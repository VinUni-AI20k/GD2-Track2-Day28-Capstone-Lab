PYTHON ?= python
GATEWAY = $(PYTHON) infra/litellm/gateway.py

.PHONY: up gateway-up gateway-init gateway-test gateway-verify gateway-lab gateway-lab-stop gateway-stop gateway-status

up: gateway-up

gateway-up:
	$(GATEWAY) up

gateway-init:
	$(GATEWAY) init

gateway-test:
	$(PYTHON) -m unittest discover -s tests/gateway -v

gateway-verify:
	$(GATEWAY) verify

gateway-lab:
	$(GATEWAY) lab

gateway-lab-stop:
	$(GATEWAY) lab-stop

gateway-stop:
	$(GATEWAY) stop

gateway-status:
	$(GATEWAY) status
