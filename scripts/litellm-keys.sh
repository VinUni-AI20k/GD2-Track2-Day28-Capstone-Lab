#!/usr/bin/env bash
# Dang ky virtual key rieng (co ngan sach) cho tung service. Khoa da sinh san trong .env boi init-env.
# Idempotent: key da ton tai thi bo qua. Khong in khoa ra man hinh.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
URL="http://127.0.0.1:${PORT_LITELLM:-28108}"

for _ in $(seq 1 60); do
  curl -fsS "$URL/health/liveliness" >/dev/null 2>&1 && break || sleep 3
done
curl -fsS "$URL/health/liveliness" >/dev/null || { echo "LiteLLM chua san sang tai $URL" >&2; exit 1; }

register() {  # alias key budget models(json) mcp_servers(json)
  local alias="$1" key="$2" budget="$3" models="$4" mcp="${5:-[]}"
  local perm="\"object_permission\":{\"mcp_servers\":${mcp}}"
  if curl -fsS -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" "$URL/key/info?key=${key}" >/dev/null 2>&1; then
    # Key da co: cap nhat quyen MCP (key cu khong bi 403 khi goi /mcp) va ngan sach theo .env.
    curl -fsS -X POST "$URL/key/update" -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" -H "Content-Type: application/json" \
      -d "{\"key\":\"${key}\",\"max_budget\":${budget},${perm}}" >/dev/null
    echo "key ${alias}: da co (cap nhat quyen MCP, ngan sach ${budget} USD)"; return
  fi
  curl -fsS -X POST "$URL/key/generate" \
    -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" -H "Content-Type: application/json" \
    -d "{\"key\":\"${key}\",\"key_alias\":\"${alias}\",\"max_budget\":${budget},\"models\":${models},${perm}}" >/dev/null
  echo "key ${alias}: da tao (ngan sach ${budget} USD)"
}

register agent-api      "$AGENT_LITELLM_KEY"     "$LITELLM_BUDGET_AGENT_USD"     '["llm","embed"]' '["mcp_data","mcp_knowledge","mcp_actions"]'
register research-agent "$RESEARCH_LITELLM_KEY"  "$LITELLM_BUDGET_RESEARCH_USD"  '["llm"]' '["mcp_knowledge"]'
register pipeline       "$PIPELINE_LITELLM_KEY"  "$LITELLM_BUDGET_PIPELINE_USD"  '["embed"]'
register mcp-knowledge  "$KNOWLEDGE_LITELLM_KEY" "$LITELLM_BUDGET_KNOWLEDGE_USD" '["embed"]'
