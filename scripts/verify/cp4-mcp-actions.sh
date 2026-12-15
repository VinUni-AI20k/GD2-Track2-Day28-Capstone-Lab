#!/usr/bin/env bash
# CP4 (Hoang): goi thang mcp-actions, khong qua backend, de chung minh server tu kiem JWT va ghi idempotent.
. "$(dirname "$0")/../lib/common.sh"
URL="http://127.0.0.1:${PORT_MCP_ACTIONS:-28114}/mcp"
sql() { docker exec -i "$(docker ps -q --filter label=com.docker.compose.project="$COMPOSE_PROJECT_NAME" --filter label=com.docker.compose.service=postgres)" \
  psql -U "${POSTGRES_USER:-day28_admin}" -d capstone -Atc "$1"; }
KEY="verify-$(openssl rand -hex 8)"
ACC="$(sql "SELECT id FROM crm.accounts WHERE status='active' ORDER BY random() LIMIT 1")"
ARGS="{\"account_id\":\"$ACC\",\"requested_vnd\":15000000,\"reason\":\"kiem tra CP4\",\"idempotency_key\":\"$KEY\"}"
create() { mcp_call "$URL" "$1" create_credit_request "${2:-$ARGS}"; }
is_error() { jq -e '.result.isError == true' >/dev/null 2>&1; }

echo "== Danh sach cong cu"
mcp_list "$URL" | jq -e '[.result.tools[].name] == ["create_credit_request"]' >/dev/null \
  && pass "tools/list co create_credit_request" || fail "tools/list sai"

echo "== Quyen kiem tai MCP server"
for role in viewer research; do
  out="$(create "$(jwt $role)")"
  echo "$out" | is_error && grep -q "HTTP 403" <<<"$out" && pass "$role bi tu choi 403" || fail "$role: $out"
done
out="$(create "$(jwt analyst -10)")"; grep -q "HTTP 401" <<<"$out" && pass "token het han bi tu choi 401" || fail "token het han: $out"
out="$(create "sai.chu.ky")"; grep -q "HTTP 401" <<<"$out" && pass "token sai bi tu choi 401" || fail "token sai: $out"
[ "$(sql "SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='$KEY'")" = 0 ] \
  && pass "cac lan bi tu choi khong ghi gi" || fail "bi tu choi nhung van ghi"

echo "== Idempotent"
TOKEN="$(jwt analyst)"
one="$(create "$TOKEN" | jq -c '.result.content[0].text|fromjson')"; two="$(create "$TOKEN" | jq -c '.result.content[0].text|fromjson')"
echo "lan 1: $one"; echo "lan 2: $two"
jq -e '.created and (.idempotent_replay|not) and .status=="submitted" and (.request_id|test("^R-[0-9]+$"))' <<<"$one" >/dev/null && pass "lan 1 tao moi" || fail "lan 1 sai"
jq -e '(.created|not) and .idempotent_replay' <<<"$two" >/dev/null && pass "lan 2 la replay" || fail "lan 2 sai"
id="$(jq -r '.request_id // empty' <<<"$one")"
[ -n "$id" ] && [ "$id" = "$(jq -r '.request_id // empty' <<<"$two")" ] && pass "cung ma yeu cau" || fail "khac ma yeu cau"
[ "$(sql "SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='$KEY'")" = 1 ] && pass "ERP co dung 1 dong" || fail "ERP khong phai 1 dong"

echo "== Tham so sai"
bad() { create "$TOKEN" "$(jq -c "$2" <<<"$ARGS")" | is_error && pass "$1 bi tu choi" || fail "$1 khong bi tu choi"; }
bad "so tien 0" '.requested_vnd=0 | .idempotency_key+="a"'
bad "so tien tren 5 ty" '.requested_vnd=5000000001 | .idempotency_key+="b"'
bad "khoa 7 ky tu" '.idempotency_key="1234567"'
bad "khoa 81 ky tu" '.idempotency_key=("x"*81)'
bad "khach khong ton tai" '.account_id="C-999999999" | .idempotency_key+="c"'
bad "cung khoa, khac so tien" '.requested_vnd=16000000'

finish
