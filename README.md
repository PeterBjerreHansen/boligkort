# Boligkort: estimated home values across Denmark

[![ci](https://github.com/PeterBjerreHansen/boligkort/actions/workflows/ci.yml/badge.svg)](https://github.com/PeterBjerreHansen/boligkort/actions/workflows/ci.yml)

**[Open the live map →](https://boligkort.boligkort.workers.dev)**

A zoomable map of what Danish homes are worth today, built only from open public data. Zoomed out
you see kr per m² wherever people live; zoomed in, every residential building, with its estimated
value, where the estimate comes from, and its public valuation history.

Under the map is a small data warehouse: loaders for three public sources, a dbt project that
links them (staging → intermediate → marts), and evaluations that test the estimates on data the
method has not seen. dbt tests fail the build if the estimates get worse.

## Where the numbers come from

| Step | Source | What it gives |
|---|---|---|
| Every home that exists today | **BBR** (building register) via Datafordeleren | Location, size, year built, kind of home, number of homes per building |
| Its public valuation | **VUR** (Vurderingsstyrelsen's property valuations) via Datafordeleren | The tax authority's estimate of market value on 1 January 2020, 2022 or 2024, for owner-occupied homes |
| Brought up to today's prices | **Danmarks Statistik** EJ56 (price index per province and type, quarterly) | Valuation × index now ÷ index on the valuation date |
| Homes without a valuation | Nearby valued buildings | Rentals, co-ops and social housing: kr/m² from the nearest valued buildings of the same kind |
| Address labels, land use | OpenStreetMap | Street names on the map; sharp edges at residential areas |

Individual sale prices are not open data in Denmark (the trade records in the owner register need
special approval), so the estimate rests on the public valuations rather than on sales.

## How accurate it is

Every part of the estimate is tested on data it never saw. The evaluations are dbt models
(`dbt/models/marts/evaluation/`), each with a test that fails the build below a threshold. National
figures, 3.27 million homes:

**Bringing a valuation up to today's prices.** Roll each 2020 valuation forward to 2022 with DST's
index and compare with the actual 2022 valuation (1.24 million properties):

| | Typical error | Assuming no price change |
|---|---|---|
| Houses | 6.9% | 13.4% |
| Flats | 6.1% | 19.2% |
| Holiday homes | 9.3% | 27.6% |

**Estimating homes without a valuation** (47% of homes: rentals, co-ops, social housing). Hide one
in five 2 km squares, estimate the valued homes in them only from homes outside, and compare
(358,000 homes):

| | Typical error | Within ±20% | Baseline (median of the kind in the province) |
|---|---|---|---|
| Houses | 12.9% | 68% | 34.0% |
| Flats | 13.4% | 67% | 18.3% |
| Holiday homes | 21.8% | 47% | 31.3% |

**Against actual sales.** Individual sale prices are not open data, but DST publishes average sale
prices per province. The average estimate across all homes in each of the 11 provinces, against the
average price of homes sold in the last four quarters: houses −10% to +9%, flats −11% to +21%.

*Typical error* is the median absolute difference. The map's "How the estimates are made" box shows
the same figures, read from the evaluation models at export time.

**What the estimate is not.** Not a sale price: the valuations are themselves model estimates, and
how close they are to actual sale prices cannot be tested with open data. For co-op flats the
estimate is the value as an owner-occupied flat, not the regulated price of the co-op share.

## Pipeline

```
Datafordeleren (GraphQL, API key in .env)        Danmarks Statistik API
  ingest/load_bbr.py      buildings, units          ingest/load_dst.py   EJ56, EJEN77, BOL101
  ingest/load_vur.py      property links,
                          valuation cross-refs,
                          valuations since 2020
  ingest/load_bbr_all.py  runs the per-municipality loads in parallel, resumable
        │                                              │
        └──────────────► raw.*  (as delivered, JSON payload + _loaded_at)
                              │
                   dbt staging      typed, decoded, placeholders → null           (views)
                              │
                   dbt intermediate int_home_units        home → property (BFE)
                                    int_bfe_valuations    latest owner-home valuation per BFE
                                    int_home_valuation    home's share, rolled to today's prices
                                    int_home_value_predictions   k-nearest-neighbours (Python model)
                              │
                   dbt marts        fct_home_value, fct_property_valuations,
                                    fct_price_index_quarterly, dim_residential_building, ...
                   dbt evaluation   eval_nearby_holdout, eval_index_rollforward, eval_dst_sale_prices
                              │
   scripts/export_map_data.py  ──►  build/map/{homes.geojsonseq, surface_input.npz}, site/data/accuracy.json
   scripts/render_tiles.py     ──►  site/tiles/price*/   (pre-rendered colour, WebP)
   tippecanoe                  ──►  site/tiles/homes/    (building dots, vector tiles)
   scripts/pack_tiles.py       ──►  site/pmtiles/*.pmtiles  (one archive per layer, 240 MB)
   site/index.html             MapLibre, no build step
```

**Linking homes to valuations.** A valuation belongs to a property (BFE number), not a building.
BBR links an owner-occupied flat to its own BFE, a building on leased land to its own BFE, and every
other building to the BFE of the plot it stands on. A property with several homes has one valuation,
split by residential area.

**Estimating homes without a valuation.** A Gaussian-weighted average of log kr/m² over the 64
nearest valued *buildings* of the same kind, with a bandwidth that adapts to density. Houses first get
a size and age adjustment (bigger houses cost less per m²). Where no valued building of the same kind
is near, the estimate falls back to all kinds, shifted by the province's typical gap between kinds.

**Checks along the way.** BBR's home counts are reconciled with DST's dwelling statistics (fails
beyond 2% nationally per kind of home, warns beyond 5% per municipality); average estimates must be
within −20% / +25% of DST's average sale prices per province; BBR placeholder values (negative
areas, year 0, coordinate 0,0) are cleaned in staging; every model has grain, key, range and
relationship tests. Rules for models and
tests: [CONVENTIONS.md](CONVENTIONS.md).

**CI** (GitHub Actions, `make ci`): on every push and pull request, and weekly, lint the SQL, load
Danmarks Statistik live, load a committed one-municipality sample of the Datafordeler tables
(`ci/sample/`, Rødovre, 7 MB, made with `ingest/sample.py export`), and run `dbt build`. CI needs
no API key. Tests that compare against country- or province-wide figures are tagged `national`
and only run on the full load.

**The map.** The colour is pre-rendered: each pixel is a multi-scale kernel average of the estimates
of nearby homes, painted only inside residential areas and around homes (never on parks, fields or
water), with sharp edges. From zoom 14.5 each building is a dot; dots with a gold ring are estimated
from neighbours rather than their own valuation.

## Run it

```bash
make setup               # Python 3.12 environment (needs uv)
brew install osmium-tool tippecanoe
# API key: create a user and an IT system on Datafordeler Administration, then
echo "DATAFORDELER_API_KEY=..." > .env     # git-ignored; personal keys expire after 14 days

make load                # Danmarks Statistik
make load-national       # BBR + property links for all municipalities (~2-3 h, resumable)
make load-valuations     # all valuations since 2020 (~20 min)
make build               # dbt: 156 models and tests, incl. evaluations (~3 min)
make lint

curl -L -o raw/dk/denmark-latest.osm.pbf https://download.geofabrik.de/europe/denmark-latest.osm.pbf
make osm                 # address labels + land use
make map                 # export + render tiles + pack archives (~30-45 min)
make serve               # http://localhost:8765
```

To try the dbt project without an API key, `make ci` builds everything on the committed Rødovre
sample. One full municipality with a key: `make load-bbr KOMMUNE=0751`, then
`.venv/bin/python -I ingest/load_vur.py links --kommune 0751` and `make load-valuations`.

## Hosting

The page is static: `index.html`, a JSON file with the accuracy figures, and four PMTiles archives.
The map reads single tiles from the archives with HTTP range requests, so no tile server is
needed. Archives go to Cloudflare R2 (free tier: 10 GB, no egress fees); the page is served as a
static Cloudflare Worker (`wrangler.jsonc`). Both are free at this size.

One-time setup (needs Node; R2 enabled in the Cloudflare dashboard):

```bash
npx wrangler login
npx wrangler r2 bucket create boligkort-tiles
npx wrangler r2 bucket dev-url enable boligkort-tiles          # prints the public URL
npx wrangler r2 bucket cors set boligkort-tiles --file deploy/r2-cors.json
```

Then, after each `make map`:

```bash
TILE_URL=https://pub-xxxx.r2.dev make deploy
```

## Findings from the data

- **BBR v2, not v1.** Datafordeleren's own guide still documents BBR/v1, which returns 404.
- **The valuation register can't be filtered by municipality** and its `in` filter takes 100 values,
  so valuations are scanned nationally. Rows come back ordered by id, and new-system valuations sit
  above id 10¹⁴, which allows a parallel scan of 5.6 million rows in about 20 minutes.
- **2024 valuations are almost the 2022 ones** (median +0.3%), while prices fell 1.5% in between,
  which is why the index test uses 2020 → 2022.
- **DST stopped updating EJ131** after September 2025 (replaced by EJEN77), and EJEN77's price per m²
  is only published for farmland.
- **Historical BBR records carry placeholders** (negative areas, build year 1 or 12, coordinate 0,0).
- **The service drops connections under load** (incomplete reads), so the client retries them.

## Data and privacy (GDPR)

- **Only public data.** Building facts come from BBR, valuations from Vurderingsstyrelsen (which
  publishes them per address on vurderingsportalen.dk), price levels from Danmarks Statistik.
- **No people.** No owner names, CPR numbers or owner register data, and no individual sale prices.
  The map shows buildings and values, not who lives there.
- **Still personal data in the GDPR sense.** A value tied to the address of a single-family home can
  identify its owner. So the map shows no more per address than the authority already publishes,
  plus a clearly labelled estimate; it is a demonstration, not a service.
- **No tracking.** The site sets no cookies and loads no analytics. Its only requests are to the
  map basemap (OpenFreeMap), the MapLibre/PMTiles libraries (unpkg) and the tile archives (Cloudflare R2).
- **Removal on request.** If an owner asks, their building can be dropped from the export and the
  tiles re-rendered (a manual step today).

## Limitations

- Public valuations lag: the latest is from 1 January 2024 at best, 2020 for many flats. The index
  adjustment is tested, but local price changes since then (a new metro line, say) are not captured.
- The price index is per province, so it can't see local differences within one: in West and South
  Jutland the 2022 valuations rose about 8% less than the index (the test's bias by province shows it).
- Holiday homes are the weakest (22% typical error from neighbours): they have few valued neighbours.
- In central Copenhagen, flats estimated from neighbours barely beat the baseline (12.0% vs 12.2%):
  prices vary within a few streets more than a 2 km held-out square lets the method see.
- Personal Datafordeler keys expire after 14 days, so reloads need a fresh key.
