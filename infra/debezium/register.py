"""Create ordered source topics, then idempotently register and await CDC."""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

NAME = "day28-postgres"
URL = "http://connect:8083/connectors/" + NAME
TABLES = ("crm.accounts", "erp.orders", "erp.credit_requests")


def sanitized(error):
    text = str(error)
    for key, value in os.environ.items():
        if value and ("PASSWORD" in key or "SECRET" in key):
            text = text.replace(value, "[redacted]")
    return text[:4000]


def cli(*args):
    result = subprocess.run(
        ["/kafka/bin/kafka-topics.sh", "--bootstrap-server", "kafka:9092", *args],
        capture_output=True, text=True, timeout=45,
    )
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout or "Kafka admin CLI failed")
    return result.stdout


def request(method, path="", config=None):
    req = urllib.request.Request(
        URL + path, method=method,
        data=json.dumps(config).encode() if config is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            body = response.read()
            return json.loads(body) if body else None  # Restart may return 202/204.
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Connect HTTP {error.code}: {error.read(8192).decode(errors='replace')}") from None


def main():
    deadline = time.monotonic() + 60
    while True:
        try:
            request("GET")
            exists = True
            break
        except RuntimeError as error:
            if str(error).startswith("Connect HTTP 404:"):
                exists = False
                break
            if not str(error).startswith(("Connect HTTP 409:", "Connect HTTP 503:")) or time.monotonic() >= deadline:
                raise
            time.sleep(2)
    topics = set(cli("--list").splitlines())
    missing = ["vin." + table for table in TABLES if "vin." + table not in topics]
    if exists and missing:
        raise RuntimeError(
            "Existing connector has missing source topics: " + ", ".join(missing) +
            "; retained offsets prevent a new snapshot. Follow infra/debezium/README.md"
        )
    # Explicit admin CLI creation guarantees topics exist BEFORE the connector,
    # even with broker auto-creation and worker topic creation both disabled.
    for table in TABLES:
        topic = "vin." + table
        cli("--create", "--if-not-exists", "--topic", topic,
            "--partitions", "1", "--replication-factor", "1",
            "--config", "retention.ms=-1")  # Keep full lab history for replay.
        description = cli("--describe", "--topic", topic)
        if not re.search(r"PartitionCount:\s*1\b", description):
            raise RuntimeError(f"{topic}: expected exactly one partition")
    # Heartbeats use their own topic, never the three source topics.
    cli("--create", "--if-not-exists", "--topic", "__debezium-heartbeat.vin",
        "--partitions", "1", "--replication-factor", "1",
        "--config", "retention.ms=60000")
    config = {
        "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
        "tasks.max": "1",
        "database.hostname": "postgres",
        "database.port": "5432",
        "database.dbname": "capstone",
        "database.user": "cdc",
        # This mounted Python file bypasses Compose interpolation of ${...}.
        "database.password": "${env:CDC_PASSWORD}",
        "plugin.name": "pgoutput",
        "publication.name": "day28_publication",
        "publication.autocreate.mode": "disabled",
        "slot.name": "day28_cdc",
        "slot.drop.on.stop": "false",
        "topic.prefix": "vin",
        "table.include.list": ",".join(TABLES),
        "snapshot.mode": "initial",
        # Pipeline tracks offsets: a trailing tombstone would be re-read forever.
        "tombstones.on.delete": "false",
        "decimal.handling.mode": "string",
        "time.precision.mode": "adaptive_time_microseconds",
        "key.converter": "org.apache.kafka.connect.json.JsonConverter",
        "value.converter": "org.apache.kafka.connect.json.JsonConverter",
        "key.converter.schemas.enable": "false",
        "value.converter.schemas.enable": "false",
        "heartbeat.interval.ms": "10000",
        # Generate WAL in this idle DB without a table or extra privileges. Must be
        # transactional: after a restart Debezium refuses to acknowledge any LSN
        # until it has seen a COMMIT, so a bare message would leave the slot stuck.
        "heartbeat.action.query": "SELECT pg_logical_emit_message(true, 'day28_heartbeat', '')",
        # pgoutput messages must not become records needing another Kafka topic.
        "message.prefix.exclude.list": "day28_heartbeat",
    }
    # The REST healthcheck can pass while the worker group is still rebalancing.
    deadline = time.monotonic() + 60
    while True:
        try:
            request("PUT", "/config", config)
            break
        except RuntimeError as error:
            if not str(error).startswith(("Connect HTTP 409:", "Connect HTTP 503:")) or time.monotonic() >= deadline:
                raise
            time.sleep(2)
    deadline = time.monotonic() + 180
    restarted_at = None
    last_error = "status not yet available"
    while time.monotonic() < deadline:
        try:
            status = request("GET", "/status")
        except (RuntimeError, OSError) as error:
            last_error = sanitized(error)
            time.sleep(2)
            continue
        components = [status.get("connector", {})] + status.get("tasks", [])
        if any(item.get("state") == "FAILED" for item in components):
            if restarted_at is None:
                request("POST", "/restart?includeTasks=true&onlyFailed=true")
                restarted_at = time.monotonic()
                deadline = max(deadline, restarted_at + 22)
            elif time.monotonic() - restarted_at >= 20:
                raise RuntimeError("CDC still FAILED after restart grace period: " + json.dumps(status))
        if status.get("tasks") and all(item.get("state") == "RUNNING" for item in components):
            print("CDC: connector and task RUNNING; three single-partition topics ready")
            return
        last_error = json.dumps(status)
        time.sleep(2)
    raise RuntimeError("CDC readiness timeout: " + last_error)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("CDC: " + sanitized(error))
