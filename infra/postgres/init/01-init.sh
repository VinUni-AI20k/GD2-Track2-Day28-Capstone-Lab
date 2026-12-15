#!/usr/bin/env bash
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v cdc_pw="$CDC_PASSWORD" \
  -v ingest_pw="$INGEST_DB_PASSWORD" \
  -v app_pw="$APP_DB_PASSWORD" \
  -v airflow_pw="$AIRFLOW_DB_PASSWORD" \
  -v litellm_pw="$LITELLM_DB_PASSWORD" \
  -v langfuse_pw="$LANGFUSE_DB_PASSWORD" \
  -v agent_pw="$AGENT_DB_PASSWORD" <<'SQL'
CREATE ROLE cdc WITH LOGIN REPLICATION PASSWORD :'cdc_pw';
CREATE ROLE ingest WITH LOGIN PASSWORD :'ingest_pw';
CREATE ROLE agent_app WITH LOGIN PASSWORD :'app_pw';
CREATE ROLE airflow WITH LOGIN PASSWORD :'airflow_pw';
CREATE ROLE litellm WITH LOGIN PASSWORD :'litellm_pw';
CREATE ROLE langfuse WITH LOGIN PASSWORD :'langfuse_pw';
CREATE ROLE agent_state WITH LOGIN PASSWORD :'agent_pw';

CREATE DATABASE capstone;
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;
REVOKE ALL ON DATABASE capstone FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname capstone <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;

CREATE TABLE crm.accounts (
  id text PRIMARY KEY CHECK (id ~ '^C-[0-9]+$'),
  display_name text NOT NULL,
  region text NOT NULL,
  segment text NOT NULL CHECK (segment IN ('sme','mid','enterprise')),
  status text NOT NULL CHECK (status IN ('active','paused','pending')),
  credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE erp.orders (
  id text PRIMARY KEY CHECK (id ~ '^O-[0-9]+$'),
  account_id text NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
  amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
  status text NOT NULL CHECK (status IN ('draft','confirmed','paid')),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX orders_account_idx ON erp.orders(account_id);

CREATE TABLE erp.credit_requests (
  id text PRIMARY KEY CHECK (id ~ '^R-[0-9]+$'),
  account_id text NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
  requested_vnd bigint NOT NULL CHECK (requested_vnd > 0),
  reason text NOT NULL,
  status text NOT NULL CHECK (status IN ('submitted','approved','rejected')),
  idempotency_key text NOT NULL UNIQUE,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX credit_requests_account_idx ON erp.credit_requests(account_id);

CREATE TABLE serving.account_features (
  account_id text PRIMARY KEY,
  display_name text NOT NULL,
  region text NOT NULL,
  segment text NOT NULL,
  status text NOT NULL,
  credit_vnd bigint NOT NULL,
  confirmed_orders integer NOT NULL,
  confirmed_total_vnd bigint NOT NULL,
  open_requests integer NOT NULL,
  gold_version bigint NOT NULL,
  published_at timestamptz NOT NULL
);

CREATE TABLE public.seed_info (
  seed integer NOT NULL,
  checksum text NOT NULL,
  accounts integer NOT NULL,
  orders integer NOT NULL,
  credit_requests integer NOT NULL,
  loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION public.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.updated_at IS NOT DISTINCT FROM OLD.updated_at THEN
    NEW.updated_at := now();
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER accounts_touch BEFORE UPDATE ON crm.accounts FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();
CREATE TRIGGER orders_touch BEFORE UPDATE ON erp.orders FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();
CREATE TRIGGER credit_requests_touch BEFORE UPDATE ON erp.credit_requests FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;

GRANT USAGE ON SCHEMA crm, erp TO cdc;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO cdc;

GRANT USAGE ON SCHEMA serving TO ingest;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;

GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp, serving TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname agent -c "ALTER SCHEMA public OWNER TO agent_state;"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname airflow -c "ALTER SCHEMA public OWNER TO airflow;"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname litellm -c "ALTER SCHEMA public OWNER TO litellm;"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname langfuse -c "ALTER SCHEMA public OWNER TO langfuse;"
