"""CRM/ERP only. Pipeline owns data access; Airflow makes HTTP calls."""
import os
from datetime import timedelta

import pendulum
import requests
from airflow import DAG
from airflow.exceptions import AirflowFailException
from airflow.operators.python import PythonOperator, ShortCircuitOperator


def call_step(step, **context):
    response = requests.post(
        os.getenv("PIPELINE_URL", "http://pipeline:28116") + "/steps/" + step,
        headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]},
        json={"airflow_run_id": context["run_id"]}, timeout=(5, 100),
    )
    if response.status_code == 422:
        # Fail immediately without retries. Include check names/counts in task logs.
        raise AirflowFailException("Data contract failed: " + response.text)
    response.raise_for_status()
    result = response.json()
    return result["changed"] if step == "bronze" else result


with DAG(
    "crm_erp_lakehouse", start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule="* * * * *", catchup=False, max_active_runs=1, is_paused_upon_creation=False,
    default_args={"retries": 2, "retry_delay": timedelta(seconds=10),
                  "execution_timeout": timedelta(minutes=2)},
    dagrun_timeout=timedelta(minutes=8), tags=["cp3", "crm", "erp"],
) as dag:
    bronze = ShortCircuitOperator(task_id="cdc_to_bronze", python_callable=call_step, op_kwargs={"step": "bronze"})
    silver = PythonOperator(task_id="bronze_to_silver", python_callable=call_step, op_kwargs={"step": "silver"})
    contract = PythonOperator(task_id="contract_check", python_callable=call_step, op_kwargs={"step": "contract"})
    gold = PythonOperator(task_id="silver_to_gold", python_callable=call_step, op_kwargs={"step": "gold"})
    publish = PythonOperator(task_id="publish", python_callable=call_step, op_kwargs={"step": "publish"})
    bronze >> silver >> contract >> gold >> publish
