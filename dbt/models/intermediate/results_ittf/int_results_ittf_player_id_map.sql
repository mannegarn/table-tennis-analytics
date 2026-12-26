{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every known results.ittf.com Bornan Reg player_id
-- to one canonical_results_ittf_player_id and deterministic
-- results_ittf_player_sk. Never auto-merges by name alone or name + country;
-- intra-source merges come strictly from
-- staging_corrections.player_identity_overrides.
with known_players as (
    select player_id
    from {{ ref('stg_results_ittf__players') }}

    union

    select home_player_1_id as player_id
    from {{ ref('stg_results_ittf__rubbers') }}
    where
        discipline = 'singles'
        and not is_cross_gender
        and game_state = 'Finished'
        and home_player_1_id is not null

    union

    select away_player_1_id as player_id
    from {{ ref('stg_results_ittf__rubbers') }}
    where
        discipline = 'singles'
        and not is_cross_gender
        and game_state = 'Finished'
        and away_player_1_id is not null
),

results_ittf_merges as (
    select
        nullif(btrim(source_player_id), '') as source_player_id,
        nullif(btrim(target_source_player_id), '') as target_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'results_ittf'
        and target_source_system = 'results_ittf'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
),

resolved as (
    select
        kp.player_id,
        coalesce(m.target_player_id, kp.player_id)
            as canonical_results_ittf_player_id,
        (m.target_player_id is not null) as is_merged_player_id,
        case
            when m.target_player_id is not null then 'manual_override'
            else 'direct'
        end as resolution_method
    from known_players as kp
    left join results_ittf_merges as m
        on kp.player_id = m.source_player_id
)

select
    player_id,
    canonical_results_ittf_player_id,
    {{ source_player_sk("'results_ittf'", 'canonical_results_ittf_player_id') }}
        as results_ittf_player_sk,
    is_merged_player_id,
    resolution_method
from resolved
