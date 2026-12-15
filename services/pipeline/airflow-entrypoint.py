"""Construct the SQLAlchemy URL with escaped credentials, then use official entrypoint."""
import os
from urllib.parse import quote

password = quote(os.environ["AIRFLOW_DB_PASSWORD"], safe="")
os.environ["AIRFLOW__DATABASE__SQL_ALCHEMY_CONN"] = f"postgresql+psycopg2://airflow:{password}@postgres:5432/airflow"
os.execv("/entrypoint", ["/entrypoint", *os.sys.argv[1:]])
