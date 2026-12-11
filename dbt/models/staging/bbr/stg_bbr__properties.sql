-- BBR's properties (BFE numbers): a whole property, an owner-occupied flat, or a building on leased land.
select
    id_lokal_id as property_relation_id,
    kommunekode as municipality_code,
    payload ->> '$.status' as status_code,
    cast(payload ->> '$.bfeNummer' as bigint) as bfe_number,
    payload ->> '$.ejendomstype' as property_type_code,
    case payload ->> '$.ejendomstype'
        when '1' then 'whole_property'
        when '2' then 'building_on_leased_land'
        when '3' then 'owner_flat'
    end as property_type,
    payload ->> '$.ejendommensEjerforholdskode' as ownership_code,
    cast(payload ->> '$.ejerlejlighedsnummer' as integer) as flat_number,
    snapshot_time,
    _loaded_at as loaded_at
from {{ source('bbr', 'bbr__ejendomsrelation') }}
-- A handful of properties are delivered under two municipalities (moved across a border): keep the
-- version that became valid last.
qualify row_number() over (
    partition by id_lokal_id order by payload ->> '$.virkningFra' desc, kommunekode
) = 1
