-- File role:
--   Unified events dimension (`marts.dim_events`, 1 row per active event or
--   league season across all 20 match sources, keyed by 60-bit `event_sk`).
--
-- Inputs:
--   - `<source>__dim_events` for every source in `unified_mart_sources()`.
--   - Unified `marts.dim_matches` and `marts.fct_senior_singles_matches` for
--     rolled-up match counts per event.
--
-- Key design choices:
--   - Sources in `mart_event_exclusion_sources()` drop `is_mart_excluded`
--     tournaments (e.g. non-elite regional events; `docs/mart-exclusions.md`)
--     while keeping them in `marts_<source>.dim_events`.
--   - `total_matches` and `senior_singles_matches` are counted from the
--     unified views rather than summed from source marts so stage-level
--     exclusions (like USA Stage 1 RR or 2026 UK Nationals qualifying) and
--     cross-gender filters are automatically reflected in event counts.
{%- set sources = unified_mart_sources() %}
{%- set excluded_sources = mart_event_exclusion_sources() %}

-- Stack active events from WTT and all 19 domestic / continental sources.
with all_events as (
    {% for src in sources %}
        select
            event_sk,
            source_system,
            source_event_id::text as source_event_id,
            event_name,
            event_type,
            event_tier_name,
            event_year,
            start_date,
            end_date,
            duration_days,
            country,
            city,
            continent_code,
            ball_sponsor,
            table_sponsor,
            has_matches,
            has_match_details,
            has_commentary,
            has_sponsors
        from {{ ref(src ~ '__dim_events') }}
        {% if src in excluded_sources %}
            where not is_mart_excluded
        {% endif %}
        {% if not loop.last %}
            union all
        {% endif %}
    {% endfor %}
),

-- Count all catalog matches (singles, doubles, team, youth, para) in unified marts.
catalog_match_counts as (
    select
        event_sk,
        count(*)::integer as total_matches
    from {{ ref('dim_matches') }}
    group by event_sk
),

-- Count senior able-bodied singles matches entering unified marts.
senior_singles_counts as (
    select
        event_sk,
        count(*)::integer as senior_singles_matches
    from {{ ref('fct_senior_singles_matches') }}
    group by event_sk
)

select
    e.event_sk,
    e.source_system,
    e.source_event_id,
    e.event_name,
    e.event_type,
    e.event_tier_name,
    e.event_year,
    e.start_date,
    e.end_date,
    e.duration_days,
    e.country,
    e.city,
    e.continent_code,
    e.ball_sponsor,
    e.table_sponsor,
    e.has_matches,
    e.has_match_details,
    e.has_commentary,
    e.has_sponsors,
    coalesce(cm.total_matches, 0) as total_matches,
    coalesce(ss.senior_singles_matches, 0) as senior_singles_matches
from all_events as e
left join catalog_match_counts as cm
    on e.event_sk = cm.event_sk
left join senior_singles_counts as ss
    on e.event_sk = ss.event_sk
