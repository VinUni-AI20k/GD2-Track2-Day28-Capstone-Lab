import uuid
from datetime import datetime, timezone

from vinpipe import lake

NAMESPACE = "vin-day28"
PRODUCER = "https://github.com/pvchiu/GD2-Track2-Day28-nhom3-Capstone-Lab/pipeline"
SCHEMA_URL = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"


def run_uuid(airflow_run_id, step):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{NAMESPACE}/{airflow_run_id}/{step}"))


def emit(step, event_type, airflow_run_id, inputs=(), outputs=None, error=None):
    ts = datetime.now(timezone.utc)
    event = {
        "eventType": event_type,
        "eventTime": ts.isoformat(),
        "producer": PRODUCER,
        "schemaURL": SCHEMA_URL,
        "run": {"runId": run_uuid(airflow_run_id, step),
                "facets": {"airflow": {"_producer": PRODUCER, "_schemaURL": SCHEMA_URL,
                                       "airflow_run_id": airflow_run_id}}},
        "job": {"namespace": NAMESPACE, "name": f"pipeline.{step}"},
        "inputs": [{"namespace": f"s3://{lake.BUCKET}", "name": name} for name in inputs],
        "outputs": [{"namespace": f"s3://{lake.BUCKET}", "name": name,
                     "outputFacets": {"outputStatistics": {"_producer": PRODUCER, "_schemaURL": SCHEMA_URL,
                                                           "rowCount": rows}}}
                    for name, rows in (outputs or {}).items()],
    }
    if error:
        event["run"]["facets"]["errorMessage"] = {"_producer": PRODUCER, "_schemaURL": SCHEMA_URL,
                                                  "message": error, "programmingLanguage": "python"}
    lake.put_json(f"lineage/{ts:%Y%m%d}/{ts:%H%M%S%f}-{step}-{event_type}.json", event)
    return event


def recent(limit=20):
    files = lake.list_files("lineage/")
    out = []
    for path in reversed(files[-limit:]):
        event = lake.get_json(path)
        if event:
            out.append(event)
    return out
