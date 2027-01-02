{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Extract TTBL Damen teams from legacy groups_raw + matches_raw and new
-- dttb.click-tt.de clicktt_groups_raw + stg_ttbl_damen__ties.
-- Deduplicates to 1 row per team_id while avoiding duplicate click-TT team rows
-- for groups already populated in legacy groups_raw.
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

clicktt_club_by_team as (
    select distinct on (season, group_id, team_name)
        season,
        group_id,
        team_name,
        permanent_club_id
    from (
        select
            cg.season,
            cg.group_id,
            nullif(btrim(m.value ->> 'home_team_name'), '') as team_name,
            'clicktt:' || btrim(m.value ->> 'home_club_id') as permanent_club_id,
            cg.fetched_at
        from {{ source('ttbl_damen', 'clicktt_groups_raw') }} as cg
        cross join
            lateral jsonb_array_elements(
                case
                    when jsonb_typeof(cg.payload -> 'meetings') = 'array'
                        then cg.payload -> 'meetings'
                    else '[]'::jsonb
                end
            ) as m (value)
        where
            jsonb_typeof(m.value) = 'object'
            and nullif(btrim(m.value ->> 'home_team_name'), '') is not null
            and nullif(btrim(m.value ->> 'home_club_id'), '') is not null

        union all

        select
            cm.season,
            cm.group_id,
            nullif(btrim(cm.payload -> 'header' ->> 'home_team_name'), '') as team_name,
            'clicktt:' || btrim(cm.payload -> 'header' ->> 'home_club_id')
                as permanent_club_id,
            cm.fetched_at
        from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
        where
            nullif(btrim(cm.payload -> 'header' ->> 'home_team_name'), '') is not null
            and nullif(btrim(cm.payload -> 'header' ->> 'home_club_id'), '') is not null

        union all

        select
            cm.season,
            cm.group_id,
            nullif(btrim(cm.payload -> 'header' ->> 'away_team_name'), '') as team_name,
            'clicktt:' || btrim(cm.payload -> 'header' ->> 'away_club_id')
                as permanent_club_id,
            cm.fetched_at
        from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
        where
            nullif(btrim(cm.payload -> 'header' ->> 'away_team_name'), '') is not null
            and nullif(btrim(cm.payload -> 'header' ->> 'away_club_id'), '') is not null
    ) as clubs
    order by
        season asc,
        group_id asc,
        team_name asc,
        fetched_at desc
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

    union all

    select
        cg.season,
        cg.competition_type,
        cg.fetched_at,
        'clicktt:' || btrim(tm.value ->> 'teamtable_id') as team_id,
        cc.permanent_club_id,
        nullif(btrim(tm.value ->> 'team_name'), '') as team_name
    from {{ source('ttbl_damen', 'clicktt_groups_raw') }} as cg
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(cg.payload -> 'teams') = 'array'
                    then cg.payload -> 'teams'
                else '[]'::jsonb
            end
        ) as tm (value)
    left join clicktt_club_by_team as cc
        on
            cg.season = cc.season
            and cg.group_id = cc.group_id
            and nullif(btrim(tm.value ->> 'team_name'), '') = cc.team_name
    where
        jsonb_typeof(tm.value) = 'object'
        and nullif(btrim(tm.value ->> 'teamtable_id'), '') is not null
        and nullif(btrim(tm.value ->> 'team_name'), '') is not null
        and not exists (
            select 1
            from {{ source('ttbl_damen', 'groups_raw') }} as g
            where
                g.season = cg.season
                and g.group_id = cg.group_id
                and g.received_count > 0
        )

    union all

    select
        t.season,
        t.competition_type,
        coalesce(t.start_date_utc, now()) as fetched_at,
        t.home_team_id as team_id,
        t.home_club_id as permanent_club_id,
        t.home_team_name as team_name
    from {{ ref('stg_ttbl_damen__ties') }} as t
    where
        t.home_team_id like 'clicktt:%'
        and t.home_team_name is not null

    union all

    select
        t.season,
        t.competition_type,
        coalesce(t.start_date_utc, now()) as fetched_at,
        t.away_team_id as team_id,
        t.away_club_id as permanent_club_id,
        t.away_team_name as team_name
    from {{ ref('stg_ttbl_damen__ties') }} as t
    where
        t.away_team_id like 'clicktt:%'
        and t.away_team_name is not null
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
where
    t.team_id is not null
    and t.team_name is not null
order by
    t.team_id asc,
    (t.permanent_club_id is null) asc,
    (t.team_name is null) asc,
    t.fetched_at desc
