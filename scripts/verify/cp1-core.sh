#!/usr/bin/env bash
# CP1 (Anh Tu): Qdrant co API key, embedding 384 chieu, LiteLLM (alias llm/embed, virtual key co ngan sach).
. "$(dirname "$0")/../lib/common.sh"
QD="http://127.0.0.1:${PORT_QDRANT:-28107}"
LL="http://127.0.0.1:${PORT_LITELLM:-28108}"

echo "== Qdrant"
c=$(code "$QD/collections"); [[ "$c" == 401 || "$c" == 403 ]] && pass "thieu api-key bi tu choi (HTTP $c)" || fail "thieu api-key phai 401/403, nhan $c"
c=$(code -H "api-key: $QDRANT_API_KEY" "$QD/collections"); [ "$c" = 200 ] && pass "co api-key -> 200" || fail "co api-key phai 200, nhan $c"

echo "== LiteLLM"
c=$(code "$LL/health/liveliness"); [ "$c" = 200 ] && pass "/health/liveliness 200" || fail "liveliness nhan $c"
c=$(code -H "Authorization: Bearer sai-khoa" "$LL/v1/models"); [ "$c" = 401 ] && pass "key sai -> 401" || fail "key sai phai 401, nhan $c"

models=$(curl -s -H "Authorization: Bearer $AGENT_LITELLM_KEY" "$LL/v1/models" | jq -r '[.data[].id]|sort|join(",")')
[ "$models" = "embed,llm" ] && pass "virtual key agent thay alias: $models" || fail "alias cua key agent: '$models' (can embed,llm)"

echo "== Chat qua alias llm"
chat=$(curl -s -m 90 "$LL/v1/chat/completions" -H "Authorization: Bearer $AGENT_LITELLM_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"llm","max_tokens":200,"messages":[{"role":"user","content":"Tra loi dung mot tu: OK"}]}')
reply=$(echo "$chat" | jq -r '.choices[0].message.content // empty')
[ -n "$reply" ] && pass "llm tra loi: $(echo "$reply" | head -c 40)" || fail "llm khong tra loi: $(echo "$chat" | head -c 200)"

echo "== Embedding"
emb=$(curl -s -m 60 "$LL/v1/embeddings" -H "Authorization: Bearer $PIPELINE_LITELLM_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"embed","input":["Ai duoc phe duyet han muc tin dung?"]}')
dim=$(echo "$emb" | jq -r '.data[0].embedding|length // 0')
[ "$dim" = 384 ] && pass "embed tra vector $dim chieu" || fail "embed tra $dim chieu (can 384): $(echo "$emb" | head -c 200)"

echo "== Spend (LiteLLM ghi theo lo ~1 phut, cho toi 120s)"
ok_spend=0; ok_emb=0
for _ in $(seq 1 24); do
  sp=$(curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LL/key/info?key=$AGENT_LITELLM_KEY" | jq -r '.info.spend // 0')
  awk "BEGIN{exit !(${sp:-0} > 0)}" && ok_spend=1
  n=$(curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LL/spend/logs" | jq '[.[]|select(.model=="embed" or .model=="openai/embed")]|length' 2>/dev/null || echo 0)
  [ "${n:-0}" -gt 0 ] && ok_emb=1
  [ $ok_spend = 1 ] && [ $ok_emb = 1 ] && break
  sleep 5
done
[ $ok_spend = 1 ] && pass "spend cua key agent > 0 ($sp USD, ngan sach co gioi han)" || fail "chua thay spend cua key agent"
[ $ok_emb = 1 ] && pass "co dong spend log cho model embed (chi phi 0)" || fail "chua thay spend log cua embed"
mb=$(curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LL/key/info?key=$AGENT_LITELLM_KEY" | jq -r '.info.max_budget')
[ "$mb" != null ] && pass "key agent co ngan sach max_budget=$mb" || fail "key agent khong co max_budget"

echo "== Metrics"
n=$(curl -s "$LL/metrics/" | grep -c '^litellm_')
[ "$n" -gt 0 ] && pass "/metrics/ co $n dong litellm_*" || fail "/metrics/ khong co litellm_*"

finish
