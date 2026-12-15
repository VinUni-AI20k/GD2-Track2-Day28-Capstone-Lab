from datetime import datetime

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from vin_common import DEFAULT_ARGS, changed_step, plain_step

with DAG(
    dag_id="vin_cdc_pipeline",
    description="CDC -> Bronze -> Silver -> contract -> Gold -> publish",
    start_date=datetime(2026, 1, 1),
    schedule="* * * * *",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["vin-day28", "lakehouse"],
) as dag:
    cdc_to_bronze = ShortCircuitOperator(task_id="cdc_to_bronze", python_callable=changed_step("bronze"))
    bronze_to_silver = PythonOperator(task_id="bronze_to_silver", python_callable=plain_step("silver"))
    contract_check = PythonOperator(task_id="contract_check", python_callable=plain_step("contract"))
    silver_to_gold = PythonOperator(task_id="silver_to_gold", python_callable=plain_step("gold"))
    publish = PythonOperator(task_id="publish", python_callable=plain_step("publish"))

    cdc_to_bronze >> bronze_to_silver >> contract_check >> silver_to_gold >> publish
