#!/usr/bin/env bash
# CP4 (Hoang): research-agent noi A2A. Can mcp-knowledge va tai lieu da nap Qdrant.
. "$(dirname "$0")/../lib/common.sh"
URL="http://127.0.0.1:${PORT_RESEARCH_AGENT:-28111}"
send() { curl -s -m 120 -X POST "$URL/" -H "Authorization: Bearer $1" -H 'A2A-Version: 1.0' -H 'Content-Type: application/json' \
  -d "$(jq -nc --arg q "$2" --arg id "$(openssl rand -hex 8)" '{jsonrpc:"2.0",id:1,method:"SendMessage",params:{message:{messageId:$id,role:"ROLE_USER",parts:[{text:$q}]}}}')"; }

echo "== Agent card"
curl -s "$URL/.well-known/agent-card.json" | jq -e '.name and .url and (.skills|length>0)' >/dev/null \
  && pass "card doc duoc khong can token, co name, skills, url" || fail "card sai"

echo "== Token"
c=$(code -X POST "$URL/" -H 'Content-Type: application/json' -d '{}'); [ "$c" = 401 ] && pass "gui tac vu khong token -> 401" || fail "khong token: $c"
c=$(code -X POST "$URL/" -H 'Authorization: Bearer sai' -H 'Content-Type: application/json' -d '{}'); [ "$c" = 401 ] && pass "token sai -> 401" || fail "token sai: $c"

echo "== Tac vu"
task="$(send "$A2A_TOKEN" "Trần hạn mức tín dụng theo phân khúc là bao nhiêu?" | jq -c '.result.task')"
jq -r '"trang thai: \(.status.state)", (.artifacts[]? | "\(.name): \(.parts[0].text)")' <<<"$task"
jq -e '.status.state=="TASK_STATE_COMPLETED"' <<<"$task" >/dev/null && pass "hoan thanh" || fail "khong hoan thanh: $task"
jq -e '.artifacts[]|select(.name=="answer")|.parts[0].text|test("DOC-[A-Z]+-[0-9]+")' <<<"$task" >/dev/null && pass "cau tra loi co trich nguon" || fail "thieu trich nguon"
jq -e '.artifacts[]|select(.name=="sources")|.parts[0].text|test("DOC-")' <<<"$task" >/dev/null && pass "co danh sach nguon" || fail "thieu sources"
send "$A2A_TOKEN" "$(printf 'x%.0s' $(seq 2001))" | jq -e '.result.task.status|.state=="TASK_STATE_FAILED" and .message' >/dev/null \
  && pass "tac vu loi ket thuc o failed, co thong diep" || fail "tac vu loi khong bao failed"

finish
