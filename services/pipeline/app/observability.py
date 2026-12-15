import logging
import time
from datetime import datetime, timezone

from prometheus_client import CollectorRegistry, Counter, Gauge

from .model import JOBS, TOPICS

PRODUCER = "https://example.org/day28/pipeline"
SPEC = "https://openlineage.io/spec/"
LOG = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Metrics:
    def __init__(self, lake):
        self.registry = CollectorRegistry()
        self.steps = Counter("day28_pipeline_steps_total", "Step executions", ["step", "outcome"], registry=self.registry)
        for step in [*JOBS, "docs_bronze", "docs_silver", "docs_contract", "docs_embed"]:
            for outcome in ("ok", "failed", "error"):
                self.steps.labels(step, outcome)
        self.quarantined = Counter("day28_pipeline_quarantined_events_total", "Invalid CDC events", ["topic", "reason"], registry=self.registry)
        for topic in TOPICS:
            for reason in ("invalid_key", "invalid_json", "invalid_op", "invalid_after", "invalid_source"):
                self.quarantined.labels(topic, reason)
        for reason in ("unreadable", "invalid_json", "not_object", "invalid_id", "id_mismatch"):
            self.quarantined.labels("documents", reason)
        self.docs_contract = Gauge("day28_pipeline_docs_contract_ok", "Latest documents contract result", registry=self.registry)
        self.docs_contract.set(int(bool((lake.get("contracts/documents.json") or {}).get("ok"))))
        if lake.version("quarantine/documents") is not None:
            for row in lake.read("quarantine/documents").to_pylist():
                self.quarantined.labels("documents", row["reason"]).inc()
        self.gold = Gauge("day28_pipeline_gold_version", "Published Gold version", registry=self.registry)
        self.published = Gauge("day28_pipeline_published_seconds", "Unix time of publication", registry=self.registry)
        self.delay = Gauge("day28_pipeline_cdc_delay_seconds", "CDC publication delay", registry=self.registry)
        self.contract = Gauge("day28_pipeline_contract_ok", "Latest contract result", registry=self.registry)
        self.cdc = Gauge("day28_pipeline_cdc_running", "Connect connector and task RUNNING", registry=self.registry)
        self.publication(lake.get("manifests/latest.json"))
        report = lake.get("contracts/latest.json")
        self.contract.set(int(bool(report and report["ok"])))
        self.cdc.set(int(bool((lake.get("health/cdc.json") or {}).get("running"))))
        if lake.version("quarantine/cdc_events") is not None:
            for row in lake.read("quarantine/cdc_events").to_pylist():
                if row["reason"] != "tombstone":
                    self.quarantined.labels(row["topic"], row["reason"]).inc()

    def publication(self, manifest):
        if manifest is not None:
            self.gold.set(manifest["gold_version"])
            self.published.set(datetime.fromisoformat(manifest["published_at"].replace("Z", "+00:00")).timestamp())
            self.delay.set(manifest["cdc_delay_seconds"])


def lineage(lake, step, event_type, run_uuid, airflow_run_id, inputs, outputs):
    try:
        def dataset(name, output=False):
            if isinstance(name, dict):
                result = dict(name)
                if output and event_type == "COMPLETE":
                    manifest = lake.get("manifests/documents.json") or {}
                    result["outputFacets"] = {"outputStatistics": {"_producer": PRODUCER,
                        "_schemaURL": SPEC + "facets/1-0-2/OutputStatisticsOutputDatasetFacet.json#/$defs/OutputStatisticsOutputDatasetFacet",
                        "rowCount": manifest.get("points", 0)}}
                return result
            result = {"namespace": lake.uri, "name": name}
            version = lake.version(name)
            if output and event_type == "COMPLETE" and version is not None:
                result["facets"] = {"version": {"_producer": PRODUCER,
                    "_schemaURL": SPEC + "facets/1-0-0/DatasetVersionDatasetFacet.json#/$defs/DatasetVersionDatasetFacet",
                    "datasetVersion": str(version)}}
                result["outputFacets"] = {"outputStatistics": {"_producer": PRODUCER,
                    "_schemaURL": SPEC + "facets/1-0-2/OutputStatisticsOutputDatasetFacet.json#/$defs/OutputStatisticsOutputDatasetFacet",
                    "rowCount": lake.read(name, version).num_rows}}
            return result
        timestamp = now()
        event = {"eventType": event_type, "eventTime": timestamp, "producer": PRODUCER,
                 "schemaURL": SPEC + "2-0-2/OpenLineage.json#/$defs/RunEvent",
                 "run": {"runId": run_uuid, "facets": {"day28_airflow": {
                     "_producer": PRODUCER,
                     "_schemaURL": "https://example.org/day28/contracts/lineage-airflow-run.schema.json",
                     "airflow_run_id": airflow_run_id}}},
                 "job": {"namespace": "day28.pipeline", "name": JOBS.get(step, step)},
                 "inputs": [dataset(n) for n in inputs], "outputs": [dataset(n, True) for n in outputs]}
        day = timestamp[:10].replace("-", "")
        lake.put(f"lineage/{day}/{10**20 - time.time_ns():021d}-{run_uuid}-{event_type}.json", event)
    except Exception:
        LOG.exception("Could not write %s lineage for %s", event_type, step)
