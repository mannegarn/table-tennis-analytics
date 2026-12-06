-- Verify all TTBL Damen rows in seeds.player_identity_overrides (intra-source
-- merges, manual ITTF links, and explicit 'NONE' blocks) have unique
-- source_player_id, valid target shape, no self-loops or chained redirects,
-- and valid foreign keys (allowing target_ittf_id = 'NONE' without requiring
-- a row in wtt__dim_players, and rejecting male WTT targets).
with ttbl_damen_overrides as (
    select
        nullif(btrim(source_player_id), '') as source_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id,
        (upper(coalesce(btrim(target_ittf_id), '')) = 'NONE') as is_none_block,
        nullif(btrim(target_source_system), '') as target_source_system,
        nullif(btrim(target_source_player_id), '') as target_source_id
    from {{ ref('player_identity_overrides') }}
    where source_system = 'ttbl_damen'
),

known_person_ids as (
    select distinct person_id
    from {{ ref('stg_ttbl_damen__players') }}
),

known_canonical_ids as (
    select canonical_ttbl_damen_player_id
    from {{ ref('int_ttbl_damen_players') }}
),

known_wtt_ids as (
    select
        ittf_id,
        gender
    from {{ ref('wtt__dim_players') }}
),

duplicate_sources as (
    select
        source_id,
        'duplicate_source_id'::text as violation
    from ttbl_damen_overrides
    group by source_id
    having count(*) > 1
),

invalid_links as (
    select
        o.source_id,
        case
            when o.source_id is null then 'null_source_id'
            when
                (o.target_ittf_id is null and o.target_source_id is null)
                or (o.target_ittf_id is not null and o.target_source_id is not null)
                then 'ambiguous_or_empty_target'
            when
                o.target_source_id is not null
                and coalesce(o.target_source_system, '') <> 'ttbl_damen'
                then 'unexpected_target_source_system'
            when
                o.target_source_id is not null
                and o.source_id = o.target_source_id
                then 'self_loop'
            when
                o.target_source_id is not null
                and ks.person_id is null
                then 'unknown_source_person_id'
            when
                o.target_source_id is not null
                and kt.person_id is null
                then 'unknown_target_person_id'
            when
                o.target_source_id is not null
                and chained.source_id is not null
                then 'chained_intra_ttbl_damen_redirect'
            when
                o.target_ittf_id is not null
                and kc.canonical_ttbl_damen_player_id is null
                then 'ittf_override_not_on_canonical_ttbl_damen_id'
            when
                o.target_ittf_id is not null
                and not o.is_none_block
                and kw.ittf_id is null
                then 'unknown_target_ittf_id'
            when
                o.target_ittf_id is not null
                and not o.is_none_block
                and kw.gender = 'M'
                then 'target_ittf_id_is_male'
        end as violation
    from ttbl_damen_overrides as o
    left join known_person_ids as ks
        on o.source_id = ks.person_id
    left join known_person_ids as kt
        on o.target_source_id = kt.person_id
    left join ttbl_damen_overrides as chained
        on
            o.target_source_id = chained.source_id
            and chained.target_source_id is not null
    left join known_canonical_ids as kc
        on o.source_id = kc.canonical_ttbl_damen_player_id
    left join known_wtt_ids as kw
        on
            o.target_ittf_id = kw.ittf_id
            and not o.is_none_block
)

select
    source_id,
    violation
from duplicate_sources
union all
select
    source_id,
    violation
from invalid_links
where violation is not null
