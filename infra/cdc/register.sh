#!/bin/sh
set -eu

connectors=http://connect:8083/connectors
connector=vin-postgres
response=$(mktemp)
trap 'rm -f "$response"' EXIT

for attempt in $(seq 1 30); do
    if code=$(curl -s --max-time 5 -o "$response" -w '%{http_code}' "$connectors/$connector/status"); then
        case "$code" in
            200)
                # The status lists the connector and its single task.
                states=$(grep -oE '"state"[[:space:]]*:[[:space:]]*"[A-Z_]+"' "$response" | cut -d '"' -f 4)
                case "$states" in
                    'RUNNING
RUNNING')
                        echo "$connector and its task are RUNNING"
                        exit 0
                        ;;
                    *FAILED*|*PAUSED*|*STOPPED*)
                        echo "$connector or its task is inactive. Inspect the Connect status and logs." >&2
                        exit 1
                        ;;
                esac
                ;;
            404)
                if code=$(curl -s --max-time 15 -o "$response" -w '%{http_code}' \
                    -H 'Content-Type: application/json' --data-binary @/opt/cdc/vin-postgres.json "$connectors"); then
                    case "$code" in
                        201|409|5??) ;;
                        *)
                            echo "Connect rejected $connector registration (HTTP $code). Inspect the Connect logs." >&2
                            exit 1
                            ;;
                    esac
                fi
                ;;
            409|5??) ;;
            *)
                echo "Could not read $connector status (HTTP $code)." >&2
                exit 1
                ;;
        esac
    fi
    sleep 2
done

echo "Timed out waiting for $connector and its task to reach RUNNING." >&2
exit 1
