{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged USA per-game scores (1 row per rubber_id, game_number) for Finished
-- non-walkover, non-bye, non-skipped senior singles matches. Unpacks directly
-- from stg_usa__rubbers.results_game_scores_raw without re-detoasting raw JSONB.
with tokens as (
    select
        r.rubber_id,
        r.tournament_id,
        r.source_event_id,
        r.event_year,
        r.category,
        r.best_of,
        r.fetched_at,
        tok.raw_ord,
        btrim(tok.score_token) as raw_score
    from {{ ref('stg_usa__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores_raw, ','))
        with ordinality as tok (score_token, raw_ord)
    where
        r.game_state = 'Finished'
        and not r.is_walkover
        and not r.is_bye
        and not r.is_skipped
        and r.results_game_scores_raw is not null
),

parsed as (
    select
        rubber_id,
        tournament_id,
        source_event_id,
        event_year,
        category,
        best_of,
        raw_ord,
        raw_score,
        case
            when raw_score !~ '^[0-9]{1,4}-[0-9]{1,4}$' then null::smallint
            else split_part(raw_score, '-', 1)::smallint
        end as home_points,
        case
            when raw_score !~ '^[0-9]{1,4}-[0-9]{1,4}$' then null::smallint
            else split_part(raw_score, '-', 2)::smallint
        end as away_points,
        fetched_at
    from tokens
),

numbered as (
    select
        rubber_id,
        tournament_id,
        source_event_id,
        event_year,
        category,
        best_of,
        row_number() over (
            partition by rubber_id
            order by raw_ord asc
        )::smallint as game_number,
        raw_score,
        home_points,
        away_points,
        fetched_at
    from parsed
    where
        home_points is not null
        and away_points is not null
)

select
    rubber_id,
    tournament_id,
    source_event_id,
    event_year,
    category,
    game_number,
    raw_score,
    home_points,
    away_points,
    case
        when home_points > away_points then 1::smallint
        when away_points > home_points then 2::smallint
    end as winner_side,
    coalesce(
        best_of is not null
        and game_number between 1 and best_of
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
from numbered
