{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack individual TTBL rubbers (singles 1..4, doubles 5) from matches_raw.games.
-- Deduplicates 3 upstream 2022-2023 ties that contain duplicate rubber objects per index,
-- normalizes completed Pokal rubbers stuck at gameState='Active' inside Finished ties,
-- derives winner_side when null on Finished rubbers, and attributes bench/pair cards.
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
)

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
    ep.scoring_updates_count
from enriched_players as ep
left join card_stats as cs
    on ep.rubber_id = cs.rubber_id
