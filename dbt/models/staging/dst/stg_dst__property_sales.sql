-- One row per area x property type x transfer type x quarter x key figure, from DST table EJEN77.
with source as (
    select * from {{ source('dst', 'dst__ejen77') }}
    -- Key figure 4 (price per m²/hectare) is only published for farmland; it is '..' for homes.
    where bnoegle <> '4'
),

area_names as (
    select
        value_code as area_code,
        value_text as area_name
    from {{ source('dst', 'dst_dimension_values') }}
    where table_id = 'EJEN77' and column_name = 'omraade'
)

select
    source.omraade as area_code,
    area_names.area_name,
    {{ dst_area_level('source.omraade') }} as area_level,
    {{ dst_property_type('source.ejendomskate') }} as property_type,
    case source.overdrag
        when '1' then 'free_trade'
        when '2' then 'family'
        when '3' then 'other'
    end as transfer_type,
    case source.bnoegle
        when '1' then 'estimated_sales'
        when '2' then 'sales_in_price_calculation'
        when '3' then 'avg_price_dkk_1000'
        when '5' then 'price_pct_of_taxable_value'
    end as key_figure,
    {{ dst_period_start('source.tid') }} as quarter_start,
    source.tid as dst_period,
    {{ dst_number('source.indhold') }} as value,
    source._loaded_at as loaded_at
from source
left join area_names on source.omraade = area_names.area_code
