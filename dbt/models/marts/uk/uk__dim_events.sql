{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- UK table tennis events dimension combining:
--   1. British Clubs League Premier Division seasons
--      ('premier-<season>', 'British League Premier <season>', 'National League',
--      'British League Premier', country = 'United Kingdom').
--   2. English Senior National Championships editions
--      ('nationals-<year>', 'English Senior National Championships <year>',
--      'National Championships', 'English Senior National Championships',
--      country = 'England').
with bl_tie_bounds as (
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
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        max(venue_name) as venue_name,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_uk__rubbers') }}
    where discipline is not null
    group by source_event_id
),

bl_season_flags as (
    select
        source_event_id,
        bool_or(is_current_season) as is_current_season
    from {{ ref('stg_uk__divisions') }}
    group by source_event_id
),

bl_events as (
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
        'british_league'::text as competition_type,
        tb.season,
        coalesce(sf.is_current_season, false) as is_current_season,
        tb.tie_count,
        tb.finished_tie_count,
        tb.scheduled_tie_count
    from bl_tie_bounds as tb
    left join event_match_flags as emf
        on tb.source_event_id = emf.source_event_id
    left join bl_season_flags as sf
        on tb.source_event_id = sf.source_event_id
),

nationals_events as (
    select
        {{ surrogate_key("'uk'", ["'nationals-' || t.event_year::text"]) }} as event_sk,
        'uk'::text as source_system,
        'nationals-' || t.event_year::text as source_event_id,
        'English Senior National Championships ' || t.event_year::text as event_name,
        'National Championships'::text as event_type,
        'English Senior National Championships'::text as event_tier_name,
        t.event_year::smallint as event_year,
        emf.min_match_date as start_date,
        emf.max_match_date as end_date,
        case
            when emf.min_match_date <= emf.max_match_date
                then (emf.max_match_date - emf.min_match_date + 1)::integer
        end as duration_days,
        'England'::text as country,
        case
            when emf.venue_name = 'David Ross Sports Village' then 'Nottingham'::text
        end as city,
        'europe'::text as continent_code,
        null::text as ball_sponsor,
        null::text as table_sponsor,
        coalesce(emf.has_matches, false) as has_matches,
        coalesce(emf.has_match_details, false) as has_match_details,
        false as has_commentary,
        false as has_sponsors,
        'nationals'::text as competition_type,
        t.event_year::text as season,
        t.is_active as is_current_season,
        null::integer as tie_count,
        null::integer as finished_tie_count,
        null::integer as scheduled_tie_count
    from {{ source('uk', 'nationals_event_targets') }} as t
    inner join event_match_flags as emf
        on 'nationals-' || t.event_year::text = emf.source_event_id
    where emf.min_match_date is not null
)

select * from bl_events
union all
select * from nationals_events
