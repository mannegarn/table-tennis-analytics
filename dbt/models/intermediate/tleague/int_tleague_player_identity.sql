{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Cross-source identity reconciliation mapping every compiled intra-T.League
-- player (1 row per canonical_tleague_player_id) to marts_wtt.dim_players
-- (ittf_id + canonical player_sk) using the AGENTS.md / docs/database-design.md
-- matching hierarchy:
--   1. manual_override       (seeds.player_identity_overrides target_ittf_id <> 'NONE')
--   2. manual_block          (seeds.player_identity_overrides target_ittf_id = 'NONE')
--   3. exact_name_country_dob (unique same-gender match on folded tokens + DOB + IOC)
--   4. source_only           (deterministic source_player_sk('tleague', canonical_id))
with tleague_players as (
    select
        p.canonical_tleague_player_id,
        p.tleague_player_sk,
        p.full_name,
        p.name_ja,
        p.name_en,
        p.gender,
        p.dob,
        p.country_code,
        case
            when p.name_en is not null
                then {{ normalize_player_name_tokens('p.name_en') }}
        end as sorted_tokens
    from {{ ref('int_tleague_players') }} as p
),

manual_ittf_overrides as (
    select
        nullif(btrim(source_player_id), '') as canonical_tleague_player_id,
        nullif(btrim(target_ittf_id), '') as target_ittf_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'tleague'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_ittf_id), '') is not null
        and upper(btrim(target_ittf_id)) <> 'NONE'
),

manual_blocks as (
    select distinct nullif(btrim(source_player_id), '') as canonical_tleague_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'tleague'
        and nullif(btrim(source_player_id), '') is not null
        and upper(coalesce(btrim(target_ittf_id), '')) = 'NONE'
),

wtt_players as (
    select
        w.ittf_id,
        w.player_name,
        w.gender,
        w.dob,
        w.country_code,
        w.organization_code,
        {{ normalize_player_name_tokens('w.player_name') }} as sorted_tokens_name,
        case
            when
                nullif(
                    btrim(
                        coalesce(w.player_given_name, '')
                        || ' '
                        || coalesce(w.player_family_name, '')
                    ),
                    ''
                ) is not null
                then
                    {{ normalize_player_name_tokens(
                        "coalesce(w.player_given_name, '') || ' ' || coalesce(w.player_family_name, '')"
                    ) }}
        end as sorted_tokens_gf
    from {{ ref('wtt__dim_players') }} as w
    where w.gender in ('M', 'F')
),

exact_auto_matches as (
    select
        t.canonical_tleague_player_id,
        min(w.ittf_id) as ittf_id
    from tleague_players as t
    inner join wtt_players as w
        on
            t.gender = w.gender
            and t.dob is not null
            and t.dob = w.dob
            and t.country_code in (w.country_code, w.organization_code)
            and t.sorted_tokens is not null
            and (
                t.sorted_tokens = w.sorted_tokens_name
                or t.sorted_tokens = w.sorted_tokens_gf
            )
    group by t.canonical_tleague_player_id
    having count(distinct w.ittf_id) = 1
),

resolved as (
    select
        t.canonical_tleague_player_id,
        t.tleague_player_sk as source_player_sk,
        t.full_name as tleague_full_name,
        t.name_ja as tleague_name_ja,
        t.name_en as tleague_name_en,
        t.gender as tleague_gender,
        t.dob as tleague_dob,
        t.country_code as tleague_country_code,
        case
            when mo.target_ittf_id is not null then mo.target_ittf_id
            when mb.canonical_tleague_player_id is not null then null::text
            else ea.ittf_id
        end as ittf_id,
        case
            when mo.target_ittf_id is not null then 'manual_override'
            when mb.canonical_tleague_player_id is not null then 'manual_block'
            when ea.ittf_id is not null then 'exact_name_country_dob'
            else 'source_only'
        end as match_method
    from tleague_players as t
    left join manual_ittf_overrides as mo
        on t.canonical_tleague_player_id = mo.canonical_tleague_player_id
    left join manual_blocks as mb
        on t.canonical_tleague_player_id = mb.canonical_tleague_player_id
    left join exact_auto_matches as ea
        on t.canonical_tleague_player_id = ea.canonical_tleague_player_id
)

select
    r.canonical_tleague_player_id,
    r.source_player_sk,
    {{ player_sk('r.ittf_id', "'tleague'", 'r.canonical_tleague_player_id') }}
        as player_sk,
    r.ittf_id,
    r.match_method,
    (r.ittf_id is not null) as is_wtt_matched,
    r.tleague_full_name,
    r.tleague_name_ja,
    r.tleague_name_en,
    r.tleague_gender,
    r.tleague_dob,
    r.tleague_country_code,
    w.player_name as wtt_player_name,
    w.dob as wtt_dob,
    w.country_code as wtt_country_code,
    w.organization_code as wtt_organization_code
from resolved as r
left join {{ ref('wtt__dim_players') }} as w
    on r.ittf_id = w.ittf_id
