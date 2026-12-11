-- Units that are owner-occupied flats, linked to the flat's own property (BFE).
select
    id_lokal_id as link_id,
    kommunekode as municipality_code,
    payload ->> '$.status' as status_code,
    payload ->> '$.enhed' as unit_id,
    payload ->> '$.ejerlejlighed' as property_relation_id,
    _loaded_at as loaded_at
from {{ source('bbr', 'bbr__enhed_ejendomsrelation') }}
