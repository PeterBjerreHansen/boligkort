-- Quarterly price index per area and property type, plus the index rebased to the latest quarter.
-- index_to_latest = 1.0 in the newest quarter; multiply an old price by 1 / index_to_latest to
-- express it in today's price level (this is what the map uses to adjust 2021–26 sales).
with pivoted as (
    select
        area_code,
        property_type,
        quarter_start,
        max(case when measure = 'index' then value end) as price_index,
        max(case when measure = 'pct_change_qoq' then value end) as dst_pct_change_qoq,
        max(case when measure = 'pct_change_yoy' then value end) as dst_pct_change_yoy
    from {{ ref('stg_dst__price_index') }}
    group by area_code, property_type, quarter_start
),

latest as (
    select
        area_code,
        property_type,
        arg_max(price_index, quarter_start) as latest_index,
        max(quarter_start) as latest_quarter
    from pivoted
    where price_index is not null
    group by area_code, property_type
)

select
    pivoted.area_code,
    pivoted.property_type,
    pivoted.quarter_start,
    pivoted.price_index,
    pivoted.dst_pct_change_qoq,
    pivoted.dst_pct_change_yoy,
    100 * (pivoted.price_index / lag(pivoted.price_index, 4) over area_type - 1) as calc_pct_change_yoy,
    pivoted.price_index / latest.latest_index as index_to_latest,
    latest.latest_quarter
from pivoted
inner join latest
    on pivoted.area_code = latest.area_code and pivoted.property_type = latest.property_type
window area_type as (partition by pivoted.area_code, pivoted.property_type order by pivoted.quarter_start)
