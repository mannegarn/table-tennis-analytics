{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack TTBL Damen team ties from groups_raw schedules enriched with
-- group_targets metadata, matches_raw reports, and deduplicated rubber totals.
with schedule_ties as (
    select distinct on (btrim(m.value ->> 'meeting_id'))
        btrim(m.value ->> 'meeting_id') as meeting_id,
        g.season,
        g.group_id,
        g.competition_type,
        case
            when g.competition_type = 'ligen' then g.season || ':league'
            when g.competition_type = 'pokalspiele' then g.season || ':pokal'
        end as source_event_id,
        nullif(btrim(m.value ->> 'round_name'), '') as round_name,
        coalesce(
            nullif(
                btrim(
                    case
                        when jsonb_typeof(m.value -> 'state') = 'string'
                            then m.value ->> 'state'
                    end
                ),
                ''
            ),
            case
                when m.value -> 'is_meeting_complete' = 'true'::jsonb then 'done'
            end
        ) as sched_meeting_state,
        coalesce(
            case
                when jsonb_typeof(m.value -> 'is_meeting_complete') = 'boolean'
                    then (m.value ->> 'is_meeting_complete')::boolean
            end,
            false
        ) as is_meeting_complete,
        nullif(btrim(m.value ->> 'date'), '') as sched_start_date_raw,
        nullif(btrim(m.value ->> 'end_date'), '') as sched_end_date_raw,
        nullif(btrim(m.value -> 'location' ->> 'label'), '') as sched_venue_name,
        nullif(btrim(m.value -> 'location' ->> 'city'), '') as sched_venue_city,
        nullif(btrim(m.value -> 'location' ->> 'zip'), '') as sched_venue_postal_code,
        nullif(btrim(m.value -> 'location' ->> 'street'), '') as sched_venue_address,
        nullif(btrim(m.value -> 'location' ->> 'country'), '') as sched_venue_country,
        nullif(btrim(m.value ->> 'team_home_id'), '') as sched_home_team_id,
        nullif(btrim(m.value ->> 'team_home_club_id'), '') as sched_home_club_id,
        nullif(btrim(m.value ->> 'team_home'), '') as sched_home_team_name,
        nullif(btrim(m.value ->> 'team_away_id'), '') as sched_away_team_id,
        nullif(btrim(m.value ->> 'team_away_club_id'), '') as sched_away_club_id,
        nullif(btrim(m.value ->> 'team_away'), '') as sched_away_team_name,
        case
            when (m.value ->> 'matches_won') ~ '^[0-9]+$'
                then (m.value ->> 'matches_won')::smallint
        end as sched_home_rubbers_raw,
        case
            when (m.value ->> 'matches_lost') ~ '^[0-9]+$'
                then (m.value ->> 'matches_lost')::smallint
        end as sched_away_rubbers_raw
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
    where
        jsonb_typeof(m.value) = 'object'
        and jsonb_typeof(m.value -> 'meeting_id') in ('string', 'number')
        and nullif(btrim(m.value ->> 'meeting_id'), '') is not null
    order by
        btrim(m.value ->> 'meeting_id') asc,
        g.fetched_at desc,
        g.season desc,
        g.group_id desc
),

rubber_totals as (
    select
        r.meeting_id,
        count(*)::smallint as rubber_count,
        count(*) filter (where r.game_state = 'Finished')::smallint as finished_rubber_count,
        count(*) filter (
            where r.game_state = 'Finished' and r.winner_side = 'Home'
        )::smallint as home_rubbers_won,
        count(*) filter (
            where r.game_state = 'Finished' and r.winner_side = 'Away'
        )::smallint as away_rubbers_won
    from {{ ref('stg_ttbl_damen__rubbers') }} as r
    group by r.meeting_id
),

joined as (
    select
        st.meeting_id,
        st.season,
        st.competition_type,
        st.source_event_id,
        st.group_id,
        gt.group_type,
        st.round_name,
        coalesce(nullif(btrim(mr.meeting_state), ''), st.sched_meeting_state) as meeting_state,
        st.is_meeting_complete,
        (mr.meeting_id is not null) as has_match_detail,
        (coalesce(rt.rubber_count, 0) > 0) as has_rubbers,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'start_date'), ''),
            st.sched_start_date_raw
        ) as start_date_raw,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'end_date'), ''),
            st.sched_end_date_raw
        ) as end_date_raw,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'label'), ''),
            st.sched_venue_name
        ) as venue_name,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'city'), ''),
            st.sched_venue_city
        ) as venue_city,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'zip'), ''),
            st.sched_venue_postal_code
        ) as venue_postal_code,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'street'), ''),
            st.sched_venue_address
        ) as venue_address,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'country'), ''),
            st.sched_venue_country
        ) as venue_country,
        case
            when (mr.payload -> 'meetingReport' ->> 'total_attendances') ~ '^[0-9]+$'
                then (mr.payload -> 'meetingReport' ->> 'total_attendances')::integer
        end as spectators,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home_id'), ''),
            st.sched_home_team_id
        ) as home_team_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home_club_nr'), ''),
            st.sched_home_club_id
        ) as home_club_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home'), ''),
            st.sched_home_team_name
        ) as home_team_name,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest_id'), ''),
            st.sched_away_team_id
        ) as away_team_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest_club_nr'), ''),
            st.sched_away_club_id
        ) as away_club_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest'), ''),
            st.sched_away_team_name
        ) as away_team_name,
        coalesce(
            case
                when jsonb_typeof(mr.payload -> 'meetingReport' -> 'team_home_wo') = 'boolean'
                    then (mr.payload -> 'meetingReport' ->> 'team_home_wo')::boolean
            end,
            false
        ) as team_home_wo,
        coalesce(
            case
                when jsonb_typeof(mr.payload -> 'meetingReport' -> 'team_guest_wo') = 'boolean'
                    then (mr.payload -> 'meetingReport' ->> 'team_guest_wo')::boolean
            end,
            false
        ) as team_guest_wo,
        coalesce(
            case
                when (mr.payload -> 'meetingReport' ->> 'matches_home') ~ '^[0-9]+$'
                    then (mr.payload -> 'meetingReport' ->> 'matches_home')::smallint
            end,
            st.sched_home_rubbers_raw
        ) as tie_home_rubbers_raw,
        coalesce(
            case
                when (mr.payload -> 'meetingReport' ->> 'matches_guest') ~ '^[0-9]+$'
                    then (mr.payload -> 'meetingReport' ->> 'matches_guest')::smallint
            end,
            st.sched_away_rubbers_raw
        ) as tie_away_rubbers_raw,
        coalesce(rt.rubber_count, 0::smallint) as rubber_count,
        coalesce(rt.finished_rubber_count, 0::smallint) as finished_rubber_count,
        coalesce(rt.home_rubbers_won, 0::smallint) as home_rubbers_won,
        coalesce(rt.away_rubbers_won, 0::smallint) as away_rubbers_won
    from schedule_ties as st
    left join {{ source('ttbl_damen', 'group_targets') }} as gt
        on
            st.season = gt.season
            and st.group_id = gt.group_id
            and st.competition_type = gt.competition_type
    left join {{ source('ttbl_damen', 'matches_raw') }} as mr
        on st.meeting_id = mr.meeting_id
    left join rubber_totals as rt
        on st.meeting_id = rt.meeting_id
),

dated as (
    select
        j.*,
        case
            when j.start_date_raw ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                then j.start_date_raw::timestamptz
        end as start_date_utc,
        case
            when j.end_date_raw ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                then j.end_date_raw::timestamptz
        end as end_date_utc
    from joined as j
)

select
    d.meeting_id,
    d.season,
    d.competition_type,
    d.source_event_id,
    d.group_id,
    d.group_type,
    d.round_name,
    d.meeting_state,
    d.is_meeting_complete,
    d.has_match_detail,
    d.has_rubbers,
    d.start_date_utc,
    case
        when d.start_date_utc is not null
            then d.start_date_utc at time zone 'Europe/Berlin'
    end as start_date_local,
    d.end_date_utc,
    d.venue_name,
    d.venue_city,
    d.venue_postal_code,
    d.venue_address,
    d.venue_country,
    d.spectators,
    d.home_team_id,
    d.home_club_id,
    d.home_team_name,
    d.away_team_id,
    d.away_club_id,
    d.away_team_name,
    d.team_home_wo,
    d.team_guest_wo,
    d.tie_home_rubbers_raw,
    d.tie_away_rubbers_raw,
    d.rubber_count,
    d.finished_rubber_count,
    d.home_rubbers_won,
    d.away_rubbers_won,
    case
        when lower(coalesce(d.meeting_state, '')) = 'done' or d.is_meeting_complete
            then
                case
                    when d.team_home_wo and not d.team_guest_wo then 'Away'
                    when d.team_guest_wo and not d.team_home_wo then 'Home'
                    when d.home_rubbers_won > d.away_rubbers_won then 'Home'
                    when d.away_rubbers_won > d.home_rubbers_won then 'Away'
                    when
                        d.home_rubbers_won = d.away_rubbers_won
                        and d.finished_rubber_count > 0
                        then 'Draw'
                end
    end as winner_side
from dated as d
