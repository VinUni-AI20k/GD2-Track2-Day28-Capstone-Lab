#!/usr/bin/env bash
# Dựng Postgres + Qdrant tạm (cổng 127.0.0.1) rồi chạy kiểm thử tích hợp CP4. Dọn sạch khi xong.
set -euo pipefail
cd "$(dirname "$0")/../.."
PG=vin-test-pg; QD=vin-test-qdrant
trap 'docker rm -f $PG $QD >/dev/null 2>&1 || true' EXIT
docker rm -f $PG $QD >/dev/null 2>&1 || true
docker run -d --name $PG -e POSTGRES_PASSWORD=test -p 127.0.0.1:28732:5432 ${PG_IMAGE:-pgvector/pgvector:pg16} >/dev/null
docker run -d --name $QD -p 127.0.0.1:28733:6333 qdrant/qdrant:v1.20.3 >/dev/null
for i in $(seq 60); do docker exec $PG pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
sleep 3
export TEST_PG_DSN="postgresql://postgres:test@127.0.0.1:28732/postgres" TEST_QDRANT_URL="http://127.0.0.1:28733"
${PYTHON:-python} -m pytest -q tests/integration "$@"
