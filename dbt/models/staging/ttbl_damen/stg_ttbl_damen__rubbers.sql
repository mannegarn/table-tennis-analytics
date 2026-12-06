{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack individual TTBL Damen rubbers from matches_raw.payload.meetingReport.match.
-- Normalizes Click-TT's "nicht anwesend" (NU74837) absent-slot placeholder to NULL
-- and marks unplayed post-clinch or team-walkover 0:0 rubbers as Inactive.
with raw_rubbers as (
    select
        m.meeting_id,
        m.season,
        m.group_id,
        m.competition_type,
        case
            when m.competition_type = 'ligen' then m.season || ':league'
            when m.competition_type = 'pokalspiele' then m.season || ':pokal'
        end as source_event_id,
        rm.ord::smallint as rubber_index,
        coalesce(
            nullif(btrim(r.match_uuid), ''),
            m.meeting_id || ':' || rm.ord::text
        ) as rubber_id,
        nullif(btrim(r.match_name), '') as match_name,
        case
            when
                lower(coalesce(btrim(r.game_type), '')) = 'double'
                or coalesce(btrim(r.match_name), '') ~ '^D[0-9]'
                then 'doubles'
            else 'singles'
        end as discipline,
        coalesce(r.home_wo, false) as home_wo,
        coalesce(r.guest_wo, false) as guest_wo,
        coalesce(r.home_penalty, false) as home_penalty,
        coalesce(r.guest_penalty, false) as guest_penalty,
        r.matches_home as home_rubber_won,
        r.matches_guest as away_rubber_won,
        r.sets_home as home_sets,
        r.sets_guest as away_sets,
        r.games_home as home_points_raw,
        r.games_guest as away_points_raw,
        r.set1_home as set_1_home_score,
        r.set1_guest as set_1_away_score,
        r.set2_home as set_2_home_score,
        r.set2_guest as set_2_away_score,
        r.set3_home as set_3_home_score,
        r.set3_guest as set_3_away_score,
        r.set4_home as set_4_home_score,
        r.set4_guest as set_4_away_score,
        r.set5_home as set_5_home_score,
        r.set5_guest as set_5_away_score,
        r.mm_player11,
        r.mm_player12,
        r.mm_player21,
        r.mm_player22
    from {{ source('ttbl_damen', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'meetingReport' -> 'match') = 'array'
                    then m.payload -> 'meetingReport' -> 'match'
                else '[]'::jsonb
            end
        ) with ordinality as rm (value, ord)
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(rm.value) = 'object' then rm.value
                else '{}'::jsonb
            end
        )
            as r (
                match_uuid text,
                match_name text,
                game_type text,
                home_wo boolean,
                guest_wo boolean,
                home_penalty boolean,
                guest_penalty boolean,
                matches_home smallint,
                matches_guest smallint,
                sets_home smallint,
                sets_guest smallint,
                games_home integer,
                games_guest integer,
                set1_home smallint,
                set1_guest smallint,
                set2_home smallint,
                set2_guest smallint,
                set3_home smallint,
                set3_guest smallint,
                set4_home smallint,
                set4_guest smallint,
                set5_home smallint,
                set5_guest smallint,
                mm_player11 jsonb,
                mm_player12 jsonb,
                mm_player21 jsonb,
                mm_player22 jsonb
            )
    where jsonb_typeof(rm.value) = 'object'
),

normalized as (
    select
        rr.rubber_id,
        rr.meeting_id,
        rr.season,
        rr.group_id,
        rr.competition_type,
        rr.source_event_id,
        rr.rubber_index,
        rr.match_name,
        rr.discipline,
        case
            when
                (coalesce(rr.home_rubber_won, 0) + coalesce(rr.away_rubber_won, 0)) > 0
                or (coalesce(rr.home_sets, 0) + coalesce(rr.away_sets, 0)) > 0
                or rr.home_penalty
                or rr.guest_penalty
                then 'Finished'
            else 'Inactive'
        end as game_state,
        case
            when
                jsonb_typeof(rr.mm_player11) = 'object'
                and nullif(btrim(rr.mm_player11 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player11 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player11 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(btrim(rr.mm_player11 ->> 'person_id'), '')
        end as home_player_1_id,
        case
            when
                jsonb_typeof(rr.mm_player11) = 'object'
                and nullif(btrim(rr.mm_player11 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player11 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player11 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(rr.mm_player11 ->> 'firstname', '')
                        || ' '
                        || coalesce(rr.mm_player11 ->> 'lastname', '')
                    ),
                    ''
                )
        end as home_player_1_name,
        case
            when
                jsonb_typeof(rr.mm_player12) = 'object'
                and nullif(btrim(rr.mm_player12 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player12 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player12 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(btrim(rr.mm_player12 ->> 'person_id'), '')
        end as home_player_2_id,
        case
            when
                jsonb_typeof(rr.mm_player12) = 'object'
                and nullif(btrim(rr.mm_player12 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player12 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player12 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(rr.mm_player12 ->> 'firstname', '')
                        || ' '
                        || coalesce(rr.mm_player12 ->> 'lastname', '')
                    ),
                    ''
                )
        end as home_player_2_name,
        case
            when
                jsonb_typeof(rr.mm_player21) = 'object'
                and nullif(btrim(rr.mm_player21 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player21 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player21 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(btrim(rr.mm_player21 ->> 'person_id'), '')
        end as away_player_1_id,
        case
            when
                jsonb_typeof(rr.mm_player21) = 'object'
                and nullif(btrim(rr.mm_player21 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player21 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player21 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(rr.mm_player21 ->> 'firstname', '')
                        || ' '
                        || coalesce(rr.mm_player21 ->> 'lastname', '')
                    ),
                    ''
                )
        end as away_player_1_name,
        case
            when
                jsonb_typeof(rr.mm_player22) = 'object'
                and nullif(btrim(rr.mm_player22 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player22 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player22 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(btrim(rr.mm_player22 ->> 'person_id'), '')
        end as away_player_2_id,
        case
            when
                jsonb_typeof(rr.mm_player22) = 'object'
                and nullif(btrim(rr.mm_player22 ->> 'person_id'), '') is not null
                and nullif(btrim(rr.mm_player22 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(rr.mm_player22 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(rr.mm_player22 ->> 'firstname', '')
                        || ' '
                        || coalesce(rr.mm_player22 ->> 'lastname', '')
                    ),
                    ''
                )
        end as away_player_2_name,
        rr.home_wo,
        rr.guest_wo,
        rr.home_penalty,
        rr.guest_penalty,
        rr.home_rubber_won,
        rr.away_rubber_won,
        rr.home_sets,
        rr.away_sets,
        rr.home_points_raw,
        rr.away_points_raw,
        rr.set_1_home_score,
        rr.set_1_away_score,
        rr.set_2_home_score,
        rr.set_2_away_score,
        rr.set_3_home_score,
        rr.set_3_away_score,
        rr.set_4_home_score,
        rr.set_4_away_score,
        rr.set_5_home_score,
        rr.set_5_away_score
    from raw_rubbers as rr
)

select
    n.rubber_id,
    n.meeting_id,
    n.season,
    n.group_id,
    n.competition_type,
    n.source_event_id,
    n.rubber_index,
    n.match_name,
    n.discipline,
    n.game_state,
    n.home_player_1_id,
    n.home_player_1_name,
    n.home_player_2_id,
    n.home_player_2_name,
    n.away_player_1_id,
    n.away_player_1_name,
    n.away_player_2_id,
    n.away_player_2_name,
    n.home_wo,
    n.guest_wo,
    n.home_penalty,
    n.guest_penalty,
    n.home_rubber_won,
    n.away_rubber_won,
    n.home_sets,
    n.away_sets,
    n.home_points_raw,
    n.away_points_raw,
    n.set_1_home_score,
    n.set_1_away_score,
    n.set_2_home_score,
    n.set_2_away_score,
    n.set_3_home_score,
    n.set_3_away_score,
    n.set_4_home_score,
    n.set_4_away_score,
    n.set_5_home_score,
    n.set_5_away_score,
    case
        when n.game_state = 'Finished'
            then
                case
                    when coalesce(n.home_rubber_won, 0) > coalesce(n.away_rubber_won, 0)
                        then 'Home'
                    when coalesce(n.away_rubber_won, 0) > coalesce(n.home_rubber_won, 0)
                        then 'Away'
                    when coalesce(n.home_sets, 0) > coalesce(n.away_sets, 0) then 'Home'
                    when coalesce(n.away_sets, 0) > coalesce(n.home_sets, 0) then 'Away'
                    when
                        (n.guest_wo or n.guest_penalty)
                        and not (n.home_wo or n.home_penalty)
                        then 'Home'
                    when
                        (n.home_wo or n.home_penalty)
                        and not (n.guest_wo or n.guest_penalty)
                        then 'Away'
                end
    end as winner_side
from normalized as n
