{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack TTBL Damen team ties across legacy mytischtennis.de groups_raw +
-- matches_raw and dttb.click-tt.de clicktt_groups_raw + clicktt_matches_raw.
-- Preserves all historical ties while allowing previously scheduled ties to
-- flip to 'done' once completed on click-TT.
with legacy_schedule_ties as (
    select distinct on (btrim(m.value ->> 'meeting_id'))
        btrim(m.value ->> 'meeting_id') as meeting_id,
        g.season,
        g.group_id,
        g.competition_type,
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

clicktt_schedule_ties as (
    select distinct on (btrim(m.value ->> 'meeting_id'))
        btrim(m.value ->> 'meeting_id') as meeting_id,
        cg.season,
        cg.group_id,
        cg.competition_type,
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
        {{ jsonb_safe_bool('m.value', 'is_meeting_complete', 'false') }}
            as is_meeting_complete,
        nullif(btrim(m.value ->> 'start_date_utc'), '') as start_date_utc_raw,
        nullif(btrim(m.value ->> 'date_iso'), '') as date_iso_raw,
        nullif(btrim(m.value ->> 'neutral_venue'), '') as neutral_venue,
        nullif(btrim(m.value ->> 'home_teamtable_id'), '') as home_teamtable_id,
        nullif(btrim(m.value ->> 'away_teamtable_id'), '') as away_teamtable_id,
        nullif(btrim(m.value ->> 'home_club_id'), '') as home_club_id,
        nullif(btrim(m.value ->> 'home_team_name'), '') as home_team_name,
        nullif(btrim(m.value ->> 'away_team_name'), '') as away_team_name,
        {{ jsonb_safe_bool('m.value', 'team_home_wo', 'false') }} as team_home_wo,
        {{ jsonb_safe_bool('m.value', 'team_guest_wo', 'false') }} as team_guest_wo,
        {{ jsonb_safe_int('m.value', 'matches_home', 'smallint') }} as matches_home,
        {{ jsonb_safe_int('m.value', 'matches_away', 'smallint') }} as matches_away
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
        and jsonb_typeof(m.value -> 'meeting_id') in ('string', 'number')
        and nullif(btrim(m.value ->> 'meeting_id'), '') is not null
    order by
        btrim(m.value ->> 'meeting_id') asc,
        cg.fetched_at desc,
        cg.season desc,
        cg.group_id desc
),

valid_clicktt_matches as (
    select
        cm.meeting_id,
        cm.season,
        cm.group_id,
        cm.competition_type,
        cm.meeting_state,
        cm.payload
    from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
    where
        not {{ jsonb_safe_bool('cm.payload', 'is_login_gated', 'false') }}
        and not {{ jsonb_safe_bool('cm.payload', 'is_stub_unplayed', 'false') }}
        and {{ jsonb_safe_bool('cm.payload', 'has_rubber_table', 'false') }}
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

all_meeting_keys as (
    select
        coalesce(lg.meeting_id, cg.meeting_id, cmr.meeting_id) as meeting_id,
        coalesce(lg.season, cg.season, cmr.season) as season,
        coalesce(lg.group_id, cg.group_id, cmr.group_id) as group_id,
        coalesce(
            lg.competition_type, cg.competition_type, cmr.competition_type
        ) as competition_type
    from legacy_schedule_ties as lg
    full outer join clicktt_schedule_ties as cg
        on lg.meeting_id = cg.meeting_id
    full outer join valid_clicktt_matches as cmr
        on coalesce(lg.meeting_id, cg.meeting_id) = cmr.meeting_id
),

joined as (
    select
        k.meeting_id,
        k.season,
        k.competition_type,
        case
            when k.competition_type = 'ligen' then k.season || ':league'
            when k.competition_type = 'pokalspiele' then k.season || ':pokal'
        end as source_event_id,
        k.group_id,
        gt.group_type,
        coalesce(lg.round_name, cg.round_name) as round_name,
        coalesce(
            nullif(btrim(mr.meeting_state), ''),
            nullif(btrim(cmr.meeting_state), ''),
            case
                when
                    coalesce(cg.is_meeting_complete, false)
                    or lower(coalesce(cg.sched_meeting_state, '')) = 'done'
                    then 'done'
            end,
            lg.sched_meeting_state,
            cg.sched_meeting_state
        ) as meeting_state,
        (
            coalesce(lg.is_meeting_complete, false)
            or coalesce(cg.is_meeting_complete, false)
            or cmr.meeting_id is not null
        ) as is_meeting_complete,
        (mr.meeting_id is not null or cmr.meeting_id is not null) as has_match_detail,
        (coalesce(rt.rubber_count, 0) > 0) as has_rubbers,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'start_date'), ''),
            nullif(btrim(cmr.payload -> 'header' ->> 'start_date_utc'), ''),
            cg.start_date_utc_raw,
            lg.sched_start_date_raw
        ) as start_date_raw,
        coalesce(
            nullif(btrim(cmr.payload -> 'header' ->> 'date_iso'), ''),
            cg.date_iso_raw
        ) as date_iso_fallback,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'end_date'), ''),
            nullif(btrim(cmr.payload -> 'header' ->> 'end_date_utc'), ''),
            lg.sched_end_date_raw
        ) as end_date_raw,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'label'), ''),
            lg.sched_venue_name,
            cg.neutral_venue
        ) as venue_name,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'city'), ''),
            lg.sched_venue_city
        ) as venue_city,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'zip'), ''),
            lg.sched_venue_postal_code
        ) as venue_postal_code,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'street'), ''),
            lg.sched_venue_address
        ) as venue_address,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' -> 'location' ->> 'country'), ''),
            lg.sched_venue_country
        ) as venue_country,
        coalesce(
            case
                when (mr.payload -> 'meetingReport' ->> 'total_attendances') ~ '^[0-9]+$'
                    then (mr.payload -> 'meetingReport' ->> 'total_attendances')::integer
            end,
            {{ jsonb_safe_int("cmr.payload -> 'header'", 'spectators', 'integer') }}
        ) as spectators,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home_id'), ''),
            lg.sched_home_team_id,
            case
                when cg.home_teamtable_id is not null
                    then 'clicktt:' || cg.home_teamtable_id
            end,
            case
                when
                    coalesce(
                        nullif(btrim(cmr.payload -> 'header' ->> 'home_team_name'), ''),
                        cg.home_team_name,
                        lg.sched_home_team_name
                    ) is not null
                    then
                        'clicktt:team:'
                        || k.group_id
                        || ':'
                        || coalesce(
                            nullif(btrim(cmr.payload -> 'header' ->> 'home_team_name'), ''),
                            cg.home_team_name,
                            lg.sched_home_team_name
                        )
            end
        ) as home_team_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home_club_nr'), ''),
            lg.sched_home_club_id,
            case
                when
                    coalesce(
                        nullif(btrim(cmr.payload -> 'header' ->> 'home_club_id'), ''),
                        cg.home_club_id
                    ) is not null
                    then
                        'clicktt:'
                        || coalesce(
                            nullif(btrim(cmr.payload -> 'header' ->> 'home_club_id'), ''),
                            cg.home_club_id
                        )
            end
        ) as home_club_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_home'), ''),
            nullif(btrim(cmr.payload -> 'header' ->> 'home_team_name'), ''),
            cg.home_team_name,
            lg.sched_home_team_name
        ) as home_team_name,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest_id'), ''),
            lg.sched_away_team_id,
            case
                when cg.away_teamtable_id is not null
                    then 'clicktt:' || cg.away_teamtable_id
            end,
            case
                when
                    coalesce(
                        nullif(btrim(cmr.payload -> 'header' ->> 'away_team_name'), ''),
                        cg.away_team_name,
                        lg.sched_away_team_name
                    ) is not null
                    then
                        'clicktt:team:'
                        || k.group_id
                        || ':'
                        || coalesce(
                            nullif(btrim(cmr.payload -> 'header' ->> 'away_team_name'), ''),
                            cg.away_team_name,
                            lg.sched_away_team_name
                        )
            end
        ) as away_team_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest_club_nr'), ''),
            lg.sched_away_club_id,
            case
                when nullif(btrim(cmr.payload -> 'header' ->> 'away_club_id'), '') is not null
                    then 'clicktt:' || btrim(cmr.payload -> 'header' ->> 'away_club_id')
            end
        ) as away_club_id,
        coalesce(
            nullif(btrim(mr.payload -> 'meetingReport' ->> 'team_guest'), ''),
            nullif(btrim(cmr.payload -> 'header' ->> 'away_team_name'), ''),
            cg.away_team_name,
            lg.sched_away_team_name
        ) as away_team_name,
        coalesce(
            case
                when jsonb_typeof(mr.payload -> 'meetingReport' -> 'team_home_wo') = 'boolean'
                    then (mr.payload -> 'meetingReport' ->> 'team_home_wo')::boolean
            end,
            cg.team_home_wo,
            false
        ) as team_home_wo,
        coalesce(
            case
                when jsonb_typeof(mr.payload -> 'meetingReport' -> 'team_guest_wo') = 'boolean'
                    then (mr.payload -> 'meetingReport' ->> 'team_guest_wo')::boolean
            end,
            cg.team_guest_wo,
            false
        ) as team_guest_wo,
        coalesce(
            case
                when (mr.payload -> 'meetingReport' ->> 'matches_home') ~ '^[0-9]+$'
                    then (mr.payload -> 'meetingReport' ->> 'matches_home')::smallint
            end,
            {{ jsonb_safe_int("cmr.payload -> 'header' -> 'totals'", 'matches_home', 'smallint') }},
            cg.matches_home,
            lg.sched_home_rubbers_raw
        ) as tie_home_rubbers_raw,
        coalesce(
            case
                when (mr.payload -> 'meetingReport' ->> 'matches_guest') ~ '^[0-9]+$'
                    then (mr.payload -> 'meetingReport' ->> 'matches_guest')::smallint
            end,
            {{
                jsonb_safe_int(
                    "cmr.payload -> 'header' -> 'totals'",
                    'matches_guest',
                    'smallint',
                )
            }},
            cg.matches_away,
            lg.sched_away_rubbers_raw
        ) as tie_away_rubbers_raw,
        coalesce(rt.rubber_count, 0::smallint) as rubber_count,
        coalesce(rt.finished_rubber_count, 0::smallint) as finished_rubber_count,
        coalesce(rt.home_rubbers_won, 0::smallint) as home_rubbers_won,
        coalesce(rt.away_rubbers_won, 0::smallint) as away_rubbers_won
    from all_meeting_keys as k
    left join legacy_schedule_ties as lg
        on k.meeting_id = lg.meeting_id
    left join clicktt_schedule_ties as cg
        on k.meeting_id = cg.meeting_id
    left join {{ source('ttbl_damen', 'group_targets') }} as gt
        on
            k.season = gt.season
            and k.group_id = gt.group_id
            and k.competition_type = gt.competition_type
    left join {{ source('ttbl_damen', 'matches_raw') }} as mr
        on k.meeting_id = mr.meeting_id
    left join valid_clicktt_matches as cmr
        on k.meeting_id = cmr.meeting_id
    left join rubber_totals as rt
        on k.meeting_id = rt.meeting_id
),

dated as (
    select
        j.*,
        coalesce(
            case
                when j.start_date_raw ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                    then j.start_date_raw::timestamptz
            end,
            case
                when j.date_iso_fallback ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                    then (j.date_iso_fallback::date::timestamp at time zone 'Europe/Berlin')
            end
        ) as start_date_utc,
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
