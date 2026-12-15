import os
from datetime import timedelta

import requests
from airflow.exceptions import AirflowFailException

PIPELINE_URL = os.environ.get("PIPELINE_URL", "http://pipeline:8080")

DEFAULT_ARGS = {
    "owner": "data",
    "retries": 2,
    "retry_delay": timedelta(seconds=10),
    "execution_timeout": timedelta(minutes=5),
}


def call_step(step, **context):
    resp = requests.post(
        f"{PIPELINE_URL}/steps/{step}",
        headers={"Authorization": f"Bearer {os.environ['PIPELINE_TOKEN']}"},
        json={"airflow_run_id": context["run_id"]},
        timeout=240,
    )
    if resp.status_code in (409, 422):
        raise AirflowFailException(f"{step} -> HTTP {resp.status_code}: {resp.text[:2000]}")
    resp.raise_for_status()
    body = resp.json()
    print(f"{step}: {body}")
    return body


def changed_step(step):
    def _run(**context):
        return bool(call_step(step, **context).get("changed"))
    return _run


def plain_step(step):
    def _run(**context):
        call_step(step, **context)
    return _run
