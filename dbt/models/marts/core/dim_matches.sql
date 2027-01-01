-- File role:
--   Unified match catalog (`marts.dim_matches`, 1 row per match or team rubber
--   across all 20 match sources and all disciplines, keyed by `match_sk`).
--
-- Inputs:
--   - `<source>__dim_matches` for every source in `unified_mart_sources()`,
--     filtered via `mart_match_exclusion_sources()` and
--     `mart_cross_gender_sources()`.
--
-- Key design choices:
--   - Unlike `fct_senior_singles_matches`, this view intentionally keeps
--     doubles, mixed, team ties, youth, para, and walkover/bye bracket rows so
--     play-by-play tables (`fct_match_commentary_wtt`, `fct_scoring_updates_ttbl`)
--     and Review UI `/find` match search have one complete `match_sk` catalog.
--   - Sources in `mart_match_exclusion_sources()` drop `is_mart_excluded` rows
--     (excluded event families or qualifying/RR stages; `docs/mart-exclusions.md`).
--   - Sources in `mart_cross_gender_sources()` drop `is_cross_gender` rubbers
--     and enforce `gender_category in ('men', 'women')` on singles so open
--     men-vs-women club rubbers remain isolated in `marts_<source>.dim_matches`.
{%- set sources = unified_mart_sources() %}
{%- set excluded_sources = mart_match_exclusion_sources() %}
{%- set cross_gender_sources = mart_cross_gender_sources() %}

{% for src in sources %}
    {%- set has_exclusion = src in excluded_sources %}
    {%- set has_cross_gender = src in cross_gender_sources %}
    select
        match_sk,
        event_sk,
        source_system,
        source_event_id::text as source_event_id,
        document_code,
        parent_document_code,
        rubber_number,
        source_match_id,
        discipline,
        is_team_rubber,
        gender_category,
        sub_event_type,
        sub_event_name,
        sub_event_description,
        age_category,
        is_youth,
        is_para,
        para_class,
        raw_round_token,
        round_code,
        round_name,
        round_stage,
        round_order,
        group_number,
        match_number_in_round,
        start_date_utc,
        start_date_local,
        venue_name,
        table_name,
        table_number,
        duration,
        ttr_review,
        max_challenges_per_competitor,
        result_status,
        is_live,
        has_match_details,
        has_commentary
    from {{ ref(src ~ '__dim_matches') }}
    {% if has_exclusion and has_cross_gender %}
        where
            not is_mart_excluded
            and not is_cross_gender
            and not (
                discipline = 'singles'
                and (
                    gender_category is null
                    or gender_category not in ('men', 'women')
                )
            )
    {% elif has_exclusion %}
        where not is_mart_excluded
    {% elif has_cross_gender %}
        where
            not is_cross_gender
            and not (
                discipline = 'singles'
                and (
                    gender_category is null
                    or gender_category not in ('men', 'women')
                )
            )
    {% endif %}
    {% if not loop.last %}
        union all
    {% endif %}
{% endfor %}
