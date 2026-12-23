{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- One row per per-season Polish club (team_id) with venue, table/ball/flooring
-- equipment from teams_raw and standings from schedules_raw. Falls back to
-- team references in schedules_raw and matches_raw if a club page has not yet
-- been fetched.
with standings_raw as (
    select
        {{ jsonb_safe_int('st.value', 'team_id', 'bigint', positive_only=true) }} as team_id,
        s.league_id,
        s.season,
        s.season_start_year::smallint as season_start_year,
        s.division,
        nullif(btrim(st.value ->> 'team_name'), '') as team_name,
        {{ jsonb_safe_int('st.value', 'rank', 'smallint', positive_only=true) }} as standings_rank,
        nullif(btrim(st.value ->> 'zone_label'), '') as standings_zone_label,
        {{ jsonb_safe_int('st.value', 'matches_played', 'smallint') }} as standings_matches_played,
        {{ jsonb_safe_int('st.value', 'wins', 'smallint') }} as standings_wins,
        {{ jsonb_safe_int('st.value', 'losses', 'smallint') }} as standings_losses,
        {{ jsonb_safe_int('st.value', 'rubbers_for', 'smallint') }} as standings_rubbers_for,
        {{ jsonb_safe_int('st.value', 'rubbers_against', 'smallint') }}
            as standings_rubbers_against,
        {{ jsonb_safe_int('st.value', 'points', 'smallint') }} as standings_points,
        st.ord as row_ord,
        s.fetched_at
    from {{ source('pl_superliga', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'standings') = 'array'
                    then s.payload -> 'standings'
                else '[]'::jsonb
            end
        ) with ordinality as st (value, ord)
    where jsonb_typeof(st.value) = 'object'
),

standings_rows as (
    select distinct on (team_id)
        team_id,
        league_id,
        season,
        season_start_year,
        division,
        team_name,
        standings_rank,
        standings_zone_label,
        standings_matches_played,
        standings_wins,
        standings_losses,
        standings_rubbers_for,
        standings_rubbers_against,
        standings_points,
        fetched_at
    from standings_raw
    where team_id is not null
    order by
        team_id asc,
        season_start_year desc,
        league_id desc,
        row_ord asc
),

schedule_team_refs as (
    select
        {{ jsonb_safe_int('m.value', 'home_team_id', 'bigint', positive_only=true) }} as team_id,
        s.league_id,
        s.season,
        s.season_start_year::smallint as season_start_year,
        s.division,
        nullif(btrim(m.value ->> 'home_team_name'), '') as team_name,
        m.ord as row_ord,
        s.fetched_at
    from {{ source('pl_superliga', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'matches') = 'array'
                    then s.payload -> 'matches'
                else '[]'::jsonb
            end
        ) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'

    union all

    select
        {{ jsonb_safe_int('m.value', 'away_team_id', 'bigint', positive_only=true) }} as team_id,
        s.league_id,
        s.season,
        s.season_start_year::smallint as season_start_year,
        s.division,
        nullif(btrim(m.value ->> 'away_team_name'), '') as team_name,
        m.ord as row_ord,
        s.fetched_at
    from {{ source('pl_superliga', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'matches') = 'array'
                    then s.payload -> 'matches'
                else '[]'::jsonb
            end
        ) with ordinality as m (value, ord)
    where jsonb_typeof(m.value) = 'object'
),

match_team_refs as (
    select
        {{ jsonb_safe_int('mr.payload', 'home_team_id', 'bigint', positive_only=true) }} as team_id,
        mr.league_id,
        mr.season,
        mr.season_start_year::smallint as season_start_year,
        mr.division,
        nullif(btrim(mr.payload ->> 'home_team_name'), '') as team_name,
        mr.match_id as tie_ord,
        mr.fetched_at
    from {{ source('pl_superliga', 'matches_raw') }} as mr

    union all

    select
        {{ jsonb_safe_int('mr.payload', 'away_team_id', 'bigint', positive_only=true) }} as team_id,
        mr.league_id,
        mr.season,
        mr.season_start_year::smallint as season_start_year,
        mr.division,
        nullif(btrim(mr.payload ->> 'away_team_name'), '') as team_name,
        mr.match_id as tie_ord,
        mr.fetched_at
    from {{ source('pl_superliga', 'matches_raw') }} as mr
),

team_candidates as (
    select
        t.team_id,
        1::smallint as source_rank,
        t.league_id,
        t.season,
        t.season_start_year::smallint as season_start_year,
        t.division,
        nullif(btrim(t.payload ->> 'team_name'), '') as team_name,
        nullif(btrim(t.payload ->> 'table_model'), '') as table_model,
        nullif(btrim(t.payload ->> 'ball_model'), '') as ball_model,
        nullif(btrim(t.payload ->> 'flooring'), '') as flooring,
        nullif(btrim(t.payload ->> 'venue_address'), '') as venue_address,
        coalesce(
            case
                when jsonb_typeof(t.payload -> 'roster') = 'array'
                    then jsonb_array_length(t.payload -> 'roster')
            end,
            0
        )::smallint as roster_count,
        0::bigint as sort_tiebreaker,
        t.fetched_at
    from {{ source('pl_superliga', 'teams_raw') }} as t

    union all

    select
        sr.team_id,
        2::smallint as source_rank,
        sr.league_id,
        sr.season,
        sr.season_start_year,
        sr.division,
        sr.team_name,
        null::text as table_model,
        null::text as ball_model,
        null::text as flooring,
        null::text as venue_address,
        0::smallint as roster_count,
        0::bigint as sort_tiebreaker,
        sr.fetched_at
    from standings_rows as sr

    union all

    select
        str.team_id,
        3::smallint as source_rank,
        str.league_id,
        str.season,
        str.season_start_year,
        str.division,
        str.team_name,
        null::text as table_model,
        null::text as ball_model,
        null::text as flooring,
        null::text as venue_address,
        0::smallint as roster_count,
        str.row_ord::bigint as sort_tiebreaker,
        str.fetched_at
    from schedule_team_refs as str
    where str.team_id is not null

    union all

    select
        mtr.team_id,
        4::smallint as source_rank,
        mtr.league_id,
        mtr.season,
        mtr.season_start_year,
        mtr.division,
        mtr.team_name,
        null::text as table_model,
        null::text as ball_model,
        null::text as flooring,
        null::text as venue_address,
        0::smallint as roster_count,
        mtr.tie_ord as sort_tiebreaker,
        mtr.fetched_at
    from match_team_refs as mtr
    where mtr.team_id is not null
),

deduped_teams as (
    select distinct on (team_id)
        team_id,
        league_id,
        season,
        season_start_year,
        division,
        team_name,
        table_model,
        ball_model,
        flooring,
        venue_address,
        roster_count,
        fetched_at
    from team_candidates
    where team_id is not null
    order by
        team_id asc,
        source_rank asc,
        (team_name is null) asc,
        season_start_year desc,
        league_id desc,
        sort_tiebreaker asc,
        team_name asc nulls last
)

select
    dt.team_id,
    dt.team_id::text as team_id_text,
    dt.league_id,
    dt.league_id::text as source_event_id,
    dt.season,
    dt.season_start_year,
    dt.division,
    case dt.division
        when 'men_superliga' then 'men'
        when 'women_ekstraklasa' then 'women'
    end as gender,
    coalesce(dt.team_name, sr.team_name) as team_name,
    dt.table_model,
    dt.ball_model,
    dt.flooring,
    dt.venue_address,
    dt.roster_count,
    sr.standings_rank,
    sr.standings_zone_label,
    sr.standings_matches_played,
    sr.standings_wins,
    sr.standings_losses,
    sr.standings_rubbers_for,
    sr.standings_rubbers_against,
    sr.standings_points,
    dt.fetched_at
from deduped_teams as dt
left join standings_rows as sr
    on dt.team_id = sr.team_id
