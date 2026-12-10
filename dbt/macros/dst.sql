{#- Helpers for Danmarks Statistik (StatBank) data. -#}

{#- DST period codes -> first day of the period: '2025K3' (quarter) -> 2025-07-01, '2025M02' (month) -> 2025-02-01. -#}
{% macro dst_period_start(column) -%}
    case
        when {{ column }} like '____K_'
            then make_date(cast(left({{ column }}, 4) as integer), (cast(right({{ column }}, 1) as integer) - 1) * 3 + 1, 1)
        when {{ column }} like '____M__'
            then make_date(cast(left({{ column }}, 4) as integer), cast(right({{ column }}, 2) as integer), 1)
    end
{%- endmacro %}

{#- DST delivers values as text and uses '..' (and sometimes '-') for "not available". -#}
{% macro dst_number(column) -%}
    case when trim({{ column }}) in ('..', '-', '') then null else cast({{ column }} as double) end
{%- endmacro %}

{#- DST property category code -> the project's property_type. -#}
{% macro dst_property_type(column) -%}
    case {{ column }}
        when '0111' then 'house'
        when '2103' then 'flat'
        when '0801' then 'cottage'
    end
{%- endmacro %}

{#- Geographic level of a DST area code: 000 = whole country, 081-085 = regions, 01-11 = provinces. -#}
{% macro dst_area_level(column) -%}
    case
        when {{ column }} = '000' then 'country'
        when {{ column }} like '08_' then 'region'
        when regexp_full_match({{ column }}, '[0-9]{2}') then 'province'
    end
{%- endmacro %}
