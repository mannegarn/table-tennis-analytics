{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Chinese domestic tournaments events dimension (1 row per event_key across
-- National Games of China, All-China Championships, and Chinese Super League),
-- mirroring other source dim_events tables for unified marts.dim_events.
with match_bounds as (
    select
        event_key,
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_china__rubbers') }}
    group by event_key
),

resolved as (
    select
        e.event_key,
        e.source_event_id,
        e.upstream_source,
        e.competition_type,
        e.season,
        e.event_name,
        e.gender_scope,
        e.country,
        e.city,
        e.is_first_to_8_games,
        e.is_current_season,
        least(e.start_date, coalesce(mb.min_match_date, e.start_date)) as start_date,
        greatest(e.end_date, coalesce(mb.max_match_date, e.end_date)) as end_date,
        coalesce(mb.has_matches, false) as has_matches,
        coalesce(mb.has_match_details, false) as has_match_details
    from {{ ref('stg_china__events') }} as e
    left join match_bounds as mb
        on e.event_key = mb.event_key
)

select
    {{ surrogate_key("'china'", ['source_event_id']) }} as event_sk,
    'china'::text as source_system,
    source_event_id,
    event_name,
    case competition_type
        when 'cttsl' then 'National League'::text
        else 'National Championships'::text
    end as event_type,
    case competition_type
        when 'national_games' then 'National Games of China'::text
        when 'national_championships' then 'All-China Championships'::text
        when 'cttsl' then 'Chinese Super League'::text
    end as event_tier_name,
    season::smallint as event_year,
    start_date,
    end_date,
    case
        when start_date <= end_date then (end_date - start_date + 1)::integer
    end as duration_days,
    case country
        when 'CHN' then 'China'::text
        when 'MAC' then 'Macao, China'::text
        when 'HKG' then 'Hong Kong, China'::text
        else coalesce(country, 'China'::text)
    end as country,
    case
        when country in ('MAC', 'HKG') then null::text
        else city
    end as city,
    'asia'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors,
    upstream_source,
    competition_type,
    gender_scope,
    is_first_to_8_games,
    is_current_season
from resolved
