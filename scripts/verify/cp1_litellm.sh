#!/usr/bin/env bash
# CP1 phần LiteLLM (Vinh giao cho Đức Minh ghép vào scripts/verify/cp1.sh). Cần: .env (LITELLM_MASTER_KEY), curl, python3.
# Dùng: scripts/verify/cp1_litellm.sh | tee -a evidence/cp1-core.txt
set -uo pipefail
cd "$(dirname "$0")/../.."
set -a; [ -f .env ] && . ./.env; set +a
URL="${LITELLM_URL:-http://127.0.0.1:28108}"; MK="${LITELLM_MASTER_KEY:?cần LITELLM_MASTER_KEY}"; fail=0
ok() { echo "PASS  $1"; }; bad() { echo "FAIL  $1  [$2]"; fail=1; }
json() { python3 -c "import sys,json; d=json.load(sys.stdin); $1"; }
auth() { curl -s -H "Authorization: Bearer $1" -H 'Content-Type: application/json' "${@:2}"; }

echo "# CP1 LiteLLM $(date -u +%FT%TZ)"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$URL/health/liveliness")" = 200 ] && ok "liveliness 200" || bad "liveliness" "không 200"
[ "$(auth sai-key -o /dev/null -w '%{http_code}' "$URL/v1/models")" = 401 ] && ok "key sai -> 401" || bad "key sai" "không 401"

KEY=$(auth "$MK" -X POST "$URL/key/generate" -d '{"key_alias":"cp1-check-'$RANDOM'","max_budget":0.05,"models":["llm","embed"]}' | json "print(d['key'])") \
  && ok "tạo virtual key có max_budget" || bad "key/generate" "không tạo được key"

R=$(auth "${KEY:-x}" "$URL/v1/chat/completions" -d '{"model":"llm","max_tokens":200,"messages":[{"role":"user","content":"Trả lời đúng một từ: xin chào"}]}')
echo "$R" | json "assert d['choices'][0]['message']['content'].strip()" 2>/dev/null && ok "chat qua alias llm trả lời được" || bad "chat llm" "${R:0:160}"

R=$(auth "${KEY:-x}" "$URL/v1/embeddings" -d '{"model":"embed","input":["điều kiện nâng hạn mức tín dụng"]}')
echo "$R" | json "assert len(d['data'][0]['embedding'])==384" 2>/dev/null && ok "embed ra đúng 384 chiều" || bad "embed" "${R:0:160}"

echo "# chờ ~65 s: LiteLLM ghi spend theo lô"; sleep 65
S=$(auth "$MK" "$URL/key/info?key=$KEY" | json "print(d['info']['spend'])" 2>/dev/null)
python3 -c "import sys; sys.exit(0 if float('${S:-0}')>0 else 1)" && ok "spend của key > 0 (=$S)" || bad "spend" "spend=${S:-?}"

M=$(curl -s -L -H "Authorization: Bearer $MK" "$URL/metrics/")
echo "$M" | grep -q '^litellm_' && ok "/metrics/ có chuỗi litellm_*" || bad "/metrics/" "không có litellm_*"
[ $fail = 0 ] && echo "ĐẠT" || { echo "RỚT"; exit 1; }
