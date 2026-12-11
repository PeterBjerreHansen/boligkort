-- New-system owner-home valuations per property (BFE), one row per BFE x valuation year
-- (the latest revision of each year). Old-system and business-property valuations are left out:
-- the old ones are frozen values, not market estimates.
with per_year as (
    select
        links.bfe_number,
        valuations.valuation_year,
        valuations.valuation_id,
        valuations.property_value_dkk,
        valuations.land_value_dkk,
        valuations.use_code,
        valuations.valued_area_m2,
        valuations.changed_on
    from {{ ref('stg_vur__bfe_valuation_links') }} as links
    inner join {{ ref('stg_vur__valuations') }} as valuations on links.valuation_id = valuations.valuation_id
    where valuations.is_owner_home_valuation and valuations.property_value_dkk > 0
    qualify row_number() over (
        partition by links.bfe_number, valuations.valuation_year
        order by valuations.changed_on desc, valuations.valuation_id desc
    ) = 1
)

select
    *,
    valuation_year = max(valuation_year) over (partition by bfe_number) as is_latest
from per_year
