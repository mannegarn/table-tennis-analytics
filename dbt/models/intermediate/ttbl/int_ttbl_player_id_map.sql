{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Tall crosswalk mapping every raw TTBL league_player_id (379 rows) to one
-- canonical intra-TTBL person ID (canonical_ttbl_player_id) and surrogate key
-- (ttbl_player_sk), applying verified intra-TTBL merges from
-- staging_corrections.player_identity_overrides.
with ttbl_merges as (
    select
        nullif(btrim(source_player_id), '') as source_permanent_player_id,
        nullif(btrim(target_source_player_id), '') as target_permanent_player_id
    from {{ ref('player_identity_overrides') }}
    where
        source_system = 'ttbl'
        and target_source_system = 'ttbl'
        and nullif(btrim(source_player_id), '') is not null
        and nullif(btrim(target_source_player_id), '') is not null
),

resolved as (
    select
        p.league_player_id,
        p.resolved_league_player_id,
        p.season_player_id,
        p.permanent_player_id,
        coalesce(
            m.target_permanent_player_id,
            p.permanent_player_id
        ) as canonical_ttbl_player_id,
        p.season,
        p.league_team_id,
        p.permanent_team_id,
        p.role,
        p.is_redirected_profile,
        (m.target_permanent_player_id is not null) as is_merged_permanent_id,
        case
            when m.target_permanent_player_id is not null then 'manual_override'
            else 'direct'
        end as resolution_method
    from {{ ref('stg_ttbl__players') }} as p
    left join ttbl_merges as m
        on p.permanent_player_id = m.source_permanent_player_id
)

select
    league_player_id,
    resolved_league_player_id,
    season_player_id,
    permanent_player_id,
    canonical_ttbl_player_id,
    {{ source_player_sk("'ttbl'", 'canonical_ttbl_player_id') }} as ttbl_player_sk,
    season,
    league_team_id,
    permanent_team_id,
    role,
    is_redirected_profile,
    is_merged_permanent_id,
    resolution_method
from resolved
