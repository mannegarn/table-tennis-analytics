{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Extract distinct T.League teams from schedules_raw, matches_raw, and players_raw.
-- Deduplicates to 1 row per canonical team_slug.
with schedule_ties as (
    select
        s.season,
        s.season_start_year,
        s.fetched_at,
        t.value as tie_json
    from {{ source('tleague', 'schedules_raw') }} as s
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(s.payload -> 'ties') = 'array'
                    then s.payload -> 'ties'
                else '[]'::jsonb
            end
        ) as t (value)
    where jsonb_typeof(t.value) = 'object'
),

all_teams as (
    select
        nullif(btrim(st.tie_json ->> 'home_team_slug'), '') as team_slug,
        nullif(btrim(st.tie_json ->> 'home_team_name'), '') as team_name_ja,
        nullif(btrim(st.tie_json ->> 'gender'), '') as gender,
        st.season,
        st.season_start_year,
        st.fetched_at
    from schedule_ties as st

    union all

    select
        nullif(btrim(st.tie_json ->> 'away_team_slug'), '') as team_slug,
        nullif(btrim(st.tie_json ->> 'away_team_name'), '') as team_name_ja,
        nullif(btrim(st.tie_json ->> 'gender'), '') as gender,
        st.season,
        st.season_start_year,
        st.fetched_at
    from schedule_ties as st

    union all

    select
        nullif(btrim(mr.payload ->> 'home_team_slug'), '') as team_slug,
        nullif(btrim(mr.payload ->> 'home_team_name'), '') as team_name_ja,
        mr.gender,
        mr.season,
        mr.season_start_year,
        mr.fetched_at
    from {{ source('tleague', 'matches_raw') }} as mr

    union all

    select
        nullif(btrim(mr.payload ->> 'away_team_slug'), '') as team_slug,
        nullif(btrim(mr.payload ->> 'away_team_name'), '') as team_name_ja,
        mr.gender,
        mr.season,
        mr.season_start_year,
        mr.fetched_at
    from {{ source('tleague', 'matches_raw') }} as mr

    union all

    select
        nullif(btrim(pr.payload ->> 'team_slug'), '') as team_slug,
        nullif(btrim(pr.payload ->> 'team_name_ja'), '') as team_name_ja,
        null::text as gender,
        pr.season,
        pr.season_start_year,
        pr.fetched_at
    from {{ source('tleague', 'players_raw') }} as pr
    where pr.received_count > 0
),

season_bounds as (
    select
        at.team_slug,
        min(at.season_start_year) as first_season_start_year,
        max(at.season_start_year) as last_season_start_year
    from all_teams as at
    where at.team_slug is not null
    group by at.team_slug
)

select distinct on (at.team_slug)
    at.team_slug,
    at.team_name_ja,
    at.gender,
    sb.first_season_start_year::smallint as first_season_start_year,
    sb.last_season_start_year::smallint as last_season_start_year
from all_teams as at
inner join season_bounds as sb
    on at.team_slug = sb.team_slug
where at.team_slug is not null
order by
    at.team_slug asc,
    (at.gender is null) asc,
    (at.team_name_ja is null) asc,
    at.season_start_year desc,
    at.fetched_at desc
