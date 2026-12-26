{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A Korea match date fell outside its logical event window or shifted calendar date on UTC conversion. Check KST timestamp anchoring in stg_korea__rubbers.sql.'
}}) }}

-- Assert every Korean match in stg_korea__rubbers has match_date_local inside
-- its logical event window (+/- 1 day) AND preserves the exact same calendar
-- date after UTC conversion (UTC+9 guard).
select
    r.rubber_id,
    r.source_event_id,
    r.upstream_source,
    r.match_date_local,
    (r.start_date_utc at time zone 'UTC')::date as start_date_utc_day,
    e.start_date as event_start_date,
    e.end_date as event_end_date
from {{ ref('stg_korea__rubbers') }} as r
inner join {{ ref('stg_korea__events') }} as e
    on r.source_event_id = e.source_event_id
where
    r.match_date_local is null
    or r.start_date_utc is null
    or (r.start_date_utc at time zone 'UTC')::date <> r.match_date_local
    or r.match_date_local < e.start_date - interval '1 day'
    or r.match_date_local > e.end_date + interval '1 day'
