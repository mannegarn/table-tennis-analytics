{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack individual TTBL rubbers (singles 1..4, doubles 5) from matches_raw.games.
-- Deduplicates 3 upstream 2022-2023 ties that contain duplicate rubber objects per index,
-- normalizes completed Pokal rubbers stuck at gameState='Active' inside Finished ties,
-- derives winner_side when null on Finished rubbers, and attributes bench/pair cards.
-- Ties with no usable rubbers in matches_raw (2023-2024 Play-off stubs) fall back to
-- official DTTB click-TT reports in clicktt_matches_raw (no cards or point stats there).
with raw_rubbers as (
    select
        m.match_id,
        m.competition,
        case
            when m.competition = 'pokal' then m.season || ':pokal'
            else m.season
        end as source_event_id,
        m.season,
        m.gameday_index,
        gm.ord as game_ord,
        nullif(btrim(g.id), '') as rubber_id,
        g.index as rubber_index,
        case
            when
                nullif(btrim(g."gameState"), '') = 'Active'
                and m.match_state = 'Finished'
                and greatest(coalesce(g."homeSets", 0), coalesce(g."awaySets", 0)) = 3
                then 'Finished'
            else nullif(btrim(g."gameState"), '')
        end as game_state,
        nullif(btrim(g."winnerSide"), '') as winner_side_raw,
        g."homeSets" as home_sets,
        g."awaySets" as away_sets,
        g."set1HomeScore" as set_1_home_score,
        g."set1AwayScore" as set_1_away_score,
        g."set2HomeScore" as set_2_home_score,
        g."set2AwayScore" as set_2_away_score,
        g."set3HomeScore" as set_3_home_score,
        g."set3AwayScore" as set_3_away_score,
        g."set4HomeScore" as set_4_home_score,
        g."set4AwayScore" as set_4_away_score,
        g."set5HomeScore" as set_5_home_score,
        g."set5AwayScore" as set_5_away_score,
        g."homePointsOnServe" as home_points_on_serve,
        g."awayPointsOnServe" as away_points_on_serve,
        g."homePointsOnReturn" as home_points_on_return,
        g."awayPointsOnReturn" as away_points_on_return,
        g."homePointsInARow" as home_points_in_a_row,
        g."awayPointsInARow" as away_points_in_a_row,
        g."homeHighestLead" as home_highest_lead,
        g."awayHighestLead" as away_highest_lead,
        g."homeLuckyPoints" as home_lucky_points,
        g."awayLuckyPoints" as away_lucky_points,
        g."homeMatchPoints" as home_match_points,
        g."awayMatchPoints" as away_match_points,
        g."homeTimeoutUsed" as home_timeout_used,
        g."awayTimeoutUsed" as away_timeout_used,
        g."homePlayer" as home_player_json,
        g."awayPlayer" as away_player_json,
        g."homeDouble" as home_double_json,
        g."awayDouble" as away_double_json,
        g.cards as cards_json,
        g."scoringUpdates" as scoring_updates_json,
        coalesce(
            jsonb_array_length(
                case
                    when jsonb_typeof(g."scoringUpdates") = 'array'
                        then g."scoringUpdates"
                end
            ),
            0
        ) as scoring_updates_count,
        array_remove(
            array[
                nullif(btrim(m.payload -> 'homePlayerOne' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'homePlayerTwo' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'homePlayerThree' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'homeSubstitutePlayerOne' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'homeSubstitutePlayerTwo' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'homeSubstitutePlayerThree' ->> 'id'), '')
            ],
            null
        ) as tie_home_roster_ids,
        array_remove(
            array[
                nullif(btrim(m.payload -> 'guestPlayerOne' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'guestPlayerTwo' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'guestPlayerThree' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'guestSubstitutePlayerOne' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'guestSubstitutePlayerTwo' ->> 'id'), ''),
                nullif(btrim(m.payload -> 'guestSubstitutePlayerThree' ->> 'id'), '')
            ],
            null
        ) as tie_away_roster_ids
    from {{ source('ttbl', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'games') = 'array'
                    then m.payload -> 'games'
                else '[]'::jsonb
            end
        ) with ordinality as gm (value, ord)
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(gm.value) = 'object' then gm.value
                else '{}'::jsonb
            end
        )
            as g (
                id text,
                index smallint,
                "gameState" text,
                "winnerSide" text,
                "homeSets" smallint,
                "awaySets" smallint,
                "set1HomeScore" smallint,
                "set1AwayScore" smallint,
                "set2HomeScore" smallint,
                "set2AwayScore" smallint,
                "set3HomeScore" smallint,
                "set3AwayScore" smallint,
                "set4HomeScore" smallint,
                "set4AwayScore" smallint,
                "set5HomeScore" smallint,
                "set5AwayScore" smallint,
                "homePointsOnServe" integer,
                "awayPointsOnServe" integer,
                "homePointsOnReturn" integer,
                "awayPointsOnReturn" integer,
                "homePointsInARow" integer,
                "awayPointsInARow" integer,
                "homeHighestLead" integer,
                "awayHighestLead" integer,
                "homeLuckyPoints" integer,
                "awayLuckyPoints" integer,
                "homeMatchPoints" integer,
                "awayMatchPoints" integer,
                "homeTimeoutUsed" integer,
                "awayTimeoutUsed" integer,
                "homePlayer" jsonb,
                "awayPlayer" jsonb,
                "homeDouble" jsonb,
                "awayDouble" jsonb,
                cards jsonb,
                "scoringUpdates" jsonb
            )
    where
        jsonb_typeof(gm.value) = 'object'
        and nullif(btrim(g.id), '') is not null
        and g.index is not null
),

deduped_rubbers as (
    select distinct on (r.match_id, r.rubber_index) r.*
    from raw_rubbers as r
    order by
        r.match_id asc,
        r.rubber_index asc,
        coalesce(r.game_state = 'Finished', false) desc,
        (coalesce(r.home_sets, 0) + coalesce(r.away_sets, 0)) desc,
        r.scoring_updates_count desc,
        r.game_ord asc
),

enriched_players as (
    select
        d.*,
        case
            when
                d.rubber_index = 5
                or jsonb_typeof(d.home_double_json) = 'object'
                or jsonb_typeof(d.away_double_json) = 'object'
                then 'doubles'
            else 'singles'
        end as discipline,
        nullif(btrim(d.home_double_json ->> 'id'), '') as home_double_id,
        nullif(btrim(d.away_double_json ->> 'id'), '') as away_double_id,
        coalesce(
            nullif(btrim(d.home_double_json -> 'leaguePlayerOne' ->> 'id'), ''),
            nullif(btrim(d.home_player_json ->> 'id'), '')
        ) as home_player_1_id,
        coalesce(
            nullif(
                btrim(
                    coalesce(d.home_double_json -> 'leaguePlayerOne' ->> 'firstName', '')
                    || ' '
                    || coalesce(d.home_double_json -> 'leaguePlayerOne' ->> 'lastName', '')
                ),
                ''
            ),
            nullif(
                btrim(
                    coalesce(d.home_player_json ->> 'firstName', '')
                    || ' '
                    || coalesce(d.home_player_json ->> 'lastName', '')
                ),
                ''
            )
        ) as home_player_1_name,
        nullif(btrim(d.home_double_json -> 'leaguePlayerTwo' ->> 'id'), '') as home_player_2_id,
        nullif(
            btrim(
                coalesce(d.home_double_json -> 'leaguePlayerTwo' ->> 'firstName', '')
                || ' '
                || coalesce(d.home_double_json -> 'leaguePlayerTwo' ->> 'lastName', '')
            ),
            ''
        ) as home_player_2_name,
        coalesce(
            nullif(btrim(d.away_double_json -> 'leaguePlayerOne' ->> 'id'), ''),
            nullif(btrim(d.away_player_json ->> 'id'), '')
        ) as away_player_1_id,
        coalesce(
            nullif(
                btrim(
                    coalesce(d.away_double_json -> 'leaguePlayerOne' ->> 'firstName', '')
                    || ' '
                    || coalesce(d.away_double_json -> 'leaguePlayerOne' ->> 'lastName', '')
                ),
                ''
            ),
            nullif(
                btrim(
                    coalesce(d.away_player_json ->> 'firstName', '')
                    || ' '
                    || coalesce(d.away_player_json ->> 'lastName', '')
                ),
                ''
            )
        ) as away_player_1_name,
        nullif(btrim(d.away_double_json -> 'leaguePlayerTwo' ->> 'id'), '') as away_player_2_id,
        nullif(
            btrim(
                coalesce(d.away_double_json -> 'leaguePlayerTwo' ->> 'firstName', '')
                || ' '
                || coalesce(d.away_double_json -> 'leaguePlayerTwo' ->> 'lastName', '')
            ),
            ''
        ) as away_player_2_name,
        coalesce(
            jsonb_array_length(
                case when jsonb_typeof(d.cards_json) = 'array' then d.cards_json end
            ),
            0
        ) as cards_total_count
    from deduped_rubbers as d
),

rubber_cards as (
    select
        ep.rubber_id,
        c.value ->> 'type' as card_type,
        coalesce(
            case
                when
                    nullif(btrim(c.value ->> 'playerId'), '') = any(
                        array_remove(
                            ep.tie_home_roster_ids
                            || ep.tie_away_roster_ids
                            || array[
                                ep.home_player_1_id,
                                ep.home_player_2_id,
                                ep.home_double_id,
                                ep.away_player_1_id,
                                ep.away_player_2_id,
                                ep.away_double_id
                            ],
                            null
                        )
                    )
                    then nullif(btrim(c.value ->> 'playerId'), '')
            end,
            (
                select nullif(btrim(su.value ->> 'playerId'), '')
                from
                    jsonb_array_elements(
                        case
                            when jsonb_typeof(ep.scoring_updates_json) = 'array'
                                then ep.scoring_updates_json
                            else '[]'::jsonb
                        end
                    ) with ordinality as su (value, ord)
                where
                    jsonb_typeof(su.value) = 'object'
                    and su.value ->> 'id' = c.value ->> 'id'
                    and nullif(btrim(su.value ->> 'playerId'), '') is not null
                order by su.ord asc
                limit 1
            )
        ) as card_player_id,
        array_remove(
            ep.tie_home_roster_ids
            || array[ep.home_player_1_id, ep.home_player_2_id, ep.home_double_id],
            null
        ) as home_roster_ids,
        array_remove(
            ep.tie_away_roster_ids
            || array[ep.away_player_1_id, ep.away_player_2_id, ep.away_double_id],
            null
        ) as away_roster_ids
    from enriched_players as ep
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(ep.cards_json) = 'array' then ep.cards_json
                else '[]'::jsonb
            end
        ) as c (value)
),

card_stats as (
    select
        rubber_id,
        count(*) filter (
            where card_type = 'Yellow' and card_player_id = any(home_roster_ids)
        )::integer as home_yellow_cards,
        count(*) filter (
            where card_type = 'Yellow' and card_player_id = any(away_roster_ids)
        )::integer as away_yellow_cards,
        count(*) filter (
            where card_type = 'YellowRed' and card_player_id = any(home_roster_ids)
        )::integer as home_yellow_red_cards,
        count(*) filter (
            where card_type = 'YellowRed' and card_player_id = any(away_roster_ids)
        )::integer as away_yellow_red_cards,
        -- Straight red cards (first seen 2026-2027, on a doubles pair).
        count(*) filter (
            where card_type = 'Red' and card_player_id = any(home_roster_ids)
        )::integer as home_red_cards,
        count(*) filter (
            where card_type = 'Red' and card_player_id = any(away_roster_ids)
        )::integer as away_red_cards
    from rubber_cards
    group by rubber_id
),

primary_final as (
    select
        ep.rubber_id,
        ep.match_id,
        ep.competition,
        ep.source_event_id,
        ep.season,
        ep.gameday_index,
        ep.rubber_index,
        ep.discipline,
        ep.game_state,
        ep.home_player_1_id,
        ep.home_player_1_name,
        ep.home_player_2_id,
        ep.home_player_2_name,
        ep.away_player_1_id,
        ep.away_player_1_name,
        ep.away_player_2_id,
        ep.away_player_2_name,
        ep.home_double_id,
        ep.away_double_id,
        ep.winner_side_raw,
        case
            when ep.game_state = 'Finished'
                then
                    coalesce(
                        case
                            when ep.home_sets > ep.away_sets then 'Home'
                            when ep.away_sets > ep.home_sets then 'Away'
                        end,
                        ep.winner_side_raw
                    )
        end as winner_side,
        ep.home_sets,
        ep.away_sets,
        ep.set_1_home_score,
        ep.set_1_away_score,
        ep.set_2_home_score,
        ep.set_2_away_score,
        ep.set_3_home_score,
        ep.set_3_away_score,
        ep.set_4_home_score,
        ep.set_4_away_score,
        ep.set_5_home_score,
        ep.set_5_away_score,
        ep.home_points_on_serve,
        ep.away_points_on_serve,
        ep.home_points_on_return,
        ep.away_points_on_return,
        ep.home_points_in_a_row,
        ep.away_points_in_a_row,
        ep.home_highest_lead,
        ep.away_highest_lead,
        ep.home_lucky_points,
        ep.away_lucky_points,
        ep.home_match_points,
        ep.away_match_points,
        ep.home_timeout_used,
        ep.away_timeout_used,
        ep.cards_total_count,
        coalesce(cs.home_yellow_cards, 0) as home_yellow_cards,
        coalesce(cs.away_yellow_cards, 0) as away_yellow_cards,
        coalesce(cs.home_yellow_red_cards, 0) as home_yellow_red_cards,
        coalesce(cs.away_yellow_red_cards, 0) as away_yellow_red_cards,
        coalesce(cs.home_red_cards, 0) as home_red_cards,
        coalesce(cs.away_red_cards, 0) as away_red_cards,
        ep.scoring_updates_count,
        'ttbl_api'::text as rubber_source
    from enriched_players as ep
    left join card_stats as cs
        on ep.rubber_id = cs.rubber_id
),

-- Verified 1-to-1 map from DTTB click-TT person_id to the TTBL league_player_id
-- of the same season. Covers every player (13 who played, 2 in unplayed slots)
-- in the 6 TTBL 2023-2024 Play-off ties. Each row was checked by hand against
-- stg_ttbl__players; no name matching is used. Keyed by season because TTBL
-- issues a new league_player_id every season.
clicktt_player_map as (
    select
        v.season,
        v.person_id,
        v.league_player_id
    from (
        values
            ('2023-2024', 'NU1079414', 'a2a119be-5ea3-426f-abe9-c8402a849ae2'),
            ('2023-2024', 'NU1409535', '068305b5-43e8-48dd-b90c-4284e764c1e3'),
            ('2023-2024', 'NU1463841', '37432ae6-61a7-4628-9912-61c4d3ad2cc3'),
            ('2023-2024', 'NU1604320', '7ff6de2d-9ca1-4e09-a2d5-4d91d59dcde0'),
            ('2023-2024', 'NU59787', 'fe3517e0-734a-402b-a7b4-306ccdf8190d'),
            ('2023-2024', 'NU1462405', 'fc0a117d-a808-4bf0-92fa-711775662812'),
            ('2023-2024', 'NU17741', '378ba747-6dc7-439a-9ecd-e63f44228519'),
            ('2023-2024', 'NU7535', '0806f4d5-0e34-4159-9ad7-eb3f07bbee23'),
            ('2023-2024', 'NU1463029', '8b0ccad9-08a3-4dc5-a03a-c1e44eae3599'),
            ('2023-2024', 'NU2108983', 'fe76bfec-d03a-4f65-8870-8d42d6cf5427'),
            ('2023-2024', 'NU982747', 'f84bc468-b5cc-4278-b037-238737053c7d'),
            ('2023-2024', 'NU1460552', 'abbd5c06-e972-4b0e-b9c2-63045fececaa'),
            ('2023-2024', 'NU1462184', 'c920c9de-c527-4774-9cc2-02505cb2ed10'),
            ('2023-2024', 'NU1578261', 'bac311dd-2bc1-44d9-a3a3-5d4236915756'),
            ('2023-2024', 'NU990342', '369f52c6-ef01-4762-8578-2dc34182f88a')
    ) as v (season, person_id, league_player_id)
),

-- Fallback: unpack official DTTB click-TT match reports only for ties where
-- matches_raw has no usable rubbers (2023-2024 Play-off stubs with games = []).
-- Absent-slot placeholders (NU74837, "nicht anwesend") become NULL players.
clicktt_raw_rubbers as (
    select
        cm.ttbl_match_id as match_id,
        cm.meeting_id::text as meeting_id,
        cm.competition,
        case
            when cm.competition = 'pokal' then cm.season || ':pokal'
            else cm.season
        end as source_event_id,
        cm.season,
        cm.gameday_index::integer as gameday_index,
        rm.ord as rubber_ord,
        coalesce(
            nullif(btrim(r.match_uuid), ''),
            'clicktt:' || cm.meeting_id::text || ':' || rm.ord::text
        ) as rubber_id,
        case
            when
                lower(coalesce(btrim(r.game_type), '')) = 'double'
                or coalesce(btrim(r.match_name), '') ~ '^D[0-9]'
                then 'doubles'
            else 'singles'
        end as discipline,
        case
            when
                (coalesce(r.matches_home, 0) + coalesce(r.matches_guest, 0)) > 0
                or (coalesce(r.sets_home, 0) + coalesce(r.sets_guest, 0)) > 0
                or coalesce(r.home_penalty, false)
                or coalesce(r.guest_penalty, false)
                then 'Finished'
            else 'Inactive'
        end as game_state,
        coalesce(r.home_wo, false) as home_wo,
        coalesce(r.guest_wo, false) as guest_wo,
        coalesce(r.home_penalty, false) as home_penalty,
        coalesce(r.guest_penalty, false) as guest_penalty,
        r.matches_home as home_rubber_won,
        r.matches_guest as away_rubber_won,
        r.sets_home as home_sets,
        r.sets_guest as away_sets,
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
        case
            when
                jsonb_typeof(r.mm_player11) = 'object'
                and nullif(btrim(r.mm_player11 ->> 'person_id'), '') is not null
                and nullif(btrim(r.mm_player11 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(r.mm_player11 ->> 'lastname'), '')) <> 'nicht anwesend'
                then r.mm_player11
        end as home_player_1_json,
        case
            when
                jsonb_typeof(r.mm_player12) = 'object'
                and nullif(btrim(r.mm_player12 ->> 'person_id'), '') is not null
                and nullif(btrim(r.mm_player12 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(r.mm_player12 ->> 'lastname'), '')) <> 'nicht anwesend'
                then r.mm_player12
        end as home_player_2_json,
        case
            when
                jsonb_typeof(r.mm_player21) = 'object'
                and nullif(btrim(r.mm_player21 ->> 'person_id'), '') is not null
                and nullif(btrim(r.mm_player21 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(r.mm_player21 ->> 'lastname'), '')) <> 'nicht anwesend'
                then r.mm_player21
        end as away_player_1_json,
        case
            when
                jsonb_typeof(r.mm_player22) = 'object'
                and nullif(btrim(r.mm_player22 ->> 'person_id'), '') is not null
                and nullif(btrim(r.mm_player22 ->> 'person_id'), '') <> 'NU74837'
                and lower(coalesce(btrim(r.mm_player22 ->> 'lastname'), '')) <> 'nicht anwesend'
                then r.mm_player22
        end as away_player_2_json
    from {{ source('ttbl', 'clicktt_matches_raw') }} as cm
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(cm.payload -> 'meetingReport' -> 'match') = 'array'
                    then cm.payload -> 'meetingReport' -> 'match'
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
    where
        jsonb_typeof(rm.value) = 'object'
        and not exists (
            select 1
            from raw_rubbers as rr
            where rr.match_id = cm.ttbl_match_id
        )
),

clicktt_enriched_rubbers as (
    select
        cr.*,
        -- Slot order, not array order: singles 1..4 in report order, doubles always 5,
        -- so click-TT rubbers line up with the TTBL rubber_index convention.
        case
            when cr.discipline = 'doubles' then 5::smallint
            else
                (
                    row_number() over (
                        partition by cr.match_id, cr.discipline
                        order by cr.rubber_ord
                    )
                )::smallint
        end as rubber_index,
        hp1.league_player_id as home_player_1_id,
        hp2.league_player_id as home_player_2_id,
        ap1.league_player_id as away_player_1_id,
        ap2.league_player_id as away_player_2_id,
        case
            when cr.game_state = 'Finished'
                then
                    case
                        when coalesce(cr.home_rubber_won, 0) > coalesce(cr.away_rubber_won, 0)
                            then 'Home'
                        when coalesce(cr.away_rubber_won, 0) > coalesce(cr.home_rubber_won, 0)
                            then 'Away'
                        when coalesce(cr.home_sets, 0) > coalesce(cr.away_sets, 0) then 'Home'
                        when coalesce(cr.away_sets, 0) > coalesce(cr.home_sets, 0) then 'Away'
                        when
                            (cr.guest_wo or cr.guest_penalty)
                            and not (cr.home_wo or cr.home_penalty)
                            then 'Home'
                        when
                            (cr.home_wo or cr.home_penalty)
                            and not (cr.guest_wo or cr.guest_penalty)
                            then 'Away'
                    end
        end as winner_side
    from clicktt_raw_rubbers as cr
    left join clicktt_player_map as hp1
        on
            cr.season = hp1.season
            and nullif(btrim(cr.home_player_1_json ->> 'person_id'), '') = hp1.person_id
    left join clicktt_player_map as hp2
        on
            cr.season = hp2.season
            and nullif(btrim(cr.home_player_2_json ->> 'person_id'), '') = hp2.person_id
    left join clicktt_player_map as ap1
        on
            cr.season = ap1.season
            and nullif(btrim(cr.away_player_1_json ->> 'person_id'), '') = ap1.person_id
    left join clicktt_player_map as ap2
        on
            cr.season = ap2.season
            and nullif(btrim(cr.away_player_2_json ->> 'person_id'), '') = ap2.person_id
),

clicktt_final as (
    select
        ce.rubber_id,
        ce.match_id,
        ce.competition,
        ce.source_event_id,
        ce.season,
        ce.gameday_index,
        ce.rubber_index,
        ce.discipline,
        ce.game_state,
        ce.home_player_1_id,
        nullif(
            btrim(
                coalesce(ce.home_player_1_json ->> 'firstname', '')
                || ' '
                || coalesce(ce.home_player_1_json ->> 'lastname', '')
            ),
            ''
        ) as home_player_1_name,
        ce.home_player_2_id,
        nullif(
            btrim(
                coalesce(ce.home_player_2_json ->> 'firstname', '')
                || ' '
                || coalesce(ce.home_player_2_json ->> 'lastname', '')
            ),
            ''
        ) as home_player_2_name,
        ce.away_player_1_id,
        nullif(
            btrim(
                coalesce(ce.away_player_1_json ->> 'firstname', '')
                || ' '
                || coalesce(ce.away_player_1_json ->> 'lastname', '')
            ),
            ''
        ) as away_player_1_name,
        ce.away_player_2_id,
        nullif(
            btrim(
                coalesce(ce.away_player_2_json ->> 'firstname', '')
                || ' '
                || coalesce(ce.away_player_2_json ->> 'lastname', '')
            ),
            ''
        ) as away_player_2_name,
        null::text as home_double_id,
        null::text as away_double_id,
        null::text as winner_side_raw,
        ce.winner_side,
        ce.home_sets,
        ce.away_sets,
        ce.set_1_home_score,
        ce.set_1_away_score,
        ce.set_2_home_score,
        ce.set_2_away_score,
        ce.set_3_home_score,
        ce.set_3_away_score,
        ce.set_4_home_score,
        ce.set_4_away_score,
        ce.set_5_home_score,
        ce.set_5_away_score,
        -- click-TT reports carry no point-by-point stats, so these stay NULL.
        null::integer as home_points_on_serve,
        null::integer as away_points_on_serve,
        null::integer as home_points_on_return,
        null::integer as away_points_on_return,
        null::integer as home_points_in_a_row,
        null::integer as away_points_in_a_row,
        null::integer as home_highest_lead,
        null::integer as away_highest_lead,
        null::integer as home_lucky_points,
        null::integer as away_lucky_points,
        null::integer as home_match_points,
        null::integer as away_match_points,
        null::integer as home_timeout_used,
        null::integer as away_timeout_used,
        -- Card counts of 0 on click-TT fallback rubbers mean "card data not
        -- available upstream", not "no cards were shown".
        0::integer as cards_total_count,
        0::integer as home_yellow_cards,
        0::integer as away_yellow_cards,
        0::integer as home_yellow_red_cards,
        0::integer as away_yellow_red_cards,
        0::integer as home_red_cards,
        0::integer as away_red_cards,
        0::integer as scoring_updates_count,
        'clicktt'::text as rubber_source
    from clicktt_enriched_rubbers as ce
)

select * from primary_final
union all
select * from clicktt_final
