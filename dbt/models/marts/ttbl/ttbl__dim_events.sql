{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- TTBL season-level events dimension (1 row per TTBL season, e.g. 2024-2025),
-- mirroring marts_wtt.dim_events for unified marts.dim_events compatibility.
with season_bounds as (
    select
        season,
        min(start_date_local)::date as start_date,
        max(start_date_local)::date as end_date,
        bool_or(has_rubbers) as has_matches,
        bool_or(has_match_detail) as has_match_details
    from {{ ref('stg_ttbl__ties') }}
    group by season
)

select
    {{ surrogate_key("'ttbl'", ['season']) }} as event_sk,
    'ttbl'::text as source_system,
    season as source_event_id,
    'TTBL ' || season as event_name,
    'National League'::text as event_type,
    '1. Bundesliga'::text as event_tier_name,
    split_part(season, '-', 1)::smallint as event_year,
    start_date,
    end_date,
    case
        when start_date <= end_date then (end_date - start_date + 1)::integer
    end as duration_days,
    'Germany'::text as country,
    null::text as city,
    'europe'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors
from season_bounds
