#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
"${PYTHON:-python3}" scripts/check_data.py --run
"${PYTHON:-python3}" scripts/check_data_handoff.py
