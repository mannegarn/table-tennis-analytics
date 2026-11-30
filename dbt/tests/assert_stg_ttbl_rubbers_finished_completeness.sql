-- Verify every Finished rubber has winner_side, set totals, and required player IDs.
select
    rubber_id,
    match_id,
    season,
    rubber_index,
    discipline,
    winner_side,
    home_sets,
    away_sets,
    home_player_1_id,
    home_player_2_id,
    away_player_1_id,
    away_player_2_id
from {{ ref('stg_ttbl__rubbers') }}
where
    game_state = 'Finished'
    and (
        winner_side is null
        or home_sets is null
        or away_sets is null
        or home_player_1_id is null
        or away_player_1_id is null
        or (
            discipline = 'doubles'
            and (home_player_2_id is null or away_player_2_id is null)
        )
    )
