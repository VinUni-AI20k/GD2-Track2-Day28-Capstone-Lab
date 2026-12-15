#!/bin/sh
set -eu

qdrant_url=http://qdrant:6333
curl -fsS --max-time 2 --output /dev/null "$qdrant_url/readyz"
curl -fsS --max-time 2 --output /dev/null \
    --header "api-key: $QDRANT_API_KEY" "$qdrant_url/collections"

status=$(curl -sS --max-time 2 --output /dev/null --write-out '%{http_code}' \
    "$qdrant_url/collections")
case "$status" in
    401|403) ;;
    *)
        printf 'Expected Qdrant to reject a request without an API key, got HTTP %s\n' "$status" >&2
        exit 1
        ;;
esac
