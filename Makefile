PY ?= .venv/bin/python
BIN := .venv/bin

.PHONY: setup data pipeline test lint dashboard docker screenshots audit clean

setup:            ## create virtualenv and install dependencies
	python3 -m venv .venv
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -r requirements-dev.txt -e .

pipeline:         ## download -> ingest -> dbt build -> export -> insights
	$(BIN)/itsi run

test:             ## unit, integration, dbt and reconciliation tests
	$(BIN)/pytest

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

dashboard:
	$(BIN)/streamlit run dashboard/app.py

docker:
	docker compose up --build

screenshots:      ## requires a running dashboard on :8501 and `playwright install chromium`
	$(PY) scripts/capture_screenshots.py

audit:  # same as CI; see docs/security-exceptions.md for the one documented exception
	$(BIN)/python scripts/check_security_exceptions.py
	$(BIN)/pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940

clean:
	rm -rf data/warehouse data/exports dbt/target .pytest_cache
