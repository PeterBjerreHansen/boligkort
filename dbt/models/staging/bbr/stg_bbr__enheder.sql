-- One row per BBR unit (a home, shop, office ...), fields picked and typed from the raw JSON.
-- Negative areas (placeholders in historical records) become nulls.
with source as (
    select * from {{ source('bbr', 'bbr__enhed') }}
)

select
    id_lokal_id as unit_id,
    payload ->> '$.bygning' as building_id,
    kommunekode as municipality_code,
    payload ->> '$.status' as status_code,
    payload ->> '$.enh020EnhedensAnvendelse' as use_code,
    payload ->> '$.enh023Boligtype' as dwelling_type_code,
    {{ bbr_nonnegative("payload ->> '$.enh026EnhedensSamledeAreal'") }} as total_area_m2,
    {{ bbr_nonnegative("payload ->> '$.enh027ArealTilBeboelse'") }} as residential_area_m2,
    cast(payload ->> '$.enh031AntalVaerelser' as integer) as rooms,
    payload ->> '$.enh045Udlejningsforhold' as rental_status_code,
    payload ->> '$.adresseIdentificerer' as address_id,
    snapshot_time,
    _loaded_at as loaded_at
from source
