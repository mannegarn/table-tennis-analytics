{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Russian competitions events dimension (1 unified M+W event per PLNT Premier
-- League or Super League season and 1 event per active FNTR senior flagship
-- championship), mirroring other source dim_events tables for marts.dim_events.
with match_bounds as (
    select
        source_event_id,
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_russia__rubbers') }}
    group by source_event_id
),

resolved as (
    select
        e.source_event_id,
        e.upstream_source,
        e.competition_type,
        e.event_family,
        e.season,
        e.event_year,
        e.event_name,
        e.event_type,
        e.event_tier_name,
        e.country,
        e.city,
        e.continent_code,
        e.is_current_season,
        least(e.start_date, coalesce(mb.min_match_date, e.start_date)) as start_date,
        greatest(e.end_date, coalesce(mb.max_match_date, e.end_date)) as end_date,
        coalesce(mb.has_matches, false) as has_matches,
        coalesce(mb.has_match_details, false) as has_match_details
    from {{ ref('stg_russia__events') }} as e
    left join match_bounds as mb
        on e.source_event_id = mb.source_event_id
)

select
    {{ surrogate_key("'russia'", ['source_event_id']) }} as event_sk,
    'russia'::text as source_system,
    source_event_id,
    event_name,
    event_type,
    event_tier_name,
    event_year::smallint as event_year,
    start_date,
    end_date,
    case
        when start_date <= end_date then (end_date - start_date + 1)::integer
    end as duration_days,
    country,
    city,
    continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors,
    upstream_source,
    competition_type,
    event_family,
    season,
    is_current_season,
    {{ is_excluded_mart_event_family('russia', 'event_family') }} as is_mart_excluded
from resolved
