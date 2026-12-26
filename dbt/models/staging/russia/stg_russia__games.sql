{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Russian per-game scores unpacked strictly from
-- stg_russia__rubbers.results_game_scores_raw (zero TOAST re-joins to raw
-- tables). Default/walkover and non-Finished rows emit 0 rows.
-- Validates PLNT rules (Games 1-4 10-10 SD; Game 5 first_to_7_sd) and FNTR
-- rules (standard 11-point win-by-2).
with tokens as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.upstream_source,
        r.season,
        r.best_of,
        r.advantage_per_game,
        r.sudden_death_point,
        r.decider_game_rule,
        r.fetched_at,
        tok.ord::smallint as game_number,
        btrim(tok.score_token) as score_token
    from {{ ref('stg_russia__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores_raw, ','))
        with ordinality as tok (score_token, ord)
    where
        r.game_state = 'Finished'
        and not r.is_default_upstream
        and r.results_game_scores_raw is not null
),

parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        upstream_source,
        season,
        best_of,
        advantage_per_game,
        sudden_death_point,
        decider_game_rule,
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
),

scored as (
    select
        p.*,
        (p.decider_game_rule = 'first_to_7_sd' and p.game_number = p.best_of)
            as is_decider_7pt_game
    from parsed as p
    where
        p.home_points is not null
        and p.away_points is not null
)

select
    rubber_id,
    tie_id,
    source_event_id,
    upstream_source,
    season,
    game_number,
    home_points,
    away_points,
    case
        when home_points > away_points then 1::smallint
        when away_points > home_points then 2::smallint
    end as winner_side,
    is_decider_7pt_game,
    (
        advantage_per_game = 1
        and sudden_death_point = 11
        and not is_decider_7pt_game
        and game_number between 1 and best_of
        and greatest(home_points, away_points) = 11
        and least(home_points, away_points) = 10
    ) as is_10_10_sudden_death_game,
    coalesce(
        best_of is not null
        and game_number between 1 and best_of
        and case
            when is_decider_7pt_game
                then (
                    greatest(home_points, away_points) = 7
                    and least(home_points, away_points) between 0 and 6
                )
            when advantage_per_game = 1 and sudden_death_point = 11
                then (
                    greatest(home_points, away_points) = 11
                    and least(home_points, away_points) between 0 and 10
                )
            else (
                (
                    greatest(home_points, away_points) = 11
                    and least(home_points, away_points) between 0 and 9
                )
                or (
                    greatest(home_points, away_points) > 11
                    and least(home_points, away_points) >= 10
                    and abs(home_points - away_points) = 2
                )
            )
        end,
        false
    ) as is_standard_russia_score,
    fetched_at
from scored
