{{ config(tags=['national']) }}
-- The nearby-valuations estimate must clearly beat the naive baseline (median kr/m² of the kind
-- in the province) on held-out blocks, for houses, flats and overall. Tagged national: on a
-- one-municipality sample the "province" median is a single suburb's, which is no fair baseline.
select *
from {{ ref('eval_nearby_holdout') }}
where
    province_code = 'all'
    and kind_group in ('all', 'house', 'flat')
    and median_abs_error >= 0.9 * baseline_median_abs_error
