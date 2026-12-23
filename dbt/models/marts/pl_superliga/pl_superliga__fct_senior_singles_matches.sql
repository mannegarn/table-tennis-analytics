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

-- Clean Polish LOTTO Superliga Men and Ekstraklasa Women senior singles match
-- fact table (1 row per Finished 2-player singles rubber), mirroring
-- marts_wtt.fct_senior_singles_matches, marts_ttbl.fct_senior_singles_matches,
-- marts_ttbl_damen.fct_senior_singles_matches,
-- marts_tleague.fct_senior_singles_matches, and
-- marts_ettu.fct_senior_singles_matches for unified marts UNION ALL while
-- preserving Polish home-club equipment, referees, cards, verification, and
-- notes on the source mart.
select
    dm.match_sk,
    dm.event_sk,
    dm.source_system,
    s.source_event_id,
    s.rubber_id as document_code,
    true as is_team_rubber,
    s.tie_id as parent_document_code,
    s.rubber_number,
    p1.player_sk as p1_player_sk,
    p1.source_player_sk as p1_source_player_sk,
    coalesce(s.p1_ittf_id, s.p1_canonical_pl_superliga_player_id) as p1_player_id,
    p1.player_name as p1_player_name,
    s.p1_country_code,
    p2.player_sk as p2_player_sk,
    p2.source_player_sk as p2_source_player_sk,
    coalesce(s.p2_ittf_id, s.p2_canonical_pl_superliga_player_id) as p2_player_id,
    p2.player_name as p2_player_name,
    s.p2_country_code,
    s.winner_side,
    case
        when s.winner_side = 1 then p1.player_sk
        when s.winner_side = 2 then p2.player_sk
    end as winner_player_sk,
    case
        when s.winner_side = 1
            then coalesce(s.p1_ittf_id, s.p1_canonical_pl_superliga_player_id)
        when s.winner_side = 2
            then coalesce(s.p2_ittf_id, s.p2_canonical_pl_superliga_player_id)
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
            then coalesce(s.p2_ittf_id, s.p2_canonical_pl_superliga_player_id)
        when s.winner_side = 2
            then coalesce(s.p1_ittf_id, s.p1_canonical_pl_superliga_player_id)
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
            then coalesce(s.p1_ittf_id, s.p1_canonical_pl_superliga_player_id)
        when s.defaulting_side = 2
            then coalesce(s.p2_ittf_id, s.p2_canonical_pl_superliga_player_id)
    end as defaulting_player_id,
    case
        when s.defaulting_side = 1 then p1.player_name
        when s.defaulting_side = 2 then p2.player_name
    end as defaulting_player_name,
    s.gender_category,
    s.round_code,
    s.round_stage,
    s.round_order,
    s.start_date_utc,
    s.start_date_local,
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
    s.division,
    s.season,
    s.section_title,
    s.stage,
    s.round_number,
    s.match_order_number,
    s.table_number,
    s.has_6pt_decider_rule,
    s.has_10_10_sudden_death_rule,
    s.home_team_id,
    s.home_team_name,
    s.away_team_id,
    s.away_team_name,
    s.is_verified,
    s.referees,
    s.cards_raw,
    s.notes,
    s.venue_address,
    s.home_table_model,
    s.home_ball_model,
    s.home_flooring
from {{ ref('int_pl_superliga_senior_singles') }} as s
inner join {{ ref('pl_superliga__dim_matches') }} as dm
    on
        dm.source_system = 'pl_superliga'
        and s.source_event_id = dm.source_event_id
        and s.rubber_id = dm.document_code
inner join {{ ref('pl_superliga__dim_players') }} as p1
    on s.p1_canonical_pl_superliga_player_id = p1.canonical_pl_superliga_player_id
inner join {{ ref('pl_superliga__dim_players') }} as p2
    on s.p2_canonical_pl_superliga_player_id = p2.canonical_pl_superliga_player_id
