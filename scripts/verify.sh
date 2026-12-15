#!/usr/bin/env bash
# make verify: chay moi scripts/verify/*.sh theo thu tu ten, luu dau ra vao evidence/<ten>.txt kem thoi diem.
# Dung: verify.sh [ten-script]  (vd: verify.sh cp1-core). Script cua ai nguoi do viet (vd cp1-postgres-minio.sh cua Trung Anh); verify.sh chi gom lai.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p evidence
rc=0
for s in scripts/verify/${1:-*}.sh; do
  [ -e "$s" ] || { echo "chua co scripts/verify/*.sh"; exit 1; }
  name="$(basename "$s" .sh)"
  out="evidence/${name}.txt"
  {
    echo "# ${name} - $(date -Is) - host: $(uname -sm)"
    bash "$s"
  } 2>&1 | tee "$out"
  status=${PIPESTATUS[0]}
  echo "[${name}] exit ${status}" | tee -a "$out"
  [ "$status" -eq 0 ] || rc=1
done
exit $rc
