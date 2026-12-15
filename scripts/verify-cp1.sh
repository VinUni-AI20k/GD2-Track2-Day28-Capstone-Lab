#!/usr/bin/env bash
source "$(dirname "$0")/lib.sh"
start_evidence cp1-core.txt

section "Postgres"
docker compose exec -T postgres pg_isready -U postgres -d capstone
check "pg_isready" docker compose exec -T postgres pg_isready -q -U postgres -d capstone
psql_c -c "SHOW wal_level"
check "wal_level=logical" test "$(psql_c -c 'SHOW wal_level')" = "logical"
docker compose exec -T postgres psql -U postgres -d capstone -c '\dx'
check "extension vector" test "$(psql_c -c "SELECT count(*) FROM pg_extension WHERE extname='vector'")" = "1"
psql_c -c "SELECT datname FROM pg_database WHERE datname IN ('capstone','airflow','litellm','langfuse','agent') ORDER BY 1"
check "5 database" test "$(psql_c -c "SELECT count(*) FROM pg_database WHERE datname IN ('capstone','airflow','litellm','langfuse','agent')")" = "5"
psql_c -c "SELECT rolname, rolreplication FROM pg_roles WHERE rolname IN ('cdc','ingest','agent_app','airflow','litellm','langfuse','agent_state') ORDER BY 1"
check "7 role tối thiểu quyền" test "$(psql_c -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('cdc','ingest','agent_app','airflow','litellm','langfuse','agent_state')")" = "7"
psql_c -c "SELECT pubname, string_agg(schemaname||'.'||tablename, ', ') FROM pg_publication_tables GROUP BY 1"

section "Object storage (S3, service minio = SeaweedFS)"
docker compose run --rm --no-deps minio-init
check "3 bucket lake/artifacts/langfuse" bash -c "docker compose run --rm --no-deps minio-init | grep -c 'bucket' | grep -qx 3"

section "Qdrant"
code=$(curl -s -o /dev/null -w '%{http_code}' "$QDRANT/collections")
echo "không api-key -> HTTP $code"
check "Qdrant từ chối khi thiếu api-key" test "$code" = "401"
code=$(curl -s -o /dev/null -w '%{http_code}' -H "api-key: ${QDRANT_API_KEY}" "$QDRANT/collections")
echo "có api-key -> HTTP $code"
check "Qdrant chấp nhận api-key đúng" test "$code" = "200"

section "LiteLLM"
curl -s "$LLM/health/liveliness"; echo
check "LiteLLM /health/liveliness" bash -c "curl -sf '$LLM/health/liveliness' >/dev/null"
code=$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer sk-sai-khoa-0000' "$LLM/v1/models")
echo "key sai -> HTTP $code"
check "key sai -> 401" test "$code" = "401"
curl -s -H "Authorization: Bearer ${AGENT_LLM_KEY}" "$LLM/v1/models" | jq -c '[.data[].id]'

resp=$(curl -s -H "Authorization: Bearer ${AGENT_LLM_KEY}" -H 'Content-Type: application/json' "$LLM/v1/chat/completions" \
  -d '{"model":"llm","max_tokens":60,"messages":[{"role":"user","content":"Trả lời đúng một câu tiếng Việt: thủ đô của Việt Nam là gì?"}]}')
echo "$resp" | jq -c '{model, answer: .choices[0].message.content, usage, error}'
check "chat qua alias llm trả lời được" jq_ok '.choices[0].message.content | length > 0' "$resp"

resp=$(curl -s -H "Authorization: Bearer ${PIPELINE_LLM_KEY}" -H 'Content-Type: application/json' "$LLM/v1/embeddings" \
  -d '{"model":"embed","input":["Ai được phê duyệt hạn mức tín dụng?","Trần hạn mức phân khúc sme"]}')
dims=$(echo "$resp" | jq '[.data[].embedding | length]')
echo "embed -> số chiều: $dims, usage: $(echo "$resp" | jq -c .usage)"
check "embedding đúng 384 chiều" jq_ok '[.data[].embedding | length] | unique == [384]' "$resp"

echo "chờ LiteLLM ghi spend theo lô (~20s)..."
sleep 20
for k in AGENT_LLM_KEY PIPELINE_LLM_KEY; do
  curl -s -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" "$LLM/key/info?key=${!k}" \
    | jq -c '{alias: .info.key_alias, models: .info.models, max_budget: .info.max_budget, spend: .info.spend}'
done
logs=$(curl -s -H "Authorization: Bearer ${LITELLM_MASTER_KEY}" "$LLM/spend/logs?api_key=${PIPELINE_LLM_KEY}")
echo "$logs" | jq -c '[.[] | {model, model_group, spend, total_tokens, startTime}] | .[-3:]'
check "spend log ghi nhận lời gọi embed" jq_ok 'map(select(.model_group == "embed")) | length > 0' "$logs"

section "LiteLLM /metrics/"
curl -s "$LLM/metrics/" | grep -E '^litellm_' | cut -c1-160 | head -12
check "/metrics/ có chuỗi litellm_*" bash -c "curl -s '$LLM/metrics/' | grep -q '^litellm_'"

section "Embedding service (TEI) không publish cổng, chỉ ở mạng nội bộ models"
docker compose ps embedding --format '{{.Service}} {{.State}} {{.Health}} ports=[{{.Ports}}]'
docker network inspect vin-day28_models --format 'internal={{.Internal}}'

finish
