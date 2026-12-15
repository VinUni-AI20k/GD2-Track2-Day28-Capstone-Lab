"""Policy corpus ingestion, independent of the every-minute CRM flow."""
from datetime import timedelta

import pendulum
from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from pipeline_steps import call_step


with DAG(
    'documents_qdrant', start_date=pendulum.datetime(2026, 1, 1, tz='UTC'),
    schedule='*/10 * * * *', catchup=False, max_active_runs=1, is_paused_upon_creation=False,
    default_args={'retries': 2, 'retry_delay': timedelta(seconds=10),
                  'execution_timeout': timedelta(minutes=2)},
    dagrun_timeout=timedelta(minutes=20), tags=['cp3', 'documents'],
) as dag:
    bronze = ShortCircuitOperator(task_id='docs_bronze', python_callable=call_step, op_kwargs={'step': 'docs_bronze'})
    silver = PythonOperator(task_id='docs_silver', python_callable=call_step, op_kwargs={'step': 'docs_silver'})
    contract = PythonOperator(task_id='docs_contract', python_callable=call_step, op_kwargs={'step': 'docs_contract'})
    embed = PythonOperator(task_id='docs_embed', python_callable=call_step, op_kwargs={'step': 'docs_embed'},
                           execution_timeout=timedelta(minutes=12))
    bronze >> silver >> contract >> embed
