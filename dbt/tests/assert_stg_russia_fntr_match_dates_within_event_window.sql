-- Assert every FNTR rubber in stg_russia__rubbers has match_date_local inside
-- its championship window (+/- 1 day), so upstream admin date-picker typos
-- (e.g. 2020-04-16 or 2022-03-16 on 2021 Nationals) cannot leak into
-- dim_events or Glicko-2 chronology.
select
    r.rubber_id,
    r.source_event_id,
    r.match_date_local,
    e.start_date as event_start_date,
    e.end_date as event_end_date
from {{ ref('stg_russia__rubbers') }} as r
inner join {{ ref('stg_russia__events') }} as e
    on r.source_event_id = e.source_event_id
where
    r.upstream_source = 'fntr'
    and (
        r.match_date_local is null
        or r.match_date_local < e.start_date - interval '1 day'
        or r.match_date_local > e.end_date + interval '1 day'
    )
