#!/usr/bin/env bash
# Run against an existing stack. For the standalone fragment, for example:
# COMPOSE='docker compose -p cp12 --env-file .env -f compose/data.yaml' bash "$0"
set +x
set -uo pipefail
COMPOSE="${COMPOSE:-docker compose}"
failures=0
pass() { printf 'PASS %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; failures=$((failures + 1)); }
check() { local label=$1; shift; if "$@"; then pass "$label"; else fail "$label"; fi; }
# Deliberately split COMPOSE into words; callers supply flags, not shell code.
compose() { $COMPOSE "$@"; }

for tool in docker jq; do
    if ! command -v "$tool" >/dev/null 2>&1; then fail "required tool: $tool"; exit 1; fi
done
sql_is() {
    local expected=$1 statement=$2 result
    result=$(printf '%s\n' "$statement" | compose exec -T postgres bash -c '
        set +x
        export PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5
        exec psql -X --no-password -h 127.0.0.1 -U "$POSTGRES_USER" \
            -d capstone -v ON_ERROR_STOP=1 -Atq
    ' 2>/dev/null) && [ "$result" = "$expected" ]
}
healthy() {
    local id
    id=$(compose ps -q postgres 2>/dev/null) && [ -n "$id" ] &&
        docker inspect "$id" 2>/dev/null | jq -e 'length == 1 and .[0].State.Health.Status == "healthy"' >/dev/null
}
check 'postgres healthy (H1 init complete)' healthy
check 'postgres wal_level=logical' sql_is logical 'SHOW wal_level;'
check 'vector extension in capstone' sql_is 1 "SELECT count(*) FROM pg_extension WHERE extname='vector';"
check 'five application databases exist' sql_is 5 \
    "SELECT count(*) FROM pg_database WHERE datname IN ('capstone','airflow','litellm','langfuse','agent');"
check 'three source tables exist' sql_is 3 \
    "SELECT count(*) FROM pg_class WHERE oid IN (to_regclass('crm.accounts'),to_regclass('erp.orders'),to_regclass('erp.credit_requests')) AND relkind='r';"
check 'minio live endpoint' compose exec -T minio curl -fsS -o /dev/null http://127.0.0.1:9000/minio/health/live

buckets_exist() {
    compose exec -T minio bash -c '
        set +x
        export MC_HOST_day28="http://${MINIO_ROOT_USER}:${MINIO_ROOT_PASSWORD}@127.0.0.1:9000"
        for bucket in lake artifacts langfuse; do
            mc stat "day28/$bucket" >/dev/null 2>&1 || exit 1
        done
    ' >/dev/null 2>&1
}
anonymous_denied() {
    local status
    status=$(compose exec -T minio curl -sS -o /dev/null -w '%{http_code}' \
        'http://127.0.0.1:9000/lake?list-type=2' 2>/dev/null) && [ "$status" = 403 ]
}
check 'minio lake, artifacts, langfuse buckets exist' buckets_exist
check 'anonymous lake listing denied (403)' anonymous_denied

ports_are() {
    local service=$1 expected=$2 id
    id=$(compose ps -q "$service" 2>/dev/null) && [ -n "$id" ] || return 1
    # Inspect actual bindings, not just the desired Compose configuration.
    docker inspect "$id" 2>/dev/null | jq -e --argjson expected "$expected" '
        [.[0].HostConfig.PortBindings // {} | to_entries[] |
         .key as $port | .value[]? | {port:$port, ip:.HostIp, host:.HostPort}]
        | sort_by(.port, .ip, .host) == ($expected | sort_by(.port, .ip, .host))
    ' >/dev/null
}
check 'minio publishes only loopback 28103/28104' ports_are minio \
    '[{"port":"9000/tcp","ip":"127.0.0.1","host":"28103"},{"port":"9001/tcp","ip":"127.0.0.1","host":"28104"}]'
# Connect belongs to the data profile, so inspect it if present in this CP1 run.
connect_id=$(compose ps -q connect 2>/dev/null) || connect_id=''
if [ -n "$connect_id" ]; then
    check 'connect publishes only loopback 28115' ports_are connect \
        '[{"port":"8083/tcp","ip":"127.0.0.1","host":"28115"}]'
else
    pass 'connect port check: data profile not running'
fi
check 'postgres has no published ports' ports_are postgres '[]'
check 'kafka has no published ports' ports_are kafka '[]'
[ "$failures" -eq 0 ]
