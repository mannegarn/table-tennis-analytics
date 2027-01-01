-- File role:
--   Unified senior able-bodied singles fact view (`marts.fct_senior_singles_matches`,
--   1 row per senior men's or women's singles match across all 20 sources,
--   keyed by `match_sk`). Direct input to Python Glicko-2 (`tt-glicko-build`),
--   Parquet snapshots (`app/data/`), and web demo exports (`make web-data`).
--
-- Inputs:
--   - `<source>__fct_senior_singles_matches` for every source in
--     `unified_mart_sources()`, filtered by `mart_match_exclusion_sources()`.
--
-- Key design choices:
--   - Every row carries both `p1_player_sk` / `p2_player_sk` (unified player
--     key resolved through `intermediate.int_player_identity`) and permanent
--     `p1_source_player_sk` / `p2_source_player_sk` (stable even when manual
--     merges later re-point `player_sk`). WTT `player_sk` is already hashed
--     from `'ittf|' || player_id`, so it serves as both columns.
--   - Unplayed walkovers, retirements, exhibitions, and non-standard 1-game
--     deciders stay in this view for complete player match histories, flagged
--     `is_rating_eligible = false` so Glicko-2 skips them cleanly.
{%- set sources = unified_mart_sources() %}
{%- set excluded_sources = mart_match_exclusion_sources() %}

{% for src in sources %}
    select
        match_sk,
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        document_code,
        is_team_rubber,
        parent_document_code,
        rubber_number,
        p1_player_sk,
        {{ 'p1_player_sk as p1_source_player_sk' if src == 'wtt' else 'p1_source_player_sk' }},
        p1_player_id::text as p1_player_id,
        p1_player_name,
        p1_country_code,
        p2_player_sk,
        {{ 'p2_player_sk as p2_source_player_sk' if src == 'wtt' else 'p2_source_player_sk' }},
        p2_player_id::text as p2_player_id,
        p2_player_name,
        p2_country_code,
        winner_side,
        winner_player_sk,
        winner_player_id::text as winner_player_id,
        winner_player_name,
        loser_player_sk,
        loser_player_id::text as loser_player_id,
        loser_player_name,
        defaulting_side,
        defaulting_player_sk,
        defaulting_player_id::text as defaulting_player_id,
        defaulting_player_name,
        gender_category,
        round_code,
        round_stage,
        round_order,
        start_date_utc,
        start_date_local,
        match_format,
        best_of,
        scheduled_games,
        scoring_rule,
        max_points_per_game,
        advantage_per_game,
        sudden_death_point,
        decider_game_rule,
        result_type,
        is_default_result,
        is_rating_eligible,
        has_result,
        has_score_anomaly,
        has_invalid_game_score,
        overall_score_raw,
        games_won_p1,
        games_won_p2,
        points_won_p1,
        points_won_p2,
        p1_timeout,
        p2_timeout,
        p1_card_y,
        p2_card_y,
        p1_card_yr1,
        p2_card_yr1,
        p1_card_yr2,
        p2_card_yr2
    from {{ ref(src ~ '__fct_senior_singles_matches') }}
    {% if src in excluded_sources %}
        where not is_mart_excluded
    {% endif %}
    {% if not loop.last %}
        union all
    {% endif %}
{% endfor %}
