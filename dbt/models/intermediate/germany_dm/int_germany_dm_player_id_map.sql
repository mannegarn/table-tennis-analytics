{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Crosswalk mapping every known Germany DM per-edition player_id
-- (event_year:gender:starter_no) to one canonical_germany_dm_player_id and
-- deterministic germany_dm_player_sk. Never auto-merges across editions
-- because MKTT exposes no DOB, ITTF ID, or persistent cross-year ID; manual
-- intra-source merges come strictly from player_identity_overrides.
with known_players as (
    select player_id
    from {{ ref('stg_germany_dm__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_germany_dm__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_1_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_germany_dm__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_1_id is not null
),

germany_dm_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'germany_dm'
        and target_source_system = 'germany_dm'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
),

resolved as (
    select
        kp.player_id,
        coalesce(m.target_player_id, kp.player_id) as canonical_germany_dm_player_id,
        (m.target_player_id is not null) as is_merged_player_id,
        case
            when m.target_player_id is not null then 'manual_override'
            else 'direct'
        end as resolution_method
    from known_players as kp
    left join germany_dm_merges as m
        on kp.player_id = m.source_player_id
)

select
    player_id,
    canonical_germany_dm_player_id,
    {{ source_player_sk("'germany_dm'", 'canonical_germany_dm_player_id') }}
        as germany_dm_player_sk,
    is_merged_player_id,
    resolution_method
from resolved
