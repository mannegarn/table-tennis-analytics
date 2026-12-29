{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Germany DM staged match has a match_date_local outside its edition window, shifted UTC calendar day on a date-only row, or a future finished timestamp.',
}}) }}

-- Assert every Germany DM match has a non-null local date within its edition
-- window, date-only fallback rows preserve calendar date in UTC via midday
-- Europe/Berlin anchoring, and Finished matches are not dated after fetched_at.
select
    r.rubber_id,
    r.event_year,
    r.round_code,
    r.home_player_1_name,
    r.away_player_1_name,
    r.match_date_local as match_date,
    r.start_time_local,
    (r.match_start_utc at time zone 'UTC')::date as start_date_utc_day,
    e.start_date as event_start_date,
    e.end_date as event_end_date,
    r.fetched_at
from {{ ref('stg_germany_dm__rubbers') }} as r
inner join {{ ref('stg_germany_dm__events') }} as e
    on r.event_year = e.event_year
where
    r.match_date_local is null
    or r.match_start_utc is null
    or r.match_date_local < e.start_date
    or r.match_date_local > greatest(e.end_date, e.start_date + 4)
    or (
        r.start_time_local is null
        and (r.match_start_utc at time zone 'UTC')::date <> r.match_date_local
    )
    or (
        r.game_state = 'Finished'
        and not r.is_bye
        and not r.has_schedule_slot
        and (r.fetched_at at time zone 'Europe/Berlin')::date >= e.start_date
        and r.match_start_utc > r.fetched_at
    )
