-- DST publishes the price index about 5 months after a quarter ends, so the newest quarter's
-- start date is normally 8–11 months back. Older than 12 months means DST has stopped publishing
-- a series (as happened to EJ131) or the load picked up a stale table.
select
    area_code,
    property_type,
    max(quarter_start) as latest_quarter
from {{ ref('fct_price_index_quarterly') }}
where price_index is not null
group by area_code, property_type
having max(quarter_start) < current_date - interval 12 month
