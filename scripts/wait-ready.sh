#!/usr/bin/env bash
# Cho container cua project san sang. Khong dung `compose up --wait` vi no treo voi service chay mot lan
# (thoat ma 0, vd register-cdc). Quy tac: running+healthy | running khong healthcheck | exited 0 la dat.
# SERVICES (tuy chon): chi cho cac service nay. Makefile truyen theo profile dang bat, vi sau `make stop`
# container cua profile chua toi luot bat con nam o trang thai exited 137/143.
set -uo pipefail
PROJECT="${COMPOSE_PROJECT_NAME:-vin-day28}"
TIMEOUT="${WAIT_TIMEOUT:-600}"
WANTED=" ${SERVICES:-} "
WANTED="${WANTED//$'\n'/ }"
deadline=$((SECONDS + TIMEOUT))

while :; do
  bad=()
  count=0
  while read -r id service; do
    [ -n "$id" ] || continue
    [ -z "${SERVICES:-}" ] || [[ "$WANTED" == *" $service "* ]] || continue
    count=$((count + 1))
    read -r name state health code <<<"$(docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.State.ExitCode}}' "$id")"
    name="${name#/}"
    case "$state/$health" in
      running/healthy|running/none) ;;
      exited/*) [ "$code" = "0" ] || bad+=("$name(exit $code)") ;;
      *) bad+=("$name($state/$health)") ;;
    esac
  done <<<"$(docker ps -a --filter "label=com.docker.compose.project=${PROJECT}" --format '{{.ID}} {{.Label "com.docker.compose.service"}}')"
  [ "$count" -gt 0 ] || { echo "khong co container nao cua ${PROJECT}"; exit 1; }
  [ ${#bad[@]} -eq 0 ] && { echo "san sang: ${count} container."; exit 0; }
  if [ $SECONDS -ge $deadline ]; then
    echo "HET GIO sau ${TIMEOUT}s, chua san sang: ${bad[*]}" >&2; exit 1
  fi
  sleep 5
done
