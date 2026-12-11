#!/bin/bash
# Render the price surface (all homes, houses, flats) and the building tiles from build/map,
# then pack them into PMTiles archives.
# Inputs: scripts/export_map_data.py (from the dbt marts) and build/map/landuse.pkl (prep_landuse.py).
# Run from the project root. ~30-45 min for all of Denmark.
set -euo pipefail
PY=.venv/bin/python
IN=build/map/surface_input.npz
$PY -I scripts/render_tiles.py $IN site/tiles/price 6 14 all
$PY -I scripts/render_tiles.py $IN site/tiles/price-house 6 14 house
$PY -I scripts/render_tiles.py $IN site/tiles/price-apt 6 14 apt
tippecanoe -e site/tiles/homes -l homes -Z14 -z14 --no-tile-compression --no-tile-size-limit \
  --no-feature-limit --force -q build/map/homes.geojsonseq
date +%s > site/tiles/version.txt
# One archive per layer for hosting (site/pmtiles/, what the page reads).
$PY -I scripts/pack_tiles.py site/tiles site/pmtiles
