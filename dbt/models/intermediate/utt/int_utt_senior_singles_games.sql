{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player UTT senior singles rubbers
-- (excluding mixed doubles, unplayed dead rubbers, missing-player rubbers,
-- default results, and OMIT overrides). Applies active overrides from
-- staging_corrections.utt_match_score_overrides and validates UTT's 11-point
-- 10-10 Golden Point sudden-death rule.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.source_event_id,
        r.season_number,
        r.season,
        r.rubber_number,
        r.gender_category,
        r.match_format,
        r.home_games_won,
        r.away_games_won,
        r.games_count,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_utt__rubbers') }} as r
    left join {{ ref('utt_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and r.gender_category in ('men', 'women')
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season_number,
        season,
        rubber_number,
        gender_category,
        match_format,
        upper(
            coalesce(
                override_result_code,
                case
                    when
                        home_games_won = away_games_won
                        and home_games_won > 0
                        and games_count > 0
                        then 'DRAW'
                    else 'PLAYED'
                end
            )
        ) as result_code,
        override_game_scores
    from resolved_rubbers
),

override_tokens as (
    select
        e.rubber_id,
        e.tie_id,
        e.source_event_id,
        e.season_number,
        e.season,
        e.rubber_number,
        e.gender_category,
        e.match_format,
        tok.raw_ord,
        btrim(tok.score_token) as score_token
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, raw_ord)
    where
        e.result_code in ('PLAYED', 'DRAW')
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
),

override_parsed as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season_number,
        season,
        rubber_number,
        gender_category,
        match_format,
        raw_ord,
        case
            when score_token ~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then split_part(score_token, '-', 1)::smallint
        end as p1_points,
        case
            when score_token ~ '^[0-9]{1,4}-[0-9]{1,4}$'
                then split_part(score_token, '-', 2)::smallint
        end as p2_points
    from override_tokens
),

override_games as (
    select
        rubber_id,
        tie_id,
        source_event_id,
        season_number,
        season,
        rubber_number,
        gender_category,
        match_format,
        row_number() over (
            partition by rubber_id
            order by raw_ord asc
        )::smallint as game_number,
        p1_points,
        p2_points
    from override_parsed
    where
        p1_points is not null
        and p2_points is not null
        and (p1_points > 0 or p2_points > 0)
),

upstream_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.source_event_id,
        e.season_number,
        e.season,
        e.rubber_number,
        e.gender_category,
        e.match_format,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_utt__games') }} as sg
        on e.rubber_id = sg.rubber_id
    where
        e.result_code in ('PLAYED', 'DRAW')
        and e.override_game_scores is null
),

all_games as (
    select * from override_games
    union all
    select * from upstream_games
)

select
    rubber_id,
    tie_id,
    source_event_id,
    season_number,
    season,
    rubber_number,
    gender_category,
    match_format,
    game_number,
    p1_points,
    p2_points,
    p1_points as p1_points_played,
    p2_points as p2_points_played,
    abs(p1_points - p2_points)::smallint as point_margin,
    case
        when p1_points > p2_points then 1::smallint
        when p2_points > p1_points then 2::smallint
    end as winner_side,
    (
        greatest(p1_points, p2_points) = 11
        and least(p1_points, p2_points) = 10
    ) as is_10_10_sudden_death_game,
    (
        game_number between 1 and 3
        and greatest(p1_points, p2_points) = 11
        and least(p1_points, p2_points) between 0 and 10
    ) as is_valid_game_score
from all_games
