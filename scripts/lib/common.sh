#!/usr/bin/env bash
# Ham dung chung cho scripts/verify/*.sh (Anh Tu). Source file nay. Can: bash, curl, jq, openssl.
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
set -a; . ./.env; set +a
FAILS=0
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; FAILS=$((FAILS+1)); }
check() { # check "mo ta" lenh...  (dat khi lenh thoat 0)
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$d"; else fail "$d"; fi
}
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
finish() { echo "--- tong: ${FAILS} loi"; [ "$FAILS" -eq 0 ]; }

b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }
# jwt <role> [ttl_giay] [sub] : phat hanh JWT HS256 (iss, sub, role, iat, exp) bang JWT_SECRET
jwt() {
  local role="$1" ttl="${2:-300}" sub="${3:-verify-$1}" now h p s
  now=$(date +%s)
  h=$(printf '{"alg":"HS256","typ":"JWT"}' | b64url)
  p=$(printf '{"iss":"%s","sub":"%s","role":"%s","iat":%d,"exp":%d}' "$JWT_ISSUER" "$sub" "$role" "$now" "$((now+ttl))" | b64url)
  s=$(printf '%s.%s' "$h" "$p" | openssl dgst -sha256 -hmac "$JWT_SECRET" -binary | b64url)
  printf '%s.%s.%s' "$h" "$p" "$s"
}
# mcp_call <url> <jwt> <tool> <json-args> : goi tools/call qua streamable HTTP (stateless, tra JSON)
mcp_call() {
  curl -s -X POST "$1" -H "Authorization: Bearer $2" -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"$3\",\"arguments\":$4}}"
}
mcp_list() {
  curl -s -X POST "$1" -H "Authorization: Bearer ${2:-x}" -H 'Content-Type: application/json' \
    -H 'Accept: application/json, text/event-stream' \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
}
