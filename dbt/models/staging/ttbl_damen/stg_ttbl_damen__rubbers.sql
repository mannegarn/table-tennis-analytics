{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack individual TTBL Damen rubbers from legacy mytischtennis.de matches_raw
-- and dttb.click-tt.de clicktt_matches_raw. Historical matches_raw strictly wins
-- on overlapping meeting_id (preserving match_uuid, NU... IDs, and active score
-- overrides); new click-TT meetings emit meeting_id:rubber_index and
-- 'clicktt:<person_id>' IDs. Absent-slot placeholders (NU74837 / "nicht
-- anwesend" / is_absent) normalize to NULL and unplayed 0:0 rubbers stay Inactive.
with legacy_raw_rubbers as (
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

legacy_normalized as (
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
        rr.set_5_away_score,
        'mytischtennis'::text as rubber_source
    from legacy_raw_rubbers as rr
),

clicktt_raw_rubbers as (
    select
        cm.meeting_id,
        cm.season,
        cm.group_id,
        cm.competition_type,
        case
            when cm.competition_type = 'ligen' then cm.season || ':league'
            when cm.competition_type = 'pokalspiele' then cm.season || ':pokal'
        end as source_event_id,
        coalesce(
            {{ jsonb_safe_int('rm.value', 'rubber_index', 'smallint', true) }},
            rm.ord::smallint
        ) as rubber_index,
        nullif(btrim(rm.value ->> 'match_name'), '') as match_name,
        case
            when
                lower(coalesce(btrim(rm.value ->> 'game_type'), '')) = 'double'
                or coalesce(btrim(rm.value ->> 'match_name'), '') ~ '^D[0-9]'
                then 'doubles'
            else 'singles'
        end as discipline,
        {{ jsonb_safe_bool('rm.value', 'home_wo', 'false') }} as home_wo,
        {{ jsonb_safe_bool('rm.value', 'guest_wo', 'false') }} as guest_wo,
        false as home_penalty,
        false as guest_penalty,
        {{ jsonb_safe_int('rm.value', 'matches_home', 'smallint') }} as home_rubber_won,
        {{ jsonb_safe_int('rm.value', 'matches_guest', 'smallint') }} as away_rubber_won,
        {{ jsonb_safe_int('rm.value', 'sets_home', 'smallint') }} as home_sets,
        {{ jsonb_safe_int('rm.value', 'sets_guest', 'smallint') }} as away_sets,
        {{ jsonb_safe_int('rm.value', 'games_home', 'integer') }} as home_points_raw,
        {{ jsonb_safe_int('rm.value', 'games_guest', 'integer') }} as away_points_raw,
        {{ jsonb_safe_int('rm.value', 'set1_home', 'smallint') }} as set_1_home_score,
        {{ jsonb_safe_int('rm.value', 'set1_guest', 'smallint') }} as set_1_away_score,
        {{ jsonb_safe_int('rm.value', 'set2_home', 'smallint') }} as set_2_home_score,
        {{ jsonb_safe_int('rm.value', 'set2_guest', 'smallint') }} as set_2_away_score,
        {{ jsonb_safe_int('rm.value', 'set3_home', 'smallint') }} as set_3_home_score,
        {{ jsonb_safe_int('rm.value', 'set3_guest', 'smallint') }} as set_3_away_score,
        {{ jsonb_safe_int('rm.value', 'set4_home', 'smallint') }} as set_4_home_score,
        {{ jsonb_safe_int('rm.value', 'set4_guest', 'smallint') }} as set_4_away_score,
        {{ jsonb_safe_int('rm.value', 'set5_home', 'smallint') }} as set_5_home_score,
        {{ jsonb_safe_int('rm.value', 'set5_guest', 'smallint') }} as set_5_away_score,
        case
            when jsonb_typeof(rm.value -> 'home_players') = 'array'
                then rm.value -> 'home_players' -> 0
        end as hp1,
        case
            when jsonb_typeof(rm.value -> 'home_players') = 'array'
                then rm.value -> 'home_players' -> 1
        end as hp2,
        case
            when jsonb_typeof(rm.value -> 'away_players') = 'array'
                then rm.value -> 'away_players' -> 0
        end as ap1,
        case
            when jsonb_typeof(rm.value -> 'away_players') = 'array'
                then rm.value -> 'away_players' -> 1
        end as ap2
    from {{ source('ttbl_damen', 'clicktt_matches_raw') }} as cm
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(cm.payload -> 'rubbers') = 'array'
                    then cm.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) with ordinality as rm (value, ord)
    where
        jsonb_typeof(rm.value) = 'object'
        and not {{ jsonb_safe_bool('cm.payload', 'is_login_gated', 'false') }}
        and not {{ jsonb_safe_bool('cm.payload', 'is_stub_unplayed', 'false') }}
        and {{ jsonb_safe_bool('cm.payload', 'has_rubber_table', 'false') }}
        and not exists (
            select 1
            from {{ source('ttbl_damen', 'matches_raw') }} as mr
            where mr.meeting_id = cm.meeting_id
        )
),

clicktt_normalized as (
    select
        cr.meeting_id || ':' || cr.rubber_index::text as rubber_id,
        cr.meeting_id,
        cr.season,
        cr.group_id,
        cr.competition_type,
        cr.source_event_id,
        cr.rubber_index,
        cr.match_name,
        cr.discipline,
        case
            when
                (coalesce(cr.home_rubber_won, 0) + coalesce(cr.away_rubber_won, 0)) > 0
                or (coalesce(cr.home_sets, 0) + coalesce(cr.away_sets, 0)) > 0
                or cr.home_penalty
                or cr.guest_penalty
                then 'Finished'
            else 'Inactive'
        end as game_state,
        case
            when
                jsonb_typeof(cr.hp1) = 'object'
                and not {{ jsonb_safe_bool('cr.hp1', 'is_absent', 'false') }}
                and nullif(btrim(cr.hp1 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.hp1 ->> 'lastname'), '')) <> 'nicht anwesend'
                then 'clicktt:' || btrim(cr.hp1 ->> 'person_id')
        end as home_player_1_id,
        case
            when
                jsonb_typeof(cr.hp1) = 'object'
                and not {{ jsonb_safe_bool('cr.hp1', 'is_absent', 'false') }}
                and nullif(btrim(cr.hp1 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.hp1 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(cr.hp1 ->> 'firstname', '')
                        || ' '
                        || coalesce(cr.hp1 ->> 'lastname', '')
                    ),
                    ''
                )
        end as home_player_1_name,
        case
            when
                jsonb_typeof(cr.hp2) = 'object'
                and not {{ jsonb_safe_bool('cr.hp2', 'is_absent', 'false') }}
                and nullif(btrim(cr.hp2 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.hp2 ->> 'lastname'), '')) <> 'nicht anwesend'
                then 'clicktt:' || btrim(cr.hp2 ->> 'person_id')
        end as home_player_2_id,
        case
            when
                jsonb_typeof(cr.hp2) = 'object'
                and not {{ jsonb_safe_bool('cr.hp2', 'is_absent', 'false') }}
                and nullif(btrim(cr.hp2 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.hp2 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(cr.hp2 ->> 'firstname', '')
                        || ' '
                        || coalesce(cr.hp2 ->> 'lastname', '')
                    ),
                    ''
                )
        end as home_player_2_name,
        case
            when
                jsonb_typeof(cr.ap1) = 'object'
                and not {{ jsonb_safe_bool('cr.ap1', 'is_absent', 'false') }}
                and nullif(btrim(cr.ap1 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.ap1 ->> 'lastname'), '')) <> 'nicht anwesend'
                then 'clicktt:' || btrim(cr.ap1 ->> 'person_id')
        end as away_player_1_id,
        case
            when
                jsonb_typeof(cr.ap1) = 'object'
                and not {{ jsonb_safe_bool('cr.ap1', 'is_absent', 'false') }}
                and nullif(btrim(cr.ap1 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.ap1 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(cr.ap1 ->> 'firstname', '')
                        || ' '
                        || coalesce(cr.ap1 ->> 'lastname', '')
                    ),
                    ''
                )
        end as away_player_1_name,
        case
            when
                jsonb_typeof(cr.ap2) = 'object'
                and not {{ jsonb_safe_bool('cr.ap2', 'is_absent', 'false') }}
                and nullif(btrim(cr.ap2 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.ap2 ->> 'lastname'), '')) <> 'nicht anwesend'
                then 'clicktt:' || btrim(cr.ap2 ->> 'person_id')
        end as away_player_2_id,
        case
            when
                jsonb_typeof(cr.ap2) = 'object'
                and not {{ jsonb_safe_bool('cr.ap2', 'is_absent', 'false') }}
                and nullif(btrim(cr.ap2 ->> 'person_id'), '') is not null
                and lower(coalesce(btrim(cr.ap2 ->> 'lastname'), '')) <> 'nicht anwesend'
                then nullif(
                    btrim(
                        coalesce(cr.ap2 ->> 'firstname', '')
                        || ' '
                        || coalesce(cr.ap2 ->> 'lastname', '')
                    ),
                    ''
                )
        end as away_player_2_name,
        cr.home_wo,
        cr.guest_wo,
        cr.home_penalty,
        cr.guest_penalty,
        cr.home_rubber_won,
        cr.away_rubber_won,
        cr.home_sets,
        cr.away_sets,
        cr.home_points_raw,
        cr.away_points_raw,
        cr.set_1_home_score,
        cr.set_1_away_score,
        cr.set_2_home_score,
        cr.set_2_away_score,
        cr.set_3_home_score,
        cr.set_3_away_score,
        cr.set_4_home_score,
        cr.set_4_away_score,
        cr.set_5_home_score,
        cr.set_5_away_score,
        'clicktt'::text as rubber_source
    from clicktt_raw_rubbers as cr
),

normalized as (
    select * from legacy_normalized
    union all
    select * from clicktt_normalized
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
    end as winner_side,
    n.rubber_source
from normalized as n
