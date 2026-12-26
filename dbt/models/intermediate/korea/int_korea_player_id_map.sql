{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every known Korean singles player_id (ksoc:<id_no>,
-- kttp:<wr_id>, or kttp_card:<gender>:<name_ko>:<team_norm>) to one
-- canonical_korea_player_id and deterministic korea_player_sk. Never
-- auto-merges by name alone; intra-source merges come strictly from
-- staging_corrections.player_identity_overrides.
with known_players as (
    select player_id
    from {{ ref('stg_korea__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_korea__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_korea__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and not is_cross_gender
        and not is_self_match
        and home_player_1_id is not null
        and away_player_1_id is not null
),

korea_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'korea'
        and target_source_system = 'korea'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
),

resolved as (
    select
        kp.player_id,
        coalesce(m.target_player_id, kp.player_id) as canonical_korea_player_id,
        (m.target_player_id is not null) as is_merged_player_id,
        case
            when m.target_player_id is not null then 'manual_override'::text
            else 'direct'::text
        end as resolution_method
    from known_players as kp
    left join korea_merges as m
        on kp.player_id = m.source_player_id
)

select
    player_id,
    canonical_korea_player_id,
    {{ source_player_sk("'korea'", 'canonical_korea_player_id') }}
        as korea_player_sk,
    is_merged_player_id,
    resolution_method
from resolved
