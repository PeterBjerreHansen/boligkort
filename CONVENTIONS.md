# Data conventions

How data moves through this project and the rules every model follows. The goal: any new source
or model looks the same no matter who (or what) writes it.

## Layers

| Layer | Where | What it holds | Materialisation |
|---|---|---|---|
| raw | `raw.*` (DuckDB / Snowflake schema) | Data exactly as delivered by the source, all text, plus `_loaded_at`. Written only by `ingest/` loaders. | tables (full refresh) |
| staging | `dbt/models/staging/<source>/` | One model per source table: rename, cast, decode codes, nothing else. No joins between sources. | views |
| marts | `dbt/models/marts/` | Business-ready facts (`fct_`) and dimensions (`dim_`) the map and analyses read. | tables |

## Naming

- Raw tables: `raw.<source>__<table>` (double underscore), e.g. `raw.dst__ej56`.
- Staging: `stg_<source>__<entity>.sql`, e.g. `stg_dst__price_index`.
- Marts: `fct_<event>_<grain>` (e.g. `fct_price_index_quarterly`) and `dim_<entity>`.
- Columns: `snake_case`, English. Codes end in `_code`, labels in `_name`, dates of a period's first day
  in `_start` (`quarter_start`), amounts carry the unit (`avg_price_dkk`, `pct_change_yoy`).
- Source-system field names (Danish) only appear in raw and in the first CTE of a staging model.

## SQL style

Enforced by `sqlfluff` (config in `.sqlfluff`, run `make lint`): lowercase keywords, 4-space indents,
explicit aliases, one select target per line, CTEs instead of subqueries. Staging models start with a
`source` CTE (`select * from {{ source(...) }}`) and end with one final select that renames and casts.

## Tests (minimum per model)

- Every model declares its **grain** with `unique_combination_of_columns`.
- Every key is `not_null`; every coded column has `accepted_values`; every foreign key has `relationships`.
- Every amount or index has a `value_between` range check (catches unit slips, e.g. thousands vs kr).
- Every source has **freshness** rules, and every time series a test that its newest period is recent.
- Where the source publishes a derived figure, a test recomputes it (`assert_yoy_change_matches_dst`).
- A test that is known to fail for a documented reason runs with `severity: warn`, never deleted.

## Source-specific rules

- **Danmarks Statistik**: load with `valuePresentation = Code`; labels come from `raw.dst_dimension_values`.
  `..` and `-` mean "not available" → `null` (macro `dst_number`). Period codes `2025K3` / `2025M02`
  become dates with `dst_period_start`. Adding a table = one line in `ingest/load_dst.py:TABLES`.
- Thin series: averages based on fewer than `min_sales_for_avg_price` (5) sales are set to `null`.

## Secrets

API keys live in `.env` (git-ignored), are read by loaders at runtime, and are never printed or logged.
