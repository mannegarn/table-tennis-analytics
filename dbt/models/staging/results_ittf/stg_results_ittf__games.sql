{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged per-game scores unpacked from stg_results_ittf__rubbers
-- results_game_scores_raw (already extracted from Bornan Home.Splits /
-- Away.Splits in one pass over day_matches_raw to avoid repeated TOAST
-- decompression). Default/walkover, NO_SCORE, and non-Finished rows emit 0
-- rows.
with tokens as (
    select
        r.rubber_id,
        r.source_event_id,
        r.season,
        r.best_of,
        r.scheduled_games,
        r.fetched_at,
        tok.ord::smallint as game_number,
        btrim(tok.score_token) as score_token
    from {{ ref('stg_results_ittf__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores_raw, ','))
        with ordinality as tok (score_token, ord)
    where
        r.game_state = 'Finished'
        and not r.is_default_upstream
        and not r.is_no_score_upstream
        and r.results_game_scores_raw is not null
),

parsed as (
    select
        rubber_id,
        source_event_id,
        season,
        best_of,
        scheduled_games,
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
    source_event_id,
    season,
    game_number,
    home_points,
    away_points,
    case
        when home_points > away_points then 1::smallint
        when away_points > home_points then 2::smallint
    end as winner_side,
    coalesce(
        coalesce(best_of, scheduled_games) is not null
        and game_number between 1 and coalesce(best_of, scheduled_games)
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
    ) as is_valid_11pt_game,
    fetched_at
from parsed
where
    home_points is not null
    and away_points is not null
