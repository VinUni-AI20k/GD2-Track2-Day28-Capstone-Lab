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

register() {  # alias key budget models(json)
  local alias="$1" key="$2" budget="$3" models="$4"
  if curl -fsS -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" "$URL/key/info?key=${key}" >/dev/null 2>&1; then
    echo "key ${alias}: da co"; return
  fi
  curl -fsS -X POST "$URL/key/generate" \
    -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" -H "Content-Type: application/json" \
    -d "{\"key\":\"${key}\",\"key_alias\":\"${alias}\",\"max_budget\":${budget},\"models\":${models}}" >/dev/null
  echo "key ${alias}: da tao (ngan sach ${budget} USD)"
}

register agent-api      "$AGENT_LITELLM_KEY"     "$LITELLM_BUDGET_AGENT_USD"     '["llm","embed"]'
register research-agent "$RESEARCH_LITELLM_KEY"  "$LITELLM_BUDGET_RESEARCH_USD"  '["llm"]'
register pipeline       "$PIPELINE_LITELLM_KEY"  "$LITELLM_BUDGET_PIPELINE_USD"  '["embed"]'
register mcp-knowledge  "$KNOWLEDGE_LITELLM_KEY" "$LITELLM_BUDGET_KNOWLEDGE_USD" '["embed"]'
