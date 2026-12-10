# Price map Denmark (demo)

A zoomable map of Danish housing prices. Zoomed out you see a smooth price surface (kr/m²) painted
only where people live; zoomed in you see individual buildings and can open their sales history.

> **Status: demo.** Buildings, addresses, price *trends* and regional price *levels* are real public
> data. **Individual sales and prices are simulated** until real sales data (Datafordeleren) is plugged in.

## What is real and what is simulated

| Part | Source | Real? |
|---|---|---|
| Residential buildings (≈525k tagged as homes) | OpenStreetMap (Geofabrik Denmark extract) | Real |
| + untyped buildings with an address at them (≈1.17M) | OSM `building=yes` + address within 12 m, 50–3000 m² footprint; <350 m² = house, else apartments | **Inferred** |
| Addresses (≈2.6M) — labels + "where homes are" mask | OpenStreetMap (imported from DAR) | Real |
| Price trend over time, per province and house/flat | Danmarks Statistik **EJ56** (price index, quarterly) | Real |
| Price level per region (relative) | Danmarks Statistik **EJ131** (avg. sale price, last 12 months) | Real |
| National level for houses (18,600 kr/m², Q1 2026) | Finans Danmark via Bolius | Real (one anchor) |
| Apartment level in Byen København (62,000 kr/m²) | Assumption | Approximate |
| Local variation (cities, coasts, neighbourhoods) | Hand-made smooth price field | **Simulated** |
| Individual sales, sizes, dates | Random draws around the level above | **Simulated** |

## How it works

```
Geofabrik .osm.pbf ──osmium──▶ residential buildings + addresses (GeoJSON)
DST API (EJ56, EJ131) ───────▶ calibration.json (price index, regional levels)
                                   │
                    scripts/build_dk.py  (place buildings, calibrate, simulate sales)
                                   │
              ┌────────────────────┴────────────────────┐
   surface_input.npz                               homes.geojsonseq
              │                                         │
 scripts/render_tiles.py                           tippecanoe
 (multi-scale smoothing + home mask)          (vector tiles, zoom 14)
              │                                         │
   site/tiles/price*/{z}/{x}/{y}.webp         site/tiles/homes/{z}/{x}/{y}.pbf
              └──────────────── site/index.html (MapLibre) ┘
```

**Smoothing.** Each pixel's price is a kernel-weighted average of nearby sales. It starts from a wide
average (several km) and refines towards finer scales only where enough sales support the detail
(confidence = n / (n + 6)). This gives a continuous surface without holes or blobs.

**Where colour goes.** Only inside OSM `landuse=residential`/`farmyard` areas (86 % of homes), plus
spots outside them where homes were actually sold (e.g. city centres mapped as retail). Never on parks,
forest, fields or water. Edges are sharp and anti-aliased (polygons drawn at 2× and downsampled).

**Look** (inspired by Housemetric's UK map). Dark basemap, nearly opaque colour, a stepped 15-colour
scale instead of a gradient, and from zoom 12 each pixel takes the value of the nearest home, so the
map reads as small flat patches rather than a blur. Roads from the basemap cut through the patches.

**Calibration.** Regional factors are blended spatially (σ ≈ 15 km) so region borders don't create
visible steps. Resulting average house levels: Hovedstaden ≈ 37k, Midtjylland ≈ 17k, Sjælland ≈ 16k,
Syddanmark ≈ 13k, Nordjylland ≈ 12k kr/m² (national 18.6k) — close to Finans Danmark's published figures.

**2026 price level.** Sales from 2021–26 are converted to 2026 prices with DST's index for their
province before smoothing, so the map shows "today's level" rather than a mix of old and new prices.

**Accuracy check** (`scripts/evaluate.py`). Hide 10 % of sales, estimate them from the rest with the
same smoothing: median error 6–10 % (Copenhagen highest), close to the ~5–6 % per-sale noise built into
the simulation. Smoothing parameters barely matter at this level; the 2026 adjustment mattered more.

## Data pipeline (dbt)

Real data flows through a small warehouse (DuckDB locally; built to move to Snowflake):

```
ingest/load_dst.py  ──►  raw.*  ──►  dbt staging (views)  ──►  dbt marts (tables)
 Danmarks Statistik       as delivered     typed, decoded           fct_price_index_quarterly
 EJ56, EJEN77, BOL101     + _loaded_at     stg_dst__*, stg_bbr__*   fct_property_sales_quarterly, dim_area
ingest/load_bbr.py                                                  dim_residential_building
 BBR via Datafordeleren (GraphQL BBR/v2, API key in .env), per municipality
```

BBR is checked against Danmarks Statistik: a test compares current dwelling units per municipality
and use with DST's dwelling count (BOL101) and fails beyond 5%. For Aarhus the gaps are 0.0–1.1%.

87 dbt checks: grain, keys, accepted codes, relationships, value ranges, source freshness, recency of
each time series, and a check that the year-on-year change computed from DST's index matches the
change DST publishes. Rules for models and tests: [CONVENTIONS.md](CONVENTIONS.md).

```bash
make setup   # once: Python 3.12 env with dbt-duckdb + sqlfluff (needs uv)
make load-bbr  # BBR for Aarhus (KOMMUNE=0101 for Copenhagen); needs the Datafordeler key
make all     # load DST -> dbt build (models + tests) -> source freshness -> sqlfluff lint
make docs    # dbt docs with lineage graph on http://localhost:8081
```

Findings from real data so far: DST stopped updating EJ131 after 2025M09 (replaced by EJEN77);
EJEN77's price per m² is only published for farmland; its "price in % of taxable value" looks like
it is delivered in tenths of a percent despite metadata saying 0 decimals (kept as-is, test warns).

## Run it (map)

```bash
# one-time
brew install osmium-tool tippecanoe
make setup   # Python 3.12 env (needs uv)
curl -L -o raw/dk/denmark-latest.osm.pbf https://download.geofabrik.de/europe/denmark-latest.osm.pbf

# pipeline (≈20–30 min on a laptop)
scripts/dk_extract.sh
osmium tags-filter raw/dk/denmark-latest.osm.pbf wr/landuse -o raw/dk/landuse_all.osm.pbf --overwrite
osmium export raw/dk/landuse_all.osm.pbf -f geojsonseq --geometry-types=polygon -o raw/dk/landuse_all.geojsonseq --overwrite
.venv/bin/python -I scripts/prep_landuse.py raw/dk/landuse_all.geojsonseq build/dk
# optional: real homes from BBR for the municipalities loaded with `make load-bbr` (see dbt pipeline)
.venv/bin/python -I scripts/export_bbr_homes.py warehouse/boligkort.duckdb build/dk/bbr_homes.csv
.venv/bin/python -I scripts/build_dk.py raw/dk build/dk
scripts/render_all.sh

# quick preview of one area (re-renders in place)
BBOX=10.05,56.08,10.32,56.25 .venv/bin/python -I scripts/render_tiles.py build/dk/surface_input.npz site/tiles/price 11 14 all

# view
python3 -I scripts/serve.py 8765 site      # then open http://localhost:8765
```

`site/copenhagen.html` is the earlier Copenhagen-only version, which computes everything live in the
browser (with a sales-period slider).

## Known limitations

- **Simulated prices.** Don't read anything into a specific street or building.
- **OSM coverage / inferred homes.** Most Danish buildings are only tagged `building=yes`; homes are
  inferred from address + footprint, so some shops/offices may appear as homes and some homes are
  missed. BBR's residential units would fix this.
- **Residential areas come from OSM land use**, which is incomplete in places; BBR's residential units
  would be exact. Untagged buildings in industrial areas, and large ones on farms, are not counted as homes.
- **Fixed period (2021–2026)** in the Denmark version: the surface is pre-rendered. Live filtering for
  the whole country needs a tile server or pre-rendering more variants.

## Next steps towards the real thing

1. Create a (free) Datafordeleren user → pull **real sales** (EJF handelsoplysninger), **BBR** (m²,
   year built, residential units) and **DAR** addresses.
2. Move the pipeline into **dbt + Snowflake**: staging (raw sales/BBR), intermediate (clean sales:
   drop family transfers / non-market sales, join m²), marts (sales per building, H3/grid aggregates),
   with tests (unique sale ids, price > 0, m² plausible, sale date within building lifetime).
3. Replace the simulated price field with the real sales; keep the same smoothing and tiles.
4. GDPR before going public: privacy notice, objection handling, respect protected addresses
   (see the discussion in the project notes).
