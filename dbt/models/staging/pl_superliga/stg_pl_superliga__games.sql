{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpivot played games for all Finished Polish LOTTO Superliga and Ekstraklasa
-- rubbers from matches_raw.payload.rubbers[].games[], joining Finished rubbers
-- first and validating game_number <= best_of alongside the 6-point decider
-- rule (Men >= 2023-2024, Women >= 2025-2026) and 10:10 sudden-death rule
-- (Men >= 2026-2027).
with finished_rubbers as (
    select
        rub.rubber_id,
        rub.tie_id,
        rub.match_id,
        rub.league_id,
        rub.source_event_id,
        rub.season,
        rub.season_start_year,
        rub.division,
        rub.gender,
        rub.rubber_number,
        rub.discipline,
        rub.match_format,
        rub.best_of,
        rub.has_6pt_decider_rule,
        rub.has_10_10_sudden_death_rule,
        r.value -> 'games' as games_json
    from {{ ref('stg_pl_superliga__rubbers') }} as rub
    inner join {{ source('pl_superliga', 'matches_raw') }} as m
        on rub.match_id = m.match_id
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(m.payload -> 'rubbers') = 'array'
                    then m.payload -> 'rubbers'
                else '[]'::jsonb
            end
        ) as r (value)
    where
        rub.game_state = 'Finished'
        and jsonb_typeof(r.value) = 'object'
        and ({{ jsonb_safe_int('r.value', 'rubber_number', 'smallint', positive_only=true) }})
        = rub.rubber_number
),

unpivoted as (
    select
        fr.rubber_id,
        fr.tie_id,
        fr.match_id,
        fr.league_id,
        fr.source_event_id,
        fr.season,
        fr.season_start_year,
        fr.division,
        fr.gender,
        fr.rubber_number,
        fr.discipline,
        fr.match_format,
        fr.best_of,
        fr.has_6pt_decider_rule,
        fr.has_10_10_sudden_death_rule,
        {{ jsonb_safe_int('g.value', 'game_number', 'smallint', positive_only=true) }}
            as game_number,
        {{ jsonb_safe_int('g.value', 'home_points', 'smallint') }} as home_points,
        {{ jsonb_safe_int('g.value', 'away_points', 'smallint') }} as away_points
    from finished_rubbers as fr
    cross join
        lateral jsonb_array_elements(
            case
                when jsonb_typeof(fr.games_json) = 'array'
                    then fr.games_json
                else '[]'::jsonb
            end
        ) as g (value)
    where jsonb_typeof(g.value) = 'object'
),

scored as (
    select
        u.*,
        (u.has_6pt_decider_rule and u.game_number = u.best_of) as is_decider_6pt_game
    from unpivoted as u
    where
        u.game_number is not null
        and u.home_points is not null
        and u.away_points is not null
)

select
    s.rubber_id,
    s.tie_id,
    s.match_id,
    s.league_id,
    s.source_event_id,
    s.season,
    s.season_start_year,
    s.division,
    s.gender,
    s.rubber_number,
    s.discipline,
    s.match_format,
    s.best_of,
    s.has_6pt_decider_rule,
    s.has_10_10_sudden_death_rule,
    s.game_number,
    s.home_points,
    s.away_points,
    abs(s.home_points - s.away_points)::smallint as point_margin,
    case
        when s.home_points > s.away_points then 'Home'
        when s.away_points > s.home_points then 'Away'
    end as winner_side,
    s.is_decider_6pt_game,
    (
        s.has_10_10_sudden_death_rule
        and not s.is_decider_6pt_game
        and s.game_number between 1 and s.best_of
        and greatest(s.home_points, s.away_points) = 11
        and least(s.home_points, s.away_points) = 10
    ) as is_10_10_sudden_death_game,
    (
        s.game_number between 1 and s.best_of
        and case
            when s.is_decider_6pt_game
                then (
                    greatest(s.home_points, s.away_points) = 6
                    and least(s.home_points, s.away_points) between 0 and 5
                )
            when s.has_10_10_sudden_death_rule
                then (
                    greatest(s.home_points, s.away_points) = 11
                    and least(s.home_points, s.away_points) between 0 and 10
                )
            else (
                (
                    greatest(s.home_points, s.away_points) = 11
                    and least(s.home_points, s.away_points) between 0 and 9
                )
                or (
                    greatest(s.home_points, s.away_points) > 11
                    and least(s.home_points, s.away_points) >= 10
                    and abs(s.home_points - s.away_points) = 2
                )
            )
        end
    ) as is_standard_pl_superliga_score
from scored as s
