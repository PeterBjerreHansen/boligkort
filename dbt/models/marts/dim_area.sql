-- Every DST area used in the project: country, regions and provinces, with the region each province belongs to.
with areas as (
    select distinct
        area_code,
        area_name,
        area_level
    from {{ ref('stg_dst__price_index') }}
    union
    select distinct
        area_code,
        area_name,
        area_level
    from {{ ref('stg_dst__property_sales') }}
)

select
    area_code,
    area_name,
    area_level,
    -- DST's provinces nest in regions; the mapping is fixed by the 2007 municipal reform.
    case
        when area_level = 'region' then area_code
        when area_code in ('01', '02', '03', '04') then '084'  -- Hovedstaden
        when area_code in ('05', '06') then '085'               -- Sjælland
        when area_code in ('07', '08') then '083'               -- Syddanmark
        when area_code in ('09', '10') then '082'               -- Midtjylland
        when area_code = '11' then '081'                        -- Nordjylland
    end as region_code
from areas
