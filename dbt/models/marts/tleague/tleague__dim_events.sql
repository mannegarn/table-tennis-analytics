{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Japan Nojima T.League season events dimension (1 multi-gender event per
-- season: 'T.League <season>'), mirroring marts_wtt.dim_events,
-- marts_ttbl.dim_events, and marts_ttbl_damen.dim_events for unified
-- marts.dim_events.
with event_bounds as (
    select
        source_event_id,
        season,
        season_start_year,
        min(match_date_local) as start_date,
        max(match_date_local) as end_date,
        bool_or(played_rubber_count > 0) as has_matches,
        bool_or(has_match_detail) as has_match_details
    from {{ ref('stg_tleague__ties') }}
    group by
        source_event_id,
        season,
        season_start_year
    having min(match_date_local) is not null
)

select
    {{ surrogate_key("'tleague'", ['source_event_id']) }} as event_sk,
    'tleague'::text as source_system,
    source_event_id,
    'T.League ' || season as event_name,
    'National League'::text as event_type,
    'T.League'::text as event_tier_name,
    season_start_year::smallint as event_year,
    start_date,
    end_date,
    case
        when start_date <= end_date then (end_date - start_date + 1)::integer
    end as duration_days,
    'Japan'::text as country,
    null::text as city,
    'asia'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors
from event_bounds
