{#- BBR uses negative numbers as placeholders in historical records; treat them as missing. -#}
{% macro bbr_nonnegative(expression) -%}
    case when cast({{ expression }} as integer) >= 0 then cast({{ expression }} as integer) end
{%- endmacro %}
