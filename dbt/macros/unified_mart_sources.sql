-- File role:
--   Shared source-list macros driving the unified views in
--   `dbt/models/marts/core/` (`dim_events`, `dim_matches`, `dim_players`,
--   `fct_senior_singles_matches`, `fct_senior_singles_games`).
--
-- Design note:
--   Domestic and continental league order comes directly from
--   `player_identity_sources()` in `dbt/macros/player_identity.sql` so the
--   20-source roster lives in one place. Capability sub-lists below declare
--   which sources omit per-game point tables (Tier B), expose mart-exclusion
--   flags (`docs/mart-exclusions.md`), or carry open-gender rubbers.
--   `tests/unit/test_review_ui_dbt_parity.py` verifies that these lists match
--   the columns exposed by every `marts/<source>/<source>__*.sql` model.

-- All 20 match sources in canonical union order: WTT first, followed by all
-- domestic, continental, and multi-sport sources in anchor priority order.
{% macro unified_mart_sources() -%}
    {{ return(['wtt'] + player_identity_sources()) }}
{%- endmacro %}

-- Tier B set-score-only sources record match set totals (e.g. 3-1) without
-- per-game point scores (11-8), so they have no `<source>__fct_senior_singles_games`
-- model and are skipped by `unified_mart_game_sources()`.
{% macro mart_tier_b_set_only_sources() -%}
    {{ return(['ukraine']) }}
{%- endmacro %}

-- All Tier A match sources that emit `<source>__fct_senior_singles_games`.
{% macro unified_mart_game_sources() -%}
    {%- set skip = mart_tier_b_set_only_sources() -%}
    {%- set ns = namespace(items=[]) -%}
    {%- for src in unified_mart_sources() -%}
        {%- if src not in skip -%}
            {%- set ns.items = ns.items + [src] -%}
        {%- endif -%}
    {%- endfor -%}
    {{ return(ns.items) }}
{%- endmacro %}

-- Sources whose `<source>__dim_events` exposes `is_mart_excluded` to keep
-- lower-tier event families in `marts_<source>.*` while excluding them from
-- unified `marts.*` (`vars.excluded_mart_event_families`; `docs/mart-exclusions.md`).
{% macro mart_event_exclusion_sources() -%}
    {{ return(['ukraine', 'russia', 'korea']) }}
{%- endmacro %}

-- Sources whose `int_<source>_players`, `<source>__dim_matches`,
-- `<source>__fct_senior_singles_matches`, `<source>__fct_senior_singles_games`
-- (when Tier A), and `<source>__dim_players` expose `is_mart_excluded` for
-- event-family or qualifying/round-robin stage exclusions (`docs/mart-exclusions.md`).
{% macro mart_match_exclusion_sources() -%}
    {{ return(['jtta', 'uk', 'ukraine', 'russia', 'korea', 'usa']) }}
{%- endmacro %}

-- Sources whose `<source>__dim_matches` exposes `is_cross_gender` (men vs
-- women open-division rubbers). Cross-gender rows stay in `marts_<source>.dim_matches`
-- for tie auditability and are filtered out of unified `marts.dim_matches`.
{% macro mart_cross_gender_sources() -%}
    {{ return(['mltt', 'uk', 'results_ittf', 'ukraine', 'russia', 'korea']) }}
{%- endmacro %}
