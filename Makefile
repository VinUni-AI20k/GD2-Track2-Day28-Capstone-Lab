.DEFAULT_GOAL := up

COMPOSE = docker compose --profile core --profile data -f compose.yaml -f compose.postgres.yaml -f compose.storage.yaml -f compose.models.yaml -f compose.cdc.yaml -f compose.cp4.yaml
DATA_SEED ?= 28
DATA_DIR = .work/cp2-data/$(DATA_SEED)

.PHONY: init-env models up up-core up-cp2 up-cp4 verify verify-core verify-embedding verify-cp2 verify-cp4 test-cp4 status stop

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

up-cp4: up
	python3 scripts/init-cp4-keys.py
	$(COMPOSE) --profile cp4 up -d --build --force-recreate --wait --wait-timeout 300 litellm mcp-data mcp-knowledge mcp-actions research-agent agent-api

verify:
	python3 scripts/verify-cp1.py

verify-core:
	python3 scripts/verify-cp1.py --core

verify-embedding:
	python3 scripts/verify-cp1.py --skip-chat

verify-cp2:
	python3 scripts/verify-cp2.py --seed "$(DATA_SEED)"

verify-cp4:
	python3 scripts/verify-cp4.py

test-cp4:
	$(COMPOSE) --profile cp4 run --build --rm --no-deps mcp-data python -m unittest -v test_auth

status:
	$(COMPOSE) --profile cp4 ps -a

stop:
	$(COMPOSE) stop
	$(COMPOSE) --profile cp4 stop
