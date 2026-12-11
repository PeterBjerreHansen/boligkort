#!/bin/bash
# Extract what the map still takes from OpenStreetMap: address labels and land-use areas.
# (Homes, sizes and values come from BBR and the public valuations via the dbt warehouse.)
# Usage: scripts/osm_extract.sh   (from the project root, after downloading the Geofabrik extract)
set -euo pipefail
D=raw/dk
PBF=$D/denmark-latest.osm.pbf

# Address points: OSM's Danish addresses were imported from Danmarks Adresseregister and keep its
# id (osak:identifier), which equals BBR's husnummer -> exact address labels for BBR buildings.
osmium tags-filter "$PBF" n/addr:housenumber -o $D/addresses.osm.pbf --overwrite
osmium export $D/addresses.osm.pbf -f geojsonseq --geometry-types=point -o $D/addresses.geojsonseq --overwrite

# Land use: residential areas give the colour its sharp edges; parks, forest and water stay dark.
osmium tags-filter "$PBF" wr/landuse -o $D/landuse_all.osm.pbf --overwrite
osmium export $D/landuse_all.osm.pbf -f geojsonseq --geometry-types=polygon -o $D/landuse_all.geojsonseq --overwrite

wc -l $D/addresses.geojsonseq $D/landuse_all.geojsonseq
