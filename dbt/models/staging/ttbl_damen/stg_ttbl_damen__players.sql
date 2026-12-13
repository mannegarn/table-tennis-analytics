{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack TTBL Damen player appearances from matches_raw mm_player11..mm_player22.
-- Excludes Click-TT's "nicht anwesend" (NU74837) absent-slot placeholder and
-- deduplicates to 1 row per (season, competition_type, person_id, team_id).
with player_slots as (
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
)

select distinct on (ps.season, ps.competition_type, ps.person_id, ps.team_id)
    ps.season,
    ps.competition_type,
    ps.source_event_id,
    ps.person_id,
    ps.player_id,
    ps.team_id,
    ps.team_name,
    ps.first_name,
    ps.last_name,
    nullif(
        btrim(coalesce(ps.first_name, '') || ' ' || coalesce(ps.last_name, '')),
        ''
    ) as full_name,
    ps.nationality,
    ps.fed_rank,
    ps.like_native,
    ps.foreigner_type,
    ps.fetched_at
from player_slots as ps
where
    ps.person_id is not null
    and ps.team_id is not null
    and ps.person_id <> 'NU74837'
    and lower(coalesce(ps.last_name, '')) <> 'nicht anwesend'
order by
    ps.season asc,
    ps.competition_type asc,
    ps.person_id asc,
    ps.team_id asc,
    (ps.fed_rank is null) asc,
    (ps.nationality is null) asc,
    ps.match_start_raw desc nulls last,
    ps.fetched_at desc,
    ps.meeting_id desc
