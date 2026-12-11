{{ config(severity='warn') }}
-- The same reconciliation per municipality and use category. Warns only: a municipality can move
-- 5-7% within a year (e.g. social housing demolished on Lolland), and small categories swing on a
-- handful of buildings, so categories under 200 dwellings are left out.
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
    and dst.dst_dwellings >= 200
    and abs(bbr.bbr_dwellings / dst.dst_dwellings - 1) > 0.05
