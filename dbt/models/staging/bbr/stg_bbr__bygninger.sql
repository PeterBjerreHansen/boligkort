-- One row per BBR building (all uses and statuses), fields picked and typed from the raw JSON.
-- Historical records (status 9 ended, 10 deleted, 11 error ...) use placeholder values: negative
-- areas, year 0 and coordinate (0, 0). They are turned into nulls here.
with source as (
    select * from {{ source('bbr', 'bbr__bygning') }}
)

select
    id_lokal_id as building_id,
    kommunekode as municipality_code,
    payload ->> '$.status' as status_code,
    payload ->> '$.byg021BygningensAnvendelse' as use_code,
    nullif(cast(payload ->> '$.byg026Opfoerelsesaar' as integer), 0) as year_built,
    nullif(cast(payload ->> '$.byg027OmTilbygningsaar' as integer), 0) as year_rebuilt,
    {{ bbr_nonnegative("payload ->> '$.byg038SamletBygningsareal'") }} as total_area_m2,
    {{ bbr_nonnegative("payload ->> '$.byg039BygningensSamledeBoligAreal'") }} as residential_area_m2,
    {{ bbr_nonnegative("payload ->> '$.byg041BebyggetAreal'") }} as footprint_m2,
    cast(payload ->> '$.byg054AntalEtager' as integer) as floors,
    cast(payload ->> '$.byg024AntalLejlighederMedKoekken' as integer) as flats_with_kitchen,
    payload ->> '$.byg056Varmeinstallation' as heating_installation_code,
    payload ->> '$.byg057Opvarmningsmiddel' as heating_fuel_code,
    -- 'POINT (573022.05 6222219.1)' in EPSG:25832 (UTM zone 32N, metres)
    nullif(cast(regexp_extract(payload ->> '$.byg404Koordinat.wkt', 'POINT \(([0-9.]+) ', 1) as double), 0) as utm32_x,
    nullif(cast(regexp_extract(payload ->> '$.byg404Koordinat.wkt', 'POINT \([0-9.]+ ([0-9.]+)\)', 1) as double), 0)
        as utm32_y,
    payload ->> '$.husnummer' as address_access_id,
    payload ->> '$.grund' as plot_id,
    cast(payload ->> '$.virkningFra' as timestamptz) as valid_from,
    snapshot_time,
    _loaded_at as loaded_at
from source
