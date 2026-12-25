{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every known UK British League Premier player GUID
-- (from stg_uk__players and Finished match appearances in stg_uk__rubbers) to
-- one canonical intra-UK player ID and deterministic source surrogate key
-- (uk_player_sk), applying any verified intra-UK merges from
-- staging_corrections.player_identity_overrides.
with known_players as (
    select player_id
    from {{ ref('stg_uk__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_1_id is not null

    union

    select home_player_2_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and home_player_2_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_1_id is not null

    union

    select away_player_2_id as player_id
    from {{ ref('stg_uk__rubbers') }}
    where
        game_state = 'Finished'
        and away_player_2_id is not null
),

uk_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'uk'
        and target_source_system = 'uk'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
),

resolved as (
    select
        kp.player_id,
        coalesce(m.target_player_id, kp.player_id) as canonical_uk_player_id,
        (m.target_player_id is not null) as is_merged_player_id,
        case
            when m.target_player_id is not null then 'manual_override'
            else 'direct'
        end as resolution_method
    from known_players as kp
    left join uk_merges as m
        on kp.player_id = m.source_player_id
)

select
    player_id,
    canonical_uk_player_id,
    {{ source_player_sk("'uk'", 'canonical_uk_player_id') }}
        as uk_player_sk,
    is_merged_player_id,
    resolution_method
from resolved
