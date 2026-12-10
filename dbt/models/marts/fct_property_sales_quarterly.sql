-- Quarterly sales and average prices per area and property type, ordinary free trade only (DST EJEN77).
with pivoted as (
    select
        area_code,
        property_type,
        quarter_start,
        max(case when key_figure = 'estimated_sales' then value end) as estimated_sales,
        max(case when key_figure = 'sales_in_price_calculation' then value end) as sales_in_price_calculation,
        1000 * max(case when key_figure = 'avg_price_dkk_1000' then value end) as avg_price_dkk,
        max(case when key_figure = 'price_pct_of_taxable_value' then value end) as price_pct_of_taxable_value
    from {{ ref('stg_dst__property_sales') }}
    where transfer_type = 'free_trade'
    group by area_code, property_type, quarter_start
)

select
    area_code,
    property_type,
    quarter_start,
    estimated_sales,
    sales_in_price_calculation,
    -- DST reports 0 kr when nothing was sold, and averages over 1–4 sales are noise (e.g. flats on
    -- Bornholm); treat both as "not available".
    case
        when sales_in_price_calculation >= {{ var('min_sales_for_avg_price', 5) }} and avg_price_dkk > 0
            then avg_price_dkk
    end as avg_price_dkk,
    case
        when sales_in_price_calculation >= {{ var('min_sales_for_avg_price', 5) }}
            then price_pct_of_taxable_value
    end as price_pct_of_taxable_value
from pivoted
