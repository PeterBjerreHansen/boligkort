-- Buildings on leased land, linked to the building's own property (BFE).
select
    id_lokal_id as link_id,
    kommunekode as municipality_code,
    payload ->> '$.status' as status_code,
    payload ->> '$.bygning' as building_id,
    payload ->> '$.bygningPaaFremmedGrund' as property_relation_id,
    _loaded_at as loaded_at
from {{ source('bbr', 'bbr__bygning_ejendomsrelation') }}
