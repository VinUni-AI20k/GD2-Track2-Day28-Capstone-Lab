.DEFAULT_GOAL := up

COMPOSE = docker compose --profile core -f compose.yaml -f compose.postgres.yaml -f compose.storage.yaml -f compose.models.yaml

.PHONY: init-env models up up-core verify verify-core verify-embedding status stop

init-env:
	sh scripts/init-env.sh

models:
	sh infra/models/download.sh

up-core: init-env
	$(COMPOSE) up -d --wait --wait-timeout 180 postgres minio qdrant qdrant-health
	$(COMPOSE) run --rm --no-deps minio-init

up: up-core models
	$(COMPOSE) up -d --wait --wait-timeout 900 vllm-embedding litellm

verify:
	python3 scripts/verify-cp1.py

verify-core:
	python3 scripts/verify-cp1.py --core

verify-embedding:
	python3 scripts/verify-cp1.py --skip-chat

status:
	$(COMPOSE) ps -a

stop:
	$(COMPOSE) stop
