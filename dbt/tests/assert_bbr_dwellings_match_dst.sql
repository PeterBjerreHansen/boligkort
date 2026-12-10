-- Reconciliation: current dwelling units in BBR vs Danmarks Statistik's count (BOL101), per loaded
-- municipality and main use category. DST builds BOL101 from BBR, so large gaps mean our status or
-- use filters are wrong. Tolerance 5% (DST counts once a year; BBR is today's snapshot).
with bbr as (
    select
        enheder.municipality_code,
        anvendelse.dst_anvendelse_code as dst_use_code,
        count(*) as bbr_dwellings
    from {{ ref('stg_bbr__enheder') }} as enheder
    inner join {{ ref('bbr_livscyklus') }} as livscyklus on enheder.status_code = livscyklus.status_code
    inner join {{ ref('bbr_anvendelse') }} as anvendelse on enheder.use_code = anvendelse.anvendelse_code
    where livscyklus.is_current
    group by all
),

dst as (
    select
        lpad(area_code, 4, '0') as municipality_code,
        dst_use_code,
        sum(dwellings) as dst_dwellings
    from {{ ref('stg_dst__dwellings') }}
    group by all
)

select
    bbr.municipality_code,
    bbr.dst_use_code,
    bbr.bbr_dwellings,
    dst.dst_dwellings,
    round(bbr.bbr_dwellings / dst.dst_dwellings - 1, 3) as relative_gap
from bbr
inner join dst
    on bbr.municipality_code = dst.municipality_code and bbr.dst_use_code = dst.dst_use_code
where
    bbr.dst_use_code in ('125', '130', '140', '150')
    and abs(bbr.bbr_dwellings / dst.dst_dwellings - 1) > 0.05
