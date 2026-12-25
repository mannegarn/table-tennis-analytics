{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Swedish competitions events (1 multi-gender seasonal event per
-- Pingisligan season 'pingisligan-YYYY-YYYY' and 1 multi-gender event per
-- Bordtennis-SM edition 'sm-YYYY').
with ttstat_tie_dates as (
    select
        s.season,
        min({{ jsonb_safe_iso_date('t.value', 'match_date_local') }})
            as min_tie_date,
        max({{ jsonb_safe_iso_date('t.value', 'match_date_local') }})
            as max_tie_date,
        max(s.fetched_at) as fetched_at
    from {{ source('sweden', 'ttstat_schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'ties') = 'array'
                    then s.payload -> 'ties'
                else '[]'::jsonb
            end
        ) as t (value)
    where jsonb_typeof(t.value) = 'object'
    group by s.season
),

pingisligan_events as (
    select
        'pingisligan-' || st.season as source_event_id,
        'pingisligan'::text as competition_type,
        st.season,
        min(st.season_start_year)::smallint as event_year,
        'Pingisligan ' || st.season as event_name,
        'National League'::text as event_type,
        'Pingisligan'::text as event_tier_name,
        coalesce(
            td.min_tie_date,
            make_date(min(st.season_start_year)::integer, 9, 1)
        ) as start_date,
        coalesce(
            td.max_tie_date,
            make_date(min(st.season_start_year)::integer + 1, 5, 1)
        ) as end_date,
        bool_or(st.is_current_season) as is_current_season,
        td.fetched_at
    from {{ source('sweden', 'ttstat_season_targets') }} as st
    left join ttstat_tie_dates as td
        on st.season = td.season
    group by
        st.season,
        td.min_tie_date,
        td.max_tie_date,
        td.fetched_at
),

sm_events as (
    select
        'sm-' || e.event_year::text as source_event_id,
        'sm'::text as competition_type,
        e.event_year::text as season,
        e.event_year::smallint as event_year,
        'Bordtennis-SM ' || e.event_year::text as event_name,
        'National Championships'::text as event_type,
        'Swedish Championships'::text as event_tier_name,
        coalesce(e.start_date, make_date(e.event_year::integer, 3, 1)) as start_date,
        coalesce(e.end_date, e.start_date, make_date(e.event_year::integer, 3, 4))
            as end_date,
        coalesce(e.end_date >= current_date, false) as is_current_season,
        max(cm.fetched_at) as fetched_at
    from {{ source('sweden', 'sbtf_event_targets') }} as e
    left join {{ source('sweden', 'sbtf_category_matches_raw') }} as cm
        on e.event_id = cm.event_id
    group by
        e.event_id,
        e.event_year,
        e.start_date,
        e.end_date
)

select * from pingisligan_events
union all
select * from sm_events
