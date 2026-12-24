{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Major League Table Tennis (MLTT) season events dimension (1 multi-gender
-- event per season from Seasons 2 onward: 'MLTT Season 2', 'MLTT Season 3',
-- ...), mirroring marts_wtt.dim_events, marts_ttbl.dim_events,
-- marts_ttbl_damen.dim_events, marts_tleague.dim_events,
-- marts_ettu.dim_events, and marts_pl_superliga.dim_events for unified
-- marts.dim_events while preserving MLTT season/schedule/tie counts on the
-- source mart.
with tie_bounds as (
    select
        season_id,
        min(match_date_local) as start_date,
        max(match_date_local) as end_date,
        count(*)::integer as tie_count,
        count(*) filter (where tie_state = 'Finished')::integer as finished_tie_count,
        count(*) filter (where tie_state = 'Scheduled')::integer as scheduled_tie_count
    from {{ ref('stg_mltt__ties') }}
    group by season_id
),

event_match_flags as (
    select
        season_id,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_mltt__rubbers') }}
    where discipline is not null
    group by season_id
),

season_dates as (
    select
        sn.*,
        least(tb.start_date, sn.effective_start_date) as start_date,
        greatest(tb.end_date, sn.effective_end_date) as end_date,
        coalesce(tb.tie_count, 0)::integer as tie_count,
        coalesce(tb.finished_tie_count, 0)::integer as finished_tie_count,
        coalesce(tb.scheduled_tie_count, 0)::integer as scheduled_tie_count
    from {{ ref('stg_mltt__seasons') }} as sn
    left join tie_bounds as tb
        on sn.season_id = tb.season_id
)

select
    {{ surrogate_key("'mltt'", ['sd.source_event_id']) }} as event_sk,
    'mltt'::text as source_system,
    sd.source_event_id,
    'MLTT Season ' || sd.season_number::text as event_name,
    'National League'::text as event_type,
    'MLTT'::text as event_tier_name,
    sd.season_start_year::smallint as event_year,
    sd.start_date,
    sd.end_date,
    case
        when sd.start_date <= sd.end_date
            then (sd.end_date - sd.start_date + 1)::integer
    end as duration_days,
    'USA'::text as country,
    null::text as city,
    'americas'::text as continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(emf.has_matches, false) as has_matches,
    coalesce(emf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    sd.season_id,
    sd.season_number,
    sd.season,
    sd.season_name,
    sd.is_current_season,
    sd.schedule_count,
    sd.tie_count,
    sd.finished_tie_count,
    sd.scheduled_tie_count
from season_dates as sd
left join event_match_flags as emf
    on sd.season_id = emf.season_id
where sd.start_date is not null
