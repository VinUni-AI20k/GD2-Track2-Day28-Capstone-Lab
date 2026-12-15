#!/usr/bin/env bash
# CP4 tự kiểm: chạy trên hệ đang chạy (`make up` hoặc profile agents). Kết quả có thể tee vào evidence/.
#   scripts/verify/cp4.sh | tee evidence/cp4-gateway-mcp-a2a.txt
set -uo pipefail
exec "${PYTHON:-python3}" "$(dirname "$0")/cp4_check.py" "$@"
