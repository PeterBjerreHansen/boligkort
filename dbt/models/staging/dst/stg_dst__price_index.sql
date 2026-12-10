-- One row per area x property type x quarter x measure, from DST table EJ56.
with source as (
    select * from {{ source('dst', 'dst__ej56') }}
),

area_names as (
    select
        value_code as area_code,
        value_text as area_name
    from {{ source('dst', 'dst_dimension_values') }}
    where table_id = 'EJ56' and column_name = 'omraade'
)

select
    source.omraade as area_code,
    area_names.area_name,
    {{ dst_area_level('source.omraade') }} as area_level,
    {{ dst_property_type('source.ejendomskate') }} as property_type,
    case source.tal
        when '100' then 'index'
        when '210' then 'pct_change_qoq'
        when '310' then 'pct_change_yoy'
    end as measure,
    {{ dst_period_start('source.tid') }} as quarter_start,
    source.tid as dst_period,
    {{ dst_number('source.indhold') }} as value,
    source._loaded_at as loaded_at
from source
left join area_names on source.omraade = area_names.area_code
