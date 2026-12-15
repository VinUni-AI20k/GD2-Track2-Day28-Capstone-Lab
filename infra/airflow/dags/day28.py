from datetime import datetime, timedelta, timezone
import os
from airflow import DAG
from airflow.exceptions import AirflowFailException
from airflow.operators.python import PythonOperator, ShortCircuitOperator


def call(step, **context):
    import requests
    r = requests.post("http://pipeline:8000/steps/" + step,
                      headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]},
                      json={"airflow_run_id": context["run_id"]}, timeout=180)
    if r.status_code == 422:
        raise AirflowFailException(r.text)
    r.raise_for_status()
    print(r.json())
    return r.json()["changed"]


def build(name, schedule, tasks):
    with DAG(name, start_date=datetime(2026, 1, 1, tzinfo=timezone.utc), schedule=schedule,
             catchup=False, max_active_runs=1, is_paused_upon_creation=False,
             default_args={"retries": 2, "retry_delay": timedelta(seconds=15)}) as dag:
        last = None
        for name, step in tasks:
            op = PythonOperator if last else ShortCircuitOperator
            task = op(task_id=name, python_callable=call, op_kwargs={"step": step})
            if last:
                last >> task
            last = task
        return dag


cdc = build("day28_cdc", "* * * * *", [("cdc_to_bronze", "bronze"), ("bronze_to_silver", "silver"),
            ("contract_check", "contract"), ("silver_to_gold", "gold"), ("publish", "publish")])
docs = build("day28_documents", "*/10 * * * *", [(s, s) for s in
             ["docs_bronze", "docs_silver", "docs_contract", "docs_embed"]])
