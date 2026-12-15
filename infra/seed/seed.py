"""Load once per Postgres volume, without changing the H1 schema or generator."""
import os
import subprocess
import sys
import tempfile

import psycopg

MARKER = "day28:seed-attempted:v1"


def main():
    with psycopg.connect(autocommit=True) as conn:
        # Serialize parallel seed jobs, including the generator's separate session.
        conn.execute("SELECT pg_advisory_lock(28002)")
        comment = conn.execute(
            "SELECT obj_description('crm'::regnamespace, 'pg_namespace')"
        ).fetchone()[0]
        empty = conn.execute(
            "SELECT NOT (EXISTS (SELECT FROM crm.accounts) OR "
            "EXISTS (SELECT FROM erp.orders) OR "
            "EXISTS (SELECT FROM erp.credit_requests))"
        ).fetchone()[0]
        if comment == MARKER:
            print("Seed: skipped (already seeded)")
            return
        if not empty:
            conn.execute("COMMENT ON SCHEMA crm IS 'day28:seed-attempted:v1'")
            print("Seed: skipped (existing source rows; marker set)")
            return
        with tempfile.TemporaryDirectory(prefix="day28-seed-") as out:
            subprocess.run(
                [sys.executable, "/app/generate.py", "--load-pg",
                 "--pg-dsn", "connect_timeout=10", "--seed", os.getenv("SEED", "42"),
                 "--out-dir", out],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        # The loader commits all three tables atomically; failures remain retryable.
        conn.execute("COMMENT ON SCHEMA crm IS 'day28:seed-attempted:v1'")
        print("Seed: loaded all three source tables")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Driver/loader exceptions can contain connection parameters or data.
        sys.exit(type(error).__name__)
