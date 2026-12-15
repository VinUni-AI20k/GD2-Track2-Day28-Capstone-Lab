#!/usr/bin/env bash
# Tạo virtual key có ngân sách cho agent-api (1.0 USD) và research-agent (0.5 USD). Chạy sau khi LiteLLM healthy.
# Dùng: LITELLM_URL=http://127.0.0.1:28108 LITELLM_MASTER_KEY=... ./create_keys.sh  -> in ra 2 dòng KEY=...
set -euo pipefail
: "${LITELLM_MASTER_KEY:?cần LITELLM_MASTER_KEY}"
URL="${LITELLM_URL:-http://127.0.0.1:28108}"
mk() { # alias, ngân sách
  curl -fsS -X POST "$URL/key/generate" -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
    -d "{\"key_alias\":\"$1\",\"max_budget\":$2,\"models\":[\"llm\",\"embed\"],\"metadata\":{\"service\":\"$1\"}}" | jq -r .key
}
echo "AGENT_API_LLM_KEY=$(mk agent-api 1.0)"
echo "RESEARCH_AGENT_LLM_KEY=$(mk research-agent 0.5)"
echo "MCP_KNOWLEDGE_LLM_KEY=$(mk mcp-knowledge 0.2)"
echo "PIPELINE_LLM_KEY=$(mk pipeline 0.2)"   # pipeline chỉ cần alias embed (docs_embed)
