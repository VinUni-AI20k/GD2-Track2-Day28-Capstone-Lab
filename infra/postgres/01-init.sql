\getenv cdc_password CDC_PASSWORD
\getenv ingest_password INGEST_DB_PASSWORD
\getenv app_password APP_DB_PASSWORD
\getenv airflow_password AIRFLOW_DB_PASSWORD
\getenv litellm_password LITELLM_DB_PASSWORD
\getenv langfuse_password LANGFUSE_DB_PASSWORD
\getenv agent_password AGENT_DB_PASSWORD

CREATE ROLE cdc LOGIN REPLICATION PASSWORD :'cdc_password';
CREATE ROLE ingest LOGIN PASSWORD :'ingest_password';
CREATE ROLE agent_app LOGIN PASSWORD :'app_password';
CREATE ROLE airflow LOGIN PASSWORD :'airflow_password';
CREATE ROLE litellm LOGIN PASSWORD :'litellm_password';
CREATE ROLE langfuse LOGIN PASSWORD :'langfuse_password';
CREATE ROLE agent_state LOGIN PASSWORD :'agent_password';

CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;

-- Grant access to each application database through its owner.
REVOKE ALL ON DATABASE airflow, litellm, langfuse, agent FROM PUBLIC;
REVOKE ALL ON DATABASE postgres, template1 FROM PUBLIC;

BEGIN;

REVOKE ALL ON DATABASE capstone FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;

CREATE EXTENSION vector;

CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;

CREATE TABLE crm.accounts (
    id text PRIMARY KEY,
    display_name text NOT NULL,
    region text NOT NULL,
    segment text NOT NULL CHECK (segment IN ('sme', 'mid', 'enterprise')),
    status text NOT NULL CHECK (status IN ('active', 'paused', 'pending')),
    credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Remove dependent ERP rows when a test or source load deletes an account.
CREATE TABLE erp.orders (
    id text PRIMARY KEY,
    account_id text NOT NULL REFERENCES crm.accounts (id) ON DELETE CASCADE,
    amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
    status text NOT NULL CHECK (status IN ('draft', 'confirmed', 'paid')),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE erp.credit_requests (
    id text PRIMARY KEY,
    account_id text NOT NULL REFERENCES crm.accounts (id) ON DELETE CASCADE,
    requested_vnd bigint NOT NULL CHECK (requested_vnd > 0),
    reason text NOT NULL,
    status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted', 'approved', 'rejected')),
    idempotency_key text NOT NULL UNIQUE,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX orders_account_id_idx ON erp.orders (account_id);
CREATE INDEX credit_requests_account_id_idx ON erp.credit_requests (account_id);

-- This snapshot follows the published Gold version and can lag the live CRM.
CREATE TABLE serving.account_features (
    account_id text PRIMARY KEY,
    credit_vnd bigint NOT NULL,
    confirmed_order_count bigint NOT NULL,
    confirmed_total_vnd bigint NOT NULL,
    open_request_count bigint NOT NULL,
    gold_version bigint NOT NULL
);

CREATE PUBLICATION day28_publication
    FOR TABLE crm.accounts, erp.orders, erp.credit_requests;

GRANT USAGE ON SCHEMA crm, erp TO cdc;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc;

GRANT USAGE ON SCHEMA serving TO ingest;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;

GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests, serving.account_features TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;

COMMIT;
