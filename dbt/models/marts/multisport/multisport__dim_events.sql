{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Multi-Sport Games and European continental events dimension (1 row per
-- active non-superseded event_key), mirroring results_ittf__dim_events for
-- unified marts.dim_events.
with match_flags as (
    select
        source_event_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_multisport__rubbers') }}
    group by source_event_id
)

select
    {{ surrogate_key("'multisport'", ['e.source_event_id']) }} as event_sk,
    'multisport'::text as source_system,
    e.source_event_id,
    e.event_name,
    e.event_type,
    e.event_type as event_tier_name,
    e.event_year::smallint as event_year,
    e.event_start_date as start_date,
    e.event_end_date as end_date,
    case
        when e.event_start_date <= e.event_end_date
            then (e.event_end_date - e.event_start_date + 1)::integer
    end as duration_days,
    e.country,
    e.city,
    e.continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(mf.has_matches, false) as has_matches,
    coalesce(mf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    e.timezone,
    e.page_count,
    e.season
from {{ ref('stg_multisport__events') }} as e
left join match_flags as mf
    on e.source_event_id = mf.source_event_id
