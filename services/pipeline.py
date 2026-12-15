"""Single-writer Delta lakehouse. The manifest is the committed read boundary."""
import hashlib
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.config import Config
from confluent_kafka import Consumer, TopicPartition
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError
import duckdb
from fastapi import Header, HTTPException, Request
import psycopg
import pyarrow as pa
from prometheus_client import Counter, Gauge
import yaml

from common import api, embed, env, qdrant, require

app = api()
lock = threading.Lock()
steps = Counter("day28_pipeline_steps", "Pipeline outcomes", ("step", "outcome"))
version = Gauge("day28_pipeline_gold_version", "Published Delta version")
published = Gauge("day28_pipeline_published_seconds", "Publication time")
delay = Gauge("day28_pipeline_cdc_delay_seconds", "Seconds since newest CDC event at commit")
s3 = boto3.client("s3", endpoint_url="http://minio:9000", region_name="us-east-1",
                  aws_access_key_id="day28admin", aws_secret_access_key=env("S3_PASSWORD"),
                  config=Config(s3={"addressing_style": "path"}, request_checksum_calculation="when_required"))
opts = dict(AWS_ENDPOINT_URL="http://minio:9000", AWS_REGION="us-east-1", AWS_ALLOW_HTTP="true",
            AWS_ACCESS_KEY_ID="day28admin", AWS_SECRET_ACCESS_KEY=env("S3_PASSWORD"),
            AWS_S3_ALLOW_UNSAFE_RENAME="true", AWS_EC2_METADATA_DISABLED="true")
tables = {"vin.crm.accounts": "accounts", "vin.erp.orders": "orders", "vin.erp.credit_requests": "credit_requests"}
contracts = yaml.safe_load(Path(__file__).with_name("contracts.yaml").read_text(encoding="utf-8"))
manifest = "manifests/latest.json"
docstate = "manifests/documents.json"
lake_root = os.environ.get("LAKE_ROOT", "s3://lake").rstrip("/")
DOCUMENT_SCHEMA = pa.schema([(name, pa.string()) for name in
                            ("id", "title", "category", "min_role", "content")])


def get(path):
    try:
        return json.loads(s3.get_object(Bucket="lake", Key=path)["Body"].read())
    except s3.exceptions.NoSuchKey:
        return {}


def put(path, data):
    s3.put_object(Bucket="lake", Key=path, Body=json.dumps(data, ensure_ascii=False, default=str).encode())


def keys(prefix):
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket="lake", Prefix=prefix)
    return sorted((r["Key"] for page in pages for r in page.get("Contents", [])), reverse=True)


def delta(name, v=None):
    return DeltaTable(lake_root + "/" + name, version=v, storage_options=opts)


def current(name):
    try:
        return delta(name).version()
    except TableNotFoundError:
        return -1


def rows(name, v=None):
    return delta(name, v).to_pyarrow_table().to_pylist()


def save(name, data, append=False):
    table = data if isinstance(data, pa.Table) else pa.Table.from_pylist(data)
    write_deltalake(lake_root + "/" + name, table, storage_options=opts,
                    mode="append" if append else "overwrite")
    return current(name)


def as_db(names):
    db = duckdb.connect(config={"threads": 2, "memory_limit": "240MB"})
    for name in names:
        db.register(name, delta("silver/" + name).to_pyarrow_table())
    return db


def bronze():
    name = "bronze/cdc"
    events = rows(name) if current(name) >= 0 else []
    start = {topic: 0 for topic in tables}
    for row in events:
        start[row["topic"]] = max(start[row["topic"]], row["offset_id"] + 1)
    client = Consumer({"bootstrap.servers": "kafka:9092", "group.id": "day28-pipeline",
                       "enable.auto.commit": False, "auto.offset.reset": "earliest"})
    batch = []
    try:
        parts = []
        ends = {}
        for topic, offset in start.items():
            part = TopicPartition(topic, 0, offset)
            low, high = client.get_watermark_offsets(part, timeout=10)
            if low > offset:
                raise ValueError("CDC offset is no longer available")
            if high > offset:
                parts.append(part)
                ends[topic] = high
        if parts:
            client.assign(parts)
            deadline = time.monotonic() + 20
            while ends and time.monotonic() < deadline:
                msg = client.poll(1)
                if msg is None:
                    continue
                if msg.error():
                    raise RuntimeError(str(msg.error()))
                topic, offset = msg.topic(), msg.offset()
                if topic not in ends:
                    continue
                if offset + 1 >= ends[topic]:
                    del ends[topic]
                if not msg.value():
                    continue
                try:
                    val = json.loads(msg.value())
                    key = json.loads(msg.key())["id"]
                    prefix = dict(accounts="C", orders="O", credit_requests="R")[tables[topic]]
                    if not re.fullmatch(prefix + r"-\d+", key) or val["op"] not in ("c", "u", "d", "r"):
                        raise ValueError()
                    if val["op"] != "d" and val["after"]["id"] != key:
                        raise ValueError()
                    batch.append(dict(topic=topic, offset_id=offset, key_id=key, op=val["op"],
                                      after_json=json.dumps(val["after"]), source_ms=val["source"]["ts_ms"]))
                except (TypeError, KeyError, ValueError):
                    put(f"quarantine/{topic}-{offset}.json", {"topic": topic, "offset": offset})
                    steps.labels("bronze", "contract_failure").inc()
            if ends:
                raise TimeoutError("Incomplete Kafka batch")
    finally:
        client.close()
    if batch:
        save(name, batch, True)
    # If a later task failed before publication, retry that batch on the next DAG.
    v = current(name)
    done = max(get(manifest).get("source_version", -1), get("contracts/rejected.json").get("version", -1))
    return {"changed": v > done, "rows": len(batch), "bronze_version": v}


def silver():
    latest = {}
    for event in rows("bronze/cdc"):
        k = (event["topic"], event["key_id"])
        if k not in latest or latest[k]["offset_id"] < event["offset_id"]:
            latest[k] = event
    total = 0
    for topic, table in tables.items():
        data = [json.loads(e["after_json"]) for (t, _), e in latest.items() if t == topic and e["op"] != "d"]
        name = "silver/" + table
        if not data:
            data = delta(name).to_pyarrow_table().slice(0, 0)
        save(name, data)
        total += len(data)
    return {"rows": total}


def contract(kind, run):
    with as_db(tables.values() if kind == "cdc" else ["documents"]) as db:
        checks = {name: db.execute(query).fetchone()[0] for name, query in contracts[kind].items()}
        failed = {k: n for k, n in checks.items() if n}
        source = current("bronze/cdc" if kind == "cdc" else "bronze/documents")
        names = list(tables.values()) if kind == "cdc" else ["documents"]
        result = dict(kind=kind, version=source, checks=checks, failed=failed, run_id=run,
                      silver_versions={name: current("silver/" + name) for name in names})
        put(f"contracts/{kind}/{time.time_ns()}.json", result)
        if failed:
            bad_rows = []
            if "credit_cap" in failed:
                query = contracts[kind]["credit_cap"].replace("count(*)", "*")
                bad_rows = db.execute(query).fetch_arrow_table().to_pylist()
            elif kind == "docs":
                bad_rows = rows("silver/documents")
            put(f"quarantine/{kind}-{time.time_ns()}.json", dict(result, violations=bad_rows))
            if kind == "cdc":
                put("contracts/rejected.json", result)
            raise HTTPException(422, {"failed": failed, "version": source})
        put(f"contracts/{kind}-valid.json", result)
        return {"checks": len(checks), "rows": len(checks)}


def ensure_valid(kind):
    source = current("bronze/cdc" if kind == "cdc" else "bronze/documents")
    valid = get(f"contracts/{kind}-valid.json")
    names = list(tables.values()) if kind == "cdc" else ["documents"]
    versions = {name: current("silver/" + name) for name in names}
    if valid.get("version") != source or valid.get("silver_versions") != versions:
        raise HTTPException(422, "Contract not verified for this version")
    return source


def gold():
    v = ensure_valid("cdc")
    staged = get("manifests/staged.json")
    if staged.get("source_version") == v:
        return dict(staged, changed=False)
    with as_db(tables.values()) as db:
        facts = db.execute("""
            SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.credit_vnd,
             coalesce(o.n,0) AS confirmed_orders, coalesce(o.total,0)::BIGINT AS confirmed_total_vnd,
             coalesce(r.n,0) AS open_requests
            FROM accounts a LEFT JOIN
              (SELECT account_id,count(*) n,sum(amount_vnd) total FROM orders
               WHERE status IN ('confirmed','paid') GROUP BY 1) o ON o.account_id=a.id
            LEFT JOIN (SELECT account_id,count(*) n FROM credit_requests WHERE status='submitted'
                       GROUP BY 1) r ON r.account_id=a.id ORDER BY 1
        """).fetch_arrow_table()
        db.register("facts", facts)
        regions = db.execute("""SELECT region,count(*) accounts, sum(confirmed_orders)::BIGINT confirmed_orders,
            sum(confirmed_total_vnd)::BIGINT confirmed_total_vnd FROM facts GROUP BY 1 ORDER BY 1""").fetch_arrow_table()
    stage = dict(source_version=v, rows=len(facts), gold_version=save("gold/account_facts", facts),
                 region_version=save("gold/region_summary", regions))
    put("manifests/staged.json", stage)
    return stage


def gauges(m):
    if m:
        version.set(m["gold_version"])
        published.set(m["published_at"])
        delay.set(m["cdc_delay"])


def publish():
    v = ensure_valid("cdc")
    m = get("manifests/staged.json")
    if m.get("source_version") != v:
        raise HTTPException(409, "Gold not ready")
    if get(manifest).get("source_version") == v:
        return dict(get(manifest), changed=False)
    facts = rows("gold/account_facts", m["gold_version"])
    with psycopg.connect(env("INGEST_DSN")) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS serving.account_features (
            account_id text primary key,display_name text,region text,segment text,credit_vnd bigint,
            confirmed_orders bigint,confirmed_total_vnd bigint,open_requests bigint,gold_version bigint)""")
        conn.execute("DELETE FROM serving.account_features")
        with conn.cursor().copy("COPY serving.account_features FROM STDIN") as cp:
            for item in facts:
                cp.write_row([*item.values(), m["gold_version"]])
    last_ms = max(e["source_ms"] for e in rows("bronze/cdc"))
    m.update(published_at=time.time(), cdc_delay=max(0, time.time() - last_ms / 1000))
    put(manifest, m)
    gauges(m)
    return m


def documents():
    return json.loads(Path("/data/documents.json").read_text(encoding="utf-8"))


def docs_bronze():
    docs = documents()
    revision = hashlib.sha256(json.dumps(docs, sort_keys=True).encode()).hexdigest()
    previous = get(docstate)
    if previous.get("revision") == revision:
        return {"changed": False, "rows": 0}
    if get("manifests/docs-staged.json").get("revision") != revision:
        # A reverted snapshot may already exist in Bronze. Append a revision once,
        # otherwise identical old snapshots become duplicate Silver documents.
        seen = {r["revision"] for r in rows("bronze/documents")} if current("bronze/documents") >= 0 else set()
        if revision not in seen:
            schema = pa.schema([("revision", pa.string()), ("document", pa.string())])
            batch = pa.Table.from_pylist([dict(revision=revision, document=json.dumps(d)) for d in docs], schema=schema)
            if len(batch) or current("bronze/documents") < 0:
                save("bronze/documents", batch, True)
        put("manifests/docs-staged.json", {"revision": revision})
    return {"rows": len(docs)}


def docs_silver():
    rev = get("manifests/docs-staged.json")["revision"]
    docs = [json.loads(r["document"]) for r in rows("bronze/documents") if r["revision"] == rev]
    # Preserve duplicate IDs so the contract can reject them instead of silently
    # dropping one policy. An empty snapshot still needs the document schema.
    save("silver/documents", pa.Table.from_pylist(docs, schema=DOCUMENT_SCHEMA))
    return {"rows": len(docs)}


def docs_embed():
    ensure_valid("docs")
    docs = rows("silver/documents")
    if not qdrant("GET", allowed=(200, 404)):
        qdrant("PUT", data={"vectors": {"size": 384, "distance": "Cosine"}})
        for field in ("doc_id", "category", "min_role"):
            qdrant("PUT", "/index?wait=true", {"field_name": field, "field_schema": "keyword"})
    ids = []
    for i in range(0, len(docs), 16):
        chunk = docs[i:i + 16]
        vectors = embed([d["title"] + " " + d["content"] for d in chunk])
        points = []
        for doc, vec in zip(chunk, vectors):
            n = int(hashlib.sha256(doc["id"].encode()).hexdigest()[:14], 16)
            ids.append(n)
            points.append(dict(id=n, vector=vec, payload=dict(doc, doc_id=doc["id"])))
        qdrant("PUT", "/points?wait=true", {"points": points})
    stale = list(set(get(docstate).get("ids", [])) - set(ids))
    if stale:
        qdrant("POST", "/points/delete?wait=true", {"points": stale})
    put(docstate, dict(get("manifests/docs-staged.json"), ids=ids))
    return {"rows": len(ids)}


def lineage(step, run, uid, event, n=0):
    now = datetime.now(timezone.utc)
    producer = "https://vin-day28.local/pipeline"
    schema = "https://openlineage.io/spec/2-0-2/OpenLineage.json"
    silver_names = ["silver/" + name for name in tables.values()]
    gold_names = ["gold/account_facts", "gold/region_summary"]
    sources, targets = {
        "bronze": (list(tables), ["bronze/cdc"]),
        "silver": (["bronze/cdc"], silver_names),
        "contract": (silver_names, ["contracts/cdc"]),
        "gold": (silver_names, gold_names),
        "publish": (gold_names, ["serving.account_features"]),
        "docs_bronze": (["documents.json"], ["bronze/documents"]),
        "docs_silver": (["bronze/documents"], ["silver/documents"]),
        "docs_contract": (["silver/documents"], ["contracts/docs"]),
        "docs_embed": (["silver/documents"], ["qdrant/docs"]),
    }[step]
    def dataset(name, output=False):
        namespace = "s3://lake"
        if name.startswith("vin."): namespace = "kafka://kafka:9092"
        if name.startswith("serving."): namespace = "postgresql://postgres/capstone"
        if name.startswith("qdrant/"): namespace = "http://qdrant:6333"
        if name == "documents.json": namespace = "file:///data"
        result = dict(namespace=namespace, name=name, facets={})
        table_version = current(name) if name.startswith(("bronze/", "silver/", "gold/")) else -1
        if table_version >= 0:
            result["facets"]["day28_deltaVersion"] = dict(_producer=producer,
                _schemaURL=schema + "#/$defs/DatasetFacet", deltaVersion=table_version)
        if output:
            count = len(rows(name)) if event == "COMPLETE" and table_version >= 0 else n
            stats = dict(_producer=producer,
                _schemaURL="https://openlineage.io/spec/facets/1-0-0/OutputStatisticsOutputDatasetFacet.json", rowCount=count)
            result["outputFacets"] = {"outputStatistics": stats}
            # Retain the legacy location consumed by the existing CP3 checker.
            result["facets"]["outputStatistics"] = stats
        return result
    data = dict(eventType=event, eventTime=now.isoformat(), run={"runId": uid, "facets": {"day28_airflow": {
                    "_producer": producer, "_schemaURL": schema + "#/$defs/RunFacet", "runId": run}}},
                job={"namespace": "vin-day28", "name": step}, producer=producer,
                schemaURL=schema + "#/$defs/RunEvent", inputs=[dataset(name) for name in sources],
                outputs=[dataset(name, True) for name in targets])
    put(f"lineage/{now:%Y%m%d}/{time.time_ns()}-{step}.json", data)


@app.middleware("http")
async def auth(req: Request, call_next):
    if req.url.path not in ("/health", "/metrics"):
        try:
            require(req.headers.get("authorization"), "PIPELINE_TOKEN")
        except HTTPException:
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "Unauthorized"}, 401)
    return await call_next(req)


@app.post("/steps/{step}")
def execute(step: str, body: dict):
    handlers = {fn.__name__: fn for fn in (bronze, silver, gold, publish, docs_bronze, docs_silver, docs_embed)}
    if step not in handlers and step not in ("contract", "docs_contract"):
        raise HTTPException(404)
    run = body["airflow_run_id"]
    uid = str(uuid.uuid4())
    with lock:
        lineage(step, run, uid, "START")
        try:
            result = handlers[step]() if step in handlers else contract("docs" if step.startswith("docs") else "cdc", run)
            lineage(step, run, uid, "COMPLETE", result["rows"])
            steps.labels(step, "ok").inc()
            return {"changed": True, **result}
        except Exception:
            steps.labels(step, "failed").inc()
            lineage(step, run, uid, "FAIL")
            raise


@app.get("/publication")
def publication():
    return get(manifest)


@app.get("/facts/{account_id}")
def facts(account_id: str):
    m = get(manifest)
    if m:
        for item in rows("gold/account_facts", m["gold_version"]):
            if account_id == item["account_id"]:
                return dict(item, gold_version=m["gold_version"])
    raise HTTPException(404, "Account not published")


@app.get("/gold/region_summary")
def regions():
    m = get(manifest)
    return dict(gold_version=m["gold_version"], rows=rows("gold/region_summary", m["region_version"]))


@app.get("/tables")
def info():
    result = {}
    for name in ["bronze/cdc", "bronze/documents", "silver/documents", "gold/account_facts", "gold/region_summary",
                 *["silver/" + n for n in tables.values()]]:
        if current(name) >= 0:
            table = delta(name)
            result[name] = dict(version=table.version(), rows=len(table.to_pyarrow_table()))
    return result


@app.get("/lineage/events")
def events(limit: int = 10):
    return [get(k) for k in keys("lineage/")[:max(1, min(limit, 100))]]


@app.get("/contracts/latest")
def contract_status():
    return {"rejected": get("contracts/rejected.json"), "quarantine": keys("quarantine/")[:5],
            "valid": get("contracts/cdc-valid.json"), "docs": get("contracts/docs-valid.json")}


@app.on_event("startup")
def init():
    gauges(get(manifest))
