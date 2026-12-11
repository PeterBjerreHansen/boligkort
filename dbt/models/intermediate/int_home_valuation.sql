-- Each home's share of its property's latest owner-home valuation, rolled forward to today's
-- price level with DST's price index (EJ56) for its province and property type.
--
-- Valuations are the estimated market value on 1 January of the valuation year. A property with
-- several homes (e.g. a two-family house) has one valuation; it is split by residential area.
-- Homes without an owner-home valuation (rentals, co-ops, social housing) get none here and are
-- estimated from nearby valuations in fct_home_value.
with homes as (
    select
        *,
        case
            when home_kind in ('apartment', 'dorm', 'institution') then 'flat'
            when home_kind = 'cottage' then 'cottage'
            else 'house'
        end as index_property_type
    from {{ ref('int_home_units') }}
),

latest as (
    select * from {{ ref('int_bfe_valuations') }}
    where is_latest
),

homes_per_bfe as (
    select
        bfe_number,
        count(*) as homes_on_bfe,
        sum(unit_area_m2) as area_on_bfe_m2,
        count(unit_area_m2) as homes_with_area
    from homes
    where bfe_number is not null
    group by bfe_number
)

select
    homes.unit_id,
    homes.bfe_number,
    latest.valuation_year,
    latest.property_value_dkk,
    homes_per_bfe.homes_on_bfe,
    case
        when homes_per_bfe.homes_on_bfe = 1 then 1.0
        when homes_per_bfe.homes_with_area = homes_per_bfe.homes_on_bfe and homes_per_bfe.area_on_bfe_m2 > 0
            then homes.unit_area_m2 / homes_per_bfe.area_on_bfe_m2
        else 1.0 / homes_per_bfe.homes_on_bfe
    end as value_share,
    latest.property_value_dkk * value_share as home_value_at_valuation_dkk,
    -- DST publishes no flat index for Bornholm and no cottage index for Copenhagen: those fall back
    -- to the province's house index.
    coalesce(price_index.index_to_latest, house_index.index_to_latest) as index_at_valuation_to_latest,
    coalesce(price_index.property_type, house_index.property_type) as index_property_type_used,
    coalesce(price_index.latest_quarter, house_index.latest_quarter) as index_latest_quarter,
    home_value_at_valuation_dkk / index_at_valuation_to_latest as home_value_today_dkk
from homes
inner join latest on homes.bfe_number = latest.bfe_number
inner join homes_per_bfe on homes.bfe_number = homes_per_bfe.bfe_number
left join {{ ref('fct_price_index_quarterly') }} as price_index
    on
        homes.province_code = price_index.area_code
        and homes.index_property_type = price_index.property_type
        and price_index.quarter_start = make_date(latest.valuation_year, 1, 1)
left join {{ ref('fct_price_index_quarterly') }} as house_index
    on
        homes.province_code = house_index.area_code
        and house_index.property_type = 'house'
        and house_index.quarter_start = make_date(latest.valuation_year, 1, 1)
