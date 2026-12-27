{{ config(meta={'review_ui_fix': {
    'kind': 'code',
    'hint': (
        'A Spanish Superdivisión tie or rubber date falls outside its season '
        'window [DATE(season_start_year, 7, 1), DATE(season_start_year + 1, '
        '7, 31)] or event date bounds.'
    )
}}) }}

-- Assert every dated Spanish Superdivisión tie and every Finished rubber sits
-- within [DATE(season_start_year, 7, 1), DATE(season_start_year + 1, 7, 31)]
-- (protecting web/ seasonOf() against shifting a season back 1 year) and
-- inside its parent stg_spain__events date bounds.
with bad_ties as (
    select
        'tie'::text as entity_type,
        t.tie_id as entity_key,
        t.source_event_id,
        t.season,
        t.match_date_local,
        (t.match_start_utc at time zone 'UTC')::date as start_date_utc_day,
        make_date(t.season_start_year::integer, 7, 1) as window_start,
        make_date(t.season_start_year::integer + 1, 7, 31) as window_end,
        e.start_date as event_start_date,
        e.end_date as event_end_date
    from {{ ref('stg_spain__ties') }} as t
    inner join {{ ref('stg_spain__events') }} as e
        on t.source_event_id = e.source_event_id
    where
        (
            t.tie_state = 'Finished'
            and (
                t.match_date_local is null
                or t.match_start_utc is null
                or (t.match_start_utc at time zone 'UTC')::date <> t.match_date_local
            )
        )
        or (
            t.match_date_local is not null
            and (
                t.match_date_local < make_date(t.season_start_year::integer, 7, 1)
                or t.match_date_local > make_date(t.season_start_year::integer + 1, 7, 31)
                or (
                    t.tie_state <> 'Cancelled'
                    and (
                        t.match_date_local < e.start_date
                        or t.match_date_local > e.end_date
                    )
                )
            )
        )
),

bad_rubbers as (
    select
        'rubber'::text as entity_type,
        r.rubber_id as entity_key,
        r.source_event_id,
        r.season,
        r.match_date_local,
        (r.match_start_utc at time zone 'UTC')::date as start_date_utc_day,
        make_date(r.season_start_year::integer, 7, 1) as window_start,
        make_date(r.season_start_year::integer + 1, 7, 31) as window_end,
        e.start_date as event_start_date,
        e.end_date as event_end_date
    from {{ ref('stg_spain__rubbers') }} as r
    inner join {{ ref('stg_spain__events') }} as e
        on r.source_event_id = e.source_event_id
    where
        r.game_state = 'Finished'
        and (
            r.match_date_local is null
            or r.match_start_utc is null
            or (r.match_start_utc at time zone 'UTC')::date <> r.match_date_local
            or r.match_date_local < make_date(r.season_start_year::integer, 7, 1)
            or r.match_date_local > make_date(r.season_start_year::integer + 1, 7, 31)
            or r.match_date_local < e.start_date
            or r.match_date_local > e.end_date
        )
)

select * from bad_ties
union all
select * from bad_rubbers
