-- File role:
--   Unified senior able-bodied singles per-game fact view
--   (`marts.fct_senior_singles_games`, 1 row per played game/set, keyed by
--   `(match_sk, game_number)`). Feeds Set Glicko-2, Point Glicko-2, deuce and
--   deciding-game clutch stats, and match game-score displays.
--
-- Inputs:
--   - `<source>__fct_senior_singles_games` for all 19 Tier A sources returned
--     by `unified_mart_game_sources()` (Tier B set-score-only sources such as
--     `ukraine` have no per-game table and are skipped automatically).
--
-- Key design choices:
--   - `p1_points` and `p2_points` store official scoreboard totals (e.g. 11-8),
--     while `starting_points` and `p1_points_played` / `p2_points_played`
--     account for non-zero starts (such as T.League 6-6 decider games, where
--     `starting_points = 6` so point-win models count only points played).
--   - Sources in `mart_match_exclusion_sources()` drop `is_mart_excluded` rows
--     to stay 1:1 with `marts.fct_senior_singles_matches`.
{%- set sources = unified_mart_game_sources() %}
{%- set excluded_sources = mart_match_exclusion_sources() %}

{% for src in sources %}
    select
        match_sk,
        game_number,
        p1_points,
        p2_points,
        starting_points,
        p1_points_played,
        p2_points_played,
        point_margin,
        winner_side,
        is_valid_game_score,
        is_rating_eligible
    from {{ ref(src ~ '__fct_senior_singles_games') }}
    {% if src in excluded_sources %}
        where not is_mart_excluded
    {% endif %}
    {% if not loop.last %}
        union all
    {% endif %}
{% endfor %}
