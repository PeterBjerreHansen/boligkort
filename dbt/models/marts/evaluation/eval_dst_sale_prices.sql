-- Independent check against Danmarks Statistik: the average estimated value of owner homes per
-- province and kind vs DST's average price of homes actually sold in the last four quarters
-- (EJEN77, free-market sales only). The two need not match exactly - the homes that sell in a
-- year are not a random sample of all homes - but large gaps would point to a level error.
with estimates as (
    select
        province_code,
        case
            when home_kind in ('apartment', 'dorm', 'institution') then 'flat'
            when home_kind = 'cottage' then 'cottage'
            else 'house'
        end as property_type,
        count(*) as homes,
        avg(estimated_value_dkk) as avg_estimated_value_dkk,
        median(estimated_value_dkk) as median_estimated_value_dkk
    from {{ ref('fct_home_value') }}
    where estimate_source = 'own_valuation'
    group by all
),

latest_sales_quarter as (
    select max(quarter_start) as latest_quarter from {{ ref('fct_property_sales_quarterly') }}
),

sales as (
    select
        quarterly.area_code as province_code,
        quarterly.property_type,
        sum(quarterly.avg_price_dkk * quarterly.estimated_sales) / sum(quarterly.estimated_sales)
            as dst_avg_sale_price_dkk,
        sum(quarterly.estimated_sales) as dst_sales,
        min(quarterly.quarter_start) as from_quarter,
        max(quarterly.quarter_start) as to_quarter
    from {{ ref('fct_property_sales_quarterly') }} as quarterly
    cross join latest_sales_quarter
    where
        quarterly.avg_price_dkk is not null
        and quarterly.quarter_start > latest_sales_quarter.latest_quarter - interval 1 year
    group by quarterly.area_code, quarterly.property_type
)

select
    estimates.province_code,
    estimates.property_type,
    estimates.homes,
    estimates.avg_estimated_value_dkk,
    estimates.median_estimated_value_dkk,
    sales.dst_avg_sale_price_dkk,
    sales.dst_sales,
    sales.from_quarter,
    sales.to_quarter,
    estimates.avg_estimated_value_dkk / sales.dst_avg_sale_price_dkk as ratio_to_dst
from estimates
inner join sales
    on estimates.province_code = sales.province_code and estimates.property_type = sales.property_type
