{{ config(
    alias='dim_events',
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- India Ultimate Table Tennis (UTT) season events dimension (1 multi-gender
-- event per season from Season 6 onward: 'UTT Season 6', 'UTT Season 7', ...),
-- mirroring other source dim_events tables for unified marts.dim_events while
-- preserving UTT season and tie counts on the source mart.
with tie_bounds as (
    select
        season_number,
        min(match_date_local) as start_date,
        max(match_date_local) as end_date,
        count(*)::integer as tie_count,
        count(*) filter (where tie_state = 'Finished')::integer as finished_tie_count,
        count(*) filter (where tie_state = 'Scheduled')::integer as scheduled_tie_count
    from {{ ref('stg_utt__ties') }}
    group by season_number
),

event_match_flags as (
    select
        season_number,
        count(*) > 0 as has_matches,
        coalesce(bool_or(game_state = 'Finished'), false) as has_match_details
    from {{ ref('stg_utt__rubbers') }}
    where discipline is not null
    group by season_number
),

season_dates as (
    select
        e.*,
        coalesce(least(tb.start_date, e.start_date), e.start_date, tb.start_date) as eff_start_date,
        coalesce(greatest(tb.end_date, e.end_date), e.end_date, tb.end_date) as eff_end_date,
        coalesce(tb.tie_count, 0)::integer as tie_count,
        coalesce(tb.finished_tie_count, 0)::integer as finished_tie_count,
        coalesce(tb.scheduled_tie_count, 0)::integer as scheduled_tie_count
    from {{ ref('stg_utt__events') }} as e
    left join tie_bounds as tb
        on e.season_number = tb.season_number
)

select
    {{ surrogate_key("'utt'", ['sd.source_event_id']) }} as event_sk,
    'utt'::text as source_system,
    sd.source_event_id,
    sd.event_name,
    'National League'::text as event_type,
    'UTT'::text as event_tier_name,
    extract(year from sd.eff_start_date)::smallint as event_year,
    sd.eff_start_date as start_date,
    sd.eff_end_date as end_date,
    case
        when sd.eff_start_date <= sd.eff_end_date
            then (sd.eff_end_date - sd.eff_start_date + 1)::integer
    end as duration_days,
    sd.country,
    sd.city,
    sd.continent_code,
    null::text as ball_sponsor,
    null::text as table_sponsor,
    coalesce(emf.has_matches, false) as has_matches,
    coalesce(emf.has_match_details, false) as has_match_details,
    false as has_commentary,
    false as has_sponsors,
    sd.season_number,
    sd.season,
    sd.is_current_season,
    sd.tie_count,
    sd.finished_tie_count,
    sd.scheduled_tie_count
from season_dates as sd
left join event_match_flags as emf
    on sd.season_number = emf.season_number
where sd.eff_start_date is not null
