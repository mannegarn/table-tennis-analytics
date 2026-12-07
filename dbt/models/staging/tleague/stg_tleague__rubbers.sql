{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpack individual T.League rubbers from matches_raw.payload.rubbers.
-- Normalizes dummy walkover player IDs ('99997', '99999') to NULL and builds
-- comma-separated results_game_scores from the unpacked games array.
with raw_rubbers as (
    select
        m.tie_id,
        m.season,
        m.season_start_year::smallint as season_start_year,
        m.season as source_event_id,
        m.gender,
        m.stage,
        nullif(btrim(m.payload ->> 'date_local'), '')::date as match_date_local,
        nullif(btrim(m.payload ->> 'home_team_slug'), '') as home_team_slug,
        nullif(btrim(m.payload ->> 'away_team_slug'), '') as away_team_slug,
        (r.value ->> 'rubber_number')::smallint as rubber_number,
        m.tie_id || ':' || (r.value ->> 'rubber_number') as rubber_id,
        coalesce((r.value ->> 'is_played')::boolean, false) as is_played,
        coalesce((r.value ->> 'is_doubles')::boolean, false) as is_doubles,
        coalesce((r.value ->> 'is_victory_match')::boolean, false) as is_victory_match,
        coalesce((r.value ->> 'has_walkover_marker')::boolean, false)
            as has_walkover_marker,
        (r.value ->> 'home_games_won')::smallint as home_games_won,
        (r.value ->> 'away_games_won')::smallint as away_games_won,
        r.value -> 'home_players' -> 0 as hp1,
        r.value -> 'home_players' -> 1 as hp2,
        r.value -> 'away_players' -> 0 as ap1,
        r.value -> 'away_players' -> 1 as ap2,
        r.value -> 'games' as games_json,
        m.fetched_at
    from {{ source('tleague', 'matches_raw') }} as m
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

game_rollups as (
    select
        rr.rubber_id,
        count(*)::smallint as games_count,
        count(*) filter (
            where coalesce((g.value ->> 'starts_at_6_6')::boolean, false)
        )::smallint as starts_at_6_6_count,
        string_agg(
            (g.value ->> 'home_points') || '-' || (g.value ->> 'away_points'),
            ','
            order by (g.value ->> 'game_number')::integer
        ) as results_game_scores
    from raw_rubbers as rr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(rr.games_json) = 'array'
                    then rr.games_json
                else '[]'::jsonb
            end
        ) as g (value)
    where
        jsonb_typeof(g.value) = 'object'
        and rr.is_played
    group by rr.rubber_id
)

select
    rr.rubber_id,
    rr.tie_id,
    rr.season,
    rr.season_start_year,
    rr.source_event_id,
    rr.gender,
    rr.stage,
    rr.match_date_local,
    rr.home_team_slug,
    rr.away_team_slug,
    rr.rubber_number,
    case
        when rr.is_doubles then 'doubles'
        else 'singles'
    end as discipline,
    rr.is_victory_match,
    case
        when rr.is_victory_match then 'best_of_1'
        else 'best_of_5'
    end as match_format,
    case
        when rr.is_victory_match then 1::smallint
        else 5::smallint
    end as best_of,
    case
        when rr.is_played then 'Finished'
        else 'Inactive'
    end as game_state,
    case
        when
            nullif(btrim(rr.hp1 ->> 'player_id'), '') not in ('99997', '99999')
            then nullif(btrim(rr.hp1 ->> 'player_id'), '')
    end as home_player_1_id,
    nullif(btrim(rr.hp1 ->> 'name_ja'), '') as home_player_1_name_ja,
    case
        when
            nullif(btrim(rr.hp2 ->> 'player_id'), '') not in ('99997', '99999')
            then nullif(btrim(rr.hp2 ->> 'player_id'), '')
    end as home_player_2_id,
    nullif(btrim(rr.hp2 ->> 'name_ja'), '') as home_player_2_name_ja,
    case
        when
            nullif(btrim(rr.ap1 ->> 'player_id'), '') not in ('99997', '99999')
            then nullif(btrim(rr.ap1 ->> 'player_id'), '')
    end as away_player_1_id,
    nullif(btrim(rr.ap1 ->> 'name_ja'), '') as away_player_1_name_ja,
    case
        when
            nullif(btrim(rr.ap2 ->> 'player_id'), '') not in ('99997', '99999')
            then nullif(btrim(rr.ap2 ->> 'player_id'), '')
    end as away_player_2_id,
    nullif(btrim(rr.ap2 ->> 'name_ja'), '') as away_player_2_name_ja,
    rr.has_walkover_marker,
    rr.home_games_won,
    rr.away_games_won,
    gr.results_game_scores,
    coalesce(gr.games_count, 0)::smallint as games_count,
    coalesce(gr.starts_at_6_6_count, 0)::smallint as starts_at_6_6_count,
    rr.fetched_at
from raw_rubbers as rr
left join game_rollups as gr
    on rr.rubber_id = gr.rubber_id
