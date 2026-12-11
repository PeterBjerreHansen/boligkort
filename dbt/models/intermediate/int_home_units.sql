-- One row per home that exists today (a current BBR dwelling unit), with its building's facts and
-- the property (BFE number) whose public valuation covers it:
--   owner-occupied flat        -> the flat's own BFE (BBR_EnhedEjendomsrelation)
--   building on leased land    -> the building's own BFE (BBR_BygningEjendomsrelation)
--   anything else              -> the BFE of the plot the building stands on (BBR_Grund)
with current_status as (
    select status_code from {{ ref('bbr_livscyklus') }}
    where is_current
),

units as (
    select
        enheder.unit_id,
        enheder.building_id,
        enheder.municipality_code,
        enheder.use_code as unit_use_code,
        enheder.residential_area_m2 as unit_area_m2,
        enheder.rooms
    from {{ ref('stg_bbr__enheder') }} as enheder
    inner join current_status on enheder.status_code = current_status.status_code
    inner join {{ ref('bbr_anvendelse') }} as anvendelse on enheder.use_code = anvendelse.anvendelse_code
    where anvendelse.is_dwelling
),

buildings as (
    select bygninger.*
    from {{ ref('stg_bbr__bygninger') }} as bygninger
    inner join current_status on bygninger.status_code = current_status.status_code
),

properties as (
    select properties.*
    from {{ ref('stg_bbr__properties') }} as properties
    inner join current_status on properties.status_code = current_status.status_code
),

flat_bfe as (
    select
        links.unit_id,
        properties.bfe_number
    from {{ ref('stg_bbr__unit_property_links') }} as links
    inner join properties on links.property_relation_id = properties.property_relation_id
    where properties.property_type = 'owner_flat'
    qualify row_number() over (partition by links.unit_id order by properties.bfe_number) = 1
),

leased_land_bfe as (
    select
        links.building_id,
        properties.bfe_number
    from {{ ref('stg_bbr__building_property_links') }} as links
    inner join properties on links.property_relation_id = properties.property_relation_id
    qualify row_number() over (partition by links.building_id order by properties.bfe_number) = 1
),

plot_bfe as (
    select
        plots.plot_id,
        properties.bfe_number
    from {{ ref('stg_bbr__plots') }} as plots
    inner join current_status on plots.status_code = current_status.status_code
    inner join properties on plots.property_relation_id = properties.property_relation_id
    qualify row_number() over (partition by plots.plot_id order by properties.bfe_number) = 1
)

select
    units.unit_id,
    units.building_id,
    units.municipality_code,
    provinces.province_code,
    anvendelse.home_kind,
    units.unit_use_code,
    buildings.use_code as building_use_code,
    units.unit_area_m2,
    units.rooms,
    buildings.year_built,
    buildings.utm32_x,
    buildings.utm32_y,
    buildings.address_access_id,
    coalesce(flat_bfe.bfe_number, leased_land_bfe.bfe_number, plot_bfe.bfe_number) as bfe_number,
    case
        when flat_bfe.bfe_number is not null then 'owner_flat'
        when leased_land_bfe.bfe_number is not null then 'building_on_leased_land'
        when plot_bfe.bfe_number is not null then 'plot'
    end as bfe_link
from units
inner join buildings on units.building_id = buildings.building_id
left join {{ ref('bbr_anvendelse') }} as anvendelse on units.unit_use_code = anvendelse.anvendelse_code
left join {{ ref('dk_municipality_province') }} as provinces on units.municipality_code = provinces.municipality_code
left join flat_bfe on units.unit_id = flat_bfe.unit_id
left join leased_land_bfe on units.building_id = leased_land_bfe.building_id
left join plot_bfe on buildings.plot_id = plot_bfe.plot_id
