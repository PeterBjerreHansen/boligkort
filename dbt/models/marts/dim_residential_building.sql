-- Buildings that exist today and contain homes: the real replacement for the map's OSM-based guess.
-- A building counts as residential if BBR has at least one current dwelling unit in it, or (for
-- buildings without registered units) if the building's own use code is a dwelling use.
with buildings as (
    select bygninger.*
    from {{ ref('stg_bbr__bygninger') }} as bygninger
    inner join {{ ref('bbr_livscyklus') }} as livscyklus
        on bygninger.status_code = livscyklus.status_code
    where livscyklus.is_current
),

dwelling_units as (
    select
        enheder.building_id,
        count(*) as dwelling_units,
        sum(enheder.residential_area_m2) as unit_residential_area_m2
    from {{ ref('stg_bbr__enheder') }} as enheder
    inner join {{ ref('bbr_livscyklus') }} as livscyklus
        on enheder.status_code = livscyklus.status_code
    inner join {{ ref('bbr_anvendelse') }} as anvendelse
        on enheder.use_code = anvendelse.anvendelse_code
    where livscyklus.is_current and anvendelse.is_dwelling
    group by enheder.building_id
)

select
    buildings.building_id,
    buildings.municipality_code,
    buildings.use_code,
    anvendelse.anvendelse_name_da as use_name,
    anvendelse.home_kind,
    coalesce(dwelling_units.dwelling_units, 0) as dwelling_units,
    buildings.year_built,
    buildings.floors,
    coalesce(buildings.residential_area_m2, dwelling_units.unit_residential_area_m2) as residential_area_m2,
    buildings.utm32_x,
    buildings.utm32_y,
    buildings.address_access_id,
    buildings.snapshot_time
from buildings
left join dwelling_units on buildings.building_id = dwelling_units.building_id
left join {{ ref('bbr_anvendelse') }} as anvendelse on buildings.use_code = anvendelse.anvendelse_code
where
    dwelling_units.dwelling_units > 0
    or (dwelling_units.building_id is null and anvendelse.is_dwelling)
