# Observability targets only. The integration owner adds the full lab targets.
PYTHON ?= python
.PHONY: obs-init obs-up obs-up-full obs-status obs-stop obs-validate obs-credentials
obs-init:
	$(PYTHON) scripts/observability.py init
obs-up:
	$(PYTHON) scripts/observability.py up
obs-up-full:
	$(PYTHON) scripts/observability.py up --full
obs-status:
	$(PYTHON) scripts/observability.py status
obs-stop:
	$(PYTHON) scripts/observability.py stop
obs-validate:
	$(PYTHON) scripts/observability.py validate
obs-credentials:
	$(PYTHON) scripts/observability.py credentials
