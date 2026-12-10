-- Same freshness rule for the sales figures (EJEN77): DST's newest published quarter should be at
-- most ~12 months back. Uses the sales count, which DST always publishes, not the average price
-- (which we null out for thin series such as flats on Bornholm).
select
    area_code,
    property_type,
    max(quarter_start) as latest_quarter
from {{ ref('fct_property_sales_quarterly') }}
where estimated_sales is not null
group by area_code, property_type
having max(quarter_start) < current_date - interval 12 month
