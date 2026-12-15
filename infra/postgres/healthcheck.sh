#!/usr/bin/env bash
set +x
set -euo pipefail

# The entrypoint's temporary server listens only on the local socket.
pg_isready -h 127.0.0.1 -p "${PGPORT:-5432}" -U "$POSTGRES_USER" -d capstone >/dev/null 2>&1 || exit 1
# Socket auth normally needs no password; support password auth without argv/logs.
export PGPASSWORD="${POSTGRES_PASSWORD:-}" PGCONNECT_TIMEOUT=3
result=$(psql -X --no-password -h /var/run/postgresql -p "${PGPORT:-5432}" \
    -U "$POSTGRES_USER" -d capstone -v ON_ERROR_STOP=1 -Atq \
    -c "SELECT EXISTS (SELECT FROM pg_publication WHERE pubname='day28_publication');" 2>/dev/null) || exit 1
[ "$result" = t ]
