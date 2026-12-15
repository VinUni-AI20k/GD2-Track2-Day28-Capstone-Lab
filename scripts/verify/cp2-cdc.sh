#!/usr/bin/env bash
# Existing core+data stack; same COMPOSE override as cp1-postgres-minio.sh.
# Host prerequisites: Docker and jq. Bash 3.2; no host Python/psql required.
set +x
set -uo pipefail
COMPOSE="${COMPOSE:-docker compose}"
failures=0
compose() { $COMPOSE "$@"; }
pass() { printf 'PASS %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; failures=$((failures + 1)); }
check() { local label=$1; shift; if "$@"; then pass "$label"; else fail "$label"; fi; }
for tool in docker jq; do
    if ! command -v "$tool" >/dev/null 2>&1; then fail "required tool: $tool"; exit 1; fi
done
scratch=$(mktemp -d "${TMPDIR:-/tmp}/day28-cp2.XXXXXX") || exit 1
temp_pending=0
temp_id="C-9$(date +%s)$$"
barrier_id="${temp_id}1"

sql() {
    compose exec -T postgres bash -c '
        set +x
        export PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5
        exec psql -X --no-password -h 127.0.0.1 -U "$POSTGRES_USER" \
            -d capstone -v ON_ERROR_STOP=1 -Atq "$@"
    ' verify "$@" 2>/dev/null
}
delete_temp() {
    sql -v temp_id="$temp_id" -v barrier_id="$barrier_id" <<'SQL' >/dev/null
DELETE FROM crm.accounts WHERE id IN (:'temp_id', :'barrier_id');
SQL
}
cleanup() {
    local status=$?
    trap - EXIT
    if [ "$temp_pending" -eq 1 ]; then
        if delete_temp; then pass 'cleanup: temporary account removed'; else fail 'cleanup: temporary account removal'; status=1; fi
    fi
    rm -rf "$scratch"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

deterministic() {
    compose run --rm --no-deps -T --entrypoint python seed-data - <<'PY' >/dev/null 2>&1
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as root:
    results = []
    seed = int(os.getenv("SEED", "42"))
    for index, value in enumerate((seed, seed, seed + 1)):
        out = Path(root) / str(index)
        subprocess.run([sys.executable, "/app/generate.py", "--seed", str(value),
                        "--out-dir", str(out)], check=True, stdout=subprocess.DEVNULL)
        results.append({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in out.glob("*.jsonl")})
    assert len(results[0]) == 3 and results[0] == results[1]
    assert all(results[0][key] != results[2][key] for key in results[0])
PY
}
counts() {
    printf '%s\n' 'SELECT json_build_array((SELECT count(*) FROM crm.accounts),(SELECT count(*) FROM erp.orders),(SELECT count(*) FROM erp.credit_requests));' | sql
}
minimum_counts() {
    jq -e '.[0]>=200 and .[1]>=2000 and .[2]>=300' <<<"$before" >/dev/null
}
running() {
    compose exec -T connect curl -fsS http://127.0.0.1:8083/connectors/day28-postgres/status 2>/dev/null |
        jq -e '.connector.state == "RUNNING" and (.tasks | length == 1) and all(.tasks[]; .state == "RUNNING")' >/dev/null
}
slot_healthy() {
    printf '%s\n' "SELECT active AND wal_status IN ('reserved','extended') FROM pg_replication_slots WHERE slot_name='day28_cdc';" |
        sql | jq -eR '. == "t"' >/dev/null
}
idle_slot_advances() {
    local previous target began result
    previous=$(printf '%s\n' "SELECT confirmed_flush_lsn FROM pg_replication_slots WHERE slot_name='day28_cdc';" | sql) || return 1
    [ -n "$previous" ] || return 1
    # WAL belongs to another DB: no source rows, tables or persistent objects.
    target=$(sql -d airflow <<'SQL'
DO $$ BEGIN
    PERFORM pg_logical_emit_message(false, 'day28_cp2_idle', repeat('x', 1024));
    PERFORM pg_switch_wal(); -- Flush the probe before capturing the write LSN.
END $$;
SELECT pg_current_wal_lsn();
SQL
    ) || return 1
    began=$(date +%s)
    while [ $(( $(date +%s) - began )) -lt 90 ]; do
        result=$(sql -v previous="$previous" -v target="$target" <<'SQL'
SELECT active AND wal_status IN ('reserved','extended')
       AND confirmed_flush_lsn > :'previous'::pg_lsn
       AND confirmed_flush_lsn >= :'target'::pg_lsn
FROM pg_replication_slots WHERE slot_name='day28_cdc';
SQL
        ) || return 1
        if [ "$result" = t ]; then return 0; fi
        sleep 2
    done
    return 1
}
kafka() {
    compose exec -T -e 'KAFKA_HEAP_OPTS=-Xms16m -Xmx96m' connect "/kafka/bin/$1.sh" "${@:2}" 2>/dev/null
}
topic_end() {
    kafka kafka-get-offsets --bootstrap-server kafka:9092 --topic "$1" --time -1 |
        jq -Rer 'split(":") | select(length == 3 and .[1] == "0") | .[2] | tonumber'
}
one_partition() {
    kafka kafka-topics --bootstrap-server kafka:9092 --topic "$1" --describe |
        awk '/PartitionCount:/ {for (i=1;i<=NF;i++) if ($i=="PartitionCount:") {seen++; ok=($(i+1)==1)}} END {exit !(seen==1 && ok)}'
}
# A bounded reader: Kafka CLI startup counts towards the deadline. Timeouts
# return any complete records already received; jq validates them on the host.
read_topic() {
    compose exec -T -e 'KAFKA_HEAP_OPTS=-Xms16m -Xmx96m' connect python3 - "$@" <<'PY' 2>/dev/null
import subprocess
import sys
topic, start, count, seconds = sys.argv[1:]
command = ["/kafka/bin/kafka-console-consumer.sh", "--bootstrap-server", "kafka:9092",
           "--topic", topic, "--partition", "0", "--offset", start,
           "--max-messages", count, "--timeout-ms", "3000",
           "--property", "print.key=true", "--property", "key.separator=\t"]
try:
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=float(seconds))
    data = result.stdout
    if result.returncode and not data:
        sys.exit(1)
except subprocess.TimeoutExpired as error:
    data = error.stdout or b""
# A killed consumer can leave a partial final line.
sys.stdout.buffer.write(data[:data.rfind(b"\n") + 1])
PY
}
events() {
    jq -Rn '[inputs | split("\t") | {key:(.[0]|fromjson), value:(.[1]|fromjson)}]' "$1"
}
current_rows_match() {
    local topic=$1 table=$2 end began remaining
    began=$(date +%s)
    while :; do
        remaining=$((40 - $(date +%s) + began))
        [ "$remaining" -gt 0 ] || return 1
        printf "SELECT coalesce(jsonb_agg(to_jsonb(t) - 'updated_at' ORDER BY id), '[]'::jsonb) FROM %s t;\n" "$table" |
            sql | jq -S 'sort_by(.id)' >"$scratch/expected" || return 1
        end=$(topic_end "$topic") || return 1
        if [ "$end" -eq 0 ]; then
            printf '[]\n' >"$scratch/actual"
        else
            remaining=$((40 - $(date +%s) + began))
            [ "$remaining" -gt 0 ] || return 1
            # One read per topic per attempt, including all columns and deletes.
            read_topic "$topic" 0 "$end" "$remaining" >"$scratch/history" || return 1
            events "$scratch/history" | jq -S --argjson end "$end" '
            if length != $end then error("incomplete read") else
              reduce .[] as $e ({};
                if $e.key.id == null then error("missing record key")
                elif $e.value == null then .
                elif ($e.value.op | IN("r","c","u","d") | not) or $e.value.source.ts_ms == null
                  then error("invalid envelope")
                elif $e.value.op == "d" then del(.[$e.key.id])
                else .[$e.key.id] = ($e.value.after | del(.updated_at)) end)
              | [.[]] | sort_by(.id) end
            ' >"$scratch/actual" 2>/dev/null || return 1
        fi
        if cmp -s "$scratch/expected" "$scratch/actual"; then return 0; fi
        sleep 1
    done
    return 1
}
wait_event() {
    local start=$1 key=$2 op=$3 credit=$4 began=$5 remaining
    while :; do
        remaining=$((15 - $(date +%s) + began))
        [ "$remaining" -gt 0 ] || return 1
        # No records yet is retryable until the full 15-second deadline.
        read_topic vin.crm.accounts "$start" 1000000 "$remaining" >"$scratch/live" || :
        if events "$scratch/live" | jq -e --arg key "$key" --arg op "$op" --arg credit "$credit" '
            any(.[]; .key.id == $key and .value.op == $op and
                ($credit == "" or (.value.after.credit_vnd | tostring) == $credit))
        ' >/dev/null 2>&1; then
            [ $(( $(date +%s) - began )) -le 15 ]; return
        fi
        sleep 0.2
    done
}

check 'generator: equal seed gives equal bytes; another seed differs (seed image)' deterministic
before=$(counts) || { fail 'read source row counts'; exit 1; }
check 'source counts >= 200 / 2000 / 300' minimum_counts
check 'connector and its task RUNNING' running
check 'slot day28_cdc active with reserved/extended WAL' slot_healthy
check 'idle slot acknowledges WAL from airflow within 90s, without source writes' idle_slot_advances
for table in crm.accounts erp.orders erp.credit_requests; do
    check "vin.$table: exactly one partition" one_partition "vin.$table"
    check "vin.$table: latest non-deleted content equals SQL (except updated_at)" current_rows_match "vin.$table" "$table"
done

start=$(topic_end vin.crm.accounts) || { fail 'read insert starting offset'; exit 1; }
temp_pending=1
began=$(date +%s)
if sql -v temp_id="$temp_id" <<'SQL' >/dev/null
INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
VALUES (:'temp_id','CP2 temporary account','Đông Nam Bộ','sme','active',1000000);
SQL
then
    check 'LIVE insert: temporary key and op=c within 15s' wait_event "$start" "$temp_id" c 1000000 "$began"
else
    fail 'LIVE insert: temporary account'
    exit 1
fi
start=$(topic_end vin.crm.accounts) || { fail 'read update starting offset'; exit 1; }
began=$(date +%s)
if sql -v temp_id="$temp_id" <<'SQL' >/dev/null
UPDATE crm.accounts SET credit_vnd=2000000, updated_at=now() WHERE id=:'temp_id';
SQL
then
    check 'LIVE update: temporary key, op=u and new credit within 15s' wait_event "$start" "$temp_id" u 2000000 "$began"
else
    fail 'LIVE update: temporary account'
fi
delete_start=$(topic_end vin.crm.accounts) || { fail 'read delete starting offset'; exit 1; }
began=$(date +%s)
if delete_temp; then
    check 'LIVE delete: temporary key and op=d within 15s' wait_event "$delete_start" "$temp_id" d '' "$began"
else
    fail 'LIVE delete: temporary account'
fi
# A second temporary insert/delete is a same-partition tombstone barrier.
barrier_start=$(topic_end vin.crm.accounts) || { fail 'read barrier starting offset'; exit 1; }
began=$(date +%s)
if sql -v barrier_id="$barrier_id" <<'SQL' >/dev/null
INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
VALUES (:'barrier_id','CP2 temporary barrier','Đông Nam Bộ','sme','active',1000000);
DELETE FROM crm.accounts WHERE id=:'barrier_id';
SQL
then
    if wait_event "$barrier_start" "$barrier_id" d '' "$began"; then
        end=$(topic_end vin.crm.accounts) || { fail 'read barrier ending offset'; exit 1; }
        if read_topic vin.crm.accounts "$delete_start" "$((end - delete_start))" 30 >"$scratch/delete" &&
           events "$scratch/delete" | jq -e --arg key "$temp_id" --arg barrier "$barrier_id" --argjson count "$((end - delete_start))" '
            length == $count and
            any(.[]; .key.id==$key and .value.op=="d") and
            any(.[]; .key.id==$barrier and .value.op=="c") and
            any(.[]; .key.id==$barrier and .value.op=="d") and
            all(.[]; .key.id!=$key or .value!=null)
        ' >/dev/null 2>&1; then pass 'LIVE delete: no tombstone through subsequent event'; else fail 'LIVE delete: tombstone or missing barrier'; fi
    else
        fail 'LIVE delete: subsequent-event barrier within 15s'
    fi
else
    fail 'LIVE delete: temporary barrier insert/delete'
fi
if delete_temp; then temp_pending=0; else fail 'LIVE cleanup: temporary accounts'; fi

if compose run --rm --no-deps -T seed-data >/dev/null 2>&1 &&
   compose run --rm --no-deps -T register-cdc >/dev/null 2>&1; then
    after=$(counts) || after=''
    if [ "$before" = "$after" ]; then pass 'rerun seed-data and register-cdc: source counts unchanged'; else fail 'rerun: source counts changed'; fi
    check 'rerun: connector and task RUNNING' running
else
    fail 'rerun seed-data and register-cdc successfully'
fi
config_private() {
    compose exec -T connect python3 - <<'PY' >/dev/null 2>&1
import json
import os
import urllib.request
with urllib.request.urlopen("http://127.0.0.1:8083/connectors/day28-postgres/config", timeout=5) as response:
    body = response.read().decode()
assert os.environ["CDC_PASSWORD"] not in body
assert json.loads(body)["database.password"] == "${env:CDC_PASSWORD}"
assert json.loads(body)["tombstones.on.delete"] == "false"
PY
}
logs_private() {
    compose logs --no-color connect register-cdc 2>/dev/null |
        compose exec -T connect python3 -c 'import os,sys; data=sys.stdin.read(); sys.exit(0 if data and os.environ["CDC_PASSWORD"] not in data else 1)' >/dev/null 2>&1
}
check 'GET connector config retains provider reference and no CDC password' config_private
check 'connect/register-cdc logs contain no CDC password' logs_private
after=$(counts) || { fail 'read final source counts'; exit 1; }
for table in crm.accounts erp.orders erp.credit_requests; do
    check "vin.$table: content still equals SQL after LIVE changes" current_rows_match "vin.$table" "$table"
done
[ "$failures" -eq 0 ]
