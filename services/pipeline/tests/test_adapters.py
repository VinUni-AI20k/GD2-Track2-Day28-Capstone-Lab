"""Exercise production adapters with only their Kafka/Postgres peers replaced."""
from types import SimpleNamespace

import pytest

from app import adapters
from app.model import TOPICS


class ConsumerPeer:
    def __init__(self, clock, missing=False):
        self.clock = clock
        self.closed = False
        self.assigned = None
        self.sent_account = False
        self.sent_order = False
        self.missing = missing

    def list_topics(self, timeout):
        topics = {t: SimpleNamespace(error=None, partitions={0: object()}) for t in TOPICS}
        if self.missing:
            del topics["vin.erp.orders"]
        return SimpleNamespace(topics=topics)

    def get_watermark_offsets(self, partition, **kwargs):
        assert kwargs["cached"] is False
        count = int(partition.topic == "vin.crm.accounts" or
                    (partition.topic == "vin.erp.orders" and self.clock[0] >= 0.5))
        return 0, count

    def assign(self, partitions):
        self.assigned = partitions

    def poll(self, timeout):
        self.clock[0] += 0.25
        if not self.sent_account:
            self.sent_account = True
            topic = "vin.crm.accounts"
        elif self.clock[0] >= 0.5 and not self.sent_order:
            self.sent_order = True
            topic = "vin.erp.orders"
        else:
            return None
        return SimpleNamespace(topic=lambda: topic, offset=lambda: 0,
                               key=lambda: b'{"id":"C-1"}', value=lambda: b'{}', error=lambda: None)

    def close(self):
        self.closed = True


def test_manual_assignment_rechecks_high_watermarks_until_cascade_is_quiet(monkeypatch):
    clock = [0.0]
    peer = ConsumerPeer(clock)
    configs = []
    def create(config):
        configs.append(config)
        return peer
    monkeypatch.setattr(adapters, "Consumer", create)
    monkeypatch.setattr(adapters.time, "monotonic", lambda: clock[0])
    rows = adapters.Kafka().batch({t: -1 for t in TOPICS})
    assert [r[0] for r in rows] == ["vin.crm.accounts", "vin.erp.orders"]
    assert clock[0] >= 2.5
    assert peer.closed
    assert {p.topic: p.offset for p in peer.assigned} == {t: 0 for t in TOPICS}
    assert configs[0]["enable.auto.commit"] is False
    assert configs[0]["enable.auto.offset.store"] is False
    # No subscribe/commit methods exist on this peer: production must never call them.


@pytest.mark.parametrize("scenario", ["missing", "recreated"])
def test_kafka_topic_failures_close_consumer(monkeypatch, scenario):
    clock = [0.0]
    peer = ConsumerPeer(clock, missing=scenario == "missing")
    monkeypatch.setattr(adapters, "Consumer", lambda _: peer)
    monkeypatch.setattr(adapters.time, "monotonic", lambda: clock[0])
    processed = {t: -1 for t in TOPICS}
    if scenario == "recreated":
        processed["vin.crm.accounts"] = 1
    with pytest.raises(RuntimeError) as error:
        adapters.Kafka().batch(processed)
    assert peer.closed
    assert "infra/debezium/README.md" in str(error.value)


@pytest.mark.parametrize("kwargs", [{"max_seconds": 1}, {"max_rows": 1}])
def test_busy_source_returns_what_was_read_instead_of_starving_gold(monkeypatch, kwargs):
    clock = [0.0]
    peer = ConsumerPeer(clock)
    monkeypatch.setattr(adapters, "Consumer", lambda _: peer)
    monkeypatch.setattr(adapters.time, "monotonic", lambda: clock[0])
    rows = adapters.Kafka().batch({t: -1 for t in TOPICS}, **kwargs)
    assert rows and peer.closed


class CursorPeer:
    def __init__(self, counts=(0, 0), fail=False):
        self.counts = counts
        self.fail = fail
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, query, args):
        self.queries.append((query, args))

    def fetchone(self):
        return self.counts

    def executemany(self, query, args):
        self.queries.append((query, args))
        if self.fail:
            raise RuntimeError("transaction error")


class PostgresPeer:
    def __init__(self, cursor):
        self.peer_cursor = cursor
        self.committed = False
        self.rolled_back = False

    def __enter__(self):
        return self

    def __exit__(self, kind, *args):
        self.committed = kind is None
        self.rolled_back = kind is not None

    def cursor(self):
        return self.peer_cursor


@pytest.mark.parametrize("fail", [False, True])
def test_serving_upsert_and_delete_are_one_ingest_transaction(monkeypatch, fail):
    cursor = CursorPeer(fail=fail)
    peer = PostgresPeer(cursor)
    config = {}
    def connect(**kwargs):
        config.update(kwargs)
        return peer
    monkeypatch.setattr(adapters.psycopg, "connect", connect)
    monkeypatch.setenv("INGEST_DB_PASSWORD", "contains /:@ special characters")
    row = dict(account_id="C-1", display_name="a", region="b", segment="sme", status="active", credit_vnd=1,
               confirmed_orders=0, confirmed_total_vnd=0, open_credit_requests=0)
    if fail:
        with pytest.raises(RuntimeError):
            adapters.Serving().sync([row], 0, "2026-12-15T00:00:00Z")
        assert peer.rolled_back and not peer.committed
    else:
        assert adapters.Serving().sync([row], 0, "2026-12-15T00:00:00Z")
        assert peer.committed
        assert len(cursor.queries) == 3
        assert "ON CONFLICT" in cursor.queries[1][0]
        assert "DELETE" in cursor.queries[2][0]
        assert cursor.queries[2][1] == (["C-1"],)
    assert config["user"] == "ingest" and config["dbname"] == "capstone"
    assert config["password"] == "contains /:@ special characters"


def test_serving_skip_and_version_zero_empty_repair(monkeypatch):
    monkeypatch.setenv("INGEST_DB_PASSWORD", "secret")
    matching = PostgresPeer(CursorPeer(counts=(1, 0)))
    monkeypatch.setattr(adapters.psycopg, "connect", lambda **_: matching)
    assert not adapters.Serving().sync([{}], 0, "2026-12-15T00:00:00Z")
    assert len(matching.peer_cursor.queries) == 1
    stale = PostgresPeer(CursorPeer(counts=(1, 1)))
    monkeypatch.setattr(adapters.psycopg, "connect", lambda **_: stale)
    assert adapters.Serving().sync([], 0, "2026-12-15T00:00:00Z")
    assert stale.peer_cursor.queries[-1][1] == ([],)
