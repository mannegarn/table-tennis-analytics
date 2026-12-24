{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack all 5 MLTT rubber slots (singles_1, singles_2, doubles_1, singles_3,
-- singles_4 in official MLTT match play order 1..5) from matches_raw.
-- Discipline is inferred strictly from side player counts, and gender_category
-- + is_cross_gender are derived strictly from participating players' genders
-- (never from slot number, because Season 2 had M-vs-F singles in singles_2/3).
with matches_slim as materialized (
    select
        m.match_id as tie_id,
        case
            when jsonb_typeof(m.payload -> 'teamA') = 'object'
                then (m.payload -> 'teamA') - 'free_agents' - 'team_info'
        end as team_a_body,
        case
            when jsonb_typeof(m.payload -> 'teamB') = 'object'
                then (m.payload -> 'teamB') - 'free_agents' - 'team_info'
        end as team_b_body,
        m.fetched_at
    from {{ source('mltt', 'matches_raw') }} as m
),

raw_rubbers as materialized (
    select
        ms.tie_id,
        slot.rubber_number::smallint as rubber_number,
        slot.slot_name,
        slot.is_doubles_slot,
        case
            when jsonb_typeof(ms.team_a_body -> slot.slot_name) = 'object'
                then ms.team_a_body -> slot.slot_name
        end as side_a,
        case
            when jsonb_typeof(ms.team_b_body -> slot.slot_name) = 'object'
                then ms.team_b_body -> slot.slot_name
        end as side_b,
        ms.fetched_at
    from matches_slim as ms
    cross join (
        values
            (1, 'singles_1', false),
            (2, 'singles_2', false),
            (3, 'doubles_1', true),
            (4, 'singles_3', false),
            (5, 'singles_4', false)
    ) as slot (rubber_number, slot_name, is_doubles_slot)
),

extracted as materialized (
    select
        rr.tie_id || ':' || rr.rubber_number::text as rubber_id,
        rr.tie_id,
        rr.rubber_number,
        rr.slot_name,
        rr.is_doubles_slot,
        rr.side_a,
        rr.side_b,
        case
            when rr.is_doubles_slot and jsonb_typeof(rr.side_a -> 'playerA') = 'object'
                then rr.side_a -> 'playerA'
            when not rr.is_doubles_slot and jsonb_typeof(rr.side_a -> 'player') = 'object'
                then rr.side_a -> 'player'
        end as hp1,
        case
            when rr.is_doubles_slot and jsonb_typeof(rr.side_a -> 'playerB') = 'object'
                then rr.side_a -> 'playerB'
        end as hp2,
        case
            when rr.is_doubles_slot and jsonb_typeof(rr.side_b -> 'playerA') = 'object'
                then rr.side_b -> 'playerA'
            when not rr.is_doubles_slot and jsonb_typeof(rr.side_b -> 'player') = 'object'
                then rr.side_b -> 'player'
        end as ap1,
        case
            when rr.is_doubles_slot and jsonb_typeof(rr.side_b -> 'playerB') = 'object'
                then rr.side_b -> 'playerB'
        end as ap2,
        {{ jsonb_safe_int('rr.side_a', 'round_score', 'smallint') }} as home_games_won,
        {{ jsonb_safe_int('rr.side_b', 'round_score', 'smallint') }} as away_games_won,
        rr.fetched_at
    from raw_rubbers as rr
),

parsed_games as (
    select
        e.rubber_id,
        g.game_number::smallint as game_number,
        g.game_key,
        (e.side_a -> g.game_key) as raw_home_points,
        (e.side_b -> g.game_key) as raw_away_points,
        case g.game_key
            when 'gm_1' then {{ jsonb_safe_int('e.side_a', 'gm_1', 'smallint') }}
            when 'gm_2' then {{ jsonb_safe_int('e.side_a', 'gm_2', 'smallint') }}
            when 'gm_3' then {{ jsonb_safe_int('e.side_a', 'gm_3', 'smallint') }}
        end as home_points,
        case g.game_key
            when 'gm_1' then {{ jsonb_safe_int('e.side_b', 'gm_1', 'smallint') }}
            when 'gm_2' then {{ jsonb_safe_int('e.side_b', 'gm_2', 'smallint') }}
            when 'gm_3' then {{ jsonb_safe_int('e.side_b', 'gm_3', 'smallint') }}
        end as away_points,
        e.home_games_won,
        e.away_games_won
    from extracted as e
    cross join (
        values
            (1, 'gm_1'),
            (2, 'gm_2'),
            (3, 'gm_3')
    ) as g (game_number, game_key)
),

game_rollups as (
    select
        pg.rubber_id,
        count(*) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (
                coalesce(pg.home_games_won, 0) + coalesce(pg.away_games_won, 0) > 0
                or pg.home_points > 0
                or pg.away_points > 0
            )
        )::smallint as games_count,
        count(*) filter (
            where pg.home_points is not null and pg.away_points is not null
            and pg.home_points > pg.away_points
        )::smallint as derived_home_games_won,
        count(*) filter (
            where pg.home_points is not null and pg.away_points is not null
            and pg.away_points > pg.home_points
        )::smallint as derived_away_games_won,
        count(*) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and pg.home_points = pg.away_points
            and (
                coalesce(pg.home_games_won, 0) + coalesce(pg.away_games_won, 0) > 0
                or pg.home_points > 0
            )
        )::smallint as tied_games_count,
        coalesce(
            bool_or(
                (
                    pg.raw_home_points is not null
                    and jsonb_typeof(pg.raw_home_points) <> 'null'
                    and pg.home_points is null
                )
                or (
                    pg.raw_away_points is not null
                    and jsonb_typeof(pg.raw_away_points) <> 'null'
                    and pg.away_points is null
                )
                or ((pg.home_points is null) <> (pg.away_points is null))
            ),
            false
        ) as has_malformed_game_score,
        string_agg(
            pg.home_points::text || '-' || pg.away_points::text,
            ','
            order by pg.game_number asc
        ) filter (
            where
            pg.home_points is not null
            and pg.away_points is not null
            and (
                coalesce(pg.home_games_won, 0) + coalesce(pg.away_games_won, 0) > 0
                or pg.home_points > 0
                or pg.away_points > 0
            )
        ) as results_game_scores
    from parsed_games as pg
    group by pg.rubber_id
),

parsed_players as (
    select
        e.rubber_id,
        e.tie_id,
        e.rubber_number,
        e.slot_name,
        case
            when
                jsonb_typeof(e.hp1 -> 'id') = 'string'
                and lower(btrim(e.hp1 ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(e.hp1 ->> 'id'))
        end as home_player_1_id,
        nullif(btrim(regexp_replace(coalesce(e.hp1 ->> 'name', ''), '\s+', ' ', 'g')), '')
            as home_player_1_name,
        case lower(btrim(coalesce(e.hp1 ->> 'gender', '')))
            when 'male' then 'M'
            when 'female' then 'F'
        end as home_player_1_gender,
        case
            when
                jsonb_typeof(e.hp2 -> 'id') = 'string'
                and lower(btrim(e.hp2 ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(e.hp2 ->> 'id'))
        end as home_player_2_id,
        nullif(btrim(regexp_replace(coalesce(e.hp2 ->> 'name', ''), '\s+', ' ', 'g')), '')
            as home_player_2_name,
        case lower(btrim(coalesce(e.hp2 ->> 'gender', '')))
            when 'male' then 'M'
            when 'female' then 'F'
        end as home_player_2_gender,
        case
            when
                jsonb_typeof(e.ap1 -> 'id') = 'string'
                and lower(btrim(e.ap1 ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(e.ap1 ->> 'id'))
        end as away_player_1_id,
        nullif(btrim(regexp_replace(coalesce(e.ap1 ->> 'name', ''), '\s+', ' ', 'g')), '')
            as away_player_1_name,
        case lower(btrim(coalesce(e.ap1 ->> 'gender', '')))
            when 'male' then 'M'
            when 'female' then 'F'
        end as away_player_1_gender,
        case
            when
                jsonb_typeof(e.ap2 -> 'id') = 'string'
                and lower(btrim(e.ap2 ->> 'id'))
                ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                then lower(btrim(e.ap2 ->> 'id'))
        end as away_player_2_id,
        nullif(btrim(regexp_replace(coalesce(e.ap2 ->> 'name', ''), '\s+', ' ', 'g')), '')
            as away_player_2_name,
        case lower(btrim(coalesce(e.ap2 ->> 'gender', '')))
            when 'male' then 'M'
            when 'female' then 'F'
        end as away_player_2_gender,
        e.home_games_won,
        e.away_games_won,
        e.fetched_at
    from extracted as e
),

enriched as (
    select
        pp.*,
        t.schedule_id,
        t.season_id,
        t.source_event_id,
        t.season_number,
        t.season,
        t.season_start_year,
        t.season_name,
        t.is_championship_weekend,
        t.stage,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order,
        t.match_date_local,
        t.match_time_local,
        t.match_datetime_local,
        t.match_start_utc,
        t.venue,
        t.city,
        t.state,
        t.venue_label,
        t.home_team_id,
        t.home_team_name,
        t.away_team_id,
        t.away_team_name,
        t.tie_state,
        (
            case when pp.home_player_1_id is not null then 1 else 0 end
            + case when pp.home_player_2_id is not null then 1 else 0 end
        )::smallint as home_player_count,
        (
            case when pp.away_player_1_id is not null then 1 else 0 end
            + case when pp.away_player_2_id is not null then 1 else 0 end
        )::smallint as away_player_count,
        gr.results_game_scores,
        coalesce(gr.games_count, 0)::smallint as games_count,
        coalesce(gr.derived_home_games_won, 0)::smallint as derived_home_games_won,
        coalesce(gr.derived_away_games_won, 0)::smallint as derived_away_games_won,
        coalesce(gr.tied_games_count, 0)::smallint as tied_games_count,
        coalesce(gr.has_malformed_game_score, false) as has_malformed_game_score
    from parsed_players as pp
    inner join {{ ref('stg_mltt__ties') }} as t
        on pp.tie_id = t.tie_id
    left join game_rollups as gr
        on pp.rubber_id = gr.rubber_id
),

classified as (
    select
        e.*,
        case
            when e.home_player_count = 1 and e.away_player_count = 1 then 'singles'
            when e.home_player_count = 2 and e.away_player_count = 2 then 'doubles'
        end as discipline,
        case
            when e.home_player_count = 1 and e.away_player_count = 1
                then
                    case
                        when e.home_player_1_gender = 'M' and e.away_player_1_gender = 'M'
                            then 'men'
                        when e.home_player_1_gender = 'F' and e.away_player_1_gender = 'F'
                            then 'women'
                        when
                            e.home_player_1_gender in ('M', 'F')
                            and e.away_player_1_gender in ('M', 'F')
                            then 'mixed'
                    end
            when e.home_player_count = 2 and e.away_player_count = 2
                then
                    case
                        when
                            e.home_player_1_gender = 'M'
                            and e.home_player_2_gender = 'M'
                            and e.away_player_1_gender = 'M'
                            and e.away_player_2_gender = 'M'
                            then 'men'
                        when
                            e.home_player_1_gender = 'F'
                            and e.home_player_2_gender = 'F'
                            and e.away_player_1_gender = 'F'
                            and e.away_player_2_gender = 'F'
                            then 'women'
                        when
                            e.home_player_1_gender in ('M', 'F')
                            and e.home_player_2_gender in ('M', 'F')
                            and e.away_player_1_gender in ('M', 'F')
                            and e.away_player_2_gender in ('M', 'F')
                            then 'mixed'
                    end
        end as gender_category,
        coalesce(
            case
                when e.home_player_count = 1 and e.away_player_count = 1
                    then (
                        e.home_player_1_gender in ('M', 'F')
                        and e.away_player_1_gender in ('M', 'F')
                        and e.home_player_1_gender <> e.away_player_1_gender
                    )
                when e.home_player_count = 2 and e.away_player_count = 2
                    then (
                        e.home_player_1_gender in ('M', 'F')
                        and e.home_player_2_gender in ('M', 'F')
                        and e.away_player_1_gender in ('M', 'F')
                        and e.away_player_2_gender in ('M', 'F')
                        and (
                            (case when e.home_player_1_gender = 'M' then 1 else 0 end)
                            + (case when e.home_player_2_gender = 'M' then 1 else 0 end)
                        ) <> (
                            (case when e.away_player_1_gender = 'M' then 1 else 0 end)
                            + (case when e.away_player_2_gender = 'M' then 1 else 0 end)
                        )
                    )
                else false
            end,
            false
        ) as is_cross_gender,
        case
            when
                e.tie_state = 'Finished'
                and (
                    coalesce(e.home_games_won, 0) + coalesce(e.away_games_won, 0) > 0
                    or e.games_count > 0
                )
                then 'Finished'
            when
                e.tie_state = 'Live'
                and (
                    coalesce(e.home_games_won, 0) + coalesce(e.away_games_won, 0) > 0
                    or e.games_count > 0
                    or e.home_player_count > 0
                    or e.away_player_count > 0
                )
                then 'Live'
            else 'Inactive'
        end as game_state
    from enriched as e
)

select
    c.rubber_id,
    c.tie_id,
    c.schedule_id,
    c.season_id,
    c.source_event_id,
    c.season_number,
    c.season,
    c.season_start_year,
    c.season_name,
    c.is_championship_weekend,
    c.stage,
    c.raw_round_token,
    c.round_code,
    c.round_name,
    c.round_stage,
    c.round_order,
    c.match_date_local,
    c.match_time_local,
    c.match_datetime_local,
    c.match_start_utc,
    c.venue,
    c.city,
    c.state,
    c.venue_label,
    c.home_team_id,
    c.home_team_name,
    c.away_team_id,
    c.away_team_name,
    c.rubber_number,
    c.slot_name,
    c.discipline,
    c.gender_category,
    c.is_cross_gender,
    'fixed_3_games'::text as match_format,
    null::smallint as best_of,
    3::smallint as scheduled_games,
    'games_won'::text as scoring_rule,
    11::smallint as max_points_per_game,
    1::smallint as advantage_per_game,
    11::smallint as sudden_death_point,
    'standard'::text as decider_game_rule,
    c.game_state,
    case
        when c.game_state <> 'Finished' then null::text
        when c.home_games_won > c.away_games_won then 'Home'
        when c.away_games_won > c.home_games_won then 'Away'
    end as winner_side,
    c.home_player_count,
    c.away_player_count,
    c.home_player_1_id,
    c.home_player_1_name,
    c.home_player_1_gender,
    c.home_player_2_id,
    c.home_player_2_name,
    c.home_player_2_gender,
    c.away_player_1_id,
    c.away_player_1_name,
    c.away_player_1_gender,
    c.away_player_2_id,
    c.away_player_2_name,
    c.away_player_2_gender,
    c.home_games_won,
    c.away_games_won,
    c.results_game_scores,
    c.games_count,
    c.derived_home_games_won,
    c.derived_away_games_won,
    c.tied_games_count,
    c.has_malformed_game_score,
    c.fetched_at
from classified as c
