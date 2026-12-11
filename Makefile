# Pipeline: load raw data -> dbt build (models + tests + evaluations) -> lint -> map tiles.
# Run from the project root. Datafordeler targets need DATAFORDELER_API_KEY in .env.
PY := .venv/bin/python
DBT := cd dbt && ../.venv/bin/dbt
WORKERS ?= 4

.PHONY: help setup load load-bbr load-national load-valuations build freshness lint docs osm map serve deploy ci all

help:             ## List the commands
	@grep -E '^[a-z-]+: +##' $(MAKEFILE_LIST) | sed -E 's/: +## /\t/' | expand -t 18

setup:            ## Create the Python 3.12 environment (needs uv)
	uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt

load:             ## Load Danmarks Statistik tables into raw.*
	$(PY) -I ingest/load_dst.py

load-bbr:         ## BBR buildings and units for one municipality (KOMMUNE=0751 by default)
	$(PY) -I ingest/load_bbr.py --kommune $(or $(KOMMUNE),0751)

load-national:    ## BBR + property links for all 98 municipalities, WORKERS at a time (resumable; ~2-3 h)
	$(PY) -I ingest/load_bbr_all.py --job bbr --workers $(WORKERS)
	$(PY) -I ingest/load_bbr_all.py --job links --workers $(WORKERS)

load-valuations:  ## All public owner-home valuations since 2020 (~20 min)
	$(PY) -I ingest/load_vur.py valuations

build:            ## Build all dbt models and run all tests (incl. the held-out accuracy tests)
	$(DBT) build --profiles-dir .

freshness:        ## Check source freshness
	$(DBT) source freshness --profiles-dir .

lint:             ## Lint dbt SQL with sqlfluff
	.venv/bin/sqlfluff lint dbt/models dbt/tests

docs:             ## Generate and serve dbt docs (lineage graph, column docs)
	$(DBT) docs generate --profiles-dir . && $(DBT) docs serve --profiles-dir . --port 8081

osm:              ## Address labels and land use from OpenStreetMap (needs raw/dk/denmark-latest.osm.pbf)
	scripts/osm_extract.sh
	$(PY) -I scripts/prep_landuse.py raw/dk/landuse_all.geojsonseq build/map

map:              ## Export the marts, render all map tiles and pack them into PMTiles (~30-45 min)
	$(PY) -I scripts/export_map_data.py
	scripts/render_all.sh

serve:            ## Serve the map on http://localhost:8765
	python3 -I scripts/serve.py 8765 site

deploy:           ## Archives to Cloudflare R2, page as a static Worker (needs TILE_URL; see README "Hosting")
	scripts/deploy.sh

ci:               ## What CI runs: lint, DST + the committed sample, dbt build without national-only tests
	mkdir -p warehouse
	$(MAKE) lint
	$(PY) -I ingest/load_dst.py
	$(PY) -I ingest/sample.py load
	$(DBT) build --profiles-dir . --exclude tag:national

all: load build freshness lint
