-- How well the nearby-valuations method predicts homes it has not seen: valued homes in held-out
-- 2 km blocks, predicted only from buildings outside those blocks (see int_home_value_predictions).
-- Compared with the nearby-valuations step alone (before the home's own facts are added) and with a
-- baseline that knows only the home's kind and province.
with holdout as (
    select
        predictions.*,
        homes.province_code,
        case
            when homes.home_kind in ('apartment', 'dorm', 'institution') then 'flat'
            when homes.home_kind = 'cottage' then 'cottage'
            else 'house'
        end as kind_group,
        abs(predictions.predicted_krm2 / predictions.actual_krm2 - 1) as abs_error,
        abs(predictions.nearby_only_krm2 / predictions.actual_krm2 - 1) as nearby_only_abs_error,
        abs(predictions.baseline_krm2 / predictions.actual_krm2 - 1) as baseline_abs_error,
        ln(predictions.predicted_krm2 / predictions.actual_krm2) as log_error
    from {{ ref('int_home_value_predictions') }} as predictions
    inner join {{ ref('int_home_units') }} as homes on predictions.unit_id = homes.unit_id
    where predictions.split = 'holdout'
)

select
    coalesce(province_code, 'all') as province_code,
    coalesce(kind_group, 'all') as kind_group,
    count(*) as homes,
    median(abs_error) as median_abs_error,
    quantile_cont(abs_error, 0.8) as p80_abs_error,
    avg(case when abs_error <= 0.2 then 1.0 else 0.0 end) as share_within_20pct,
    exp(median(log_error)) - 1 as median_bias,
    median(nearby_only_abs_error) as nearby_only_median_abs_error,
    median(baseline_abs_error) as baseline_median_abs_error,
    avg(case when baseline_abs_error <= 0.2 then 1.0 else 0.0 end) as baseline_share_within_20pct
from holdout
group by grouping sets ((), (kind_group), (province_code, kind_group))
