{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A USA match date fell outside its tournament window, shifted date on '
        'UTC conversion, or was estimated after fetched_at for a Finished '
        'match. Check timestamp anchoring and fetched_at capping in '
        'stg_usa__rubbers.sql.'
    ),
}}) }}

-- Assert every USA match in stg_usa__rubbers has match_date_local inside its
-- tournament window, preserves the exact same calendar date after UTC
-- conversion, and never places a Finished match in the future relative to
-- fetched_at when fetched on or after event start.
select
    r.rubber_id,
    r.source_event_id,
    r.game_state,
    r.match_date_local,
    (r.start_date_utc at time zone 'UTC')::date as start_date_utc_day,
    r.start_date_utc,
    r.fetched_at,
    e.start_date as event_start_date,
    e.end_date as event_end_date,
    e.event_timezone
from {{ ref('stg_usa__rubbers') }} as r
inner join {{ ref('stg_usa__events') }} as e
    on r.tournament_id = e.tournament_id
where
    r.match_date_local is null
    or r.start_date_utc is null
    or (r.start_date_utc at time zone 'UTC')::date <> r.match_date_local
    or r.match_date_local < e.start_date
    or r.match_date_local > e.end_date
    or (
        r.game_state = 'Finished'
        and (r.fetched_at at time zone e.event_timezone)
        >= e.start_date::timestamp
        and r.start_date_utc > r.fetched_at
    )
