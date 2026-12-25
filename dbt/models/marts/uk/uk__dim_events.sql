{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- British Clubs League Premier Division season events dimension (1 multi-gender
-- event per season: 'British League Premier <season>'), mirroring
-- marts_tleague.dim_events and marts_mltt.dim_events for unified
-- marts.dim_events.
with tie_bounds as (
    select
        source_event_id,
        season,
        season_start_year,
        min(match_date_local) as start_date,
        max(match_date_local) as end_date,
        count(*)::integer as tie_count,
        count(*) filter (where tie_state = 'Finished')::integer as finished_tie_count,
        count(*) filter (where tie_state = 'Scheduled')::integer as scheduled_tie_count
    from {{ ref('stg_uk__ties') }}
    group by
        source_event_id,
        season,
        season_start_year
    having min(match_date_local) is not null
),

event_match_flags as (
    select
        source_event_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_uk__rubbers') }}
    where discipline is not null
    group by source_event_id
),

season_flags as (
    select
        source_event_id,
        bool_or(is_current_season) as is_current_season
    from {{ ref('stg_uk__divisions') }}
    group by source_event_id
)

select
    {{ surrogate_key("'uk'", ['tb.source_event_id']) }} as event_sk,
    'uk'::text as source_system,
    tb.source_event_id,
    'British League Premier ' || tb.season as event_name,
    'National League'::text as event_type,
    'British League Premier'::text as event_tier_name,
    tb.season_start_year::smallint as event_year,
    tb.start_date,
    tb.end_date,
    case
        when tb.start_date <= tb.end_date
            then (tb.end_date - tb.start_date + 1)::integer
    end as duration_days,
    'United Kingdom'::text as country,
    null::text as city,
    'europe'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(emf.has_matches, false) as has_matches,
    coalesce(emf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    tb.season,
    coalesce(sf.is_current_season, false) as is_current_season,
    tb.tie_count,
    tb.finished_tie_count,
    tb.scheduled_tie_count
from tie_bounds as tb
left join event_match_flags as emf
    on tb.source_event_id = emf.source_event_id
left join season_flags as sf
    on tb.source_event_id = sf.source_event_id
