#!/usr/bin/env bash
# Keo truoc image phan cua Anh Tu (co the keo them bang tham so). Dung lai neu o dia < 4 GB trong.
set -uo pipefail
IMAGES=(
  qdrant/qdrant:v1.20.3
  redis:7.2.11-alpine
  prom/prometheus:v3.5.0
  grafana/grafana:12.1.1
  ghcr.io/berriai/litellm:v1.111.0
  langfuse/langfuse:3.226.0
  langfuse/langfuse-worker:3.226.0
  clickhouse/clickhouse-server:25.8.33.6-alpine
)
case "${EMBED_BACKEND:-$(grep -s '^EMBED_BACKEND=' .env | cut -d= -f2)}" in
  tei) IMAGES+=(ghcr.io/huggingface/text-embeddings-inference:cpu-1.8) ;;
  *)   IMAGES+=(vllm/vllm-openai-cpu:v0.35.0) ;;
esac
IMAGES+=("$@")
fail=0
for i in "${IMAGES[@]}"; do
  echo "== $i"
  docker pull -q "$i" >/dev/null || { echo "LOI keo $i"; fail=1; }
done
exit $fail
