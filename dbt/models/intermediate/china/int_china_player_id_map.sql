{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every known China domestic source_player_id
-- (ttm:<slug>, ttm_name:<event_key>:<M|F>:<slug>, zhw:<event_key>:<M|F>:<name>,
-- tkt:<event_key>:<M|F>:<name>, xvr:<event_key>:<M|F>:<name>) to one
-- canonical_china_player_id and deterministic china_player_sk.
-- Never auto-merges by name alone or name + country; intra-source merges are
-- applied strictly from staging_corrections.player_identity_overrides.
with known_players as (
    select source_player_id as player_id
    from {{ ref('stg_china__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_china__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and home_player_1_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_china__rubbers') }}
    where
        discipline = 'singles'
        and game_state = 'Finished'
        and away_player_1_id is not null
),

china_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'china'
        and target_source_system = 'china'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
),

resolved as (
    select
        kp.player_id,
        coalesce(m.target_player_id, kp.player_id) as canonical_china_player_id,
        (m.target_player_id is not null) as is_merged_player_id,
        case
            when m.target_player_id is not null then 'manual_override'
            else 'direct'
        end as resolution_method
    from known_players as kp
    left join china_merges as m
        on kp.player_id = m.source_player_id
)

select
    player_id,
    canonical_china_player_id,
    {{ source_player_sk("'china'", 'canonical_china_player_id') }}
        as china_player_sk,
    is_merged_player_id,
    resolution_method
from resolved
