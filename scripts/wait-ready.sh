#!/usr/bin/env bash
set -uo pipefail
TIMEOUT="${WAIT_TIMEOUT:-900}"
deadline=$(( $(date +%s) + TIMEOUT ))

while true; do
  state=$(docker compose ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}')
  pending=()
  failed=()
  while IFS='|' read -r svc st health code; do
    [[ -z "$svc" ]] && continue
    if [[ "$st" == "exited" ]]; then
      [[ "$code" != "0" ]] && failed+=("$svc(exit $code)")
    elif [[ "$st" != "running" ]]; then
      pending+=("$svc($st)")
    elif [[ -n "$health" && "$health" != "healthy" ]]; then
      pending+=("$svc($health)")
    fi
  done <<< "$state"
  if (( ${#failed[@]} )); then
    echo "LỖI: ${failed[*]}" >&2
    exit 1
  fi
  if (( ${#pending[@]} == 0 )); then
    echo "Tất cả service sẵn sàng."
    docker compose ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Health}}\t{{.Ports}}'
    exit 0
  fi
  if (( $(date +%s) > deadline )); then
    echo "Hết thời gian chờ: ${pending[*]}" >&2
    exit 1
  fi
  echo "đang chờ: ${pending[*]}"
  sleep 5
done
