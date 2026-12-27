{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Spanish Superdivisión per-game scores unpacked strictly from
-- stg_spain__rubbers.results_game_scores (zero TOAST re-joins to raw tables).
-- Validates standard ITTF 11-point win-by-2 scoring (decider_game_rule =
-- 'standard', best_of = 5).
with tokens as materialized (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season,
        r.season_start_year,
        r.sexo,
        r.gender_category,
        r.rubber_number,
        r.discipline,
        r.best_of,
        r.fetched_at,
        tok.ord::smallint as game_number,
        btrim(tok.score_token) as score_token
    from {{ ref('stg_spain__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores, ','))
        with ordinality as tok (score_token, ord)
    where
        r.game_state = 'Finished'
        and r.results_game_scores is not null
),

parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season,
        season_start_year,
        sexo,
        gender_category,
        rubber_number,
        discipline,
        best_of,
        game_number,
        case
            when score_token ~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then split_part(score_token, '-', 1)::smallint
        end as home_points,
        case
            when score_token ~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then split_part(score_token, '-', 2)::smallint
        end as away_points,
        fetched_at
    from tokens
)

select
    rubber_id,
    tie_id,
    source_event_id,
    season,
    season_start_year,
    sexo,
    gender_category,
    rubber_number,
    discipline,
    best_of,
    game_number,
    home_points,
    away_points,
    abs(home_points - away_points)::smallint as point_margin,
    case
        when home_points > away_points then 'Home'::text
        when away_points > home_points then 'Away'::text
    end as winner_side,
    coalesce(
        game_number between 1 and best_of
        and (
            (
                greatest(home_points, away_points) = 11
                and least(home_points, away_points) between 0 and 9
            )
            or (
                greatest(home_points, away_points) > 11
                and least(home_points, away_points) >= 10
                and abs(home_points - away_points) = 2
            )
        ),
        false
    ) as is_standard_spain_score,
    fetched_at
from parsed
where
    home_points is not null
    and away_points is not null
