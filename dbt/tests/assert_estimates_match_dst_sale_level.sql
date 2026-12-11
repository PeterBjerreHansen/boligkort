{{ config(tags=['national']) }}
-- Level check against actual sales: the average estimated value per province and kind must be
-- within -20% / +25% of DST's average sale price over the last four quarters (eval_dst_sale_prices).
-- Sold homes are not a random sample of all homes, so the band is wide; nationally the gaps are
-- 4-10% for houses and up to 21% for flats. Provinces with under 100 sales are too noisy to judge.
select *
from {{ ref('eval_dst_sale_prices') }}
where
    property_type in ('house', 'flat')
    and dst_sales >= 100
    and (ratio_to_dst < 0.8 or ratio_to_dst > 1.25)
