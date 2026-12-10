# Data pipeline: load raw data -> dbt build (models + tests) -> lint. Run from the project root.
PY := .venv/bin/python
DBT := cd dbt && ../.venv/bin/dbt

.PHONY: setup load build test freshness lint docs all

setup:            ## Create the Python 3.12 environment (needs uv)
	uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt

load:             ## Load Danmarks Statistik tables into raw.*
	$(PY) -I ingest/load_dst.py

build:            ## Build all dbt models and run all tests
	$(DBT) build --profiles-dir .

freshness:        ## Check source freshness
	$(DBT) source freshness --profiles-dir .

lint:             ## Lint dbt SQL with sqlfluff
	.venv/bin/sqlfluff lint dbt/models dbt/tests

docs:             ## Generate and serve dbt docs (lineage graph, column docs)
	$(DBT) docs generate --profiles-dir . && $(DBT) docs serve --profiles-dir . --port 8081

all: load build freshness lint
