{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Spanish Superdivisión league-season events dimension (1 row per
-- Superdivisión Masculina or Superdivisión Femenina season, 2021-2022 onward),
-- mirroring other source dim_events tables for unified marts.dim_events while
-- preserving Spanish division and tie counts on the source mart.
with event_match_flags as (
    select
        source_event_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_spain__rubbers') }}
    where discipline is not null
    group by source_event_id
)

select
    {{ surrogate_key("'spain'", ['e.source_event_id']) }} as event_sk,
    'spain'::text as source_system,
    e.source_event_id,
    e.event_name,
    e.event_type,
    e.event_tier_name,
    e.event_year::smallint as event_year,
    e.start_date,
    e.end_date,
    case
        when e.start_date <= e.end_date
            then (e.end_date - e.start_date + 1)::integer
    end as duration_days,
    e.country,
    e.city,
    e.continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(emf.has_matches, false) as has_matches,
    coalesce(emf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    e.season,
    e.sexo,
    e.gender_category,
    e.is_current_season,
    e.division_count,
    e.tie_count,
    e.finished_tie_count,
    e.standings_team_count
from {{ ref('stg_spain__events') }} as e
left join event_match_flags as emf
    on e.source_event_id = emf.source_event_id
where e.start_date is not null
