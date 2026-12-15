#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
set -a
source .env
set +a
export COMPOSE_PROFILES="${COMPOSE_PROFILES:-core,data,agents,observability}"

PIPE="http://127.0.0.1:28116"
LLM="http://127.0.0.1:28108"
QDRANT="http://127.0.0.1:28107"
CONNECT="http://127.0.0.1:28115"
AIRFLOW="http://127.0.0.1:28102"
PASS=0
FAIL=0

start_evidence() {
  EVIDENCE="evidence/$1"
  mkdir -p evidence
  : > "$EVIDENCE"
  exec > >(sed -u -E 's/sk-[A-Za-z0-9_-]{8,}/sk-***/g' | tee -a "$EVIDENCE") 2>&1
  echo "# $1 — $(date -u +%Y-%m-%dT%H:%M:%SZ) — host $(uname -sr) — git $(git rev-parse --short HEAD 2>/dev/null)"
}

section() { echo; echo "## $*"; }
ok() { PASS=$((PASS + 1)); echo "[PASS] $*"; }
bad() { FAIL=$((FAIL + 1)); echo "[FAIL] $*"; }
check() { local desc="$1"; shift; if "$@"; then ok "$desc"; else bad "$desc"; fi; }
jq_ok() { jq -e "$1" >/dev/null 2>&1 <<<"$2"; }

finish() {
  echo
  echo "Kết quả: ${PASS} PASS, ${FAIL} FAIL"
  [[ "$FAIL" == 0 ]]
}

psql_c() { docker compose exec -T postgres psql -U postgres -d capstone -v ON_ERROR_STOP=1 -At "$@"; }
pipe() { curl -s -H "Authorization: Bearer ${PIPELINE_TOKEN}" "$@"; }
pipe_post() { curl -s -H "Authorization: Bearer ${PIPELINE_TOKEN}" -H 'Content-Type: application/json' -X POST "$@"; }
airflow_api() { curl -s -u "admin:${AIRFLOW_ADMIN_PASSWORD}" "$AIRFLOW/api/v1$1"; }
gold_version() { pipe "$PIPE/publication" | jq -r '.gold_version // -1'; }

wait_until() {
  local timeout="$1" desc="$2"; shift 2
  local start=$(date +%s)
  while ! "$@"; do
    if (( $(date +%s) - start > timeout )); then
      echo "  hết ${timeout}s chờ: $desc"
      return 1
    fi
    sleep 5
  done
  WAITED=$(( $(date +%s) - start ))
  echo "  đạt sau ${WAITED}s: $desc"
}
