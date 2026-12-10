#!/bin/bash
# Extract residential buildings and address points for all of Denmark from the Geofabrik extract.
# Usage: scripts/dk_extract.sh   (run from the boligkort-demo folder)
set -euo pipefail
D=raw/dk
PBF=$D/denmark-latest.osm.pbf

osmium tags-filter "$PBF" \
  w/building=house,detached,residential,apartments,terrace,semidetached_house,bungalow,villa,farm,yes \
  -o $D/res_buildings.osm.pbf --overwrite
osmium export $D/res_buildings.osm.pbf -f geojsonseq --geometry-types=polygon \
  -o $D/res_buildings.geojsonseq --overwrite

osmium tags-filter "$PBF" n/addr:housenumber -o $D/addresses.osm.pbf --overwrite
osmium export $D/addresses.osm.pbf -f geojsonseq --geometry-types=point \
  -o $D/addresses.geojsonseq --overwrite

wc -l $D/res_buildings.geojsonseq $D/addresses.geojsonseq
