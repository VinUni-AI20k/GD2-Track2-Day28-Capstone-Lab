#!/usr/bin/env bash
set +x
set -euo pipefail
# Passwords are hex by the repository's init-env convention, hence URL-safe.
# mc reads credentials from env, never argv or an on-disk alias configuration.
export MC_HOST_day28="http://${MINIO_ROOT_USER}:${MINIO_ROOT_PASSWORD}@minio:9000"
for bucket in lake artifacts langfuse; do
    mc mb --ignore-existing "day28/$bucket" >/dev/null 2>&1
    mc anonymous set none "day28/$bucket" >/dev/null 2>&1
done
printf 'MinIO: lake, artifacts, langfuse ready (private)\n'
