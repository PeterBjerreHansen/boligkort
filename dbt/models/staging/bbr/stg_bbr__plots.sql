-- BBR plots (grund): the link from a building to the property it stands on.
select
    id_lokal_id as plot_id,
    kommunekode as municipality_code,
    payload ->> '$.status' as status_code,
    payload ->> '$.bestemtFastEjendom' as property_relation_id,
    _loaded_at as loaded_at
from {{ source('bbr', 'bbr__grund') }}
