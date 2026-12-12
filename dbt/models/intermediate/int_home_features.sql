-- Facts about each home that help predict its kr/m² beyond its location, for the estimate model
-- (int_home_value_predictions). One row per home in int_home_units.
--   Building facts from BBR: size, floors, renovation, heating, how many homes share the building.
--   Old-system land value per m² of plot: the frozen pre-2020 valuation system valued the land of
--   nearly every property, rentals and co-ops included, which the new system has not. Its level is
--   out of date, so it is used only as a relative signal of how good a site is, never as a value.
with current_status as (
    select status_code from {{ ref('bbr_livscyklus') }}
    where is_current
),

current_buildings as (
    select bygninger.*
    from {{ ref('stg_bbr__bygninger') }} as bygninger
    inner join current_status on bygninger.status_code = current_status.status_code
),

current_units as (
    select enheder.*
    from {{ ref('stg_bbr__enheder') }} as enheder
    inner join current_status on enheder.status_code = current_status.status_code
),

homes_per_building as (
    select
        building_id,
        count(*) as homes_in_building
    from {{ ref('int_home_units') }}
    group by building_id
),

old_land_values as (
    select
        links.bfe_number,
        valuations.land_value_dkk,
        valuations.valued_area_m2
    from {{ ref('stg_vur__bfe_valuation_links') }} as links
    inner join {{ ref('stg_vur__valuations') }} as valuations
        on links.valuation_id = valuations.valuation_id
    where
        not valuations.is_owner_home_valuation
        and valuations.valuation_year = 2020
        and valuations.land_value_dkk > 0
        and valuations.valued_area_m2 > 0
    qualify row_number() over (
        partition by links.bfe_number
        order by valuations.changed_on desc, valuations.valuation_id desc
    ) = 1
)

select
    homes.unit_id,
    units.dwelling_type_code,
    buildings.year_rebuilt,
    buildings.total_area_m2 as building_area_m2,
    buildings.residential_area_m2 as building_residential_area_m2,
    buildings.footprint_m2 as building_footprint_m2,
    buildings.floors,
    buildings.heating_installation_code,
    buildings.heating_fuel_code,
    homes_per_building.homes_in_building,
    old_land_values.land_value_dkk / old_land_values.valued_area_m2 as old_land_value_dkk_per_m2
from {{ ref('int_home_units') }} as homes
left join current_units as units on homes.unit_id = units.unit_id
left join current_buildings as buildings on homes.building_id = buildings.building_id
left join homes_per_building on homes.building_id = homes_per_building.building_id
left join old_land_values on homes.bfe_number = old_land_values.bfe_number
