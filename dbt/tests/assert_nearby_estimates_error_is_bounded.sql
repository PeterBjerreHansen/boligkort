-- The estimate for homes without a valuation must stay within a sane typical error on held-out
-- blocks, for houses, flats and overall (nationally 9-10%; Rødovre sample 11-12%). Returns the
-- failing rows.
select *
from {{ ref('eval_nearby_holdout') }}
where
    province_code = 'all'
    and kind_group in ('all', 'house', 'flat')
    and median_abs_error > {{ var('max_nearby_median_abs_error', 0.13) }}
