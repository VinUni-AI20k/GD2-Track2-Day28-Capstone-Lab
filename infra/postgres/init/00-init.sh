#!/usr/bin/env bash
# The official entrypoint runs this once, after creating POSTGRES_USER/POSTGRES_DB.
set +x
set -euo pipefail

missing=0
for name in CDC_PASSWORD INGEST_DB_PASSWORD APP_DB_PASSWORD AIRFLOW_DB_PASSWORD \
    LITELLM_DB_PASSWORD LANGFUSE_DB_PASSWORD AGENT_DB_PASSWORD; do
    if [ -z "${!name:-}" ]; then
        printf 'H1 init: missing or empty %s\n' "$name" >&2
        missing=1
    fi
done
if [ "$missing" -ne 0 ]; then
    exit 1
fi
case "${POSTGRES_DB:-$POSTGRES_USER}" in
    airflow|litellm|langfuse|agent)
        printf 'H1 init: POSTGRES_DB must not be airflow, litellm, langfuse or agent\n' >&2
        exit 1 ;;
esac
printf 'H1 init: environment validated\n'

# Read secrets inside psql, never through -v/argv or shell interpolation.
# The temporary entrypoint server accepts Unix sockets only.
psql --no-psqlrc --host /var/run/postgresql --username "$POSTGRES_USER" \
    --dbname "${POSTGRES_DB:-$POSTGRES_USER}" --set ON_ERROR_STOP=1 --quiet <<'SQL'
\set ECHO none
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SET log_min_duration_statement = -1;
DO $$
DECLARE existing_roles text;
BEGIN
    SELECT string_agg(rolname, ', ' ORDER BY rolname) INTO existing_roles
    FROM pg_roles WHERE rolname IN
        ('cdc','ingest','agent_app','airflow','litellm','langfuse','agent_state');
    IF existing_roles IS NOT NULL THEN
        RAISE EXCEPTION 'H1 init: roles already exist: %; use an empty volume', existing_roles;
    END IF;
END;
$$;

\getenv cdc_password CDC_PASSWORD
\getenv ingest_password INGEST_DB_PASSWORD
\getenv app_password APP_DB_PASSWORD
\getenv airflow_password AIRFLOW_DB_PASSWORD
\getenv litellm_password LITELLM_DB_PASSWORD
\getenv langfuse_password LANGFUSE_DB_PASSWORD
\getenv agent_password AGENT_DB_PASSWORD

CREATE ROLE cdc LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE REPLICATION PASSWORD :'cdc_password';
CREATE ROLE ingest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'ingest_password';
CREATE ROLE agent_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'app_password';
CREATE ROLE airflow LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'airflow_password';
CREATE ROLE litellm LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'litellm_password';
CREATE ROLE langfuse LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'langfuse_password';
CREATE ROLE agent_state LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'agent_password';

-- POSTGRES_DB may already be capstone; keep its actual admin owner.
SELECT 'CREATE DATABASE capstone'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'capstone')
\gexec
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;

REVOKE CONNECT, TEMPORARY ON DATABASE capstone, airflow, litellm, langfuse, agent FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
GRANT CONNECT ON DATABASE airflow TO airflow;
GRANT CONNECT ON DATABASE litellm TO litellm;
GRANT CONNECT ON DATABASE langfuse TO langfuse;
GRANT CONNECT ON DATABASE agent TO agent_state;

\connect capstone
CREATE EXTENSION vector;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;
REVOKE ALL ON SCHEMA crm, erp, serving FROM PUBLIC;

-- Deliberately no CHECK on ID format or per-segment credit caps:
-- graders inject bad source rows; the Silver contract must catch them.
CREATE TABLE crm.accounts (
    id text PRIMARY KEY,
    display_name text NOT NULL,
    region text NOT NULL,
    segment text NOT NULL CHECK (segment IN ('sme', 'mid', 'enterprise')),
    status text NOT NULL CHECK (status IN ('active', 'paused', 'pending')),
    credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE erp.orders (
    id text PRIMARY KEY,
    account_id text NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
    amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
    status text NOT NULL CHECK (status IN ('draft', 'confirmed', 'paid')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX orders_account_id_idx ON erp.orders(account_id);
CREATE TABLE erp.credit_requests (
    id text PRIMARY KEY,
    account_id text NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
    requested_vnd bigint NOT NULL CHECK (requested_vnd > 0),
    reason text NOT NULL,
    status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'approved', 'rejected')),
    idempotency_key text NOT NULL UNIQUE,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX credit_requests_account_id_idx ON erp.credit_requests(account_id);

-- A published Gold snapshot survives changes/deletes in the live source.
CREATE TABLE serving.account_features (
    account_id text PRIMARY KEY,
    display_name text NOT NULL,
    region text NOT NULL,
    segment text NOT NULL,
    status text NOT NULL,
    credit_vnd bigint NOT NULL,
    confirmed_orders bigint NOT NULL,
    confirmed_total_vnd bigint NOT NULL,
    open_credit_requests bigint NOT NULL,
    gold_version bigint NOT NULL,
    published_at timestamptz NOT NULL
);

GRANT USAGE ON SCHEMA crm, erp TO cdc, agent_app;
GRANT USAGE ON SCHEMA serving TO ingest, agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc, agent_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;
GRANT SELECT ON serving.account_features TO agent_app;
-- SELECT above also permits ON CONFLICT (idempotency_key) DO NOTHING.
GRANT INSERT (id, account_id, requested_vnd, reason, idempotency_key)
    ON erp.credit_requests TO agent_app;
-- Completion marker: keep this as the very last statement.
CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
SQL
