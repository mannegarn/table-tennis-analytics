{{ config(severity='warn') }}

-- Surface any standalone Ukrainian round mixing Bo5 (3-x) and Bo7 (4-x)
-- played scores in the same (tournament, stage, draw, round, main-draw) bucket.
select distinct
    tournament_slug,
    stage_idx,
    draw_idx,
    draw_name,
    round_idx,
    is_main_draw_path,
    round_min_winning_games,
    round_max_winning_games
from {{ ref('stg_ukraine__rubbers') }}
where
    not is_team_rubber
    and game_state = 'Finished'
    and not is_walkover
    and round_min_winning_games is not null
    and round_max_winning_games is not null
    and round_min_winning_games <> round_max_winning_games
