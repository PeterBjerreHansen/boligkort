-- Tests the step that brings a valuation up to today's prices. For properties valued in two
-- valuation years, roll the earlier valuation forward with DST's price index (1 January to
-- 1 January) and compare with the later valuation, which the roll-forward never saw:
--   2020 -> 2022   prices rose ~18% (a real test of the index)
--   2022 -> 2024   prices were roughly flat (shows the floor: valuations differ even then)
with kind_per_bfe as (
    select
        bfe_number,
        any_value(province_code) as province_code,
        case
            when bool_or(bfe_link = 'owner_flat') then 'flat'
            when bool_and(home_kind = 'cottage') then 'cottage'
            else 'house'
        end as index_property_type
    from {{ ref('int_home_units') }}
    where bfe_number is not null
    group by bfe_number
),

year_pairs as (
    select * from (values (2020, 2022), (2022, 2024)) as pairs (from_year, to_year)
),

pairs as (
    select
        year_pairs.from_year || '-' || year_pairs.to_year as valuation_period,
        kind_per_bfe.province_code,
        kind_per_bfe.index_property_type,
        earlier.property_value_dkk as earlier_value,
        later.property_value_dkk as later_value,
        earlier.property_value_dkk * index_to.price_index / index_from.price_index as rolled_forward
    from year_pairs
    inner join {{ ref('int_bfe_valuations') }} as earlier on year_pairs.from_year = earlier.valuation_year
    inner join {{ ref('int_bfe_valuations') }} as later
        on earlier.bfe_number = later.bfe_number and year_pairs.to_year = later.valuation_year
    inner join kind_per_bfe on earlier.bfe_number = kind_per_bfe.bfe_number
    inner join {{ ref('fct_price_index_quarterly') }} as index_from
        on
            kind_per_bfe.province_code = index_from.area_code
            and kind_per_bfe.index_property_type = index_from.property_type
            and index_from.quarter_start = make_date(year_pairs.from_year, 1, 1)
    inner join {{ ref('fct_price_index_quarterly') }} as index_to
        on
            kind_per_bfe.province_code = index_to.area_code
            and kind_per_bfe.index_property_type = index_to.property_type
            and index_to.quarter_start = make_date(year_pairs.to_year, 1, 1)
)

select
    valuation_period,
    coalesce(province_code, 'all') as province_code,
    coalesce(index_property_type, 'all') as property_type,
    count(*) as properties,
    median(abs(rolled_forward / later_value - 1)) as median_abs_error,
    quantile_cont(abs(rolled_forward / later_value - 1), 0.8) as p80_abs_error,
    exp(median(ln(rolled_forward / later_value))) - 1 as median_bias,
    -- For comparison: assuming prices did not change at all.
    median(abs(earlier_value / later_value - 1)) as unchanged_median_abs_error
from pairs
group by grouping sets (
    (valuation_period),
    (valuation_period, index_property_type),
    (valuation_period, province_code, index_property_type)
)
