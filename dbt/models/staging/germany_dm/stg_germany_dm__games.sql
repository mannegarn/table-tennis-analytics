{{ config(
    materialized='table',
    pre_hook=["set local jit = off", "set local enable_memoize = off"],
    post_hook="analyze {{ this }}",
) }}

-- Staged German National Championships per-game scores
-- (1 row per rubber_id, game_number) for Finished non-walkover, non-bye
-- senior singles matches. Unpacks directly from
-- stg_germany_dm__rubbers.results_game_scores_raw without re-reading draws_raw.
with raw_games as (
    select
        r.rubber_id,
        r.event_year,
        r.match_key,
        r.category,
        r.best_of,
        tok.raw_ord,
        btrim(tok.score_token) as raw_score,
        r.fetched_at
    from {{ ref('stg_germany_dm__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores_raw, ','))
        with ordinality as tok (score_token, raw_ord)
    where
        r.game_state = 'Finished'
        and not r.is_walkover
        and not r.is_bye
        and r.result_hint is null
        and r.results_game_scores_raw is not null
),

parsed as (
    select
        rubber_id,
        event_year,
        match_key,
        category,
        best_of,
        raw_ord,
        raw_score,
        case
            when raw_score !~ '^[0-9]{1,4}-[0-9]{1,4}$' then null::smallint
            when split_part(raw_score, '-', 1)::integer > 32767 then null::smallint
            else split_part(raw_score, '-', 1)::smallint
        end as home_points,
        case
            when raw_score !~ '^[0-9]{1,4}-[0-9]{1,4}$' then null::smallint
            when split_part(raw_score, '-', 2)::integer > 32767 then null::smallint
            else split_part(raw_score, '-', 2)::smallint
        end as away_points,
        fetched_at
    from raw_games
),

numbered as (
    select
        rubber_id,
        event_year,
        match_key,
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
    event_year,
    match_key,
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
