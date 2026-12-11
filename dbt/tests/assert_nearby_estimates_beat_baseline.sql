-- The nearby-valuations estimate must clearly beat the naive baseline (median kr/m² of the kind
-- in the province) on held-out blocks, and stay within a sane typical error, for houses, flats and
-- overall. Returns the failing rows.
select *
from {{ ref('eval_nearby_holdout') }}
where
    province_code = 'all'
    and kind_group in ('all', 'house', 'flat')
    and (
        median_abs_error >= 0.9 * baseline_median_abs_error
        or median_abs_error > {{ var('max_nearby_median_abs_error', 0.15) }}
    )
