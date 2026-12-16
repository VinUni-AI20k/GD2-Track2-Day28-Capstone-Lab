# Makefile goc (Anh Tu). Chay trong WSL2 / Git Bash / Linux / macOS.
# Muc tieu bat buoc: models, up, test, verify, stop, status.
SHELL := /bin/bash
.DEFAULT_GOAL := help

EMBED_BACKEND ?= $(or $(shell grep -s '^EMBED_BACKEND=' .env | cut -d= -f2),tei)
PROFILES      ?= core data agents observability
# Thu muc du an cho Compose = compose/ (duong dan trong cac file con tinh tu day, vd ../infra/...). Neu chay make trong WSL
# nhung dung docker.exe cua Windows, truyen duong dan Windows:  make up PROJECT_DIR=$(wslpath -m .)/compose
PROJECT_DIR   ?= compose

# Ghep bang -f va TU BO QUA file chua co (Compose 2.40 khong ho tro include required:false). Xem compose.yaml.
# compose.local.yaml (gitignored) la file ghi de rieng cua tung may, vd chi dinh subnet mang.
BASE_FILES    := compose/infra.yaml compose/data.yaml compose/agents.yaml
OPT_FILES     := compose/obs.yaml compose/knowledge.yaml compose.local.yaml
FILES         := -p vin-day28 --project-directory $(PROJECT_DIR) --env-file .env \
                 $(foreach f,$(BASE_FILES) $(OPT_FILES),$(if $(wildcard $(f)),-f $(f)))
dc             = docker compose $(FILES) $(foreach p,$(1),--profile $(p)) --profile embed-$(EMBED_BACKEND)

.PHONY: help init models pull up phase keys verify status stop test logs down reset

help: ## Liet ke muc tieu
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

init: ## Sinh .env (chi dien o trong), .llm.env mau
	@bash scripts/init-env

models: ## Tai mo hinh embedding vao ./models (chi mot lan)
	@bash scripts/download-model.sh

pull: ## Keo truoc image cua cac service Anh Tu
	@bash scripts/pull-images.sh

up: init models ## Dung toan he theo thu tu: core -> khoa LiteLLM -> cac profile con lai. Chay lai khong hong
	@$(MAKE) --no-print-directory phase P="core"
	@bash scripts/litellm-keys.sh
	@rest="$(filter-out core,$(PROFILES))"; [ -z "$$rest" ] || $(MAKE) --no-print-directory phase P="$$rest"

phase: # noi bo: bat mot nhom profile roi cho san sang
	$(call dc,$(P)) up -d --build
	@SERVICES="$$($(call dc,$(P)) config --services)" bash scripts/wait-ready.sh

keys: ## Dang ky virtual key LiteLLM (co ngan sach)
	@bash scripts/litellm-keys.sh

verify: ## Kiem tung chang, ghi evidence/*.txt (verify one: make verify S=cp1-core)
	@bash scripts/verify.sh $(S)

status: ## Trang thai container + RAM
	@$(call dc,$(PROFILES)) ps -a
	@docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' $$(docker ps -q --filter label=com.docker.compose.project=vin-day28) 2>/dev/null || true

stop: ## Dung container (GIU volume)
	$(call dc,$(PROFILES)) stop

down: ## Go container va mang (GIU volume)
	$(call dc,$(PROFILES)) down

reset: ## XOA CA VOLUME (can CONFIRM=yes)
	@[ "$(CONFIRM)" = "yes" ] || { echo "Lenh nay xoa toan bo du lieu. Chay: make reset CONFIRM=yes"; exit 1; }
	$(call dc,$(PROFILES)) down -v

logs: ## Log mot service: make logs S=litellm
	$(call dc,$(PROFILES)) logs -f --tail=100 $(S)

test: ## Bo chap nhan (tests/runner cua Hoang)
	@if [ -f tests/runner/run_all.py ]; then python3 tests/runner/run_all.py; \
	 elif [ -x tests/runner/run.sh ]; then tests/runner/run.sh; \
	 else echo "Chua co tests/runner/"; exit 2; fi
