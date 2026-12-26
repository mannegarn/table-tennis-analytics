{{ config(severity='warn') }}

-- Surface any Korea round bucket mixing Bo5 (3-x) and Bo7 (4-x) played scores
-- in the same (source_event_id, upstream_source, gender_category, stage_bucket,
-- round_code).
select distinct
    source_event_id,
    upstream_source,
    gender_category,
    stage_bucket,
    round_code,
    round_min_winning_games,
    round_max_winning_games
from {{ ref('stg_korea__rubbers') }}
where
    game_state = 'Finished'
    and not is_default_upstream
    and round_min_winning_games is not null
    and round_max_winning_games is not null
    and round_min_winning_games <> round_max_winning_games
