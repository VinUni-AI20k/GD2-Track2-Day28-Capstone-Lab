\set ON_ERROR_STOP on
\getenv cdc_pass CDC_PASSWORD
\getenv ingest_pass INGEST_DB_PASSWORD
\getenv app_pass APP_DB_PASSWORD
\getenv airflow_pass AIRFLOW_DB_PASSWORD
\getenv llm_pass LITELLM_DB_PASSWORD
\getenv langfuse_pass LANGFUSE_DB_PASSWORD
\getenv state_pass AGENT_DB_PASSWORD
CREATE ROLE cdc LOGIN REPLICATION PASSWORD :'cdc_pass';
CREATE ROLE ingest LOGIN PASSWORD :'ingest_pass';
CREATE ROLE agent_app LOGIN PASSWORD :'app_pass';
CREATE ROLE airflow LOGIN PASSWORD :'airflow_pass';
CREATE ROLE litellm LOGIN PASSWORD :'llm_pass';
CREATE ROLE langfuse LOGIN PASSWORD :'langfuse_pass';
CREATE ROLE agent_state LOGIN PASSWORD :'state_pass';
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;
REVOKE CONNECT ON DATABASE airflow, litellm, langfuse, agent, capstone FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving AUTHORIZATION ingest;

CREATE TABLE crm.accounts (
    id text PRIMARY KEY CHECK (id ~ '^C-[0-9]+$'),
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    region text NOT NULL,
    segment text NOT NULL CHECK (segment IN ('sme','mid','enterprise')),
    status text NOT NULL CHECK (status IN ('active','paused','pending')),
    credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE erp.orders (
    id text PRIMARY KEY CHECK (id ~ '^O-[0-9]+$'),
    account_id text NOT NULL REFERENCES crm.accounts(id),
    amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
    status text NOT NULL CHECK (status IN ('draft','confirmed','paid')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE erp.credit_requests (
    id text PRIMARY KEY CHECK (id ~ '^R-[0-9]+$'),
    account_id text NOT NULL REFERENCES crm.accounts(id),
    requested_vnd bigint NOT NULL CHECK (requested_vnd > 0),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted','approved','rejected')),
    idempotency_key text NOT NULL UNIQUE,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX orders_by_account ON erp.orders(account_id);
CREATE INDEX requests_by_account ON erp.credit_requests(account_id);
CREATE TABLE public.seed_info (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    seed bigint NOT NULL, checksum text NOT NULL
);
CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
GRANT USAGE ON SCHEMA crm, erp TO cdc, agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc, agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
GRANT USAGE ON SCHEMA serving TO agent_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ingest IN SCHEMA serving GRANT SELECT ON TABLES TO agent_app;
