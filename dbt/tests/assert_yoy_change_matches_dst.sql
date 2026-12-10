-- Our year-on-year change, computed from the index, must match the change DST publishes itself.
-- A mismatch means a gap in the series, a duplicated quarter, or a mis-parsed period.
-- Tolerance 0.15 percentage points: DST rounds the index to one decimal.
select
    area_code,
    property_type,
    quarter_start,
    calc_pct_change_yoy,
    dst_pct_change_yoy
from {{ ref('fct_price_index_quarterly') }}
where
    calc_pct_change_yoy is not null
    and dst_pct_change_yoy is not null
    and abs(calc_pct_change_yoy - dst_pct_change_yoy) > 0.15
