{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A multisport team tie or rubber date falls outside its parent event '
        'date window or shifts calendar day when converted to UTC.'
    )
}}) }}

-- Assert every multisport team tie and match/rubber has a non-null local date
-- inside [e.event_start_date, e.event_end_date] and that
-- (start_date_utc AT TIME ZONE 'UTC')::date equals match_date_local
-- (verifying midday local anchoring for date-only rows).
with bad_ties as (
    select
        'tie'::text as entity_type,
        t.tie_id as entity_key,
        t.event_key,
        t.match_date_local,
        (t.start_date_utc at time zone 'UTC')::date as start_date_utc_day,
        e.event_start_date,
        e.event_end_date
    from {{ ref('stg_multisport__ties') }} as t
    inner join {{ ref('stg_multisport__events') }} as e
        on t.event_key = e.event_key
    where
        t.match_date_local is null
        or t.start_date_utc is null
        or (
            t.match_time_local is null
            and (t.start_date_utc at time zone 'UTC')::date <> t.match_date_local
        )
        or t.match_date_local < e.event_start_date
        or t.match_date_local > e.event_end_date
),

bad_rubbers as (
    select
        'rubber'::text as entity_type,
        r.rubber_id as entity_key,
        r.event_key,
        r.match_date_local,
        (r.start_date_utc at time zone 'UTC')::date as start_date_utc_day,
        e.event_start_date,
        e.event_end_date
    from {{ ref('stg_multisport__rubbers') }} as r
    inner join {{ ref('stg_multisport__events') }} as e
        on r.event_key = e.event_key
    where
        r.match_date_local is null
        or r.start_date_utc is null
        or (
            r.match_time_local is null
            and (r.start_date_utc at time zone 'UTC')::date <> r.match_date_local
        )
        or r.match_date_local < e.event_start_date
        or r.match_date_local > e.event_end_date
)

select * from bad_ties
union all
select * from bad_rubbers
