{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': 'A finished Korea match is dated after the day it was collected. Check the capped CTE in stg_korea__rubbers.sql, or an exact portal date (match_date_raw) that lies in the future.'
}}) }}

-- Assert no finished Korean match is dated after the day we collected it
-- (Asia/Seoul). Unplayed matches keep their planned date, so they are left out.
-- The event start is the earliest date a match can get, so a match on that day
-- passes even if the portal showed its result earlier.
select
    r.rubber_id,
    r.source_event_id,
    r.upstream_source,
    r.match_date_local,
    (r.fetched_at at time zone 'Asia/Seoul')::date as collected_date_local,
    e.start_date as event_start_date,
    e.end_date as event_end_date
from {{ ref('stg_korea__rubbers') }} as r
inner join {{ ref('stg_korea__events') }} as e
    on r.source_event_id = e.source_event_id
where
    r.game_state = 'Finished'
    and r.match_date_local > (r.fetched_at at time zone 'Asia/Seoul')::date
    and r.match_date_local > e.start_date
