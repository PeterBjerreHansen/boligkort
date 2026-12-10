-- Number of dwellings per municipality and DST use category (BOL101), latest published year.
with source as (
    select * from {{ source('dst', 'dst__bol101') }}
)

select
    omraade as area_code,
    anvendelse as dst_use_code,
    bebo as occupancy_code,
    cast(tid as integer) as stats_year,
    cast({{ dst_number('indhold') }} as integer) as dwellings,
    _loaded_at as loaded_at
from source
