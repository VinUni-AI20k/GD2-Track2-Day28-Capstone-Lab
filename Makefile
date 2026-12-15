.DEFAULT_GOAL := up

COMPOSE = docker compose --profile core --profile data -f compose.yaml -f compose.postgres.yaml -f compose.storage.yaml -f compose.models.yaml -f compose.cdc.yaml
DATA_SEED ?= 28
DATA_DIR = .work/cp2-data/$(DATA_SEED)

.PHONY: init-env models up up-core up-cp2 verify verify-core verify-embedding verify-cp2 status stop

init-env:
	sh scripts/init-env.sh

models:
	sh infra/models/download.sh

up-core: init-env
	$(COMPOSE) up -d --wait --wait-timeout 180 postgres minio qdrant qdrant-health
	$(COMPOSE) run --rm --no-deps minio-init

up-cp2: up-core
	python3 data/generate.py --seed "$(DATA_SEED)" --output "$(DATA_DIR)"
	$(COMPOSE) exec -T postgres psql -Xq -v ON_ERROR_STOP=1 -U postgres -d capstone < "$(DATA_DIR)/seed.sql"
	$(COMPOSE) up -d --wait --wait-timeout 240 kafka connect
	$(COMPOSE) run --rm --no-deps register-cdc

up: up-cp2 models
	$(COMPOSE) up -d --wait --wait-timeout 900 vllm-embedding litellm

verify:
	python3 scripts/verify-cp1.py

verify-core:
	python3 scripts/verify-cp1.py --core

verify-embedding:
	python3 scripts/verify-cp1.py --skip-chat

verify-cp2:
	python3 scripts/verify-cp2.py --seed "$(DATA_SEED)"

status:
	$(COMPOSE) ps -a

stop:
	$(COMPOSE) stop
