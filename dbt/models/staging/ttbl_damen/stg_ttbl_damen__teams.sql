{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Extract TTBL Damen teams from groups_raw schedules and matches_raw reports.
-- Deduplicates to 1 row per team_id (RegularSeason + PlayOff share team_id;
-- League vs Pokal assign distinct team_ids to the same permanent_club_id).
with schedule_meetings as (
    select
        g.season,
        g.competition_type,
        g.fetched_at,
        m.value as meeting_json
    from {{ source('ttbl_damen', 'groups_raw') }} as g
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(g.payload -> 'data' -> 'meetings') = 'array'
                    then g.payload -> 'data' -> 'meetings'
                else '[]'::jsonb
            end
        ) as bucket (value)
    cross join
        lateral jsonb_each(
            case
                when jsonb_typeof(bucket.value) = 'object' then bucket.value
                else '{}'::jsonb
            end
        ) as entry (key, value)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(entry.value) = 'array' then entry.value
                else '[]'::jsonb
            end
        ) as m (value)
    where jsonb_typeof(m.value) = 'object'
),

all_teams as (
    select
        sm.season,
        sm.competition_type,
        sm.fetched_at,
        nullif(btrim(sm.meeting_json ->> 'team_home_id'), '') as team_id,
        nullif(btrim(sm.meeting_json ->> 'team_home_club_id'), '') as permanent_club_id,
        nullif(btrim(sm.meeting_json ->> 'team_home'), '') as team_name
    from schedule_meetings as sm

    union all

    select
        sm.season,
        sm.competition_type,
        sm.fetched_at,
        nullif(btrim(sm.meeting_json ->> 'team_away_id'), '') as team_id,
        nullif(btrim(sm.meeting_json ->> 'team_away_club_id'), '') as permanent_club_id,
        nullif(btrim(sm.meeting_json ->> 'team_away'), '') as team_name
    from schedule_meetings as sm

    union all

    select
        mr.season,
        mr.competition_type,
        mr.fetched_at,
        nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home_id'), '') as team_id,
        nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home_club_nr'), '')
            as permanent_club_id,
        nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home'), '') as team_name
    from {{ source('ttbl_damen', 'matches_raw') }} as mr

    union all

    select
        mr.season,
        mr.competition_type,
        mr.fetched_at,
        nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest_id'), '') as team_id,
        nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest_club_nr'), '')
            as permanent_club_id,
        nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest'), '') as team_name
    from {{ source('ttbl_damen', 'matches_raw') }} as mr
)

select distinct on (t.team_id)
    t.team_id,
    t.season,
    t.competition_type,
    case
        when t.competition_type = 'ligen' then t.season || ':league'
        when t.competition_type = 'pokalspiele' then t.season || ':pokal'
    end as source_event_id,
    t.permanent_club_id,
    t.team_name
from all_teams as t
where t.team_id is not null
order by
    t.team_id asc,
    (t.permanent_club_id is null) asc,
    (t.team_name is null) asc,
    t.fetched_at desc
