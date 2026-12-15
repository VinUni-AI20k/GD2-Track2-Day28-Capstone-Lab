"""Shared HTTP driver; Airflow adds the dags folder to sys.path."""
import os

import requests
from airflow.exceptions import AirflowFailException


def call_step(step, **context):
    response = requests.post(
        os.getenv("PIPELINE_URL", "http://pipeline:28116") + "/steps/" + step,
        headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]},
        json={"airflow_run_id": context["run_id"]}, timeout=(5, 600 if step == "docs_embed" else 100),
    )
    if response.status_code == 422:
        # Fail immediately without retries. Include check names/counts in task logs.
        raise AirflowFailException("Data contract failed: " + response.text)
    response.raise_for_status()
    result = response.json()
    return result["changed"] if step in ("bronze", "docs_bronze") else result

