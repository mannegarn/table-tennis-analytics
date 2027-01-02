{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack TTBL Damen player appearances from legacy matches_raw and new
-- dttb.click-tt.de clicktt_matches_raw (strictly where meeting_id is not already
-- in matches_raw). Excludes absent-slot placeholders (NU74837 / "nicht anwesend"
-- / is_absent) and deduplicates to 1 row per (season, competition_type,
-- person_id, team_id) while preserving each group's true latest_match_start_utc.
with legacy_player_slots as (
    select
        m.meeting_id,
        m.season,
        m.competition_type,
        case
            when m.competition_type = 'ligen' then m.season || ':league'
            when m.competition_type = 'pokalspiele' then m.season || ':pokal'
        end as source_event_id,
        m.fetched_at,
        nullif(btrim(m.payload -> 'meetingReport' ->> 'start_date'), '') as match_start_raw,
        case
            when
                nullif(btrim(m.payload -> 'meetingReport' ->> 'start_date'), '')
                ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                then
                    nullif(
                        btrim(m.payload -> 'meetingReport' ->> 'start_date'), ''
                    )::timestamptz
        end as match_start_utc,
        nullif(btrim(slot.team_id), '') as team_id,
        nullif(btrim(slot.team_name), '') as team_name,
        nullif(btrim(slot.player_json ->> 'person_id'), '') as person_id,
        nullif(btrim(slot.player_json ->> 'player_id'), '') as player_id,
        nullif(btrim(slot.player_json ->> 'firstname'), '') as first_name,
        nullif(btrim(slot.player_json ->> 'lastname'), '') as last_name,
        nullif(btrim(slot.player_json ->> 'nationality'), '') as nationality,
        case
            when (slot.player_json ->> 'fed_rank') ~ '^[1-9][0-9]*$'
                then (slot.player_json ->> 'fed_rank')::integer
        end as fed_rank,
        case
            when jsonb_typeof(slot.player_json -> 'like_native') = 'boolean'
                then (slot.player_json ->> 'like_native')::boolean
        end as like_native,
        nullif(btrim(slot.player_json ->> 'foreigner_type'), '') as foreigner_type
    from {{ source('ttbl_damen', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'meetingReport' -> 'match') = 'array'
                    then m.payload -> 'meetingReport' -> 'match'
                else '[]'::jsonb
            end
        ) as rm (value)
    cross join
        lateral (
            values
                (
                    rm.value -> 'mm_player11',
                    m.payload -> 'meetingReport' ->> 'team_home_id',
                    m.payload -> 'meetingReport' ->> 'team_home'
                ),
                (
                    rm.value -> 'mm_player12',
                    m.payload -> 'meetingReport' ->> 'team_home_id',
                    m.payload -> 'meetingReport' ->> 'team_home'
                ),
                (
                    rm.value -> 'mm_player21',
                    m.payload -> 'meetingReport' ->> 'team_guest_id',
                    m.payload -> 'meetingReport' ->> 'team_guest'
                ),
                (
                    rm.value -> 'mm_player22',
                    m.payload -> 'meetingReport' ->> 'team_guest_id',
                    m.payload -> 'meetingReport' ->> 'team_guest'
                )
        ) as slot (player_json, team_id, team_name)
    where
        jsonb_typeof(rm.value) = 'object'
        and jsonb_typeof(slot.player_json) = 'object'
),

clicktt_player_slots as (
    select
        cm.meeting_id,
        cm.season,
        cm.competition_type,
        case
            when cm.competition_type = 'ligen' then cm.season || ':league'
            when cm.competition_type = 'pokalspiele' then cm.season || ':pokal'
        end as source_event_id,
        cm.fetched_at,
        coalesce(
            nullif(btrim(cm.payload -> 'header' ->> 'start_date_utc'), ''),
            t.start_date_utc::text
        ) as match_start_raw,
        coalesce(
            case
                when
                    nullif(btrim(cm.payload -> 'header' ->> 'start_date_utc'), '')
                    ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}'
                    then
                        nullif(
                            btrim(cm.payload -> 'header' ->> 'start_date_utc'), ''
                        )::timestamptz
            end,
            t.start_date_utc
        ) as match_start_utc,
        coalesce(
            side.team_id,
            case
                when side.team_name is not null
                    then 'clicktt:team:' || cm.group_id || ':' || side.team_name
            end
        ) as team_id,
        side.team_name,
        case
            when
                not {{ jsonb_safe_bool('p.value', 'is_absent', 'false') }}
                and nullif(btrim(p.value ->> 'person_id'), '') is not null
                then 'clicktt:' || btrim(p.value ->> 'person_id')
        end as person_id,
        null::text as player_id,
        nullif(btrim(p.value ->> 'firstname'), '') as first_name,
        nullif(btrim(p.value ->> 'lastname'), '') as last_name,
        null::text as nationality,
        null::integer as fed_rank,
        null::boolean as like_native,
        null::text as foreigner_type
    from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
    left join {{ ref('stg_ttbl_damen__ties') }} as t
        on cm.meeting_id = t.meeting_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(cm.payload -> 'rubbers') = 'array'
                    then cm.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as rm (value)
    cross join
        lateral (
            values
                (
                    rm.value -> 'home_players',
                    t.home_team_id,
                    coalesce(
                        t.home_team_name,
                        nullif(btrim(cm.payload -> 'header' ->> 'home_team_name'), '')
                    )
                ),
                (
                    rm.value -> 'away_players',
                    t.away_team_id,
                    coalesce(
                        t.away_team_name,
                        nullif(btrim(cm.payload -> 'header' ->> 'away_team_name'), '')
                    )
                )
        ) as side (players_json, team_id, team_name)
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(side.players_json) = 'array'
                    then side.players_json
                else '[]'::jsonb
            end
        ) as p (value)
    where
        jsonb_typeof(rm.value) = 'object'
        and jsonb_typeof(p.value) = 'object'
        and not {{ jsonb_safe_bool('cm.payload', 'is_login_gated', 'false') }}
        and not {{ jsonb_safe_bool('cm.payload', 'is_stub_unplayed', 'false') }}
        and {{ jsonb_safe_bool('cm.payload', 'has_rubber_table', 'false') }}
        and not exists (
            select 1
            from {{ source('ttbl_damen', 'matches_raw') }} as mr
            where mr.meeting_id = cm.meeting_id
        )
),

all_player_slots as (
    select * from legacy_player_slots
    union all
    select * from clicktt_player_slots
),

filtered as (
    select
        ps.*,
        max(ps.match_start_utc) over (
            partition by ps.season, ps.competition_type, ps.person_id, ps.team_id
        ) as latest_match_start_utc
    from all_player_slots as ps
    where
        ps.person_id is not null
        and ps.team_id is not null
        and ps.person_id <> 'NU74837'
        and lower(coalesce(ps.last_name, '')) <> 'nicht anwesend'
)

select distinct on (f.season, f.competition_type, f.person_id, f.team_id)
    f.season,
    f.competition_type,
    f.source_event_id,
    f.person_id,
    f.player_id,
    f.team_id,
    f.team_name,
    f.first_name,
    f.last_name,
    nullif(
        btrim(coalesce(f.first_name, '') || ' ' || coalesce(f.last_name, '')),
        ''
    ) as full_name,
    f.nationality,
    f.fed_rank,
    f.like_native,
    f.foreigner_type,
    f.latest_match_start_utc,
    f.fetched_at
from filtered as f
order by
    f.season asc,
    f.competition_type asc,
    f.person_id asc,
    f.team_id asc,
    (f.fed_rank is null) asc,
    (f.nationality is null) asc,
    f.match_start_raw desc nulls last,
    f.fetched_at desc,
    f.meeting_id desc
