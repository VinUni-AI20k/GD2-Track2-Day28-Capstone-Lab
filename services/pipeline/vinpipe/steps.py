import json
import os
import re
import time
from datetime import datetime, timezone

import duckdb
import psycopg
import pyarrow as pa
import yaml
from confluent_kafka import Consumer, TopicPartition

from vinpipe import lake

KAFKA = os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092")
CONTRACT_PATH = os.environ.get("CONTRACT_PATH", "/contracts/silver.yaml")
TOPICS = {
    "vin.crm.accounts": "accounts",
    "vin.erp.orders": "orders",
    "vin.erp.credit_requests": "credit_requests",
}
KEY_RE = re.compile(r"^[A-Z]+-[0-9]+$")
VALID_OPS = {"c", "u", "d", "r"}
BRONZE = "bronze/cdc"
CDC_QUARANTINE = "quarantine/cdc"
CONTRACT_QUARANTINE = "quarantine/contract"
GOLD_FACTS = "gold/account_facts"
GOLD_REGION = "gold/region_summary"
MANIFEST = "manifests/latest.json"
SILVER_SOURCE = "state/silver_source.json"

BRONZE_SCHEMA = pa.schema([
    ("topic", pa.string()), ("partition", pa.int32()), ("offset_id", pa.int64()), ("key_id", pa.string()),
    ("op", pa.string()), ("after_json", pa.string()), ("source_ms", pa.int64()),
    ("ingested_ms", pa.int64()), ("run_id", pa.string()),
])
CDC_QUARANTINE_SCHEMA = pa.schema([
    ("topic", pa.string()), ("partition", pa.int32()), ("offset_id", pa.int64()), ("reason", pa.string()),
    ("raw_key", pa.string()), ("raw_value", pa.string()), ("ingested_ms", pa.int64()), ("run_id", pa.string()),
])
CONTRACT_QUARANTINE_SCHEMA = pa.schema([
    ("run_id", pa.string()), ("checked_ms", pa.int64()), ("dataset", pa.string()), ("check_name", pa.string()),
    ("violations", pa.int64()), ("sample_json", pa.string()),
])

SILVER_SQL = {
    "accounts": """
        SELECT json_extract_string(after_json, '$.id') AS id,
               json_extract_string(after_json, '$.display_name') AS display_name,
               json_extract_string(after_json, '$.region') AS region,
               json_extract_string(after_json, '$.segment') AS segment,
               json_extract_string(after_json, '$.status') AS status,
               TRY_CAST(json_extract_string(after_json, '$.credit_vnd') AS BIGINT) AS credit_vnd,
               TRY_CAST(json_extract_string(after_json, '$.updated_at') AS TIMESTAMPTZ) AS updated_at,
               offset_id AS source_offset, source_ms
        FROM latest ORDER BY id""",
    "orders": """
        SELECT json_extract_string(after_json, '$.id') AS id,
               json_extract_string(after_json, '$.account_id') AS account_id,
               TRY_CAST(json_extract_string(after_json, '$.amount_vnd') AS BIGINT) AS amount_vnd,
               json_extract_string(after_json, '$.status') AS status,
               TRY_CAST(json_extract_string(after_json, '$.updated_at') AS TIMESTAMPTZ) AS updated_at,
               offset_id AS source_offset, source_ms
        FROM latest ORDER BY id""",
    "credit_requests": """
        SELECT json_extract_string(after_json, '$.id') AS id,
               json_extract_string(after_json, '$.account_id') AS account_id,
               TRY_CAST(json_extract_string(after_json, '$.requested_vnd') AS BIGINT) AS requested_vnd,
               json_extract_string(after_json, '$.reason') AS reason,
               json_extract_string(after_json, '$.status') AS status,
               json_extract_string(after_json, '$.idempotency_key') AS idempotency_key,
               TRY_CAST(json_extract_string(after_json, '$.updated_at') AS TIMESTAMPTZ) AS updated_at,
               offset_id AS source_offset, source_ms
        FROM latest ORDER BY id""",
}

GOLD_FACTS_SQL = """
    WITH o AS (
        SELECT account_id,
               count(*) FILTER (WHERE status IN ('confirmed', 'paid')) AS confirmed_orders,
               coalesce(sum(amount_vnd) FILTER (WHERE status IN ('confirmed', 'paid')), 0) AS confirmed_total_vnd,
               count(*) AS total_orders
        FROM orders GROUP BY account_id),
    r AS (
        SELECT account_id, count(*) FILTER (WHERE status = 'submitted') AS open_requests
        FROM credit_requests GROUP BY account_id)
    SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
           CAST(coalesce(o.confirmed_orders, 0) AS INTEGER) AS confirmed_orders,
           CAST(coalesce(o.confirmed_total_vnd, 0) AS BIGINT) AS confirmed_total_vnd,
           CAST(coalesce(o.total_orders, 0) AS INTEGER) AS total_orders,
           CAST(coalesce(r.open_requests, 0) AS INTEGER) AS open_requests,
           a.updated_at
    FROM accounts a LEFT JOIN o ON o.account_id = a.id LEFT JOIN r ON r.account_id = a.id
    ORDER BY a.id"""

GOLD_REGION_SQL = """
    SELECT region,
           CAST(count(*) AS INTEGER) AS accounts,
           CAST(count(*) FILTER (WHERE status = 'active') AS INTEGER) AS active_accounts,
           CAST(sum(credit_vnd) AS BIGINT) AS total_credit_vnd,
           CAST(sum(confirmed_orders) AS INTEGER) AS confirmed_orders,
           CAST(sum(confirmed_total_vnd) AS BIGINT) AS confirmed_total_vnd,
           CAST(sum(open_requests) AS INTEGER) AS open_requests
    FROM facts GROUP BY region ORDER BY region"""


class StepResult(dict):
    def __init__(self, changed, outputs=None, inputs=None, **extra):
        super().__init__(changed=changed, **extra)
        self.outputs = outputs or {}
        self.inputs = inputs or []


class ContractViolation(Exception):
    def __init__(self, report):
        super().__init__(f"contract vi phạm: {', '.join(f['check'] for f in report['failed'])}")
        self.report = report


class GuardError(Exception):
    pass


def now_ms():
    return int(time.time() * 1000)


def processed_offsets():
    con = duckdb.connect()
    seen = {}
    for path, schema in ((BRONZE, BRONZE_SCHEMA), (CDC_QUARANTINE, CDC_QUARANTINE_SCHEMA)):
        tbl = lake.read(path, schema=schema).select(["topic", "partition", "offset_id"])
        con.register("t", tbl)
        for topic, part, off in con.execute(
                "SELECT topic, partition, max(offset_id) FROM t GROUP BY 1, 2").fetchall():
            seen[(topic, part)] = max(seen.get((topic, part), -1), off)
        con.unregister("t")
    return seen


def parse_message(msg):
    raw_key = msg.key().decode() if msg.key() else None
    raw_value = msg.value().decode() if msg.value() is not None else None
    if raw_value is None:
        return "tombstone", None
    try:
        key = json.loads(raw_key) if raw_key else None
        value = json.loads(raw_value)
    except (ValueError, TypeError):
        return "invalid", "json không hợp lệ"
    key_id = key.get("id") if isinstance(key, dict) else None
    op = value.get("op") if isinstance(value, dict) else None
    after = value.get("after") if isinstance(value, dict) else None
    if not isinstance(key_id, str) or not KEY_RE.match(key_id):
        return "invalid", f"khóa không đúng dạng: {key_id!r}"
    if op not in VALID_OPS:
        return "invalid", f"op không hợp lệ: {op!r}"
    if op != "d" and not isinstance(after, dict):
        return "invalid", "thiếu after"
    if op != "d" and after.get("id") != key_id:
        return "invalid", "after.id khác khóa"
    source_ms = (value.get("source") or {}).get("ts_ms") or value.get("ts_ms") or 0
    return "ok", {"key_id": key_id, "op": op,
                  "after_json": json.dumps(after, ensure_ascii=False) if after is not None else None,
                  "source_ms": int(source_ms)}


def step_bronze(run_id, max_messages=20000, max_seconds=20):
    seen = processed_offsets()
    consumer = Consumer({"bootstrap.servers": KAFKA, "group.id": "vin-pipeline-bronze",
                         "enable.auto.commit": False, "auto.offset.reset": "earliest"})
    try:
        meta = consumer.list_topics(timeout=10)
        targets = {}
        for topic in TOPICS:
            if topic not in meta.topics:
                continue
            for part in meta.topics[topic].partitions:
                low, high = consumer.get_watermark_offsets(TopicPartition(topic, part), timeout=10)
                start = max(seen.get((topic, part), -1) + 1, low)
                if start < high:
                    targets[(topic, part)] = (start, high)
        rows, bad, tombstones = [], [], 0
        if targets:
            consumer.assign([TopicPartition(t, p, s) for (t, p), (s, _) in targets.items()])
            pending = {k: h for k, (_, h) in targets.items()}
            deadline = time.time() + max_seconds
            ingested = now_ms()
            while pending and time.time() < deadline and len(rows) + len(bad) < max_messages:
                for msg in consumer.consume(num_messages=500, timeout=1.0):
                    if msg.error():
                        continue
                    tp = (msg.topic(), msg.partition())
                    status, parsed = parse_message(msg)
                    if status == "ok":
                        rows.append({"topic": msg.topic(), "partition": msg.partition(), "offset_id": msg.offset(),
                                     "ingested_ms": ingested, "run_id": run_id, **parsed})
                    elif status == "invalid":
                        bad.append({"topic": msg.topic(), "partition": msg.partition(), "offset_id": msg.offset(),
                                    "reason": parsed,
                                    "raw_key": msg.key().decode(errors="replace") if msg.key() else None,
                                    "raw_value": msg.value().decode(errors="replace")[:4000],
                                    "ingested_ms": ingested, "run_id": run_id})
                    else:
                        tombstones += 1
                    if tp in pending and msg.offset() >= pending[tp] - 1:
                        pending.pop(tp)
    finally:
        consumer.close()
    if bad:
        lake.write(CDC_QUARANTINE, pa.Table.from_pylist(bad, schema=CDC_QUARANTINE_SCHEMA), "append")
    if not rows:
        current = lake.version(BRONZE)
        published = (lake.get_json(MANIFEST) or {}).get("bronze_version", -1)
        behind = current is not None and current > published
        return StepResult(behind, outputs={BRONZE: 0}, inputs=list(TOPICS), quarantined=len(bad),
                          tombstones=tombstones, catching_up=behind)
    version = lake.write(BRONZE, pa.Table.from_pylist(rows, schema=BRONZE_SCHEMA), "append")
    return StepResult(True, outputs={BRONZE: len(rows)}, inputs=list(TOPICS), rows=len(rows),
                      quarantined=len(bad), tombstones=tombstones, bronze_version=version,
                      max_source_ms=max(r["source_ms"] for r in rows))


def step_silver(run_id):
    bronze_version = lake.version(BRONZE)
    bronze = lake.read(BRONZE, version=bronze_version, schema=BRONZE_SCHEMA)
    con = duckdb.connect()
    con.register("bronze", bronze)
    outputs, versions = {}, {}
    for topic, name in TOPICS.items():
        con.execute(f"""
            CREATE OR REPLACE TEMP VIEW latest AS
            SELECT * FROM (
                SELECT *, row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) AS rn
                FROM bronze WHERE topic = '{topic}') WHERE rn = 1 AND op <> 'd'""")
        tbl = con.execute(SILVER_SQL[name]).arrow()
        versions[name] = lake.write(f"silver/{name}", tbl, "overwrite")
        outputs[f"silver/{name}"] = tbl.num_rows
    lake.put_json(SILVER_SOURCE, {"bronze_version": bronze_version, "silver_versions": versions})
    return StepResult(True, outputs=outputs, inputs=[BRONZE], silver_versions=versions,
                      bronze_version=bronze_version)


def load_contract():
    with open(CONTRACT_PATH, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def run_contract(run_id, scope):
    contract = load_contract()
    datasets = [d for d in contract["schema"] if d.get("scope") == scope]
    con = duckdb.connect()
    versions = {}
    for d in datasets:
        name = d["name"]
        versions[name] = lake.version(d["physicalName"])
        tbl = lake.read(d["physicalName"])
        if tbl is None:
            raise GuardError(f"chưa có {d['physicalName']}")
        con.register(name, tbl)
    failed, checks = [], []
    for d in datasets:
        for check in d.get("quality", []):
            sql = check["query"]
            n = con.execute(f"SELECT count(*) FROM ({sql}) v").fetchone()[0]
            checks.append({"dataset": d["name"], "check": check["name"], "violations": n})
            if n != check.get("mustBe", 0):
                sample = con.execute(f"SELECT * FROM ({sql}) v LIMIT 20").fetch_arrow_table().to_pylist()
                failed.append({"dataset": d["name"], "check": check["name"], "violations": n,
                               "sample": sample})
    ts = datetime.now(timezone.utc)
    report = {"contract": contract["id"], "contract_version": contract["version"], "scope": scope,
              "run_id": run_id, "checked_at": ts.isoformat(), "silver_versions": versions,
              "status": "failed" if failed else "passed", "checks": checks, "failed": failed}
    lake.put_json(f"contracts/reports/{ts:%Y%m%d}/{ts:%H%M%S%f}-{scope}.json", report)
    lake.put_json(f"contracts/latest_{scope}.json", report)
    if failed:
        rows = [{"run_id": run_id, "checked_ms": now_ms(), "dataset": f["dataset"], "check_name": f["check"],
                 "violations": f["violations"], "sample_json": json.dumps(f["sample"], ensure_ascii=False,
                                                                         default=str)} for f in failed]
        lake.write(CONTRACT_QUARANTINE, pa.Table.from_pylist(rows, schema=CONTRACT_QUARANTINE_SCHEMA), "append")
        raise ContractViolation(report)
    return StepResult(True, outputs={f"contracts/latest_{scope}.json": len(checks)},
                      inputs=[d["physicalName"] for d in datasets], ok=True, checks=len(checks))


def require_contract(scope, names):
    report = lake.get_json(f"contracts/latest_{scope}.json")
    if not report or report.get("status") != "passed":
        raise GuardError(f"contract {scope} chưa đạt, không được đi tiếp")
    current = {n: lake.version(f"silver/{n}") for n in names}
    if report.get("silver_versions") != current:
        raise GuardError(f"silver đã đổi sau lần kiểm contract {scope}: {current} != {report.get('silver_versions')}")


def step_contract(run_id):
    return run_contract(run_id, "core")


def step_gold(run_id):
    require_contract("core", list(TOPICS.values()))
    con = duckdb.connect()
    for name in TOPICS.values():
        con.register(name, lake.read(f"silver/{name}"))
    facts = con.execute(GOLD_FACTS_SQL).arrow()
    con.register("facts", facts)
    region = con.execute(GOLD_REGION_SQL).arrow()
    facts_version = lake.write(GOLD_FACTS, facts, "overwrite")
    region_version = lake.write(GOLD_REGION, region, "overwrite")
    return StepResult(True, outputs={GOLD_FACTS: facts.num_rows, GOLD_REGION: region.num_rows},
                      inputs=[f"silver/{n}" for n in TOPICS.values()], gold_version=facts_version,
                      region_summary_version=region_version)


def ingest_dsn():
    return (f"host={os.environ.get('PG_HOST', 'postgres')} dbname=capstone user=ingest "
            f"password={os.environ['INGEST_DB_PASSWORD']}")


def step_publish(run_id):
    gold_version = lake.version(GOLD_FACTS)
    if gold_version is None:
        raise GuardError("chưa có Gold")
    manifest = lake.get_json(MANIFEST) or {}
    if manifest.get("gold_version") == gold_version:
        return StepResult(False, outputs={"serving.account_features": 0}, inputs=[GOLD_FACTS],
                          gold_version=gold_version)
    facts = lake.read(GOLD_FACTS, version=gold_version).to_pylist()
    published = datetime.now(timezone.utc)
    cols = ["account_id", "display_name", "region", "segment", "status", "credit_vnd", "confirmed_orders",
            "confirmed_total_vnd", "open_requests"]
    with psycopg.connect(ingest_dsn()) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))",
                        ([f["account_id"] for f in facts],))
            cur.executemany(
                f"INSERT INTO serving.account_features ({', '.join(cols)}, gold_version, published_at) "
                f"VALUES ({', '.join(['%s'] * (len(cols) + 2))}) ON CONFLICT (account_id) DO UPDATE SET "
                + ", ".join(f"{c} = EXCLUDED.{c}" for c in cols[1:] + ["gold_version", "published_at"]),
                [[f[c] for c in cols] + [gold_version, published] for f in facts],
            )
        conn.commit()
    con = duckdb.connect()
    con.register("bronze", lake.read(BRONZE, schema=BRONZE_SCHEMA).select(["source_ms"]))
    max_source_ms = con.execute("SELECT max(source_ms) FROM bronze").fetchone()[0]
    published_ms = int(published.timestamp() * 1000)
    cdc_delay = round((published_ms - max_source_ms) / 1000, 3) if max_source_ms else None
    new_manifest = {"gold_version": gold_version, "region_summary_version": lake.version(GOLD_REGION),
                    "bronze_version": (lake.get_json(SILVER_SOURCE) or {}).get("bronze_version"),
                    "published_at": published.isoformat(), "published_ms": published_ms,
                    "cdc_delay_seconds": cdc_delay, "latest_source_ms": max_source_ms,
                    "airflow_run_id": run_id, "accounts": len(facts)}
    lake.put_json(MANIFEST, new_manifest)
    lake.put_json(f"manifests/history/{gold_version:08d}.json", new_manifest)
    return StepResult(True, outputs={"serving.account_features": len(facts), MANIFEST: 1}, inputs=[GOLD_FACTS],
                      gold_version=gold_version, cdc_delay_seconds=cdc_delay)
