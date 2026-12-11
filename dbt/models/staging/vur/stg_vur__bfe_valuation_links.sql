-- BFE number <-> valuation id. Tagged with the municipality it was loaded for.
select
    cast(payload ->> '$.BFEnummer' as bigint) as bfe_number,
    cast(payload ->> '$.fkEjendomsvurderingID' as bigint) as valuation_id,
    kommunekode as municipality_code,
    _loaded_at as loaded_at
from {{ source('vur', 'vur__bfe_krydsreference') }}
