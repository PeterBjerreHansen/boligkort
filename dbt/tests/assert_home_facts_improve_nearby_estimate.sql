-- Adding the home's own facts (the boosted step) must not make the estimate worse than the
-- nearby-valuations step alone, for houses, flats or overall. Returns the failing rows.
select *
from {{ ref('eval_nearby_holdout') }}
where
    province_code = 'all'
    and kind_group in ('all', 'house', 'flat')
    and median_abs_error > nearby_only_median_abs_error
