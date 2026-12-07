-- Verify all T.League rows in seeds.player_identity_overrides have unique
-- source_player_id, valid target shape (target_ittf_id including 'NONE' or
-- intra-tleague target_source_player_id), no self-loops or chained merges,
-- valid foreign keys, and matching gender between T.League and WTT targets.
with tleague_overrides as (
    select
        nullif(btrim(source_player_id), '') as source_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id,
        nullif(btrim(target_source_system), '') as target_source_system,
        nullif(btrim(target_source_player_id), '') as target_source_id
    from {{ ref('player_identity_overrides') }}
    where source_system = 'tleague'
),

known_raw_ids as (
    select player_id
    from {{ ref('int_tleague_player_id_map') }}
),

known_canonical_ids as (
    select
        canonical_tleague_player_id,
        gender
    from {{ ref('int_tleague_players') }}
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
    from tleague_overrides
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
                and coalesce(o.target_source_system, '') <> 'tleague'
                then 'unexpected_target_source_system'
            when
                o.target_source_id is not null
                and o.source_id = o.target_source_id
                then 'self_loop'
            when
                o.target_source_id is not null
                and ks.player_id is null
                then 'unknown_source_player_id'
            when
                o.target_source_id is not null
                and kt.player_id is null
                then 'unknown_target_player_id'
            when
                o.target_source_id is not null
                and chained.source_id is not null
                then 'chained_intra_tleague_redirect'
            when
                o.target_ittf_id is not null
                and kc.canonical_tleague_player_id is null
                then 'ittf_override_not_on_canonical_tleague_id'
            when
                o.target_ittf_id is not null
                and upper(o.target_ittf_id) <> 'NONE'
                and kw.ittf_id is null
                then 'unknown_target_ittf_id'
            when
                o.target_ittf_id is not null
                and upper(o.target_ittf_id) <> 'NONE'
                and kw.gender is not null
                and kc.gender is not null
                and kw.gender <> kc.gender
                then 'target_ittf_id_gender_mismatch'
        end as violation
    from tleague_overrides as o
    left join known_raw_ids as ks
        on o.source_id = ks.player_id
    left join known_raw_ids as kt
        on o.target_source_id = kt.player_id
    left join tleague_overrides as chained
        on
            o.target_source_id = chained.source_id
            and chained.target_source_id is not null
    left join known_canonical_ids as kc
        on o.source_id = kc.canonical_tleague_player_id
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
