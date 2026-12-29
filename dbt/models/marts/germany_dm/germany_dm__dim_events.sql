{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- German National Championships events dimension (1 row per annual edition),
-- mirroring other source dim_events tables for unified marts.dim_events.
-- Derives start_date/end_date from actual staged senior singles match dates
-- with fallback to stg_germany_dm__events discovery bounds.
with match_bounds as (
    select
        event_year,
        min(match_date_local) as min_match_date,
        max(match_date_local) as max_match_date,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_germany_dm__rubbers') }}
    group by event_year
),

resolved as (
    select
        e.event_year,
        e.source_event_id,
        e.event_name,
        e.mktt_id,
        e.edition_number,
        e.edition_label,
        e.city,
        e.is_current_edition,
        coalesce(mb.min_match_date, e.start_date) as start_date,
        coalesce(mb.max_match_date, e.end_date) as end_date,
        coalesce(mb.has_matches, false) as has_matches,
        coalesce(mb.has_match_details, false) as has_match_details
    from {{ ref('stg_germany_dm__events') }} as e
    left join match_bounds as mb
        on e.event_year = mb.event_year
)

select
    {{ surrogate_key("'germany_dm'", ['source_event_id']) }} as event_sk,
    'germany_dm'::text as source_system,
    source_event_id,
    event_name,
    'National Championships'::text as event_type,
    'German National Championships'::text as event_tier_name,
    event_year::smallint as event_year,
    start_date,
    end_date,
    case
        when start_date <= end_date then (end_date - start_date + 1)::integer
    end as duration_days,
    'Germany'::text as country,
    city,
    'europe'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    has_matches,
    has_match_details,
    false as has_commentary,
    false as has_sponsors,
    mktt_id,
    edition_number,
    edition_label,
    is_current_edition
from resolved
