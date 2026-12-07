{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack T.League team ties from schedules_raw enriched with matches_raw
-- detail payloads and aggregated rubber totals.
with schedule_ties as (
    select distinct on (btrim(t.value ->> 'tie_id'))
        btrim(t.value ->> 'tie_id') as tie_id,
        s.season,
        s.season_start_year,
        s.season as source_event_id,
        nullif(btrim(t.value ->> 'gender'), '') as gender,
        nullif(btrim(t.value ->> 'stage'), '') as stage,
        nullif(btrim(t.value ->> 'round_label'), '') as round_label,
        coalesce((t.value ->> 'is_finished')::boolean, false) as is_finished,
        nullif(btrim(t.value ->> 'date_local'), '')::date as sched_date_local,
        nullif(btrim(t.value ->> 'start_time_local'), '') as sched_start_time_local,
        nullif(btrim(t.value ->> 'venue'), '') as sched_venue,
        nullif(btrim(t.value ->> 'home_team_slug'), '') as sched_home_team_slug,
        nullif(btrim(t.value ->> 'home_team_name'), '') as sched_home_team_name,
        nullif(btrim(t.value ->> 'away_team_slug'), '') as sched_away_team_slug,
        nullif(btrim(t.value ->> 'away_team_name'), '') as sched_away_team_name,
        nullif(btrim(t.value ->> 'home_seed_label'), '') as home_seed_label,
        nullif(btrim(t.value ->> 'away_seed_label'), '') as away_seed_label,
        case
            when (t.value ->> 'home_score') ~ '^[0-9]+$'
                then (t.value ->> 'home_score')::smallint
        end as sched_home_score,
        case
            when (t.value ->> 'away_score') ~ '^[0-9]+$'
                then (t.value ->> 'away_score')::smallint
        end as sched_away_score,
        s.fetched_at as schedule_fetched_at
    from {{ source('tleague', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'ties') = 'array'
                    then s.payload -> 'ties'
                else '[]'::jsonb
            end
        ) as t (value)
    where
        jsonb_typeof(t.value) = 'object'
        and btrim(t.value ->> 'tie_id') ~ '^[1-9][0-9]*$'
    order by
        btrim(t.value ->> 'tie_id') asc,
        s.season_start_year desc,
        s.fetched_at desc
),

rubber_totals as (
    select
        m.tie_id,
        count(*)::smallint as rubber_count,
        count(*) filter (
            where coalesce((r.value ->> 'is_played')::boolean, false)
        )::smallint as played_rubber_count,
        count(*) filter (
            where coalesce((r.value ->> 'is_played')::boolean, false)
            and coalesce((r.value ->> 'home_games_won')::integer, 0)
            > coalesce((r.value ->> 'away_games_won')::integer, 0)
        )::smallint as home_rubbers_won,
        count(*) filter (
            where coalesce((r.value ->> 'is_played')::boolean, false)
            and coalesce((r.value ->> 'away_games_won')::integer, 0)
            > coalesce((r.value ->> 'home_games_won')::integer, 0)
        )::smallint as away_rubbers_won
    from {{ source('tleague', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'rubbers') = 'array'
                    then m.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    where jsonb_typeof(r.value) = 'object'
    group by m.tie_id
)

select
    st.tie_id,
    st.tie_id::integer as tie_id_num,
    st.season,
    st.season_start_year::smallint as season_start_year,
    st.source_event_id,
    st.gender,
    st.stage,
    st.round_label,
    st.is_finished,
    (mr.tie_id is not null) as has_match_detail,
    coalesce(
        nullif(btrim(mr.payload ->> 'date_local'), '')::date,
        st.sched_date_local
    ) as match_date_local,
    coalesce(
        nullif(btrim(mr.payload ->> 'start_time_local'), ''),
        st.sched_start_time_local
    ) as start_time_local,
    nullif(btrim(mr.payload ->> 'end_time_local'), '') as end_time_local,
    coalesce(
        nullif(btrim(mr.payload ->> 'venue'), ''),
        st.sched_venue
    ) as venue,
    case
        when (mr.payload ->> 'attendance') ~ '^[0-9]+$'
            then (mr.payload ->> 'attendance')::integer
    end as attendance,
    coalesce(
        nullif(btrim(mr.payload ->> 'home_team_slug'), ''),
        st.sched_home_team_slug
    ) as home_team_slug,
    coalesce(
        nullif(btrim(mr.payload ->> 'home_team_name'), ''),
        st.sched_home_team_name
    ) as home_team_name,
    coalesce(
        nullif(btrim(mr.payload ->> 'away_team_slug'), ''),
        st.sched_away_team_slug
    ) as away_team_slug,
    coalesce(
        nullif(btrim(mr.payload ->> 'away_team_name'), ''),
        st.sched_away_team_name
    ) as away_team_name,
    st.home_seed_label,
    st.away_seed_label,
    coalesce(
        case
            when (mr.payload ->> 'home_score') ~ '^[0-9]+$'
                then (mr.payload ->> 'home_score')::smallint
        end,
        st.sched_home_score
    ) as home_score,
    coalesce(
        case
            when (mr.payload ->> 'away_score') ~ '^[0-9]+$'
                then (mr.payload ->> 'away_score')::smallint
        end,
        st.sched_away_score
    ) as away_score,
    coalesce(rt.rubber_count, 0)::smallint as rubber_count,
    coalesce(rt.played_rubber_count, 0)::smallint as played_rubber_count,
    rt.home_rubbers_won,
    rt.away_rubbers_won,
    coalesce(
        case
            when jsonb_typeof(mr.payload -> 'bench_players') = 'array'
                then jsonb_array_length(mr.payload -> 'bench_players')
        end,
        0
    )::smallint as bench_player_count,
    st.schedule_fetched_at,
    mr.fetched_at as match_fetched_at
from schedule_ties as st
left join {{ source('tleague', 'matches_raw') }} as mr
    on st.tie_id = mr.tie_id
left join rubber_totals as rt
    on st.tie_id = rt.tie_id
