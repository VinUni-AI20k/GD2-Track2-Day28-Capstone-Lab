#!/bin/sh
set -eu

mc alias set storage http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"

for bucket in lake artifacts langfuse; do
    if [ "${1:-}" != "--check" ]; then
        mc mb --ignore-existing "storage/$bucket"
    fi
    mc stat "storage/$bucket" > /dev/null
done
