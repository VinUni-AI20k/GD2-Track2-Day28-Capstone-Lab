#!/usr/bin/env bash
set -euo pipefail

set -a
source .env
source .llm.env
set +a

OUT="evidence/cp1-core.txt"
mkdir -p evidence

{
  echo "=== CP1 Model Serving & LiteLLM Verification ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="

  echo -e "\n[1] LiteLLM /health/liveliness"
  curl -sf http://127.0.0.1:28108/health/liveliness && echo ""

  echo -e "\n[2] Invalid key -> expect HTTP 401"
  CODE=$(curl -s -o /dev/null -w "%{http_code}" -H "Authorization: Bearer invalid-key" http://127.0.0.1:28108/v1/models)
  echo "HTTP status: $CODE"
  test "$CODE" = "401"

  echo -e "\n[3] Provision virtual keys (agent-api, research-agent)"
  python3 services/litellm/init_keys.py

  echo -e "\n[4] Test alias 'llm' chat completion"
  curl -sf http://127.0.0.1:28108/v1/chat/completions \
    -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" \
    -H "Content-Type: application/json" \
    -d '{"model":"llm","messages":[{"role":"user","content":"Trả lời đúng 1 từ: OK"}],"max_tokens":16}' \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print('model:', d.get('model'), '| reply:', d['choices'][0]['message']['content'].strip())"

  echo -e "\n[5] Test alias 'embed' -> verify 384 dimensions"
  curl -sf http://127.0.0.1:28108/v1/embeddings \
    -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" \
    -H "Content-Type: application/json" \
    -d '{"model":"embed","input":["Chính sách nâng hạn mức tín dụng doanh nghiệp"]}' \
    | python3 -c "import sys,json; d=json.load(sys.stdin); vec=d['data'][0]['embedding']; print('dim:', len(vec), '| sample[:4]:', [round(x,4) for x in vec[:4]]); assert len(vec)==384"

  echo -e "\n[6] Check Prometheus /metrics/ has litellm_* metrics"
  curl -sf http://127.0.0.1:28108/metrics/ | grep -E "^litellm_" | head -n 5
} | tee "$OUT"
