{{ config(tags=['national']) }}
-- Reconciliation: current dwelling units in BBR vs Danmarks Statistik's count (BOL101) for the whole
-- country, per main use category. DST builds BOL101 from BBR, so a gap beyond 2% means our status or
-- use filters are wrong. (DST counts once a year; BBR is today's snapshot.)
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
),

matched as (
    select
        bbr.dst_use_code,
        sum(bbr.bbr_dwellings) as bbr_dwellings,
        sum(dst.dst_dwellings) as dst_dwellings
    from bbr
    inner join dst
        on bbr.municipality_code = dst.municipality_code and bbr.dst_use_code = dst.dst_use_code
    where bbr.dst_use_code in ('125', '130', '140', '150')
    group by bbr.dst_use_code
)

select
    dst_use_code,
    bbr_dwellings,
    dst_dwellings,
    round(bbr_dwellings / dst_dwellings - 1, 4) as relative_gap
from matched
where abs(bbr_dwellings / dst_dwellings - 1) > 0.02
