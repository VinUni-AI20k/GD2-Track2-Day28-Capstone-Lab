#!/usr/bin/env bash
# Existing CP2 stack + pipeline; jq on host, Bash 3.2, no host Python/psql.
set +x
set -uo pipefail
COMPOSE="${COMPOSE:-docker compose}"
failures=0
compose() { $COMPOSE "$@"; }
pass() { printf 'PASS %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; failures=$((failures + 1)); }
jq_ok() { jq -e "$@" >/dev/null; }
check() { local label=$1; shift; if "$@"; then pass "$label"; else fail "$label"; fi; }
for tool in docker jq; do
    if ! command -v "$tool" >/dev/null 2>&1; then fail "required tool: $tool"; exit 1; fi
done
scratch=$(mktemp -d "${TMPDIR:-/tmp}/day28-cp3.XXXXXX") || exit 1
temp_id="C-9$(date +%s)$$"
bad_id="cp3-malformed-$(date +%s)-$$"
temp_label="CP3 temporary $scratch"
bad_label="CP3 malformed $scratch"
order_base="9$(date +%s)$$"
temp_pending=0
scheduler=0
if compose ps --status running --services 2>/dev/null | awk '$0=="airflow-scheduler" {found=1} END {exit !found}'; then
    scheduler=1
    printf 'Driver: waiting for scheduled crm_erp_lakehouse runs (240s per scenario)\n'
else
    printf 'Driver: direct pipeline HTTP calls in DAG order\n'
fi

sql() {
    compose exec -T postgres bash -c '
        set +x
        export PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5
        exec psql -X --no-password -h 127.0.0.1 -U "$POSTGRES_USER" \
            -d capstone -v ON_ERROR_STOP=1 -Atq "$@"
    ' verify "$@" 2>/dev/null
}
cleanup_source() {
    sql -v temp_id="$temp_id" -v bad_id="$bad_id" -v temp_label="$temp_label" -v bad_label="$bad_label" <<'SQL' >/dev/null
-- Ownership markers protect preexisting rows even if an ID collision made INSERT fail.
DELETE FROM crm.accounts WHERE (id=:'temp_id' AND display_name=:'temp_label')
                           OR (id=:'bad_id' AND display_name=:'bad_label');
SQL
}
cleanup() {
    local status=$?
    trap - EXIT
    if [ "$temp_pending" -eq 1 ]; then
        if cleanup_source; then pass 'cleanup: temporary source accounts removed'; else fail 'cleanup: source accounts'; status=1; fi
    fi
    rm -rf "$scratch"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

# Token remains in the container environment, never host args or output.
# Wrap status separately so an expected 422 remains inspectable by host jq.
api() {
    compose exec -T pipeline python - "$@" <<'PY'
import json, os, sys, urllib.request, urllib.error
method, path = sys.argv[1:3]
body = sys.argv[3] if len(sys.argv) > 3 else None
request = urllib.request.Request('http://127.0.0.1:28116' + path, method=method,
    data=body.encode() if body else None,
    headers={'Authorization':'Bearer ' + os.environ['PIPELINE_TOKEN'], 'Content-Type':'application/json'})
try:
    with urllib.request.urlopen(request, timeout=110) as response:
        print(json.dumps({'status':response.status,'body':json.load(response)}))
except urllib.error.HTTPError as error:
    print(json.dumps({'status':error.code,'body':json.load(error)}))
PY
}
lake_json() {
    compose exec -T pipeline python -c 'import json,sys; from app.storage import Lake; print(json.dumps(Lake().get(sys.argv[1])))' "$1"
}
direct_run() {
    local step code changed
    for step in bronze silver contract gold publish; do
        api POST "/steps/$step" '{"airflow_run_id":"cp3-verify"}' >"$scratch/step" || return 1
        code=$(jq -r .status "$scratch/step")
        if [ "$code" != 200 ]; then
            # Stop at the first failure. The caller can inspect the 422 checks.
            [ "$code" = 422 ] && return 22
            # A running manual request can briefly hold the process lock.
            [ "$code" = 409 ] && return 9
            jq -c '.body' "$scratch/step"
            return 1
        fi
        if [ "$step" = bronze ]; then
            changed=$(jq -r .body.changed "$scratch/step")
            [ "$changed" = false ] && return 0
        fi
    done
}
wait_for() {
    local predicate=$1 began status
    began=$(date +%s)
    while [ $(( $(date +%s) - began )) -lt 240 ]; do
        if [ "$scheduler" -eq 0 ]; then
            direct_run; status=$?
            case "$status" in 0|9|22) ;; *) return 1 ;; esac
        fi
        if "$predicate"; then return 0; fi
        sleep 2
    done
    return 1
}
published() {
    api GET /publication >"$scratch/publication" && jq -e '.status==200' "$scratch/publication" >/dev/null
}
fact_is() {
    api GET "/facts/$temp_id" >"$scratch/fact" || return 1
    jq -e --argjson credit "$expected_credit" --argjson previous "$previous_version" '
        .status==200 and .body.credit_vnd==$credit and .body.gold_version>$previous and
        .body.confirmed_orders==2 and .body.confirmed_total_vnd==5000000
    ' "$scratch/fact" >/dev/null
}
contract_failed() {
    lake_json contracts/latest.json >"$scratch/contract" || return 1
    jq -e --arg id "$temp_id" '.ok==false and any(.failed[]; .name=="accounts_credit_cap" and (.keys|index($id)!=null))' \
        "$scratch/contract" >/dev/null || return 1
    if [ "$scheduler" -eq 0 ]; then
        # The direct driver's first failing HTTP call must be this contract 422.
        jq -e '.status==422 and any(.body.failed[]; .name=="accounts_credit_cap")' "$scratch/step" >/dev/null || return 1
    else
        local run_id
        run_id=$(jq -r .airflow_run_id "$scratch/contract")
        sql -d airflow -v run_id="$run_id" <<'SQL' >"$scratch/tasks" || return 1
SELECT json_build_object(
 'contract', (SELECT state FROM task_instance WHERE dag_id='crm_erp_lakehouse' AND run_id=:'run_id' AND task_id='contract_check'),
 'tries', (SELECT try_number FROM task_instance WHERE dag_id='crm_erp_lakehouse' AND run_id=:'run_id' AND task_id='contract_check'),
 'gold', (SELECT state FROM task_instance WHERE dag_id='crm_erp_lakehouse' AND run_id=:'run_id' AND task_id='silver_to_gold'));
SQL
        jq -e '.contract=="failed" and .tries==1 and .gold=="upstream_failed"' "$scratch/tasks" >/dev/null || return 1
        # AirflowFailException includes the exact 422 response and failed checks.
        compose exec -T airflow-scheduler python - "$run_id" <<'PY' >/dev/null || return 1
import os, pathlib, sys
root = pathlib.Path(os.environ.get('AIRFLOW_HOME','/opt/airflow')) / 'logs' / 'dag_id=crm_erp_lakehouse' / ('run_id=' + sys.argv[1]) / 'task_id=contract_check'
assert any('Data contract failed:' in p.read_text(errors='replace') and 'accounts_credit_cap' in p.read_text(errors='replace') for p in root.glob('attempt=*.log'))
PY
    fi
    # Quarantine must contain a corresponding report, not just latest.json.
    compose exec -T pipeline python - "$temp_id" <<'PY' >/dev/null
import sys
import pyarrow.fs as fs
from app.storage import Lake
lake=Lake()
files=lake.fs.get_file_info(fs.FileSelector(lake.root+'/quarantine/contract', recursive=True, allow_not_found=True))
assert any(any(c['name']=='accounts_credit_cap' and sys.argv[1] in c.get('keys',[]) for c in lake.get(f.path[len(lake.root)+1:])['failed']) for f in files if f.path.endswith('.json'))
PY
}
deleted() {
    api GET "/facts/$temp_id" >"$scratch/deleted" || return 1
    jq -e '.status==404' "$scratch/deleted" >/dev/null
}
malformed_quarantined() {
    # The quarantine table does not exist until the first invalid event: poll quietly.
    compose exec -T pipeline python - "$bad_id" <<'PY' >/dev/null 2>&1 || return 1
import json,sys
from app.storage import Lake
lake=Lake()
found=False
for row in lake.read('quarantine/cdc_events').to_pylist():
    try:
        key=json.loads(row['key'])
    except (ValueError,TypeError):
        continue
    if isinstance(key,dict) and key.get('id')==sys.argv[1] and row['reason']=='invalid_key':
        found=True
assert found
assert lake.get('contracts/latest.json')['ok']
assert lake.get('manifests/latest.json')['bronze_version']==lake.version('bronze/cdc')
PY
}
no_auth() {
    compose exec -T pipeline python - <<'PY' >/dev/null
import urllib.request,urllib.error
for path in ('/facts/C-1','/gold/account_facts','/gold/region_summary','/publication','/tables','/lineage/events'):
    try:
        urllib.request.urlopen('http://127.0.0.1:28116'+path,timeout=5)
        raise AssertionError('unauthenticated read succeeded')
    except urllib.error.HTTPError as error:
        assert error.code==401
PY
}
idle_bronze() {
    local began
    began=$(date +%s)
    while [ $(( $(date +%s) - began )) -lt 15 ]; do
        api POST /steps/bronze '{"airflow_run_id":"cp3-idle-replay"}' >"$scratch/idle" || return 1
        if [ "$(jq -r .status "$scratch/idle")" = 409 ]; then
            # The scheduled heartbeat may hold the lock for its quiet window.
            sleep 1
            continue
        fi
        jq -e '.status==200 and .body.changed==false' "$scratch/idle" >/dev/null
        return $?
    done
    return 1
}

check 'initial publication (DAG or direct driver)' wait_for published
[ "$failures" -eq 0 ] || exit 1
check 'all reads without token return 401' no_auth
previous_version=$(jq -r .body.gold_version "$scratch/publication")
temp_pending=1
if ! sql -v id="$temp_id" -v base="$order_base" -v label="$temp_label" <<'SQL' >/dev/null; then
BEGIN;
INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
VALUES (:'id',:'label','Đông Nam Bộ','sme','active',100000000);
INSERT INTO erp.orders (id,account_id,amount_vnd,status) VALUES
('O-' || :'base' || '1', :'id', 1000000, 'draft'),
('O-' || :'base' || '2', :'id', 2000000, 'confirmed'),
('O-' || :'base' || '3', :'id', 3000000, 'paid');
COMMIT;
SQL
    fail 'insert temporary customer/orders'; exit 1
fi
expected_credit=100000000
check 'insert publishes: confirmed + paid only, draft excluded' wait_for fact_is
previous_version=$(jq -r .body.gold_version "$scratch/fact")
sql -v id="$temp_id" <<'SQL' >/dev/null || { fail 'update temporary credit'; exit 1; }
UPDATE crm.accounts SET credit_vnd=200000000, updated_at=now() WHERE id=:'id';
SQL
expected_credit=200000000
check 'credit change grows gold_version and updates facts' wait_for fact_is
api GET /publication >"$scratch/before-bad" || exit 1
cp "$scratch/fact" "$scratch/good-fact"
sql -v id="$temp_id" <<'SQL' >/dev/null || { fail 'set over-cap credit'; exit 1; }
UPDATE crm.accounts SET credit_vnd=401000000, updated_at=now() WHERE id=:'id';
SQL
check 'over-cap: named contract 422, quarantine, Airflow fails once and blocks Gold' wait_for contract_failed
api GET "/facts/$temp_id" >"$scratch/bad-fact" || exit 1
api GET /publication >"$scratch/after-bad" || exit 1
check 'contract failure keeps published facts unchanged' cmp -s "$scratch/good-fact" "$scratch/bad-fact"
check 'contract failure keeps Gold publication unchanged' cmp -s "$scratch/before-bad" "$scratch/after-bad"
previous_version=$(jq -r .body.gold_version "$scratch/before-bad")
sql -v id="$temp_id" <<'SQL' >/dev/null || { fail 'fix temporary credit'; exit 1; }
UPDATE crm.accounts SET credit_vnd=300000000, updated_at=now() WHERE id=:'id';
SQL
expected_credit=300000000
check 'fix publishes again' wait_for fact_is

sql -v id="$bad_id" -v label="$bad_label" <<'SQL' >/dev/null || { fail 'insert malformed temporary id'; exit 1; }
INSERT INTO crm.accounts (id,display_name,region,segment,status,credit_vnd)
VALUES (:'id',:'label','Đông Nam Bộ','sme','active',1000000);
SQL
check 'malformed source id quarantined without blocking Gold' wait_for malformed_quarantined

# Independent computation over live source, with every account and region compared.
sql <<'SQL' >"$scratch/expected-facts" || exit 1
WITH facts AS (
 SELECT a.id AS account_id,a.display_name,a.region,a.segment,a.status,a.credit_vnd,
   (SELECT count(*) FROM erp.orders o WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) AS confirmed_orders,
   (SELECT coalesce(sum(o.amount_vnd),0) FROM erp.orders o WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) AS confirmed_total_vnd,
   (SELECT count(*) FROM erp.credit_requests r WHERE r.account_id=a.id AND r.status='submitted') AS open_credit_requests
 FROM crm.accounts a WHERE a.id ~ '^C-[0-9]+$'
) SELECT coalesce(json_agg(facts ORDER BY account_id),'[]'::json) FROM facts;
SQL
api GET /gold/account_facts | jq -S '.body.rows|sort_by(.account_id)' >"$scratch/actual-facts"
jq -S 'sort_by(.account_id)' "$scratch/expected-facts" >"$scratch/expected-sorted"
check 'every Gold account equals independent live-source SQL' cmp -s "$scratch/expected-sorted" "$scratch/actual-facts"
sql <<'SQL' >"$scratch/expected-regions" || exit 1
WITH facts AS (
 SELECT a.region,a.status,a.credit_vnd,
 (SELECT count(*) FROM erp.orders o WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) AS confirmed_orders,
 (SELECT coalesce(sum(amount_vnd),0) FROM erp.orders o WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) AS confirmed_total_vnd,
 (SELECT count(*) FROM erp.credit_requests r WHERE r.account_id=a.id AND r.status='submitted') AS open_credit_requests
 FROM crm.accounts a WHERE a.id ~ '^C-[0-9]+$'
), regions AS (
 SELECT region,count(*) AS accounts,count(*) FILTER (WHERE status='active') AS active_accounts,
 sum(credit_vnd) AS credit_total_vnd,sum(confirmed_orders) AS confirmed_orders,
 sum(confirmed_total_vnd) AS confirmed_total_vnd,sum(open_credit_requests) AS open_credit_requests
 FROM facts GROUP BY region
) SELECT coalesce(json_agg(regions ORDER BY region),'[]'::json) FROM regions;
SQL
api GET /gold/region_summary | jq -S '.body.rows|sort_by(.region)' >"$scratch/actual-regions"
jq -S 'sort_by(.region)' "$scratch/expected-regions" >"$scratch/expected-sorted"
check 'every region total equals independent live-source SQL' cmp -s "$scratch/expected-sorted" "$scratch/actual-regions"
sql <<'SQL' | jq -S 'sort_by(.account_id)' >"$scratch/serving"
SELECT coalesce(jsonb_agg(to_jsonb(f) - 'gold_version' - 'published_at' ORDER BY account_id),'[]'::jsonb) FROM serving.account_features f;
SQL
check 'serving rows equal Gold' cmp -s "$scratch/actual-facts" "$scratch/serving"
api GET /publication >"$scratch/current-publication"
gold_version=$(jq -r .body.gold_version "$scratch/current-publication")
published_at=$(jq -r .body.published_at "$scratch/current-publication")
serving_versions=$(sql -v version="$gold_version" -v published_at="$published_at" <<'SQL'
SELECT count(*) FROM serving.account_features WHERE gold_version != :'version'::bigint OR published_at != :'published_at'::timestamptz;
SQL
)
if [ "$serving_versions" = 0 ]; then pass 'serving version and publication time equal manifest'; else fail 'serving publication metadata'; fi

cleanup_source || { fail 'delete temporary customers'; exit 1; }
check 'customer delete propagates to facts 404' wait_for deleted
api GET /gold/account_facts >"$scratch/after-delete"
check 'customer absent from Gold' jq_ok --arg id "$temp_id" 'all(.body.rows[]; .account_id!=$id)' "$scratch/after-delete"
remaining=$(sql -v id="$temp_id" <<'SQL'
SELECT count(*) FROM serving.account_features WHERE account_id=:'id';
SQL
)
if [ "$remaining" = 0 ]; then pass 'customer absent from serving'; else fail 'customer still in serving'; fi
temp_pending=0

api GET /tables >"$scratch/tables-before"
api GET /publication >"$scratch/pub-before"
for attempt in 1 2; do
    check "idle bronze $attempt: changed=false" idle_bronze
done
api GET /tables >"$scratch/tables-after"
api GET /publication >"$scratch/pub-after"
if [ "$(jq '.body["bronze/cdc"].rows' "$scratch/tables-before")" = "$(jq '.body["bronze/cdc"].rows' "$scratch/tables-after")" ]; then
    pass 'idle replay preserves Bronze row count'
else fail 'idle replay changed Bronze row count'; fi
check 'idle replay preserves Gold version and publication time' cmp -s "$scratch/pub-before" "$scratch/pub-after"
api GET '/lineage/events?limit=200' >"$scratch/lineage"
check 'Gold lineage START+COMPLETE, version facet equals published Gold' jq_ok '
 .body as $b | [$b.events[] | select(.job.name=="silver_to_gold" and .eventType=="COMPLETE") |
 select(any(.outputs[]; .name=="gold/account_facts" and .facets.version.datasetVersion==($b.gold_version|tostring)))] as $complete |
 ($complete|length)>0 and any($b.events[]; .eventType=="START" and .run.runId==$complete[0].run.runId)
' "$scratch/lineage"
[ "$failures" -eq 0 ]
