{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- All-Japan Table Tennis Championships events dimension (1 row per annual
-- edition), mirroring other source dim_events tables for unified
-- marts.dim_events. Derives start_date/end_date from actual staged senior
-- singles match dates with fallback to stg_jtta__editions timetable bounds.
with match_bounds as (
    select
        fiscal_year,
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_jtta__rubbers') }}
    group by fiscal_year
),

resolved as (
    select
        e.fiscal_year,
        e.event_year,
        e.source_event_id,
        e.event_name,
        e.edition_label,
        e.is_current_edition,
        coalesce(mb.min_match_date, e.start_date) as start_date,
        coalesce(mb.max_match_date, e.end_date) as end_date,
        coalesce(mb.has_matches, false) as has_matches,
        coalesce(mb.has_match_details, false) as has_match_details
    from {{ ref('stg_jtta__editions') }} as e
    left join match_bounds as mb
        on e.fiscal_year = mb.fiscal_year
)

select
    {{ surrogate_key("'jtta'", ['source_event_id']) }} as event_sk,
    'jtta'::text as source_system,
    source_event_id,
    event_name,
    'National Championships'::text as event_type,
    'All-Japan Championships'::text as event_tier_name,
    event_year::smallint as event_year,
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
    false as has_sponsors,
    fiscal_year,
    edition_label,
    is_current_edition
from resolved
