-- Rolling 2020 valuations forward to 2022 with DST's price index must land close to the actual
-- 2022 valuations, and well closer than assuming no price change (at most 60% of its error).
-- Not 50%: in West and South Jutland the valuations rose less than DST's sale-price index, so
-- there the index overshoots (bias about +8%), which the national figure for houses includes.
select *
from {{ ref('eval_index_rollforward') }}
where
    valuation_period = '2020-2022'
    and province_code = 'all'
    and property_type in ('all', 'house', 'flat')
    and (
        median_abs_error > {{ var('max_rollforward_median_abs_error', 0.08) }}
        or median_abs_error >= 0.6 * unchanged_median_abs_error
    )
