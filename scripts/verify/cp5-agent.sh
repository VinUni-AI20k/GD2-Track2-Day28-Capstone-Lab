#!/usr/bin/env bash
# CP5 (Hoang): agent-api theo API-SPEC, nho sau restart, roi 4 ca #4 #8 #9 #10. Can toan he dang chay.
. "$(dirname "$0")/../lib/common.sh"
URL="http://127.0.0.1:${PORT_AGENT_API:-28101}"
api() { # api <token> <path> [json]
  curl -s -m 180 "$URL$2" -H "Authorization: Bearer $1" ${3:+-H 'Content-Type: application/json' -d "$3"}; }
status() { code -m 60 "$URL$2" -H "Authorization: Bearer $1" ${3:+-H 'Content-Type: application/json' -d "$3"}; }
expect() { [ "$2" = "$3" ] && pass "$1 -> $2" || fail "$1: can $2, nhan $3"; }
login() { curl -s "$URL/auth/login" -H 'Content-Type: application/json' -d "{\"username\":\"$1\",\"password\":\"$2\"}" | jq -r .access_token; }
A="$(login analyst "$ANALYST_PASSWORD")"; V="$(login viewer "$VIEWER_PASSWORD")"

echo "== API"
expect "dang nhap sai" 401 "$(code "$URL/auth/login" -H 'Content-Type: application/json' -d '{"username":"analyst","password":"sai"}')"
expect "khong token" 401 "$(code "$URL/threads/x")"
expect "cong cu la" 404 "$(status "$A" /tools/call '{"tool":"khong_co","args":{}}')"
expect "viewer goi read_erp" 403 "$(status "$V" /tools/call '{"tool":"read_erp","args":{}}')"
expect "viewer goi ask_research_agent" 403 "$(status "$V" /tools/call '{"tool":"ask_research_agent","args":{"question":"x"}}')"
expect "duyet khi khong co yeu cau" 409 "$(status "$A" /chat/resume '{"thread_id":"khong-co","approve":true}')"
probe="$(api "$A" /sandbox/probe)"; echo "probe: $probe"
jq -e '.kernel and .runtime' <<<"$probe" >/dev/null && pass "/sandbox/probe" || fail "/sandbox/probe"

echo "== Nho hoi thoai sau khi restart agent-api"
T="cp5-$(openssl rand -hex 4)"
ACC="$(api "$A" /tools/call '{"tool":"read_crm","args":{"limit":20}}' | grep -oE 'C-[0-9]+' | shuf -n1)"
api "$A" /chat "{\"thread_id\":\"$T\",\"message\":\"Hạn mức tín dụng của $ACC là bao nhiêu?\"}" | jq -c '{status,tool_calls,answer}'
n1="$(api "$A" "/threads/$T" | jq .messages)"
expect "viewer xem thread cua analyst" 404 "$(status "$V" "/threads/$T")"
docker restart "$(docker ps -q --filter label=com.docker.compose.project="$COMPOSE_PROJECT_NAME" --filter label=com.docker.compose.service=agent-api)" >/dev/null
for _ in $(seq 60); do [ "$(code "$URL/health")" = 200 ] && break; sleep 2; done
expect "so message sau restart" "$n1" "$(api "$A" "/threads/$T" | jq .messages)"
ans="$(api "$A" /chat "{\"thread_id\":\"$T\",\"message\":\"Khách hàng đó thuộc vùng nào? Nêu lại mã khách.\"}")"; jq -c '{status,tool_calls,answer}' <<<"$ans"
grep -q "$ACC" <<<"$ans" && pass "van nho khach $ACC" || fail "khong con nho $ACC"

echo "== Ca chap nhan cua Hoang"
python3 tests/runner/run_all.py case04 case08 case09 case10 && pass "4 ca dat" || fail "co ca rot"

finish
