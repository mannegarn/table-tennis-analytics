{{ config(severity='warn') }}

-- Surface any FNTR round bucket mixing Bo5 (3-x) and Bo7 (4-x) played scores
-- in the same (championship_id, discipline_id, fntr_stage_bucket, round_code).
select distinct
    source_event_id,
    championship_id,
    discipline_id,
    fntr_stage_bucket,
    round_code,
    round_min_winning_games,
    round_max_winning_games
from {{ ref('stg_russia__rubbers') }}
where
    upstream_source = 'fntr'
    and game_state = 'Finished'
    and not is_default_upstream
    and round_min_winning_games is not null
    and round_max_winning_games is not null
    and round_min_winning_games <> round_max_winning_games
