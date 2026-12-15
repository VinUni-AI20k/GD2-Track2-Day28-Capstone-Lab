import hashlib
import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

import duckdb
import pyarrow as pa

from .contracts import evaluate
from .documents import Documents, LOCK as DOCS_LOCK, TABLES as DOCS_TABLES
from .adapters import Kafka, Serving, connect_running
from .model import BRONZE, QUARANTINE, SILVER, TOPICS, PREFIX, FACTS, REGIONS, TABLES
from .observability import Metrics, lineage, now
from .storage import Lake, arrow

LOCK = threading.Lock()
LOG = logging.getLogger(__name__)


class StepError(Exception):
    def __init__(self, status, message, **extra):
        self.status = status
        self.body = {"message": message, **extra}
        super().__init__(message)


class Pipeline:
    def __init__(self, lake=None, kafka=None, serving=None, contract_path=None, cdc_probe=connect_running,
                 docs_dir=None, documents_contract_path=None, http=None):
        self.lake = lake or Lake()
        self.kafka = kafka or Kafka()
        self.serving = serving or Serving()
        self.contract_path = Path(contract_path or os.getenv("CONTRACT_PATH", "/contracts/crm_erp.yaml"))
        self.cdc_probe = cdc_probe
        self.metrics = Metrics(self.lake)
        self.fault = lambda point: None  # Tests inject process crashes at durable boundaries.
        self.steps = {name: getattr(self, name) for name in ("bronze", "silver", "contract", "gold", "publish")}
        self.documents = Documents(self, docs_dir, documents_contract_path, http)
        self.steps.update({name: getattr(self.documents, name) for name in
                           ("docs_bronze", "docs_silver", "docs_contract", "docs_embed")})

    def contract_hash(self):
        return hashlib.sha256(self.contract_path.read_bytes()).hexdigest()

    def silver_versions(self):
        return {name: self.lake.version("silver/" + name) for name in SILVER}

    def execute(self, step, run_id):
        if step not in self.steps:
            raise StepError(404, "Unknown step")
        lock = DOCS_LOCK if step.startswith("docs_") else LOCK
        if not lock.acquire(timeout=0.2):
            raise StepError(409, "Another pipeline step is running")
        run_uuid = str(uuid.uuid4())
        io = {
            "bronze": ([], ["bronze/cdc", "quarantine/cdc_events"]),
            "silver": (["bronze/cdc"], ["silver/" + n for n in SILVER]),
            "contract": (["silver/" + n for n in SILVER], []),
            "gold": (["silver/" + n for n in SILVER], ["gold/account_facts", "gold/region_summary"]),
            "publish": (["gold/account_facts", "gold/region_summary"], []),
            "docs_bronze": ([], ["bronze/documents", "quarantine/documents"]),
            "docs_silver": (["bronze/documents"], ["silver/documents"]),
            "docs_contract": (["silver/documents"], []),
            "docs_embed": (["silver/documents"], [{"namespace": self.documents.qdrant_url, "name": "docs"}]),
        }.get(step, ([], []))
        def emit(kind):
            lineage(self.lake, step, kind, run_uuid, run_id, *io)
        started = step not in ("bronze", "docs_bronze")
        try:
            if started:
                emit("START")
            result = self.steps[step](run_id)
            if step not in ("bronze", "docs_bronze") or result["changed"]:
                if not started:
                    emit("START")
                emit("COMPLETE")
            self.metrics.steps.labels(step, "ok").inc()
            return result
        except Exception as error:
            if not started:
                emit("START")
            emit("FAIL")
            outcome = "failed" if isinstance(error, StepError) and error.status == 422 else "error"
            self.metrics.steps.labels(step, outcome).inc()
            raise
        finally:
            lock.release()

    def processed(self):
        offsets = {topic: -1 for topic in TOPICS}
        if self.lake.version("bronze/cdc") is not None:
            for row in self.lake.read("bronze/cdc").to_pylist():
                offsets[row["topic"]] = max(offsets[row["topic"]], row["offset_id"])
        quarantined = set()
        if self.lake.version("quarantine/cdc_events") is not None:
            quarantined = {(r["topic"], r["offset_id"]) for r in self.lake.read("quarantine/cdc_events").to_pylist()}
        for topic in TOPICS:
            while (topic, offsets[topic] + 1) in quarantined:
                offsets[topic] += 1
        return offsets, quarantined

    def validate(self, topic, offset, raw_key, raw_value):
        def decode(value):
            return json.loads(value) if value is not None else None
        try:
            key = decode(raw_key)
        except (ValueError, UnicodeError, TypeError):
            key = None
        if raw_value is None:
            return None, "tombstone"
        if not isinstance(key, dict) or not isinstance(key.get("id"), str) or not re.fullmatch(PREFIX[topic] + r"-\d+", key["id"]):
            return None, "invalid_key"
        try:
            value = decode(raw_value)
        except (ValueError, UnicodeError, TypeError):
            return None, "invalid_json"
        if not isinstance(value, dict) or value.get("op") not in ("r", "c", "u", "d"):
            return None, "invalid_op"
        after = value.get("after")
        if value["op"] != "d" and (not isinstance(after, dict) or
                not all(column in after for column, _ in SILVER[TOPICS[topic]]) or after["id"] != key["id"]):
            return None, "invalid_after"
        source = value.get("source")
        if not isinstance(source, dict) or type(source.get("ts_ms")) is not int or not 0 <= source["ts_ms"] < 2**63:
            return None, "invalid_source"
        return {"topic": topic, "offset_id": offset, "key_id": key["id"], "op": value["op"],
                "after_json": json.dumps(after, ensure_ascii=False), "source_ms": source["ts_ms"]}, None

    def unfinished(self):
        version = self.lake.version("bronze/cdc")
        if version is None:
            return False
        contract_hash = self.contract_hash()
        manifest = self.lake.get("manifests/latest.json") or {}
        failed = self.lake.get("contracts/latest.json") or {}
        done = manifest.get("bronze_version") == version and manifest.get("contract_hash") == contract_hash
        rejected = (failed.get("ok") is False and failed.get("bronze_version") == version and
                    failed.get("contract_hash") == contract_hash)
        return not done and not rejected

    def bronze(self, run_id):
        running = bool(self.cdc_probe())
        self.metrics.cdc.set(int(running))
        try:
            self.lake.put("health/cdc.json", {"running": running, "checked_at": now()})
        except Exception:
            LOG.exception("Could not persist CDC health")
        offsets, quarantined = self.processed()
        events = self.kafka.batch(offsets)
        good, bad = [], []
        for topic, offset, key, value in events:
            if offset <= offsets[topic]:
                continue
            row, reason = self.validate(topic, offset, key, value)
            if reason is None:
                good.append(row)
            elif (topic, offset) not in quarantined:
                def raw(data):
                    return data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
                bad.append({"topic": topic, "offset_id": offset, "key": raw(key), "raw_value": raw(value),
                            "reason": reason, "quarantined_at": now(), "airflow_run_id": run_id})
        # Quarantine FIRST, then ONE Bronze commit. processed extends max(Bronze)
        # only through contiguous quarantined offsets: a crash cannot skip a good
        # event between bad ones, and a trailing bad event is never read forever.
        if bad:
            self.lake.write("quarantine/cdc_events", arrow(bad, QUARANTINE), append=True)
            for row in bad:
                if row["reason"] != "tombstone":
                    self.metrics.quarantined.labels(row["topic"], row["reason"]).inc()
        self.fault("after_quarantine")
        if good:
            self.lake.write("bronze/cdc", arrow(good, BRONZE), append=True)
        self.fault("after_bronze")
        return {"changed": bool(good) or self.unfinished(), "rows": len(good),
                "quarantined": len(bad), "bronze_version": self.lake.version("bronze/cdc")}

    def sql(self):
        connection = duckdb.connect()
        connection.execute("SET threads=2")
        connection.execute("SET memory_limit='512MB'")
        for name in SILVER:
            if self.lake.version("silver/" + name) is not None:
                connection.register(name, self.lake.read("silver/" + name))
        return connection

    def silver(self, run_id):
        if self.lake.version("bronze/cdc") is None:
            raise StepError(409, "Bronze is not ready")
        changed = False
        with duckdb.connect() as connection:
            connection.execute("SET threads=2")
            connection.register("cdc", self.lake.read("bronze/cdc"))
            for topic, name in TOPICS.items():
                columns = []
                for column, kind in SILVER[name]:
                    sql_type = "BIGINT" if pa.types.is_integer(kind) else "TIMESTAMPTZ" if pa.types.is_timestamp(kind) else "VARCHAR"
                    columns.append(f"TRY_CAST(json_extract_string(after_json, '$.{column}') AS {sql_type}) AS {column}")
                query = "SELECT " + ",".join(columns) + """ FROM (
                    SELECT *, row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) AS rn
                    FROM cdc WHERE topic = ?) WHERE rn=1 AND op != 'd' ORDER BY id"""
                data = connection.sql(query, params=[topic]).to_arrow_table().cast(pa.schema(SILVER[name]))
                changed = self.lake.write("silver/" + name, data) or changed
        self.lake.put("silver/latest.json", {"bronze_version": self.lake.version("bronze/cdc"),
                                           "silver_versions": self.silver_versions()})
        return {"changed": changed, "silver_versions": self.silver_versions()}

    def current_silver(self):
        versions = self.silver_versions()
        proof = self.lake.get("silver/latest.json")
        if (any(v is None for v in versions.values()) or proof is None or
                proof["silver_versions"] != versions or proof["bronze_version"] != self.lake.version("bronze/cdc")):
            raise StepError(409, "Silver must be built from current Bronze")
        return versions

    def contract(self, run_id):
        versions = self.current_silver()
        with self.sql() as connection:
            contract_hash, checks, failed = evaluate(self.contract_path, connection)
        report = {"ok": not failed, "bronze_version": self.lake.version("bronze/cdc"),
                  "silver_versions": versions, "contract_hash": contract_hash, "checks": checks,
                  "failed": failed, "airflow_run_id": run_id, "checked_at": now()}
        object_id = datetime.now().strftime("%Y%m%d") + "/" + uuid.uuid4().hex + ".json"
        self.lake.put("contracts/reports/" + object_id, report)
        if failed:
            self.lake.put("quarantine/contract/" + object_id, report)
        self.lake.put("contracts/latest.json", report)
        self.metrics.contract.set(int(not failed))
        if failed:
            raise StepError(422, "Data contract failed", failed=failed)
        return {"changed": False, **report}

    def approved(self):
        versions = self.current_silver()
        report = self.lake.get("contracts/latest.json")
        if (report is None or not report["ok"] or report["silver_versions"] != versions or
                report["contract_hash"] != self.contract_hash() or report["bronze_version"] != self.lake.version("bronze/cdc")):
            raise StepError(409, "Current Silver and contract file require a successful contract check")
        return report

    def gold(self, run_id):
        report = self.approved()
        with self.sql() as connection:
            facts = connection.sql("""
                SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
                       coalesce(o.n,0)::BIGINT AS confirmed_orders,
                       coalesce(o.total,0)::BIGINT AS confirmed_total_vnd,
                       coalesce(r.n,0)::BIGINT AS open_credit_requests
                FROM accounts a LEFT JOIN (
                    SELECT account_id, count(*) n, sum(amount_vnd) total FROM orders
                    WHERE status IN ('confirmed','paid') GROUP BY account_id
                ) o ON a.id=o.account_id LEFT JOIN (
                    SELECT account_id, count(*) n FROM credit_requests WHERE status='submitted' GROUP BY account_id
                ) r ON a.id=r.account_id ORDER BY a.id
            """).to_arrow_table().cast(pa.schema(FACTS))
            connection.register("facts", facts)
            regions = connection.sql("""
                SELECT region, count(*)::BIGINT AS accounts,
                    count(*) FILTER (WHERE status='active')::BIGINT AS active_accounts,
                    sum(credit_vnd)::BIGINT AS credit_total_vnd, sum(confirmed_orders)::BIGINT AS confirmed_orders,
                    sum(confirmed_total_vnd)::BIGINT AS confirmed_total_vnd,
                    sum(open_credit_requests)::BIGINT AS open_credit_requests
                FROM facts GROUP BY region ORDER BY region
            """).to_arrow_table().cast(pa.schema(REGIONS))
        changed_facts = self.lake.write("gold/account_facts", facts)
        changed_regions = self.lake.write("gold/region_summary", regions)
        self.fault("after_gold")
        proof = {k: report[k] for k in ("bronze_version", "silver_versions", "contract_hash")}
        proof.update(gold_version=self.lake.version("gold/account_facts"),
                     region_summary_version=self.lake.version("gold/region_summary"))
        self.lake.put("gold/latest.json", proof)
        return {"changed": changed_facts or changed_regions, **proof}

    def publish(self, run_id):
        report = self.approved()
        proof = self.lake.get("gold/latest.json")
        if (proof is None or any(proof[k] != report[k] for k in ("bronze_version", "silver_versions", "contract_hash")) or
                proof["gold_version"] != self.lake.version("gold/account_facts") or
                proof["region_summary_version"] != self.lake.version("gold/region_summary")):
            raise StepError(409, "Gold must be built from contract-approved current Silver")
        previous = self.lake.get("manifests/latest.json")
        same = previous is not None and all(previous[k] == proof[k] for k in ("gold_version", "region_summary_version"))
        pending = self.lake.get("manifests/pending.json")
        if same:
            published_at = previous["published_at"]
        elif pending and all(pending.get(k) == proof[k] for k in ("gold_version", "region_summary_version")):
            published_at = pending["published_at"]
        else:
            published_at = now()
        newest_ms = max(self.lake.read("bronze/cdc").column("source_ms").to_pylist(), default=0)
        seconds = datetime.fromisoformat(published_at.replace("Z", "+00:00")).timestamp()
        delay = previous["cdc_delay_seconds"] if same else max(0.0, seconds - newest_ms / 1000)
        manifest = {**proof, "published_at": published_at, "cdc_delay_seconds": delay}
        # Persist the timestamp before the transaction so retry heals a committed
        # serving write without giving serving and the manifest different times.
        self.lake.put("manifests/pending.json", manifest)
        rows = self.lake.read("gold/account_facts", proof["gold_version"]).to_pylist()
        repaired = self.serving.sync(rows, proof["gold_version"], published_at)
        self.fault("after_postgres")
        self.lake.put("manifests/latest.json", manifest)
        self.metrics.publication(manifest)
        return {"changed": not same, "serving_repaired": repaired, **manifest}

    def publication(self):
        manifest = self.lake.get("manifests/latest.json")
        if manifest is None:
            raise StepError(503, "No Gold publication yet")
        return manifest

    def gold_rows(self, name):
        manifest = self.publication()
        key = "gold_version" if name == "account_facts" else "region_summary_version"
        rows = self.lake.read("gold/" + name, manifest[key]).to_pylist()
        order_key = "account_id" if name == "account_facts" else "region"
        return {"gold_version": manifest["gold_version"], "published_at": manifest["published_at"],
                "rows": sorted(rows, key=lambda row: row[order_key])}

    def tables(self):
        return {name: {"version": self.lake.version(name),
                       "rows": 0 if self.lake.version(name) is None else self.lake.read(name).num_rows} for name in TABLES + DOCS_TABLES}
