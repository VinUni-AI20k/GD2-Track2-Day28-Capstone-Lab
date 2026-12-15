"""Only Kafka and serving Postgres are replaced by fakes in the step tests."""
import os
import time
from urllib.request import urlopen
import json

from confluent_kafka import Consumer, TopicPartition, KafkaException
import psycopg

from .model import TOPICS


def connect_running():
    try:
        url = os.getenv("CONNECT_URL", "http://connect:8083") + "/connectors/day28-postgres/status"
        with urlopen(url, timeout=2) as response:
            status = json.load(response)
        parts = [status.get("connector", {})] + status.get("tasks", [])
        return bool(status.get("tasks")) and all(p.get("state") == "RUNNING" for p in parts)
    except Exception:
        return False


class Kafka:
    def batch(self, processed, quiet_seconds=2, max_seconds=20, max_rows=100000):
        consumer = Consumer({"bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
                             # librdkafka requires group.id even for manual assignment.
                             # No subscribe, group coordination, offset store or commit occurs.
                             "group.id": "day28-manual-unused", "enable.auto.commit": False,
                             "enable.auto.offset.store": False, "allow.auto.create.topics": False,
                             "enable.partition.eof": True, "socket.timeout.ms": 5000})
        deadline = time.monotonic() + max_seconds
        positions = {topic: processed[topic] + 1 for topic in TOPICS}
        rows = []
        try:
            metadata = consumer.list_topics(timeout=5)
            for topic in TOPICS:
                info = metadata.topics.get(topic)
                if info is None or info.error or set(info.partitions) != {0}:
                    raise RuntimeError(f"{topic}: missing topic or not single-partition; see infra/debezium/README.md")
            def watermarks():
                ends = {}
                for topic in TOPICS:
                    low, high = consumer.get_watermark_offsets(TopicPartition(topic, 0), timeout=3, cached=False)
                    if positions[topic] > high or positions[topic] < low:
                        raise RuntimeError(f"{topic}: topic recreated or history missing; see infra/debezium/README.md")
                    ends[topic] = high
                return ends
            ends = watermarks()
            consumer.assign([TopicPartition(topic, 0, offset) for topic, offset in positions.items()])
            quiet_since = None
            while time.monotonic() < deadline and len(rows) < max_rows:
                if all(positions[t] >= ends[t] for t in TOPICS):
                    refreshed = watermarks()
                    if refreshed != ends:
                        ends, quiet_since = refreshed, None
                    elif quiet_since is None:
                        quiet_since = time.monotonic()
                    elif time.monotonic() - quiet_since >= quiet_seconds:
                        return rows
                message = consumer.poll(0.1)
                if message is None:
                    continue
                if message.error():
                    from confluent_kafka import KafkaError
                    if message.error().code() == KafkaError._PARTITION_EOF:
                        continue
                    raise KafkaException(message.error())
                topic, offset = message.topic(), message.offset()
                if offset < positions[topic]:
                    continue
                if offset != positions[topic]:
                    raise RuntimeError(f"{topic}: offset gap; see infra/debezium/README.md")
                rows.append((topic, offset, message.key(), message.value()))
                positions[topic] = offset + 1
                quiet_since = None
            # A busy source may never go quiet. Take what was read rather than starve
            # Gold; if this splits a cascading delete, the contract blocks publication
            # and the next run, which sees the remaining events, heals it.
            if rows:
                return rows
            raise RuntimeError("CDC made no progress within the time bound")
        finally:
            consumer.close()


class Serving:
    def sync(self, rows, version, published_at):
        with psycopg.connect(host=os.getenv("PGHOST", "postgres"), port=os.getenv("PGPORT", "5432"),
                              dbname="capstone", user="ingest", password=os.environ["INGEST_DB_PASSWORD"],
                              connect_timeout=5) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*), count(*) FILTER (WHERE gold_version IS DISTINCT FROM %s) "
                               "FROM serving.account_features", (version,))
                count, wrong_version = cursor.fetchone()
                if count == len(rows) and wrong_version == 0:
                    return False
                columns = ["account_id", "display_name", "region", "segment", "status", "credit_vnd",
                           "confirmed_orders", "confirmed_total_vnd", "open_credit_requests"]
                all_columns = columns + ["gold_version", "published_at"]
                query = ("INSERT INTO serving.account_features (" + ",".join(all_columns) + ") VALUES (" +
                         ",".join(["%s"] * len(all_columns)) + ") ON CONFLICT (account_id) DO UPDATE SET " +
                         ",".join(f"{c}=EXCLUDED.{c}" for c in all_columns[1:]))
                cursor.executemany(query, [tuple(row[c] for c in columns) + (version, published_at) for row in rows])
                cursor.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s::text[]))",
                               ([row["account_id"] for row in rows],))
            # Context manager commits the upserts and deletions together.
        return True
