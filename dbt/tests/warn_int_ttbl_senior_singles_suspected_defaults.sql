{{ config(
    severity='warn',
    meta={
        'review_ui': {
            'tab': 'scores',
            'check_name': 'senior_singles_suspected_defaults',
            'source_system': 'ttbl',
            'key_columns': ['rubber_id'],
        }
    },
) }}

-- Surface any future PLAYED TTBL singles rubber that looks like an unlabelled
-- walkover (11-0,11-0,11-0), trailing retirement (11-x,11-0,11-0), or rapid
-- umpire-tapped 11-0 set (< 45 seconds in ttbl__fct_scoring_updates),
-- excluding verified PLAYED rubbers in review_dismissals.
with fast_bagel_rubbers as (
    select
        u.document_code as rubber_id,
        u.set_number,
        extract(
            epoch from (
                max(u.event_ts_utc) filter (where u.event_type = 'Point')
                - min(u.event_ts_utc) filter (where u.event_type = 'Point')
            )
        ) as set_duration_seconds
    from {{ ref('ttbl__fct_scoring_updates') }} as u
    inner join {{ ref('stg_ttbl__sets') }} as s
        on
            u.document_code = s.rubber_id
            and u.set_number = s.set_number
    where
        u.set_number between 1 and 5
        and (s.home_points = 0 or s.away_points = 0)
    group by
        u.document_code,
        u.set_number
    having
        count(*) filter (where u.event_type = 'Point') >= 11
        and extract(
            epoch from (
                max(u.event_ts_utc) filter (where u.event_type = 'Point')
                - min(u.event_ts_utc) filter (where u.event_type = 'Point')
            )
        ) < 45
)

select
    s.rubber_id,
    s.match_id,
    s.season,
    coalesce(
        s.start_date_local::date,
        (s.start_date_utc at time zone 'UTC')::date
    ) as match_date,
    s.rubber_number,
    s.p1_player_name,
    s.p2_player_name,
    s.overall_score_raw,
    fb.set_number as fast_bagel_set_number,
    fb.set_duration_seconds
from {{ ref('int_ttbl_senior_singles') }} as s
inner join {{ ref('stg_ttbl__rubbers') }} as r
    on s.rubber_id = r.rubber_id
left join fast_bagel_rubbers as fb
    on s.rubber_id = fb.rubber_id
where
    s.result_type = 'played'
    and (
        fb.rubber_id is not null
        or (
            r.set_2_home_score = 11
            and r.set_2_away_score = 0
            and r.set_3_home_score = 11
            and r.set_3_away_score = 0
        )
        or (
            r.set_2_home_score = 0
            and r.set_2_away_score = 11
            and r.set_3_home_score = 0
            and r.set_3_away_score = 11
        )
    )
    and not exists (
        select 1
        from {{ ref('review_dismissals') }} as d
        where
            d.check_name = 'senior_singles_suspected_defaults'
            and d.source_system = 'ttbl'
            and d.item_key = s.rubber_id::text
    )
