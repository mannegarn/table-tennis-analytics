{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged Korean per-game scores unpacked strictly from
-- stg_korea__rubbers.results_game_scores (zero TOAST re-joins to raw tables).
-- Default/walkover and non-Finished matches emit 0 rows. Validates KSOC
-- standard 11-point win-by-2 and KTTP Game 5 first_to_6_deuce rules.
with tokens as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.upstream_source,
        r.season,
        r.best_of,
        r.decider_game_rule,
        r.fetched_at,
        tok.ord::smallint as game_number,
        btrim(tok.score_token) as score_token
    from {{ ref('stg_korea__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores, ','))
        with ordinality as tok (score_token, ord)
    where
        r.game_state = 'Finished'
        and not r.is_default_upstream
        and r.results_game_scores is not null
),

parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        upstream_source,
        season,
        best_of,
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
        (p.decider_game_rule = 'first_to_6_deuce' and p.game_number = p.best_of)
            as is_decider_6pt_deuce_game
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
    is_decider_6pt_deuce_game,
    coalesce(
        best_of is not null
        and game_number between 1 and best_of
        and case
            when is_decider_6pt_deuce_game
                then (
                    (
                        greatest(home_points, away_points) = 6
                        and least(home_points, away_points) between 0 and 4
                    )
                    or (
                        greatest(home_points, away_points) > 6
                        and least(home_points, away_points) >= 5
                        and abs(home_points - away_points) = 2
                    )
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
    ) as is_standard_korea_score,
    fetched_at
from scored
