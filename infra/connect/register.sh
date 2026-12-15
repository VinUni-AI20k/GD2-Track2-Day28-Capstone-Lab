#!/bin/sh
set -eu
URL="${CONNECT_URL:-http://connect:8083}"
NAME=vin-postgres-cdc

for i in $(seq 1 60); do
  if curl -sf "$URL/connectors" >/dev/null; then break; fi
  sleep 2
done

code=$(curl -s -o /tmp/resp -w '%{http_code}' -X PUT -H 'Content-Type: application/json' \
  --data @/connect/connector.json "$URL/connectors/$NAME/config")
cat /tmp/resp; echo
case "$code" in 200|201) ;; *) echo "đăng ký connector lỗi HTTP $code" >&2; exit 1;; esac

for i in $(seq 1 60); do
  state=$(curl -s "$URL/connectors/$NAME/status" | sed -n 's/.*"connector":{"state":"\([A-Z]*\)".*/\1/p')
  if [ "$state" = "RUNNING" ]; then
    echo "connector $NAME RUNNING"
    exit 0
  fi
  sleep 2
done
echo "connector $NAME chưa RUNNING" >&2
curl -s "$URL/connectors/$NAME/status" >&2
exit 1
