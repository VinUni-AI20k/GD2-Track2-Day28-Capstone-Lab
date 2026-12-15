#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"
start_evidence cp3-lakehouse.txt
DAG=vin_cdc_pipeline

facts_field() { pipe "$PIPE/facts/$1" | jq -r ".$2 // \"none\""; }
facts_code() { curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${PIPELINE_TOKEN}" "$PIPE/facts/$1"; }
table_rows() { pipe "$PIPE/tables" | jq -r ".\"$1\".rows // 0"; }
run_ids() { airflow_api "/dags/$DAG/dagRuns?order_by=-start_date&limit=20" | jq -r '.dag_runs[].dag_run_id'; }
gold_is() { [[ "$(gold_version)" -gt "$1" ]] && [[ "$(facts_field "$2" credit_vnd)" == "$3" ]]; }
new_failed_run() {
  local id
  for id in $(airflow_api "/dags/$DAG/dagRuns?order_by=-start_date&limit=10&state=failed" | jq -r '.dag_runs[].dag_run_id'); do
    grep -qxF "$id" <<<"$BEFORE_RUNS" || { FAILED_RUN="$id"; return 0; }
  done
  return 1
}

section "Trạng thái ban đầu"
wait_until 240 "Gold đã công bố" bash -c "[[ \$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer ${PIPELINE_TOKEN}' $PIPE/publication) == 200 ]]"
pipe "$PIPE/publication" | jq -c '{gold_version, bronze_version, published_at, cdc_delay_seconds, accounts}'
pipe "$PIPE/tables" | jq -c 'to_entries | map({(.key): .value}) | add'
airflow_api "/dags?only_active=true" | jq -c '[.dags[] | {dag_id, is_paused, schedule_interval: .schedule_interval.value}]'

section "1. Sửa nguồn -> gold_version tăng và GET /facts/<id> đổi"
A=$(psql_c -c "SELECT id FROM crm.accounts WHERE status='active' AND credit_vnd >= 2000000 ORDER BY id LIMIT 1")
A_OLD=$(psql_c -c "SELECT credit_vnd FROM crm.accounts WHERE id='$A'")
A_NEW=$((A_OLD - 1000000))
V0=$(gold_version)
echo "$A: credit_vnd $A_OLD -> $A_NEW, gold_version trước = $V0, facts trước = $(facts_field "$A" credit_vnd)"
psql_c -c "UPDATE crm.accounts SET credit_vnd = $A_NEW WHERE id = '$A'" >/dev/null
if wait_until 180 "gold_version > $V0 và facts.credit_vnd = $A_NEW" gold_is "$V0" "$A" "$A_NEW"; then
  ok "Gold công bố lại sau ${WAITED}s (gold_version $V0 -> $(gold_version))"
else bad "Gold không cập nhật trong 180s"; fi
pipe "$PIPE/facts/$A" | jq -c '{gold_version, account_id, credit_vnd, confirmed_orders, confirmed_total_vnd, open_requests}'
psql_c -c "SELECT account_id, credit_vnd, gold_version FROM serving.account_features WHERE account_id = '$A'"

section "2. credit_vnd vượt trần phân khúc -> contract_check đỏ, Gold giữ nguyên, có quarantine"
B=$(psql_c -c "SELECT id FROM crm.accounts WHERE segment='sme' ORDER BY id LIMIT 1")
B_OLD=$(psql_c -c "SELECT credit_vnd FROM crm.accounts WHERE id='$B'")
V1=$(gold_version)
Q0=$(table_rows quarantine/contract)
BEFORE_RUNS=$(run_ids)
echo "$B (sme, trần 400 triệu): credit_vnd $B_OLD -> 450000000; gold_version trước = $V1; quarantine/contract rows = $Q0"
psql_c -c "UPDATE crm.accounts SET credit_vnd = 450000000 WHERE id = '$B'" >/dev/null
if wait_until 240 "có DAG run mới thất bại" new_failed_run; then
  airflow_api "/dags/$DAG/dagRuns/$FAILED_RUN/taskInstances" | jq -r '.task_instances[] | "  \(.task_id): \(.state)"' | sort
  tis=$(airflow_api "/dags/$DAG/dagRuns/$FAILED_RUN/taskInstances")
  check "contract_check = failed" jq_ok '.task_instances[] | select(.task_id == "contract_check") | .state == "failed"' "$tis"
  check "silver_to_gold = upstream_failed" jq_ok '.task_instances[] | select(.task_id == "silver_to_gold") | .state == "upstream_failed"' "$tis"
  check "contract_check không retry (try_number = 1)" jq_ok '.task_instances[] | select(.task_id == "contract_check") | .try_number == 1' "$tis"
else bad "không thấy DAG run thất bại"; fi
pipe "$PIPE/contracts/latest?scope=core" | jq -c '{status, silver_versions, failed: [.failed[] | {check, violations, sample}]}'
check "Gold không đổi (gold_version = $V1)" test "$(gold_version)" = "$V1"
check "facts $B vẫn là giá trị cũ $B_OLD" test "$(facts_field "$B" credit_vnd)" = "$B_OLD"
Q1=$(table_rows quarantine/contract)
echo "quarantine/contract rows: $Q0 -> $Q1"
check "có bản ghi quarantine mới" test "$Q1" -gt "$Q0"
psql_c -c "UPDATE crm.accounts SET credit_vnd = $B_OLD WHERE id = '$B'" >/dev/null
echo "sửa lại $B về $B_OLD"
if wait_until 240 "Gold công bố lại với $B = $B_OLD" gold_is "$V1" "$B" "$B_OLD"; then
  ok "sửa nguồn -> xanh, Gold công bố gold_version $(gold_version)"
else bad "Gold không công bố lại sau khi sửa"; fi
airflow_api "/dags/$DAG/dagRuns?order_by=-start_date&limit=1" | jq -c '.dag_runs[0] | {dag_run_id, state}'

section "3. Xóa 1 khách -> biến mất khỏi Gold"
X="C-$(psql_c -c "SELECT max(substring(id from 3)::int) + 1 FROM crm.accounts")"
REGION=$(psql_c -c "SELECT region FROM crm.accounts ORDER BY id LIMIT 1")
psql_c -c "INSERT INTO crm.accounts (id, display_name, region, segment, status, credit_vnd) VALUES ('$X', 'Công ty TNHH Kiểm thử Xóa', '$REGION', 'sme', 'active', 100000000)" >/dev/null
echo "thêm $X tạm để thử xóa"
wait_until 180 "$X xuất hiện trong Gold" bash -c "[[ \$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer ${PIPELINE_TOKEN}' $PIPE/facts/$X) == 200 ]]"
V2=$(gold_version)
echo "GET /facts/$X -> $(facts_code "$X") tại gold_version $V2"
psql_c -c "DELETE FROM crm.accounts WHERE id = '$X'" >/dev/null
if wait_until 180 "$X biến mất khỏi Gold" bash -c "[[ \$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer ${PIPELINE_TOKEN}' $PIPE/facts/$X) == 404 ]]"; then
  ok "$X bị xóa khỏi Gold (gold_version $(gold_version))"
else bad "$X vẫn còn trong Gold"; fi
check "$X không còn trong serving.account_features" test "$(psql_c -c "SELECT count(*) FROM serving.account_features WHERE account_id='$X'")" = "0"
pipe "$PIPE/tables" | jq -c '{bronze: .["bronze/cdc"], silver_accounts: .["silver/accounts"]}'

section "4. Chạy lại bronze 2 lần -> số dòng không đổi"
sleep 65
R0=$(table_rows bronze/cdc)
r1=$(pipe_post "$PIPE/steps/bronze" -d '{"airflow_run_id":"verify-replay-1"}')
R1=$(table_rows bronze/cdc)
r2=$(pipe_post "$PIPE/steps/bronze" -d '{"airflow_run_id":"verify-replay-2"}')
R2=$(table_rows bronze/cdc)
echo "lần 1: $(echo "$r1" | jq -c .)"
echo "lần 2: $(echo "$r2" | jq -c .)"
echo "bronze/cdc rows: $R0 -> $R1 -> $R2"
check "bronze không trùng dòng khi chạy lại" test "$R0" = "$R1" -a "$R1" = "$R2"

section "5. Tìm kiếm ngữ nghĩa trên Qdrant docs (lọc vai trò trong truy vấn)"
curl -s -H "api-key: ${QDRANT_API_KEY}" "$QDRANT/collections/docs" | jq -c '.result | {status, points_count, vectors: .config.params.vectors, payload_schema: (.payload_schema | keys)}'
res=$(docker compose exec -T pipeline python -m vinpipe.search "Ai được phê duyệt hạn mức tín dụng?" --role viewer)
echo "viewer: Ai được phê duyệt hạn mức tín dụng?"; echo "$res" | jq -c '.[]'
check "top-1 là tài liệu tín dụng" jq_ok '.[0].doc_id | startswith("DOC-CREDIT-")' "$res"
q="Ma trận thẩm quyền phê duyệt theo giá trị yêu cầu"
rv=$(docker compose exec -T pipeline python -m vinpipe.search "$q" --role viewer --top-k 10)
ra=$(docker compose exec -T pipeline python -m vinpipe.search "$q" --role analyst --top-k 10)
echo "viewer: $q"; echo "$rv" | jq -c '[.[] | {doc_id, min_role, score}]'
echo "analyst: $q"; echo "$ra" | jq -c '[.[] | {doc_id, min_role, score}]'
check "viewer không thấy tài liệu min_role analyst/admin" jq_ok 'all(.min_role == "viewer")' "$rv"
check "analyst thấy tài liệu min_role analyst" jq_ok 'any(.min_role == "analyst")' "$ra"

section "Lineage và manifest"
pipe "$PIPE/lineage/events?limit=10" | jq -r '.events[] | "  \(.eventTime) \(.job.name) \(.eventType) \([.outputs[]? | "\(.name)=\(.outputFacets.outputStatistics.rowCount)"] | join(" "))"'
pipe "$PIPE/publication" | jq -c .
psql_c -c "UPDATE crm.accounts SET credit_vnd = $A_OLD WHERE id = '$A'" >/dev/null
echo "đã trả $A về $A_OLD"

finish
