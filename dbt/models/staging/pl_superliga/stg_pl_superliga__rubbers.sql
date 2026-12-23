{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack individual Polish LOTTO Superliga and Ekstraklasa rubbers from
-- matches_raw.payload.rubbers, inferring discipline strictly from side player
-- counts, deriving season/division match format and decider rules, and rolling
-- up canonical results_game_scores from games[].
with raw_rubbers as (
    select
        m.match_id,
        {{ jsonb_safe_int('r.value', 'rubber_number', 'smallint', positive_only=true) }}
            as rubber_number,
        {{ jsonb_safe_int('r.value', 'home_games_won', 'smallint') }} as home_games_won,
        {{ jsonb_safe_int('r.value', 'away_games_won', 'smallint') }} as away_games_won,
        nullif(btrim(r.value ->> 'rubber_score_raw'), '') as rubber_score_raw,
        nullif(btrim(r.value ->> 'games_raw'), '') as games_raw,
        {{ jsonb_safe_bool('r.value', 'has_malformed_game_score', 'false') }}
            as has_malformed_game_score,
        {{ jsonb_safe_int('r.value', 'match_order_number', 'smallint', positive_only=true) }}
            as match_order_number,
        nullif(btrim(r.value ->> 'table_number'), '') as table_number,
        nullif(btrim(r.value ->> 'slot_meta_raw'), '') as slot_meta_raw,
        case
            when jsonb_typeof(r.value -> 'home_players') = 'array'
                then jsonb_array_length(r.value -> 'home_players')
            else 0
        end::smallint as home_player_count,
        case
            when jsonb_typeof(r.value -> 'away_players') = 'array'
                then jsonb_array_length(r.value -> 'away_players')
            else 0
        end::smallint as away_player_count,
        case
            when jsonb_typeof(r.value -> 'home_players') = 'array'
                then r.value -> 'home_players' -> 0
        end as hp1,
        case
            when jsonb_typeof(r.value -> 'home_players') = 'array'
                then r.value -> 'home_players' -> 1
        end as hp2,
        case
            when jsonb_typeof(r.value -> 'away_players') = 'array'
                then r.value -> 'away_players' -> 0
        end as ap1,
        case
            when jsonb_typeof(r.value -> 'away_players') = 'array'
                then r.value -> 'away_players' -> 1
        end as ap2,
        r.value -> 'games' as games_json,
        m.fetched_at
    from {{ source('pl_superliga', 'matches_raw') }} as m
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'rubbers') = 'array'
                    then m.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    where jsonb_typeof(r.value) = 'object'
),

keyed_rubbers as (
    select
        rr.match_id::text || ':' || rr.rubber_number::text as rubber_id,
        rr.match_id::text as tie_id,
        rr.*
    from raw_rubbers as rr
    where rr.rubber_number is not null
),

parsed_games as (
    select
        kr.rubber_id,
        g.ord as game_ord,
        {{ jsonb_safe_int('g.value', 'game_number', 'smallint', positive_only=true) }}
            as game_number,
        {{ jsonb_safe_int('g.value', 'home_points', 'smallint') }} as home_points,
        {{ jsonb_safe_int('g.value', 'away_points', 'smallint') }} as away_points
    from keyed_rubbers as kr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(kr.games_json) = 'array'
                    then kr.games_json
                else '[]'::jsonb
            end
        ) with ordinality as g (value, ord)
    where jsonb_typeof(g.value) = 'object'
),

game_rollups as (
    select
        pg.rubber_id,
        count(*)::smallint as games_count,
        count(*) filter (where pg.home_points > pg.away_points)::smallint
            as derived_home_games_won,
        count(*) filter (where pg.away_points > pg.home_points)::smallint
            as derived_away_games_won,
        count(*) filter (where pg.home_points = pg.away_points)::smallint
            as tied_games_count,
        string_agg(
            pg.home_points::text || '-' || pg.away_points::text,
            ','
            order by pg.game_number asc, pg.game_ord asc
        ) as results_game_scores
    from parsed_games as pg
    where
        pg.game_number is not null
        and pg.home_points is not null
        and pg.away_points is not null
    group by pg.rubber_id
),

enriched as (
    select
        kr.rubber_id,
        t.tie_id,
        t.match_id,
        t.league_id,
        t.source_event_id,
        t.season,
        t.season_start_year,
        t.division,
        t.gender,
        t.section_title,
        t.stage,
        t.raw_round_token,
        t.round_code,
        t.round_name,
        t.round_stage,
        t.round_order,
        t.tie_number,
        t.round_number,
        t.match_date_local,
        t.match_time_local,
        t.match_datetime_local,
        t.match_start_utc,
        t.home_team_id,
        t.home_team_name,
        t.away_team_id,
        t.away_team_name,
        t.is_verified,
        t.tie_state,
        kr.rubber_number,
        case
            when kr.home_player_count = 1 and kr.away_player_count = 1 then 'singles'
            when kr.home_player_count = 2 and kr.away_player_count = 2 then 'doubles'
        end as discipline,
        case
            when
                t.division = 'men_superliga'
                and t.season_start_year in (2021, 2022)
                and kr.rubber_number in (4, 5)
                then 3::smallint
            when
                t.division = 'men_superliga'
                and t.season_start_year >= 2026
                and kr.rubber_number = 5
                then 3::smallint
            else 5::smallint
        end as best_of,
        (
            (t.division = 'men_superliga' and t.season_start_year >= 2023)
            or (t.division = 'women_ekstraklasa' and t.season_start_year >= 2025)
        ) as has_6pt_decider_rule,
        (
            t.division = 'men_superliga'
            and t.season_start_year >= 2026
        ) as has_10_10_sudden_death_rule,
        case
            when
                t.tie_state = 'Finished'
                and kr.home_games_won is not null
                and kr.away_games_won is not null
                and (kr.home_games_won > 0 or kr.away_games_won > 0)
                then 'Finished'
            when t.tie_state = 'Live' then 'Live'
            else 'Inactive'
        end as game_state,
        kr.home_player_count,
        kr.away_player_count,
        ({{ jsonb_safe_int('kr.hp1', 'player_id', 'bigint', positive_only=true) }})::text
            as home_player_1_id,
        nullif(btrim(kr.hp1 ->> 'full_name'), '') as home_player_1_name,
        ({{ jsonb_safe_int('kr.hp2', 'player_id', 'bigint', positive_only=true) }})::text
            as home_player_2_id,
        nullif(btrim(kr.hp2 ->> 'full_name'), '') as home_player_2_name,
        ({{ jsonb_safe_int('kr.ap1', 'player_id', 'bigint', positive_only=true) }})::text
            as away_player_1_id,
        nullif(btrim(kr.ap1 ->> 'full_name'), '') as away_player_1_name,
        ({{ jsonb_safe_int('kr.ap2', 'player_id', 'bigint', positive_only=true) }})::text
            as away_player_2_id,
        nullif(btrim(kr.ap2 ->> 'full_name'), '') as away_player_2_name,
        kr.home_games_won,
        kr.away_games_won,
        kr.rubber_score_raw,
        kr.games_raw,
        gr.results_game_scores,
        coalesce(gr.games_count, 0)::smallint as games_count,
        coalesce(gr.derived_home_games_won, 0)::smallint as derived_home_games_won,
        coalesce(gr.derived_away_games_won, 0)::smallint as derived_away_games_won,
        coalesce(gr.tied_games_count, 0)::smallint as tied_games_count,
        kr.has_malformed_game_score,
        kr.match_order_number,
        kr.table_number,
        kr.slot_meta_raw,
        t.referees,
        t.cards_raw,
        t.notes,
        t.venue_address,
        t.home_table_model,
        t.home_ball_model,
        t.home_flooring,
        kr.fetched_at
    from keyed_rubbers as kr
    inner join {{ ref('stg_pl_superliga__ties') }} as t
        on kr.match_id = t.match_id
    left join game_rollups as gr
        on kr.rubber_id = gr.rubber_id
)

select
    e.rubber_id,
    e.tie_id,
    e.match_id,
    e.league_id,
    e.source_event_id,
    e.season,
    e.season_start_year,
    e.division,
    e.gender,
    e.section_title,
    e.stage,
    e.raw_round_token,
    e.round_code,
    e.round_name,
    e.round_stage,
    e.round_order,
    e.tie_number,
    e.round_number,
    e.match_date_local,
    e.match_time_local,
    e.match_datetime_local,
    e.match_start_utc,
    e.home_team_id,
    e.home_team_name,
    e.away_team_id,
    e.away_team_name,
    e.is_verified,
    e.rubber_number,
    e.discipline,
    case e.best_of
        when 3 then 'best_of_3'
        else 'best_of_5'
    end as match_format,
    e.best_of,
    e.has_6pt_decider_rule,
    e.has_10_10_sudden_death_rule,
    case
        when e.has_6pt_decider_rule then 'first_to_6_sd'
        else 'standard'
    end as decider_game_rule,
    e.game_state,
    case
        when e.game_state <> 'Finished' then null::text
        when e.home_games_won > e.away_games_won then 'Home'
        when e.away_games_won > e.home_games_won then 'Away'
    end as winner_side,
    e.home_player_count,
    e.away_player_count,
    e.home_player_1_id,
    e.home_player_1_name,
    e.home_player_2_id,
    e.home_player_2_name,
    e.away_player_1_id,
    e.away_player_1_name,
    e.away_player_2_id,
    e.away_player_2_name,
    e.home_games_won,
    e.away_games_won,
    e.rubber_score_raw,
    e.games_raw,
    e.results_game_scores,
    e.games_count,
    e.derived_home_games_won,
    e.derived_away_games_won,
    e.tied_games_count,
    e.has_malformed_game_score,
    e.match_order_number,
    e.table_number,
    e.slot_meta_raw,
    e.referees,
    e.cards_raw,
    e.notes,
    e.venue_address,
    e.home_table_model,
    e.home_ball_model,
    e.home_flooring,
    e.fetched_at
from enriched as e
