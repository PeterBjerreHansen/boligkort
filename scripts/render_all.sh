#!/bin/bash
# Render all surface variants + building tiles. Run from the boligkort-demo folder.
# Needs build/dk/landuse.pkl from scripts/prep_landuse.py (sharp edges from OSM residential areas).
set -euo pipefail
PY=.venv/bin/python
$PY -I scripts/render_tiles.py build/dk/surface_input.npz site/tiles/price 6 14 all
$PY -I scripts/render_tiles.py build/dk/surface_input.npz site/tiles/price-house 6 14 house
$PY -I scripts/render_tiles.py build/dk/surface_input.npz site/tiles/price-apt 6 14 apt
tippecanoe -e site/tiles/homes -l homes -Z14 -z14 --no-tile-compression --no-tile-size-limit \
  --no-feature-limit --force -q build/dk/homes.geojsonseq
du -sh site/tiles/*
date +%s > site/tiles/version.txt
