{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack TTBL team ties from gamedays_raw schedule enriched with matches_raw details,
-- permanent team metadata from stg_ttbl__teams, and deduplicated rubber totals.
with gameday_matches as (
    select distinct on (gm.id)
        gm.id as match_id,
        g.competition,
        case
            when g.competition = 'pokal' then g.season || ':pokal'
            else g.season
        end as source_event_id,
        g.season,
        case
            when
                jsonb_typeof(gm.gameday) = 'object'
                and jsonb_typeof(gm.gameday -> 'index') in ('number', 'string')
                and (gm.gameday ->> 'index') ~ '^[1-9][0-9]{0,8}$'
                then (gm.gameday ->> 'index')::integer
            else g.gameday_index
        end as gameday_index,
        coalesce(
            nullif(btrim(gm.gameday ->> 'name'), ''),
            case
                when g.competition = 'bundesliga'
                    then nullif(
                        btrim(g.payload -> 'pageProps' -> 'selectedGameday' ->> 'name'),
                        ''
                    )
            end
        ) as gameday_name,
        coalesce(
            nullif(btrim(gm.gameday ->> 'type'), ''),
            case
                when g.competition = 'bundesliga'
                    then nullif(
                        btrim(g.payload -> 'pageProps' -> 'selectedGameday' ->> 'type'),
                        ''
                    )
            end
        ) as gd_gameday_type,
        nullif(btrim(gm."matchState"), '') as match_state,
        coalesce(gm."isFlaggedAsBroken", false) as is_flagged_as_broken,
        gm."timeStamp" as start_unix_seconds,
        gm."isTimeToBeDefined" as is_time_tbd,
        nullif(btrim(gm."matchNumber"), '') as match_number,
        nullif(btrim(gm."tableNumber"), '') as table_number,
        gm.spectators,
        coalesce(
            nullif(btrim(gm."venueId"), ''),
            nullif(btrim(gm.venue ->> 'id'), '')
        ) as venue_id,
        nullif(btrim(gm.venue ->> 'name'), '') as venue_name,
        nullif(btrim(gm.venue ->> 'place'), '') as venue_city,
        nullif(btrim(gm.venue ->> 'zipCode'), '') as venue_postal_code,
        nullif(btrim(gm.venue ->> 'adress'), '') as venue_address,
        nullif(btrim(gm."livestreamUrl"), '') as livestream_url,
        coalesce(
            nullif(btrim(gm."homeTeamId"), ''),
            nullif(btrim(gm."homeTeam" ->> 'id'), '')
        ) as home_league_team_id,
        coalesce(
            nullif(btrim(gm."awayTeamId"), ''),
            nullif(btrim(gm."awayTeam" ->> 'id'), '')
        ) as away_league_team_id,
        nullif(btrim(gm."homePlayerOneId"), '') as gd_home_player_1_id,
        nullif(btrim(gm."homePlayerTwoId"), '') as gd_home_player_2_id,
        nullif(btrim(gm."homePlayerThreeId"), '') as gd_home_player_3_id,
        nullif(btrim(gm."homeSubstitutePlayerOneId"), '') as gd_home_sub_player_1_id,
        nullif(btrim(gm."homeSubstitutePlayerTwoId"), '') as gd_home_sub_player_2_id,
        nullif(btrim(gm."homeSubstitutePlayerThreeId"), '') as gd_home_sub_player_3_id,
        nullif(btrim(gm."guestPlayerOneId"), '') as gd_away_player_1_id,
        nullif(btrim(gm."guestPlayerTwoId"), '') as gd_away_player_2_id,
        nullif(btrim(gm."guestPlayerThreeId"), '') as gd_away_player_3_id,
        nullif(btrim(gm."guestSubstitutePlayerOneId"), '') as gd_away_sub_player_1_id,
        nullif(btrim(gm."guestSubstitutePlayerTwoId"), '') as gd_away_sub_player_2_id,
        nullif(btrim(gm."guestSubstitutePlayerThreeId"), '') as gd_away_sub_player_3_id,
        nullif(btrim(gm."homeTrainerId"), '') as home_trainer_id,
        nullif(btrim(gm."guestTrainerId"), '') as away_trainer_id,
        gm."homeGames" as home_games_raw,
        gm."awayGames" as away_games_raw,
        gm."homeSets" as home_sets_raw,
        gm."awaySets" as away_sets_raw,
        gm."homeBalls" as home_balls_raw,
        gm."awayBalls" as away_balls_raw
    from {{ source('ttbl', 'gamedays_raw') }} as g
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(g.payload -> 'pageProps' -> 'matches') = 'array'
                    then g.payload -> 'pageProps' -> 'matches'
                else '[]'::jsonb
            end
        ) as m (value)
    cross join
        lateral jsonb_to_record(
            case
                when jsonb_typeof(m.value) = 'object' then m.value
                else '{}'::jsonb
            end
        )
            as gm (
                id text,
                "matchState" text,
                "isFlaggedAsBroken" boolean,
                "timeStamp" bigint,
                "isTimeToBeDefined" boolean,
                "matchNumber" text,
                "tableNumber" text,
                spectators integer,
                "venueId" text,
                venue jsonb,
                gameday jsonb,
                "livestreamUrl" text,
                "homeTeamId" text,
                "awayTeamId" text,
                "homeTeam" jsonb,
                "awayTeam" jsonb,
                "homePlayerOneId" text,
                "homePlayerTwoId" text,
                "homePlayerThreeId" text,
                "homeSubstitutePlayerOneId" text,
                "homeSubstitutePlayerTwoId" text,
                "homeSubstitutePlayerThreeId" text,
                "guestPlayerOneId" text,
                "guestPlayerTwoId" text,
                "guestPlayerThreeId" text,
                "guestSubstitutePlayerOneId" text,
                "guestSubstitutePlayerTwoId" text,
                "guestSubstitutePlayerThreeId" text,
                "homeTrainerId" text,
                "guestTrainerId" text,
                "homeGames" smallint,
                "awayGames" smallint,
                "homeSets" smallint,
                "awaySets" smallint,
                "homeBalls" integer,
                "awayBalls" integer
            )
    where
        jsonb_typeof(m.value) = 'object'
        and nullif(btrim(gm.id), '') is not null
    order by
        gm.id asc,
        g.fetched_at desc,
        g.gameday_index desc,
        g.competition asc
),

rubber_totals as (
    select
        r.match_id,
        count(*)::smallint as rubber_count,
        count(*) filter (where r.game_state = 'Finished')::smallint as finished_rubber_count,
        count(*) filter (
            where r.game_state = 'Finished' and r.winner_side = 'Home'
        )::smallint as home_rubbers_won,
        count(*) filter (
            where r.game_state = 'Finished' and r.winner_side = 'Away'
        )::smallint as away_rubbers_won
    from {{ ref('stg_ttbl__rubbers') }} as r
    group by r.match_id
),

joined as (
    select
        gm.match_id,
        gm.competition,
        gm.source_event_id,
        gm.season,
        gm.gameday_index,
        coalesce(
            nullif(btrim(gt.gameday_name), ''),
            nullif(btrim(mr.payload -> 'gameday' ->> 'name'), ''),
            gm.gameday_name
        ) as gameday_name,
        coalesce(gm.gd_gameday_type, nullif(btrim(gt.gameday_type), '')) as gameday_type,
        coalesce(
            nullif(btrim(mr.payload ->> 'matchState'), ''),
            gm.match_state
        ) as match_state,
        (mr.match_id is not null) as has_match_detail,
        (coalesce(rt.rubber_count, 0) > 0) as has_rubbers,
        gm.is_flagged_as_broken,
        coalesce(
            case
                when (mr.payload ->> 'timeStamp') ~ '^-?[0-9]+$'
                    then (mr.payload ->> 'timeStamp')::bigint
            end,
            gm.start_unix_seconds
        ) as start_unix_seconds,
        coalesce(
            case
                when jsonb_typeof(mr.payload -> 'isTimeToBeDefined') = 'boolean'
                    then (mr.payload ->> 'isTimeToBeDefined')::boolean
            end,
            gm.is_time_tbd
        ) as is_time_tbd,
        coalesce(nullif(btrim(mr.payload ->> 'matchNumber'), ''), gm.match_number) as match_number,
        coalesce(nullif(btrim(mr.payload ->> 'tableNumber'), ''), gm.table_number) as table_number,
        coalesce(
            case
                when (mr.payload ->> 'spectators') ~ '^[0-9]+$'
                    then (mr.payload ->> 'spectators')::integer
            end,
            gm.spectators
        ) as spectators,
        gm.venue_id,
        coalesce(
            nullif(btrim(mr.payload -> 'venue' ->> 'name'), ''),
            gm.venue_name
        ) as venue_name,
        coalesce(
            nullif(btrim(mr.payload -> 'venue' ->> 'place'), ''),
            gm.venue_city
        ) as venue_city,
        coalesce(
            nullif(btrim(mr.payload -> 'venue' ->> 'zipCode'), ''),
            gm.venue_postal_code
        ) as venue_postal_code,
        coalesce(
            nullif(btrim(mr.payload -> 'venue' ->> 'adress'), ''),
            gm.venue_address
        ) as venue_address,
        coalesce(
            nullif(btrim(mr.payload ->> 'livestreamUrl'), ''),
            gm.livestream_url
        ) as livestream_url,
        gm.home_league_team_id,
        ht.season_team_id as home_season_team_id,
        ht.permanent_team_id as home_permanent_team_id,
        coalesce(
            nullif(btrim(mr.payload -> 'homeTeam' ->> 'name'), ''),
            ht.team_name
        ) as home_team_name,
        gm.away_league_team_id,
        at_.season_team_id as away_season_team_id,
        at_.permanent_team_id as away_permanent_team_id,
        coalesce(
            nullif(btrim(mr.payload -> 'awayTeam' ->> 'name'), ''),
            at_.team_name
        ) as away_team_name,
        coalesce(
            nullif(btrim(mr.payload -> 'homePlayerOne' ->> 'id'), ''),
            gm.gd_home_player_1_id
        ) as home_player_1_id,
        coalesce(
            nullif(btrim(mr.payload -> 'homePlayerTwo' ->> 'id'), ''),
            gm.gd_home_player_2_id
        ) as home_player_2_id,
        coalesce(
            nullif(btrim(mr.payload -> 'homePlayerThree' ->> 'id'), ''),
            gm.gd_home_player_3_id
        ) as home_player_3_id,
        coalesce(
            nullif(btrim(mr.payload -> 'homeSubstitutePlayerOne' ->> 'id'), ''),
            gm.gd_home_sub_player_1_id
        ) as home_sub_player_1_id,
        coalesce(
            nullif(btrim(mr.payload -> 'homeSubstitutePlayerTwo' ->> 'id'), ''),
            gm.gd_home_sub_player_2_id
        ) as home_sub_player_2_id,
        coalesce(
            nullif(btrim(mr.payload -> 'homeSubstitutePlayerThree' ->> 'id'), ''),
            gm.gd_home_sub_player_3_id
        ) as home_sub_player_3_id,
        coalesce(
            nullif(btrim(mr.payload -> 'guestPlayerOne' ->> 'id'), ''),
            gm.gd_away_player_1_id
        ) as away_player_1_id,
        coalesce(
            nullif(btrim(mr.payload -> 'guestPlayerTwo' ->> 'id'), ''),
            gm.gd_away_player_2_id
        ) as away_player_2_id,
        coalesce(
            nullif(btrim(mr.payload -> 'guestPlayerThree' ->> 'id'), ''),
            gm.gd_away_player_3_id
        ) as away_player_3_id,
        coalesce(
            nullif(btrim(mr.payload -> 'guestSubstitutePlayerOne' ->> 'id'), ''),
            gm.gd_away_sub_player_1_id
        ) as away_sub_player_1_id,
        coalesce(
            nullif(btrim(mr.payload -> 'guestSubstitutePlayerTwo' ->> 'id'), ''),
            gm.gd_away_sub_player_2_id
        ) as away_sub_player_2_id,
        coalesce(
            nullif(btrim(mr.payload -> 'guestSubstitutePlayerThree' ->> 'id'), ''),
            gm.gd_away_sub_player_3_id
        ) as away_sub_player_3_id,
        nullif(btrim(mr.payload -> 'homeDouble' ->> 'id'), '') as home_double_id,
        nullif(
            btrim(mr.payload -> 'homeDouble' -> 'leaguePlayerOne' ->> 'id'),
            ''
        ) as home_double_player_1_id,
        nullif(
            btrim(mr.payload -> 'homeDouble' -> 'leaguePlayerTwo' ->> 'id'),
            ''
        ) as home_double_player_2_id,
        nullif(btrim(mr.payload -> 'awayDouble' ->> 'id'), '') as away_double_id,
        nullif(
            btrim(mr.payload -> 'awayDouble' -> 'leaguePlayerOne' ->> 'id'),
            ''
        ) as away_double_player_1_id,
        nullif(
            btrim(mr.payload -> 'awayDouble' -> 'leaguePlayerTwo' ->> 'id'),
            ''
        ) as away_double_player_2_id,
        gm.home_trainer_id,
        gm.away_trainer_id,
        gm.home_games_raw,
        gm.away_games_raw,
        gm.home_sets_raw,
        gm.away_sets_raw,
        gm.home_balls_raw,
        gm.away_balls_raw,
        coalesce(rt.rubber_count, 0::smallint) as rubber_count,
        coalesce(rt.finished_rubber_count, 0::smallint) as finished_rubber_count,
        coalesce(rt.home_rubbers_won, 0::smallint) as home_rubbers_won,
        coalesce(rt.away_rubbers_won, 0::smallint) as away_rubbers_won
    from gameday_matches as gm
    left join {{ source('ttbl', 'gameday_targets') }} as gt
        on
            gm.competition = gt.competition
            and gm.season = gt.season
            and gm.gameday_index = gt.gameday_index
    left join {{ source('ttbl', 'matches_raw') }} as mr
        on gm.match_id = mr.match_id
    left join {{ ref('stg_ttbl__teams') }} as ht
        on gm.home_league_team_id = ht.league_team_id
    left join {{ ref('stg_ttbl__teams') }} as at_
        on gm.away_league_team_id = at_.league_team_id
    left join rubber_totals as rt
        on gm.match_id = rt.match_id
)

select
    j.match_id,
    j.competition,
    j.source_event_id,
    j.season,
    j.gameday_index,
    j.gameday_name,
    j.gameday_type,
    j.match_state,
    j.has_match_detail,
    j.has_rubbers,
    j.is_flagged_as_broken,
    j.start_unix_seconds,
    case
        when j.start_unix_seconds is not null
            then to_timestamp(j.start_unix_seconds)
    end as start_date_utc,
    case
        when j.start_unix_seconds is not null
            then to_timestamp(j.start_unix_seconds) at time zone 'Europe/Berlin'
    end as start_date_local,
    j.is_time_tbd,
    j.match_number,
    j.table_number,
    j.spectators,
    j.venue_id,
    j.venue_name,
    j.venue_city,
    j.venue_postal_code,
    j.venue_address,
    j.livestream_url,
    j.home_league_team_id,
    j.home_season_team_id,
    j.home_permanent_team_id,
    j.home_team_name,
    j.away_league_team_id,
    j.away_season_team_id,
    j.away_permanent_team_id,
    j.away_team_name,
    j.home_player_1_id,
    j.home_player_2_id,
    j.home_player_3_id,
    j.home_sub_player_1_id,
    j.home_sub_player_2_id,
    j.home_sub_player_3_id,
    j.away_player_1_id,
    j.away_player_2_id,
    j.away_player_3_id,
    j.away_sub_player_1_id,
    j.away_sub_player_2_id,
    j.away_sub_player_3_id,
    j.home_double_id,
    j.home_double_player_1_id,
    j.home_double_player_2_id,
    j.away_double_id,
    j.away_double_player_1_id,
    j.away_double_player_2_id,
    j.home_trainer_id,
    j.away_trainer_id,
    j.home_games_raw,
    j.away_games_raw,
    j.home_sets_raw,
    j.away_sets_raw,
    j.home_balls_raw,
    j.away_balls_raw,
    j.rubber_count,
    j.finished_rubber_count,
    j.home_rubbers_won,
    j.away_rubbers_won,
    case
        when j.match_state = 'Finished' and j.finished_rubber_count > 0
            then
                case
                    when j.home_rubbers_won > j.away_rubbers_won then 'Home'
                    when j.away_rubbers_won > j.home_rubbers_won then 'Away'
                end
    end as winner_side
from joined as j
