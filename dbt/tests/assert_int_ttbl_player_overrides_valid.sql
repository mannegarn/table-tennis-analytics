-- Verify all TTBL rows in seeds.player_identity_overrides (intra-TTBL merges,
-- TTBL->ITTF links, and explicit 'NONE' blocks) have unique source_player_id,
-- valid target shape (exactly one of target_ittf_id or target_source_player_id),
-- no self-loops or chained intra-TTBL redirects, valid foreign keys, and no
-- female WTT targets.
with ttbl_overrides as (
    select
        nullif(btrim(source_player_id), '') as source_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id,
        nullif(btrim(target_source_system), '') as target_source_system,
        nullif(btrim(target_source_player_id), '') as target_source_id
    from {{ ref('player_identity_overrides') }}
    where source_system = 'ttbl'
),

known_perm_ids as (
    select distinct permanent_player_id
    from {{ ref('stg_ttbl__players') }}
),

known_canonical_ids as (
    select canonical_ttbl_player_id
    from {{ ref('int_ttbl_players') }}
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
    from ttbl_overrides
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
                and coalesce(o.target_source_system, '') <> 'ttbl'
                then 'unexpected_target_source_system'
            when
                o.target_source_id is not null
                and o.source_id = o.target_source_id
                then 'self_loop'
            when
                o.target_source_id is not null
                and ks.permanent_player_id is null
                then 'unknown_source_permanent_id'
            when
                o.target_source_id is not null
                and kt.permanent_player_id is null
                then 'unknown_target_permanent_id'
            when
                o.target_source_id is not null
                and chained.source_id is not null
                then 'chained_intra_ttbl_redirect'
            when
                o.target_ittf_id is not null
                and kc.canonical_ttbl_player_id is null
                then 'ittf_override_not_on_canonical_ttbl_id'
            when
                o.target_ittf_id is not null
                and upper(o.target_ittf_id) <> 'NONE'
                and kw.ittf_id is null
                then 'unknown_target_ittf_id'
            when
                o.target_ittf_id is not null
                and upper(o.target_ittf_id) <> 'NONE'
                and kw.gender = 'F'
                then 'target_ittf_id_is_female'
        end as violation
    from ttbl_overrides as o
    left join known_perm_ids as ks
        on o.source_id = ks.permanent_player_id
    left join known_perm_ids as kt
        on o.target_source_id = kt.permanent_player_id
    left join ttbl_overrides as chained
        on
            o.target_source_id = chained.source_id
            and chained.target_source_id is not null
    left join known_canonical_ids as kc
        on o.source_id = kc.canonical_ttbl_player_id
    left join known_wtt_ids as kw
        on o.target_ittf_id = kw.ittf_id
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
