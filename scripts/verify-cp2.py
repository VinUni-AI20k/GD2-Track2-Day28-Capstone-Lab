import argparse
import csv
import fcntl
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen


COMPOSE = [
    "docker", "compose", "--profile", "core", "--profile", "data", "-f", "compose.yaml",
    "-f", "compose.postgres.yaml", "-f", "compose.storage.yaml",
    "-f", "compose.models.yaml", "-f", "compose.cdc.yaml",
]
TOPICS = {
    "vin.crm.accounts": "accounts.csv",
    "vin.erp.orders": "orders.csv",
    "vin.erp.credit_requests": "credit_requests.csv",
}
CONNECTOR = "http://127.0.0.1:28115/connectors/vin-postgres/status"
EVIDENCE = Path("evidence/cp2-cdc.txt")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def command(args, *, sql=None, timeout=60):
    proc = subprocess.run(args, input=sql, capture_output=True, text=True, timeout=timeout)
    require(proc.returncode == 0, f"{' '.join(args[:4])} exited with status {proc.returncode}")
    return proc.stdout.strip()


def postgres(sql, **variables):
    options = [f"--set={key}={value}" for key, value in variables.items()]
    return command([
        *COMPOSE, "exec", "-T", "postgres", "psql", "-XAtq",
        "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "capstone", *options,
    ], sql=sql)


def kafka(tool, *args, timeout=35):
    return command([
        *COMPOSE, "exec", "-T", "kafka", f"/opt/kafka/bin/{tool}.sh",
        "--bootstrap-server", "kafka:9092", *args,
    ], timeout=timeout)


def topic_end(topic):
    offsets = kafka("kafka-get-offsets", "--topic", f"^{topic.replace('.', '[.]')}$")
    partition = f"{topic}:0:"
    require(offsets.startswith(partition) and "\n" not in offsets,
            f"{topic} must have exactly one partition")
    return int(offsets.removeprefix(partition))


def events(topic, start, count, idle_timeout=15000):
    lines = kafka(
        "kafka-console-consumer", "--topic", topic, "--partition", "0",
        "--offset", str(start), "--max-messages", str(count),
        "--timeout-ms", str(idle_timeout), "--property", "print.key=true",
    )
    for line in lines.splitlines():
        key, value = line.split("\t", 1)
        if value == "null":
            continue
        yield json.loads(key), json.loads(value)


def checksum(folder):
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(folder)).encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def generate_twice(seed, folder, report):
    expected = folder / "first"
    replay = folder / "second"
    for output in (expected, replay):
        command([sys.executable, "data/generate.py", "--seed", str(seed), "--output", str(output)])
    fingerprint = checksum(expected)
    require(fingerprint == checksum(replay), "same seed produced different files")
    report(f"Data generator: seed {seed} produced matching SHA-256 checksums ({fingerprint})")
    return expected


def check_snapshot(folder, report):
    with urlopen(CONNECTOR, timeout=10) as response:
        status = json.load(response)
    require(status["connector"]["state"] == "RUNNING", "Debezium connector is down")
    require(status["tasks"] and all(task["state"] == "RUNNING" for task in status["tasks"]),
            "Debezium has no running task")
    report("Debezium: vin-postgres connector and task RUNNING")
    expected_by_topic = {}
    for topic, filename in TOPICS.items():
        with (folder / filename).open(newline="") as source:
            expected_by_topic[topic] = {row["id"] for row in csv.DictReader(source)}

    deadline = time.monotonic() + 90
    offsets = {}
    while time.monotonic() < deadline:
        readings = kafka("kafka-get-offsets", "--topic", "^vin[.].+$")
        offsets = {}
        for line in readings.splitlines():
            topic, partition, offset = line.split(":")
            if topic in TOPICS:
                require(partition == "0", f"{topic} must have exactly one partition")
                offsets[topic] = int(offset)
        if all(offsets.get(topic, 0) >= len(ids) > 0 for topic, ids in expected_by_topic.items()):
            break
        time.sleep(2)
    else:
        raise RuntimeError("initial snapshot did not fill all three vin.* topics")

    for topic, expected_ids in expected_by_topic.items():
        snapshot_ids = set()
        for key, value in events(topic, 0, offsets[topic]):
            if value.get("op") == "r":
                row_id = value["after"]["id"]
                require(row_id == key["id"], f"{topic} snapshot key differs from the row ID")
                snapshot_ids.add(row_id)
        require(snapshot_ids == expected_ids, f"{topic} snapshot IDs differ from generated data")
        report(f"Kafka: {topic} contains all {len(snapshot_ids)} snapshot rows")


def check_update(report):
    account = postgres("""
        SELECT json_build_object('id', id, 'credit', credit_vnd, 'updated_at', updated_at,
            'limit', CASE segment WHEN 'sme' THEN 400000000 WHEN 'mid' THEN 2000000000
                                  ELSE 10000000000 END)
        FROM crm.accounts ORDER BY id LIMIT 1;
    """)
    require(account, "CRM has no accounts")
    account = json.loads(account)
    old_amount = account["credit"]
    new_amount = old_amount + 1000000 if old_amount + 1000000 <= account["limit"] else old_amount - 1000000
    topic = "vin.crm.accounts"
    offset = topic_end(topic)
    started = time.monotonic()
    updated = postgres("""
        UPDATE crm.accounts SET credit_vnd = :'new', updated_at = clock_timestamp()
        WHERE id = :'account' AND credit_vnd = :'old' AND updated_at = :'timestamp'
        RETURNING updated_at;
    """, account=account["id"], old=old_amount, new=new_amount, timestamp=account["updated_at"])
    require(updated, "source account changed concurrently")
    try:
        for key, value in events(topic, offset, 1, idle_timeout=12000):
            if (value.get("op") == "u" and key["id"] == account["id"]
                    and value["after"]["credit_vnd"] == new_amount):
                elapsed = time.monotonic() - started
                report(f"CDC: {key['id']} credit_vnd {old_amount} -> {new_amount} at offset {offset}, read after {elapsed:.2f} s")
                break
        else:
            raise RuntimeError("Kafka did not return the source credit update")
    finally:
        restored = postgres("""
            UPDATE crm.accounts SET credit_vnd = :'old', updated_at = :'original'
            WHERE id = :'account' AND credit_vnd = :'new' AND updated_at = :'changed'
            RETURNING id;
        """, account=account["id"], old=old_amount, new=new_amount,
            original=account["updated_at"], changed=updated)
        require(restored, "source update could not be restored because the account changed")
    report("Postgres: verification update was restored")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=28)
    args = parser.parse_args()
    lines = []

    def report(line):
        print(line, flush=True)
        lines.append(line)

    workspace = Path(".work")
    workspace.mkdir(exist_ok=True)
    with (workspace / "verify-cp2.lock").open("w") as lock, tempfile.TemporaryDirectory() as temp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        report(f"CP2 · {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
        samples = generate_twice(args.seed, Path(temp), report)
        require(postgres("SELECT seed FROM crm._cp2_seed_bootstrap;") == str(args.seed),
                "DATA_SEED does not match the data seeded in Postgres")
        check_snapshot(samples, report)
        check_update(report)
        report("CP2 PASS")
        with tempfile.NamedTemporaryFile(mode="w", dir=EVIDENCE.parent, delete=False) as log:
            log.write("\n".join(lines) + "\n")
        Path(log.name).replace(EVIDENCE)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
        sys.exit(f"CP2 verification failed: {error}")
