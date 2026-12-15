from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from vin_common import DEFAULT_ARGS, changed_step, plain_step

with DAG(
    dag_id="vin_docs_pipeline",
    description="Tài liệu JSON -> Bronze -> Silver -> contract -> embed -> Qdrant docs",
    start_date=datetime(2026, 1, 1),
    schedule="*/10 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["vin-day28", "documents"],
) as dag:
    docs_bronze = ShortCircuitOperator(task_id="docs_bronze", python_callable=changed_step("docs_bronze"))
    docs_silver = PythonOperator(task_id="docs_silver", python_callable=plain_step("docs_silver"))
    docs_contract = PythonOperator(task_id="docs_contract", python_callable=plain_step("docs_contract"))
    docs_embed = PythonOperator(task_id="docs_embed", python_callable=plain_step("docs_embed"))

    docs_bronze >> docs_silver >> docs_contract >> docs_embed
