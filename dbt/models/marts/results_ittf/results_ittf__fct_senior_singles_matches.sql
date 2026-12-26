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

-- Clean results.ittf.com senior singles match fact table (1 row per Finished
-- 2-player senior able-bodied singles match or team rubber). Keeps defaults
-- (WO/INJ/RET/DSQ/DNS), NO_SCORE rows, and score anomalies with
-- is_rating_eligible = false. Reads start_date_utc and start_date_local from
-- results_ittf__dim_matches for strict consistency with the match dimension.
select
    dm.match_sk,
    dm.event_sk,
    dm.source_system,
    s.source_event_id,
    s.rubber_id as document_code,
    s.is_team_rubber,
    dm.parent_document_code,
    dm.rubber_number,
    p1.player_sk as p1_player_sk,
    p1.source_player_sk as p1_source_player_sk,
    coalesce(s.p1_ittf_id, s.p1_canonical_results_ittf_player_id) as p1_player_id,
    p1.player_name as p1_player_name,
    s.p1_country_code,
    p2.player_sk as p2_player_sk,
    p2.source_player_sk as p2_source_player_sk,
    coalesce(s.p2_ittf_id, s.p2_canonical_results_ittf_player_id) as p2_player_id,
    p2.player_name as p2_player_name,
    s.p2_country_code,
    s.winner_side,
    case
        when s.winner_side = 1 then p1.player_sk
        when s.winner_side = 2 then p2.player_sk
    end as winner_player_sk,
    case
        when s.winner_side = 1
            then coalesce(s.p1_ittf_id, s.p1_canonical_results_ittf_player_id)
        when s.winner_side = 2
            then coalesce(s.p2_ittf_id, s.p2_canonical_results_ittf_player_id)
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
            then coalesce(s.p2_ittf_id, s.p2_canonical_results_ittf_player_id)
        when s.winner_side = 2
            then coalesce(s.p1_ittf_id, s.p1_canonical_results_ittf_player_id)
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
            then coalesce(s.p1_ittf_id, s.p1_canonical_results_ittf_player_id)
        when s.defaulting_side = 2
            then coalesce(s.p2_ittf_id, s.p2_canonical_results_ittf_player_id)
    end as defaulting_player_id,
    case
        when s.defaulting_side = 1 then p1.player_name
        when s.defaulting_side = 2 then p2.player_name
    end as defaulting_player_name,
    s.gender_category,
    dm.round_code,
    dm.round_stage,
    dm.round_order,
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
    null::integer as p1_timeout,
    null::integer as p2_timeout,
    null::integer as p1_card_y,
    null::integer as p2_card_y,
    null::integer as p1_card_yr1,
    null::integer as p2_card_yr1,
    null::integer as p1_card_yr2,
    null::integer as p2_card_yr2,
    s.competition_family,
    s.season,
    dm.round_name,
    s.match_date_local,
    s.has_game_scores,
    s.home_team_code,
    s.away_team_code,
    s.home_team_name,
    s.away_team_name
from {{ ref('int_results_ittf_senior_singles') }} as s
inner join {{ ref('results_ittf__dim_matches') }} as dm
    on
        dm.source_system = 'results_ittf'
        and s.source_event_id = dm.source_event_id
        and s.rubber_id = dm.document_code
inner join {{ ref('results_ittf__dim_players') }} as p1
    on s.p1_canonical_results_ittf_player_id = p1.canonical_results_ittf_player_id
inner join {{ ref('results_ittf__dim_players') }} as p2
    on s.p2_canonical_results_ittf_player_id = p2.canonical_results_ittf_player_id
