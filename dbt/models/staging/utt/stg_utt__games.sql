{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Staged per-game scores unpacked directly from stg_utt__rubbers
-- results_game_scores_raw (never re-detoasting ingest_utt.matches_raw).
-- Validates UTT's fixed 3-game, 11-point, 10-10 Golden Point sudden-death
-- scoring rules.
with tokens as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season_number,
        r.season,
        r.rubber_number,
        r.discipline,
        r.gender_category,
        r.fetched_at,
        tok.ord::smallint as game_number,
        btrim(tok.score_token) as score_token
    from {{ ref('stg_utt__rubbers') }} as r
    cross join
        lateral unnest(string_to_array(r.results_game_scores_raw, ','))
        with ordinality as tok (score_token, ord)
    where
        r.game_state = 'Finished'
        and r.results_game_scores_raw is not null
),

parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season_number,
        season,
        rubber_number,
        discipline,
        gender_category,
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
    season_number,
    season,
    rubber_number,
    discipline,
    gender_category,
    game_number,
    home_points,
    away_points,
    abs(home_points - away_points)::smallint as point_margin,
    case
        when home_points > away_points then 'Home'::text
        when away_points > home_points then 'Away'::text
    end as winner_side,
    (
        greatest(home_points, away_points) = 11
        and least(home_points, away_points) = 10
    ) as is_10_10_sudden_death_game,
    (
        game_number between 1 and 3
        and greatest(home_points, away_points) = 11
        and least(home_points, away_points) between 0 and 10
    ) as is_standard_utt_score,
    fetched_at
from parsed
where
    home_points is not null
    and away_points is not null
