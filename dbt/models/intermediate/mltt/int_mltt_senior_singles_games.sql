{{ config(
    materialized='table',
    post_hook="analyze {{ this }}",
) }}

-- Unpacked per-game scores for Finished 2-player same-gender MLTT senior
-- singles rubbers (strictly excluding Season 2 cross-gender M-vs-F singles,
-- doubles, and Golden Game). Excludes default results (WO/DSQ/INJ/RET/DNS/
-- NO_SCORE) and OMIT overrides, applies verified score fixes from
-- staging_corrections.mltt_match_score_overrides, and validates MLTT's
-- 11-point 10-10 Golden Point sudden-death rule.
with resolved_rubbers as (
    select
        r.rubber_id,
        r.tie_id,
        r.schedule_id,
        r.season_id,
        r.source_event_id,
        r.season,
        r.season_number,
        r.season_start_year,
        r.rubber_number,
        r.slot_name,
        r.gender_category,
        r.match_format,
        r.home_games_won,
        r.away_games_won,
        r.games_count,
        nullif(btrim(o.result_code), '') as override_result_code,
        nullif(btrim(o.results_game_scores), '') as override_game_scores
    from {{ ref('stg_mltt__rubbers') }} as r
    left join {{ ref('mltt_match_score_overrides') }} as o
        on r.rubber_id = nullif(btrim(o.rubber_id), '')
    where
        r.discipline = 'singles'
        and r.game_state = 'Finished'
        and not r.is_cross_gender
        and r.gender_category in ('men', 'women')
        and r.home_player_1_id is not null
        and r.away_player_1_id is not null
),

eligible_rubbers as (
    select
        rubber_id,
        tie_id,
        schedule_id,
        season_id,
        source_event_id,
        season,
        season_number,
        season_start_year,
        rubber_number,
        slot_name,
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

override_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.schedule_id,
        e.season_id,
        e.source_event_id,
        e.season,
        e.season_number,
        e.season_start_year,
        e.rubber_number,
        e.slot_name,
        e.gender_category,
        e.match_format,
        tok.game_number::smallint as game_number,
        split_part(btrim(tok.score_token), '-', 1)::smallint as p1_points,
        split_part(btrim(tok.score_token), '-', 2)::smallint as p2_points
    from eligible_rubbers as e
    cross join
        lateral unnest(string_to_array(e.override_game_scores, ','))
        with ordinality as tok (score_token, game_number)
    where
        e.result_code in ('PLAYED', 'DRAW')
        and e.override_game_scores is not null
        and upper(e.override_game_scores) <> 'OMIT'
        and btrim(tok.score_token) ~ '^[0-9]{1,4}-[0-9]{1,4}$'
        and btrim(tok.score_token) <> '0-0'
),

upstream_games as (
    select
        e.rubber_id,
        e.tie_id,
        e.schedule_id,
        e.season_id,
        e.source_event_id,
        e.season,
        e.season_number,
        e.season_start_year,
        e.rubber_number,
        e.slot_name,
        e.gender_category,
        e.match_format,
        sg.game_number,
        sg.home_points as p1_points,
        sg.away_points as p2_points
    from eligible_rubbers as e
    inner join {{ ref('stg_mltt__games') }} as sg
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
    schedule_id,
    season_id,
    source_event_id,
    season,
    season_number,
    season_start_year,
    rubber_number,
    slot_name,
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
