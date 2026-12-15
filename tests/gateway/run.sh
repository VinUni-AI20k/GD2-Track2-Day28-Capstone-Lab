#!/usr/bin/env bash
# Dựng Postgres + Qdrant tạm (127.0.0.1) và chạy kiểm thử cô lập Gateway/MCP/A2A. Dọn sạch khi xong.
#   PYTHON=<python có đủ services/requirements.txt + pytest + qdrant-client> bash tests/gateway/run.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
PG=vin-test-pg; QD=vin-test-qdrant
trap 'docker rm -f $PG $QD >/dev/null 2>&1 || true' EXIT
docker rm -f $PG $QD >/dev/null 2>&1 || true
docker run -d --name $PG -e POSTGRES_PASSWORD=test -p 127.0.0.1:28832:5432 ${PG_IMAGE:-pgvector/pgvector:0.8.7-pg16} >/dev/null
docker run -d --name $QD -p 127.0.0.1:28833:6333 qdrant/qdrant:v1.20.3 >/dev/null
for i in $(seq 60); do docker exec $PG pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
sleep 3
export TEST_PG_DSN="postgresql://postgres:test@127.0.0.1:28832/postgres" TEST_QDRANT_URL="http://127.0.0.1:28833"
${PYTHON:-python} -m pytest -q -p no:warnings tests/gateway "$@"
