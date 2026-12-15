PYTHON := $(shell command -v python3.11 || command -v python3)
export PYTHONDONTWRITEBYTECODE := 1
.PHONY: up models init data status stop verify verify-cp1 verify-cp2 verify-cp3 verify-cp4 test-data test
up: init models data
	$(PYTHON) scripts/lab.py up
models:
	$(PYTHON) scripts/models.py
init:
	$(PYTHON) scripts/init_env.py
data:
	$(PYTHON) scripts/generate.py
status:
	docker compose ps -a
stop:
	docker compose stop
verify verify-cp1 verify-cp2:
	$(PYTHON) scripts/lab.py $@
verify-cp3:
	$(PYTHON) scripts/check_data.py --run
	$(PYTHON) scripts/check_data_handoff.py
test-data:
	$(PYTHON) scripts/check_data_units.py
verify-cp4:
	$(PYTHON) scripts/check_tools.py
test:
	$(PYTHON) -m unittest discover -s tests -v
	$(MAKE) verify
