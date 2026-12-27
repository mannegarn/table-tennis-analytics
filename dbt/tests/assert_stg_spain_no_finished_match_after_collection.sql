{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A Finished Spanish Superdivisión rubber is dated after the local '
        'Europe/Madrid date it was collected. Inspect the raw tie date in '
        'jornadas_raw or listapar_weeks_raw.'
    )
}}) }}

-- Assert no Finished Spanish rubber is dated after the day it was collected
-- (Europe/Madrid). Unplayed ties keep their scheduled date and are excluded.
select
    r.rubber_id,
    r.tie_id,
    r.source_event_id,
    r.collection_mode,
    r.match_date_local,
    (r.fetched_at at time zone 'Europe/Madrid')::date as collected_date_local,
    e.start_date as event_start_date,
    e.end_date as event_end_date
from {{ ref('stg_spain__rubbers') }} as r
inner join {{ ref('stg_spain__events') }} as e
    on r.source_event_id = e.source_event_id
where
    r.game_state = 'Finished'
    and r.match_date_local > (r.fetched_at at time zone 'Europe/Madrid')::date
