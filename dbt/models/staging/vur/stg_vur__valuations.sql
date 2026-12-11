-- Public property valuations, one row per property x valuation year x revision.
-- Since 2020 the new valuation system values owner homes ("ejerboliger") in even years at their
-- estimated market value on 1 January; the old system's frozen values were still issued for 2020
-- and are kept here but flagged, as they are not comparable.
select
    cast(id as bigint) as valuation_id,
    cast(payload ->> '$.fkVurderingsejendomID' as bigint) as valuation_property_id,
    cast(payload ->> '$.aar' as integer) as valuation_year,
    cast(payload ->> '$.aendringDato' as date) as changed_on,
    nullif(payload ->> '$.aendringKode', '') as change_code,
    cast(payload ->> '$.ejendomvaerdiBeloeb' as bigint) as property_value_dkk,
    cast(payload ->> '$.grundvaerdiBeloeb' as bigint) as land_value_dkk,
    payload ->> '$.benyttelseKode' as use_code,
    cast(payload ->> '$.vurderetAreal' as bigint) as valued_area_m2,
    cast(payload ->> '$.antalMedvurderedeLejligheder' as integer) as flats_included,
    cast(payload ->> '$.juridiskKategoriKode' as integer) as legal_category_code,
    nullif(regexp_replace(trim(payload ->> '$.juridiskKategoriTekst'), '\s+', ' ', 'g'), '') as legal_category,
    coalesce(regexp_replace(trim(payload ->> '$.juridiskKategoriTekst'), '\s+', ' ', 'g'), '')
    like 'Ejerbolig%' as is_owner_home_valuation,
    _loaded_at as loaded_at
from {{ source('vur', 'vur__ejendomsvurdering') }}
