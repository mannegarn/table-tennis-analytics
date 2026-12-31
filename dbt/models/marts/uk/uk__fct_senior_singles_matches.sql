{{ config(
    alias='fct_senior_singles_matches',
    materialized='table',
    post_hook=[
        "create unique index on {{ this }} (match_sk)",
        "create index on {{ this }} (event_sk)",
        "create index on {{ this }} (p1_player_sk)",
        "create index on {{ this }} (p2_player_sk)",
        "create index on {{ this }} (winner_player_sk)",
        "analyze {{ this }}",
    ],
) }}

-- Clean UK senior singles match fact table across British League Premier team
-- rubbers and English Senior National Championships standalone matches (1 row
-- per Finished 2-player same-gender singles match/rubber; excludes cross-gender
-- Senior Premier rubbers, team-forfeit placeholders without player UUIDs, and
-- doubles). Unified marts.fct_senior_singles_matches filters out
-- is_mart_excluded (2026 Nationals open qualifying groups).
select
    dm.match_sk,
    dm.event_sk,
    dm.source_system,
    s.source_event_id,
    s.rubber_id as document_code,
    s.is_team_rubber,
    case when s.is_team_rubber then s.parent_tie_id end as parent_document_code,
    case when s.is_team_rubber then s.rubber_number end as rubber_number,
    p1.player_sk as p1_player_sk,
    p1.source_player_sk as p1_source_player_sk,
    coalesce(s.p1_ittf_id, s.p1_canonical_uk_player_id) as p1_player_id,
    p1.player_name as p1_player_name,
    s.p1_country_code,
    p2.player_sk as p2_player_sk,
    p2.source_player_sk as p2_source_player_sk,
    coalesce(s.p2_ittf_id, s.p2_canonical_uk_player_id) as p2_player_id,
    p2.player_name as p2_player_name,
    s.p2_country_code,
    s.winner_side,
    case
        when s.winner_side = 1 then p1.player_sk
        when s.winner_side = 2 then p2.player_sk
    end as winner_player_sk,
    case
        when s.winner_side = 1
            then coalesce(s.p1_ittf_id, s.p1_canonical_uk_player_id)
        when s.winner_side = 2
            then coalesce(s.p2_ittf_id, s.p2_canonical_uk_player_id)
    end as winner_player_id,
    case
        when s.winner_side = 1 then p1.player_name
        when s.winner_side = 2 then p2.player_name
    end as winner_player_name,
    case
        when s.winner_side = 1 then p2.player_sk
        when s.winner_side = 2 then p1.player_sk
    end as loser_player_sk,
    case
        when s.winner_side = 1
            then coalesce(s.p2_ittf_id, s.p2_canonical_uk_player_id)
        when s.winner_side = 2
            then coalesce(s.p1_ittf_id, s.p1_canonical_uk_player_id)
    end as loser_player_id,
    case
        when s.winner_side = 1 then p2.player_name
        when s.winner_side = 2 then p1.player_name
    end as loser_player_name,
    s.defaulting_side,
    case
        when s.defaulting_side = 1 then p1.player_sk
        when s.defaulting_side = 2 then p2.player_sk
    end as defaulting_player_sk,
    case
        when s.defaulting_side = 1
            then coalesce(s.p1_ittf_id, s.p1_canonical_uk_player_id)
        when s.defaulting_side = 2
            then coalesce(s.p2_ittf_id, s.p2_canonical_uk_player_id)
    end as defaulting_player_id,
    case
        when s.defaulting_side = 1 then p1.player_name
        when s.defaulting_side = 2 then p2.player_name
    end as defaulting_player_name,
    s.gender_category,
    s.round_code,
    s.round_stage,
    s.round_order,
    dm.start_date_utc,
    dm.start_date_local,
    s.match_format,
    s.best_of,
    s.scheduled_games,
    s.scoring_rule,
    s.max_points_per_game,
    s.advantage_per_game,
    s.sudden_death_point,
    s.decider_game_rule,
    s.result_type,
    s.is_default_result,
    s.is_rating_eligible,
    s.has_result,
    s.has_score_anomaly,
    s.has_invalid_game_score,
    s.overall_score_raw,
    s.games_won_p1,
    s.games_won_p2,
    s.points_won_p1,
    s.points_won_p2,
    s.p1_timeout,
    s.p2_timeout,
    s.p1_card_y,
    s.p2_card_y,
    s.p1_card_yr1,
    s.p2_card_yr1,
    s.p1_card_yr2,
    s.p2_card_yr2,
    s.competition_type,
    s.season,
    s.competition_group,
    s.division_id,
    s.division_stage,
    s.venue_name,
    s.home_team_id,
    s.home_team_name,
    s.away_team_id,
    s.away_team_name,
    dm.is_mart_excluded
from {{ ref('int_uk_senior_singles') }} as s
inner join {{ ref('uk__dim_matches') }} as dm
    on
        dm.source_system = 'uk'
        and s.source_event_id = dm.source_event_id
        and s.rubber_id = dm.document_code
inner join {{ ref('uk__dim_players') }} as p1
    on s.p1_canonical_uk_player_id = p1.canonical_uk_player_id
inner join {{ ref('uk__dim_players') }} as p2
    on s.p2_canonical_uk_player_id = p2.canonical_uk_player_id
