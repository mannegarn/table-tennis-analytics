{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- USA National Championships and US Open events dimension (1 row per Omnipong
-- tournament_id), mirroring marts_jtta.dim_events and marts_mltt.dim_events
-- for unified marts.dim_events while preserving Omnipong metadata on the
-- source mart.
with match_bounds as (
    select
        tournament_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_usa__rubbers') }}
    where not is_bye
    group by tournament_id
)

select
    {{ surrogate_key("'usa'", ['e.source_event_id']) }} as event_sk,
    'usa'::text as source_system,
    e.source_event_id,
    e.event_name,
    e.event_type,
    e.event_tier_name,
    e.event_year,
    e.start_date,
    e.end_date,
    case
        when e.start_date <= e.end_date
            then (e.end_date - e.start_date + 1)::integer
    end as duration_days,
    'USA'::text as country,
    e.city,
    'americas'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(mb.has_matches, false) as has_matches,
    coalesce(mb.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    e.tournament_id,
    e.event_family,
    e.state,
    e.tournament_name,
    e.is_current_edition
from {{ ref('stg_usa__events') }} as e
left join match_bounds as mb
    on e.tournament_id = mb.tournament_id
