#!/usr/bin/env bash
# Cho moi container cua project san sang. Khong dung `compose up --wait` vi no treo voi service chay mot lan
# (thoat ma 0, vd register-cdc). Quy tac: running+healthy | running khong healthcheck | exited 0 la dat.
set -uo pipefail
PROJECT="${COMPOSE_PROJECT_NAME:-vin-day28}"
TIMEOUT="${WAIT_TIMEOUT:-600}"
deadline=$((SECONDS + TIMEOUT))

while :; do
  bad=()
  ids=$(docker ps -a -q --filter "label=com.docker.compose.project=${PROJECT}")
  [ -n "$ids" ] || { echo "khong co container nao cua ${PROJECT}"; exit 1; }
  for id in $ids; do
    read -r name state health code <<<"$(docker inspect -f '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.State.ExitCode}}' "$id")"
    name="${name#/}"
    case "$state/$health" in
      running/healthy|running/none) ;;
      exited/*) [ "$code" = "0" ] || bad+=("$name(exit $code)") ;;
      *) bad+=("$name($state/$health)") ;;
    esac
  done
  [ ${#bad[@]} -eq 0 ] && { echo "san sang: $(echo "$ids" | wc -l) container."; exit 0; }
  if [ $SECONDS -ge $deadline ]; then
    echo "HET GIO sau ${TIMEOUT}s, chua san sang: ${bad[*]}" >&2; exit 1
  fi
  sleep 5
done
