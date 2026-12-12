-- One row per home that exists today, with an estimated value at today's price level.
--   estimate_source = 'own_valuation'     the home's share of its property's latest public
--                                          valuation, rolled forward with DST's price index
--   estimate_source = 'nearby_valuations' no usable valuation of its own (rentals, co-ops,
--                                          social housing, missing data): kr/m² predicted from
--                                          nearby valued buildings of the same kind and the
--                                          home's own facts (int_home_value_predictions)
-- Values are estimates of what the home would sell for as an owner-occupied home. For co-op
-- (andels) flats that is not the regulated price a co-op share sells for.
with predictions as (
    select * from {{ ref('int_home_value_predictions') }}
    where split = 'final'
)

select
    homes.unit_id,
    homes.building_id,
    homes.municipality_code,
    homes.province_code,
    homes.home_kind,
    homes.unit_area_m2,
    homes.rooms,
    homes.year_built,
    homes.utm32_x,
    homes.utm32_y,
    homes.address_access_id,
    homes.bfe_number,
    valuation.valuation_year,
    valuation.home_value_at_valuation_dkk,
    valuation.home_value_today_dkk as valuation_today_dkk,
    predictions.actual_krm2 as own_krm2,
    predictions.predicted_krm2 as nearby_krm2,
    predictions.bandwidth_m as nearby_bandwidth_m,
    case when predictions.actual_krm2 is not null then 'own_valuation' else 'nearby_valuations' end
        as estimate_source,
    coalesce(predictions.actual_krm2, predictions.predicted_krm2) as estimated_krm2,
    case
        when predictions.actual_krm2 is not null then valuation.home_value_today_dkk
        when homes.unit_area_m2 between 15 and 1000 then predictions.predicted_krm2 * homes.unit_area_m2
    end as estimated_value_dkk
from {{ ref('int_home_units') }} as homes
left join {{ ref('int_home_valuation') }} as valuation on homes.unit_id = valuation.unit_id
left join predictions on homes.unit_id = predictions.unit_id
