-- Public owner-home valuations per property (BFE) and valuation year, for the map's history panel.
select
    bfe_number,
    valuation_year,
    property_value_dkk,
    land_value_dkk,
    is_latest
from {{ ref('int_bfe_valuations') }}
