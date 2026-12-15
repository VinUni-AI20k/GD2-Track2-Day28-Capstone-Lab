#!/usr/bin/env bash
# Self-contained; requires Docker, od and tr. Compatible with macOS bash 3.2.
# No host psql, .env or published port; only disposable anonymous volumes.
set +x
set -uo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd) || exit 1
init_dir="$root/infra/postgres/init"
healthcheck="$root/infra/postgres/healthcheck.sh"
failures=0
owned_containers=''
container=''
context='setup'
pass() { printf 'PASS %s: %s\n' "$context" "$1"; }
fail() { printf 'FAIL %s: %s\n' "$context" "$1"; failures=$((failures + 1)); }
cleanup() {
    # Only IDs returned by our successful docker create calls enter this list.
    for owned_id in $owned_containers; do
        docker rm --force --volumes "$owned_id" >/dev/null 2>&1 || :
    done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

for tool in docker od tr; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        fail "required tool: $tool"
        exit 1
    fi
done
if ! docker info >/dev/null 2>&1; then
    fail 'Docker daemon is reachable'
    exit 1
fi
if [ ! -f "$init_dir/00-init.sh" ] || [ ! -f "$healthcheck" ]; then
    fail 'init and healthcheck scripts exist'
    exit 1
fi
random_hex() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
POSTGRES_USER=cp1_owner
POSTGRES_PASSWORD=$(random_hex) || exit 1
CDC_PASSWORD=$(random_hex) || exit 1
INGEST_DB_PASSWORD=$(random_hex) || exit 1
# Exercise SQL literal quoting and real password authentication together.
APP_DB_PASSWORD="$(random_hex)'$(random_hex)" || exit 1
AIRFLOW_DB_PASSWORD=$(random_hex) || exit 1
LITELLM_DB_PASSWORD=$(random_hex) || exit 1
LANGFUSE_DB_PASSWORD=$(random_hex) || exit 1
AGENT_DB_PASSWORD=$(random_hex) || exit 1
export POSTGRES_USER POSTGRES_PASSWORD CDC_PASSWORD INGEST_DB_PASSWORD APP_DB_PASSWORD
export AIRFLOW_DB_PASSWORD LITELLM_DB_PASSWORD LANGFUSE_DB_PASSWORD AGENT_DB_PASSWORD
suffix="$$-$(random_hex)"

launch() {
    local database=$1 mode=$2 created_id
    local agent_env=() storage=()
    case "$mode" in
        valid) agent_env=(--env AGENT_DB_PASSWORD) ;;
        empty) agent_env=(--env AGENT_DB_PASSWORD=) ;;
        missing) agent_env=() ;;
    esac
    if [ "$mode" = valid ]; then
        storage=(--tmpfs /var/lib/postgresql/data:rw)
    else
        storage=(--volume /var/lib/postgresql/data)
    fi
    # Pass names only: Docker reads values from the inherited environment.
    if ! created_id=$(docker create --name "cp1-pg-$suffix-$database-$mode" \
        "${storage[@]}" \
        --mount "type=bind,source=$init_dir,target=/docker-entrypoint-initdb.d,readonly" \
        --mount "type=bind,source=$healthcheck,target=/usr/local/bin/day28-postgres-healthcheck.sh,readonly" \
        --env POSTGRES_USER --env POSTGRES_PASSWORD --env "POSTGRES_DB=$database" \
        --env POSTGRES_HOST_AUTH_METHOD=scram-sha-256 \
        --env 'POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --encoding=UTF8' \
        --env CDC_PASSWORD --env INGEST_DB_PASSWORD --env APP_DB_PASSWORD \
        --env AIRFLOW_DB_PASSWORD --env LITELLM_DB_PASSWORD --env LANGFUSE_DB_PASSWORD \
        ${agent_env[@]+"${agent_env[@]}"} --env LC_ALL=C \
        pgvector/pgvector:pg16 postgres -c wal_level=logical \
        -c log_statement=all -c log_min_duration_statement=0 2>/dev/null); then
        fail 'create throwaway container (image pull may be needed)'
        return 1
    fi
    container=$created_id
    owned_containers="$owned_containers $created_id"
    if ! docker start "$container" >/dev/null 2>&1; then
        fail 'start throwaway container'
        return 1
    fi
}

password_variable() {
    case "$1" in
        cp1_owner) printf POSTGRES_PASSWORD ;;
        cdc) printf CDC_PASSWORD ;;
        ingest) printf INGEST_DB_PASSWORD ;;
        agent_app) printf APP_DB_PASSWORD ;;
        airflow) printf AIRFLOW_DB_PASSWORD ;;
        litellm) printf LITELLM_DB_PASSWORD ;;
        langfuse) printf LANGFUSE_DB_PASSWORD ;;
        agent_state) printf AGENT_DB_PASSWORD ;;
        *) return 1 ;;
    esac
}
sql() {
    local role=$1 database=$2 statement=$3 secret_name
    secret_name=$(password_variable "$role") || return 1
    # Secrets stay inside the container environment; argv contains only the key.
    printf '%s\n' "$statement" | docker exec -i "$container" bash -c '
        set +x
        export PGPASSWORD="${!1}" PGCONNECT_TIMEOUT=3
        exec psql -X -h 127.0.0.1 -U "$2" -d "$3" \
            -v ON_ERROR_STOP=1 -v VERBOSITY=verbose -Atq
    ' verify "$secret_name" "$role" "$database" 2>&1
}
check_sql() {
    local label=$1 role=$2 database=$3 expected=$4 statement=$5 output
    if output=$(sql "$role" "$database" "$statement") && [ "$output" = "$expected" ]; then
        pass "$label"
    else
        # Never dump command output or container logs: they may contain secrets.
        fail "$label"
    fi
}
denied() {
    local label=$1 role=$2 database=$3 statement=$4 output
    if output=$(sql "$role" "$database" "$statement"); then
        fail "$label (unexpected success)"
    else
        case "$output" in
            *'42501:'*'permission denied'*) pass "$label" ;;
            *) fail "$label (expected SQLSTATE 42501 permission error)" ;;
        esac
    fi
}
denied_connect() {
    local role=$1 database=$2 output
    if output=$(sql "$role" "$database" 'SELECT 1;'); then
        fail "$role cannot CONNECT $database (unexpected success)"
    else
        # libpq startup failures do not expose SQLSTATE through psql verbosity.
        case "$output" in
            *'FATAL:'*"permission denied for database \"$database\""*)
                pass "$role cannot CONNECT $database" ;;
            *) fail "$role cannot CONNECT $database (expected database permission error)" ;;
        esac
    fi
}
wait_final() {
    local attempt=0 output
    while [ "$attempt" -lt 120 ]; do
        # The temporary entrypoint server has listen_addresses=''. Requiring
        # TCP plus PID 1 = postgres excludes it and the entrypoint shell.
        if docker exec "$container" bash -c \
            'read -r name < /proc/1/comm; [ "$name" = postgres ]' >/dev/null 2>&1; then
            if output=$(sql cp1_owner capstone 'SELECT 1;') && [ "$output" = 1 ]; then
                pass 'final server accepts authenticated TCP'
                return 0
            fi
        fi
        if [ "$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null)" != true ]; then
            fail 'final server starts (container exited during init)'
            return 1
        fi
        sleep 1
        attempt=$((attempt + 1))
    done
    fail 'final server starts within 120 seconds'
    return 1
}

suite() {
    local role database table key value name mode output logs secret escaped
    if docker exec "$container" bash /usr/local/bin/day28-postgres-healthcheck.sh >/dev/null 2>&1; then
        pass 'healthcheck accepts completed init'
    else
        fail 'healthcheck accepts completed init'
    fi
    check_sql 'five required databases' cp1_owner capstone 5 \
        "SELECT count(*) FROM pg_database WHERE datname IN ('capstone','airflow','litellm','langfuse','agent');"
    check_sql 'all five databases use UTF8' cp1_owner capstone t "
        SELECT count(*)=5 AND bool_and(pg_encoding_to_char(encoding)='UTF8')
        FROM pg_database WHERE datname IN ('capstone','airflow','litellm','langfuse','agent');"
    check_sql 'seven LOGIN roles with exact security attributes' cp1_owner capstone t "
        SELECT count(*) = 7 AND bool_and(rolcanlogin AND NOT rolsuper AND NOT rolcreatedb
            AND NOT rolcreaterole AND NOT rolbypassrls AND rolreplication = (rolname = 'cdc'))
        FROM pg_roles WHERE rolname IN ('cdc','ingest','agent_app','airflow','litellm','langfuse','agent_state');"
    check_sql 'database ownership uses the configured admin' cp1_owner capstone t "
        SELECT bool_and(pg_get_userbyid(datdba) = CASE datname
            WHEN 'capstone' THEN 'cp1_owner' WHEN 'agent' THEN 'agent_state' ELSE datname END)
        FROM pg_database WHERE datname IN ('capstone','airflow','litellm','langfuse','agent');"
    check_sql 'PUBLIC has neither CONNECT nor TEMP on the five databases' cp1_owner capstone 0 "
        SELECT count(*) FROM pg_database d, LATERAL aclexplode(d.datacl) a
        WHERE d.datname IN ('capstone','airflow','litellm','langfuse','agent')
            AND a.grantee = 0 AND a.privilege_type IN ('CONNECT','TEMPORARY');"
    check_sql 'vector extension' cp1_owner capstone 1 "SELECT count(*) FROM pg_extension WHERE extname='vector';"
    check_sql 'wal_level=logical' cp1_owner capstone logical 'SHOW wal_level;'
    check_sql 'publication contains exactly the three source tables' cp1_owner capstone \
        crm.accounts,erp.credit_requests,erp.orders "
        SELECT string_agg(schemaname || '.' || tablename, ',' ORDER BY schemaname, tablename)
        FROM pg_publication_tables WHERE pubname='day28_publication';"
    check_sql 'publication is explicit, with all CDC operations' cp1_owner capstone t "
        SELECT NOT puballtables AND pubinsert AND pubupdate AND pubdelete AND pubtruncate
        FROM pg_publication WHERE pubname='day28_publication';"
    check_sql 'all 30 contract columns are NOT NULL' cp1_owner capstone t "
        SELECT count(*)=30 AND bool_and(is_nullable='NO') FROM information_schema.columns
        WHERE (table_schema,table_name) IN (('crm','accounts'),('erp','orders'),
            ('erp','credit_requests'),('serving','account_features'));"
    check_sql 'exact column names, order and types' cp1_owner capstone t "
        WITH expected(schema_name, table_name, columns) AS (VALUES
            ('crm','accounts','id:text,display_name:text,region:text,segment:text,status:text,credit_vnd:int8,updated_at:timestamptz'),
            ('erp','orders','id:text,account_id:text,amount_vnd:int8,status:text,updated_at:timestamptz'),
            ('erp','credit_requests','id:text,account_id:text,requested_vnd:int8,reason:text,status:text,idempotency_key:text,updated_at:timestamptz'),
            ('serving','account_features','account_id:text,display_name:text,region:text,segment:text,status:text,credit_vnd:int8,confirmed_orders:int8,confirmed_total_vnd:int8,open_credit_requests:int8,gold_version:int8,published_at:timestamptz')
        ) SELECT bool_and(e.columns = COALESCE((
            SELECT string_agg(c.column_name || ':' || c.udt_name, ',' ORDER BY c.ordinal_position)
            FROM information_schema.columns c
            WHERE c.table_schema=e.schema_name AND c.table_name=e.table_name), '')) FROM expected e;"
    check_sql 'both cascading FKs have leading-column indexes' cp1_owner capstone 2 "
        SELECT count(*) FROM pg_constraint c WHERE c.contype='f' AND c.confdeltype='c'
        AND c.confrelid='crm.accounts'::regclass AND c.conrelid IN
            ('erp.orders'::regclass,'erp.credit_requests'::regclass)
        AND EXISTS (SELECT FROM pg_index i WHERE i.indrelid=c.conrelid
            AND i.indisvalid AND i.indkey[0]=c.conkey[1]);"
    check_sql 'serving has no foreign key to live CRM' cp1_owner capstone 0 "
        SELECT count(*) FROM pg_constraint WHERE contype='f' AND conrelid='serving.account_features'::regclass;"

    for role in cdc ingest agent_app airflow litellm langfuse agent_state; do
        for database in capstone airflow litellm langfuse agent; do
            case "$role:$database" in
                cdc:capstone|ingest:capstone|agent_app:capstone|airflow:airflow|litellm:litellm|langfuse:langfuse|agent_state:agent)
                    check_sql "$role authenticates and CONNECTs $database" "$role" "$database" "$role" 'SELECT current_user;' ;;
                *) denied_connect "$role" "$database" ;;
            esac
        done
    done
    for role in airflow litellm langfuse agent_state; do
        database=$role
        [ "$role" != agent_state ] || database=agent
        check_sql "$role owns and migrates $database" "$role" "$database" '' '
            CREATE TABLE public.cp1_probe (id bigint PRIMARY KEY);
            INSERT INTO public.cp1_probe VALUES (1);
            UPDATE public.cp1_probe SET id=2;
            DELETE FROM public.cp1_probe;
            DROP TABLE public.cp1_probe;
            CREATE TEMP TABLE cp1_temp (id bigint);'
    done

    check_sql 'admin loads source seed and published snapshot' cp1_owner capstone '' "
        INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
            VALUES ('C-verify','Công ty Hư Cấu Kiểm Tra','Bắc','sme','active',100000000);
        INSERT INTO erp.orders (id,account_id,amount_vnd,status)
            VALUES ('O-verify','C-verify',20000000,'confirmed');
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
            VALUES ('R-seed','C-verify',10000000,'Kiểm tra','verify-seed');
        INSERT INTO serving.account_features VALUES
            ('C-verify','Công ty Hư Cấu Kiểm Tra','Bắc','sme','active',100000000,1,20000000,1,1,now());"
    for role in cdc agent_app; do
        for table in crm.accounts erp.orders erp.credit_requests; do
            if output=$(sql "$role" capstone "SELECT * FROM $table;") && [ -n "$output" ]; then
                pass "$role SELECT * FROM $table"
            else
                fail "$role SELECT * FROM $table"
            fi
        done
    done
    for role in cdc agent_app ingest; do
        for table in crm.accounts erp.orders erp.credit_requests serving.account_features; do
            [ "$role:$table" != ingest:serving.account_features ] || continue
            check_sql "$role has no table or column UPDATE on $table" cp1_owner capstone t "
                SELECT NOT has_table_privilege('$role','$table','UPDATE')
                    AND NOT bool_or(has_column_privilege('$role',attrelid,attnum,'UPDATE'))
                FROM pg_attribute WHERE attrelid='$table'::regclass AND attnum>0 AND NOT attisdropped;"
        done
    done
    check_sql 'agent_app INSERT is exactly the five allowed columns' cp1_owner capstone t "
        SELECT count(*)=30 AND NOT bool_or(has_table_privilege('agent_app',attrelid,'INSERT'))
            AND bool_and(has_column_privilege('agent_app',attrelid,attnum,'INSERT') =
                (attrelid='erp.credit_requests'::regclass AND attname IN
                    ('id','account_id','requested_vnd','reason','idempotency_key')))
        FROM pg_attribute WHERE attrelid IN ('crm.accounts'::regclass,'erp.orders'::regclass,
            'erp.credit_requests'::regclass,'serving.account_features'::regclass)
            AND attnum>0 AND NOT attisdropped;"
    for role in ingest agent_app; do
        check_sql "$role SELECT serving" "$role" capstone 1 'SELECT count(*) FROM serving.account_features;'
    done
    denied 'cdc cannot SELECT serving' cdc capstone 'SELECT * FROM serving.account_features;'
    for table in crm.accounts erp.orders erp.credit_requests; do
        denied "ingest cannot SELECT $table" ingest capstone "SELECT * FROM $table;"
    done
    check_sql 'ingest INSERT serving without a live CRM account' ingest capstone ghost "
        INSERT INTO serving.account_features VALUES ('ghost','Hư Cấu','Nam','sme','active',0,0,0,0,1,now()) RETURNING account_id;"
    check_sql 'ingest UPDATE serving' ingest capstone 2 \
        "UPDATE serving.account_features SET gold_version=2 WHERE account_id='ghost' RETURNING gold_version;"
    check_sql 'ingest DELETE serving' ingest capstone ghost \
        "DELETE FROM serving.account_features WHERE account_id='ghost' RETURNING account_id;"
    check_sql 'agent_app INSERT with ON CONFLICT replay' agent_app capstone '' "
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
        VALUES ('R-agent','C-verify',1000000,'Hư cấu','verify-agent') ON CONFLICT (idempotency_key) DO NOTHING;
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
        VALUES ('R-replay','C-verify',1000000,'Hư cấu','verify-agent') ON CONFLICT (idempotency_key) DO NOTHING;"
    check_sql 'one replayed request, submitted status and timestamp defaults' agent_app capstone t "
        SELECT count(*)=1 AND bool_and(status='submitted' AND updated_at IS NOT NULL)
        FROM erp.credit_requests WHERE idempotency_key='verify-agent';"
    denied 'agent_app cannot supply status' agent_app capstone "
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key,status)
        VALUES ('R-status','C-verify',1,'x','verify-status','approved');"
    denied 'agent_app cannot supply updated_at' agent_app capstone "
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key,updated_at)
        VALUES ('R-time','C-verify',1,'x','verify-time',now());"
    denied 'agent_app cannot upsert UPDATE' agent_app capstone "
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
        VALUES ('R-upsert','C-verify',1,'x','verify-agent') ON CONFLICT (idempotency_key) DO UPDATE SET reason='x';"

    for role in cdc ingest agent_app; do
        denied "$role cannot create schema" "$role" capstone 'CREATE SCHEMA forbidden;'
        denied "$role cannot create public table" "$role" capstone 'CREATE TABLE public.forbidden (id int);'
        denied "$role cannot create TEMP table" "$role" capstone 'CREATE TEMP TABLE forbidden (id int);'
        for table in crm.accounts erp.orders erp.credit_requests serving.account_features; do
            key=id
            [ "$table" != serving.account_features ] || key=account_id
            if [ "$role:$table" != ingest:serving.account_features ]; then
                denied "$role cannot UPDATE $table" "$role" capstone "UPDATE $table SET $key=$key;"
                denied "$role cannot DELETE $table" "$role" capstone "DELETE FROM $table;"
            fi
            denied "$role cannot TRUNCATE $table" "$role" capstone "TRUNCATE $table CASCADE;"
            case "$role:$table" in
                agent_app:erp.credit_requests|ingest:serving.account_features) continue ;;
            esac
            case "$table" in
                crm.accounts) value="('C-denied','Hư Cấu','Bắc','sme','active',0,now())" ;;
                erp.orders) value="('O-denied','C-verify',0,'draft',now())" ;;
                erp.credit_requests) value="('R-denied','C-verify',1,'x','submitted','verify-denied',now())" ;;
                serving.account_features) value="('denied','Hư Cấu','Bắc','sme','active',0,0,0,0,1,now())" ;;
            esac
            denied "$role cannot INSERT $table" "$role" capstone "INSERT INTO $table VALUES $value;"
        done
    done
    check_sql 'source accepts a per-segment over-cap account' cp1_owner capstone 401000000 "
        INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
        VALUES ('C-overcap','Hư Cấu Vượt Trần','Bắc','sme','active',401000000) RETURNING credit_vnd;"
    check_sql 'source accepts deliberately malformed IDs in all three tables' cp1_owner capstone '' "
        INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
        VALUES ('bad-account','Hư Cấu Sai Mã','Bắc','sme','active',0);
        INSERT INTO erp.orders (id,account_id,amount_vnd,status) VALUES ('bad-order','bad-account',0,'draft');
        INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key)
        VALUES ('bad-request','bad-account',1,'x','verify-bad-id');"
    check_sql 'admin deletes account with both kinds of children' cp1_owner capstone C-verify \
        "DELETE FROM crm.accounts WHERE id='C-verify' RETURNING id;"
    check_sql 'delete cascades to orders and credit requests' cp1_owner capstone 0 "
        SELECT (SELECT count(*) FROM erp.orders WHERE account_id='C-verify') +
               (SELECT count(*) FROM erp.credit_requests WHERE account_id='C-verify');"
    check_sql 'source deletion preserves the published serving row' agent_app capstone 1 \
        "SELECT count(*) FROM serving.account_features WHERE account_id='C-verify';"

    # Check every variable, both unset and empty, without letting psql run.
    for name in CDC_PASSWORD INGEST_DB_PASSWORD APP_DB_PASSWORD AIRFLOW_DB_PASSWORD \
        LITELLM_DB_PASSWORD LANGFUSE_DB_PASSWORD AGENT_DB_PASSWORD; do
        for mode in missing empty; do
            if output=$(docker exec "$container" bash -c '
                set +x
                if [ "$2" = missing ]; then unset "$1"; else export "$1="; fi
                exec bash /docker-entrypoint-initdb.d/00-init.sh
            ' verify "$name" "$mode" 2>&1); then
                fail "$name $mode is rejected before SQL (unexpected success)"
            elif [ "$output" = "H1 init: missing or empty $name" ]; then
                pass "$name $mode is rejected before SQL"
            else
                fail "$name $mode is rejected before SQL"
            fi
        done
    done

    # Reserved bootstrap DBs must fail in shell, before the SQL connection.
    for database in airflow litellm langfuse agent; do
        if output=$(docker exec "$container" bash -c '
            export POSTGRES_DB="$1"
            exec bash /docker-entrypoint-initdb.d/00-init.sh
        ' verify "$database" 2>&1); then
            fail "POSTGRES_DB=$database is rejected before SQL (unexpected success)"
        elif [ "$output" = 'H1 init: POSTGRES_DB must not be airflow, litellm, langfuse or agent' ]; then
            pass "POSTGRES_DB=$database is rejected before SQL"
        else
            fail "POSTGRES_DB=$database is rejected before SQL"
        fi
    done

    if output=$(docker exec "$container" bash /docker-entrypoint-initdb.d/00-init.sh 2>&1); then
        fail 'rerunning init rejects existing roles (unexpected success)'
    else
        case "$output" in
            *'H1 init: roles already exist:'*) pass 'rerunning init rejects existing roles before password DDL' ;;
            *) fail 'rerunning init rejects existing roles before password DDL' ;;
        esac
    fi
    if logs=$(docker logs "$container" 2>&1); then
        for name in POSTGRES_PASSWORD CDC_PASSWORD INGEST_DB_PASSWORD APP_DB_PASSWORD \
            AIRFLOW_DB_PASSWORD LITELLM_DB_PASSWORD LANGFUSE_DB_PASSWORD AGENT_DB_PASSWORD; do
            secret=${!name}
            escaped=${secret//\'/\'\'}
            case "$logs" in
                *"$secret"*|*"$escaped"*) fail "$name is absent from server logs" ;;
                *) pass "$name is absent from server logs" ;;
            esac
        done
    else
        fail 'read server logs for password leak check'
    fi
}

for database in capstone bootstrap; do
    context="POSTGRES_DB=$database"
    if launch "$database" valid && wait_final; then
        suite
    fi
done

# Also exercise the real entrypoint failure on a fresh, empty PGDATA.
for mode in missing empty; do
    context="fresh init, AGENT_DB_PASSWORD $mode"
    if launch capstone "$mode"; then
        attempt=0
        while [ "$attempt" -lt 120 ] && \
            [ "$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null)" = true ]; do
            sleep 1
            attempt=$((attempt + 1))
        done
        state=$(docker inspect -f '{{.State.Running}}:{{.State.ExitCode}}' "$container" 2>/dev/null)
        logs=$(docker logs "$container" 2>&1)
        case "$state:$logs" in
            false:0:*) fail 'entrypoint exits nonzero' ;;
            false:*'H1 init: missing or empty AGENT_DB_PASSWORD'*)
                case "$logs" in
                    *'H1 init: environment validated'*) fail 'entrypoint rejects password before SQL' ;;
                    *) pass 'entrypoint rejects password before SQL and exits nonzero' ;;
                esac ;;
            *) fail 'entrypoint rejects password and exits within 120 seconds' ;;
        esac
        if [ "$mode" = missing ] && [ "${state%%:*}" = false ]; then
            if docker start "$container" >/dev/null 2>&1 && wait_final; then
                check_sql 'failed init then restart has no H1 roles' cp1_owner capstone 0 "
                    SELECT count(*) FROM pg_roles WHERE rolname IN
                        ('cdc','ingest','agent_app','airflow','litellm','langfuse','agent_state');"
                if docker exec "$container" bash /usr/local/bin/day28-postgres-healthcheck.sh >/dev/null 2>&1; then
                    fail 'healthcheck rejects restarted server after incomplete init'
                else
                    pass 'healthcheck rejects restarted server after incomplete init'
                fi
            else
                fail 'restart server on the same anonymous volume'
            fi
        fi
    fi
done

[ "$failures" -eq 0 ]
