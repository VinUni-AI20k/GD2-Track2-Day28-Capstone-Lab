#!/usr/bin/env bash
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
  DO \$\$
  BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'litellm') THEN
      CREATE ROLE litellm LOGIN PASSWORD '${LITELLM_DB_PASSWORD}';
    END IF;
  END
  \$\$;
  SELECT 'CREATE DATABASE litellm OWNER litellm'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'litellm')\gexec
EOSQL
