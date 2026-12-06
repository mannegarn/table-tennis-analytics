-- Verify every Finished rubber has winner_side, set totals, and required player IDs
-- (allowing absent-slot NULLs only on walkover/penalty rubbers).
select
    rubber_id,
    meeting_id,
    season,
    rubber_index,
    discipline,
    home_wo,
    guest_wo,
    home_penalty,
    guest_penalty,
    winner_side,
    home_sets,
    away_sets,
    home_player_1_id,
    home_player_2_id,
    away_player_1_id,
    away_player_2_id
from {{ ref('stg_ttbl_damen__rubbers') }}
where
    game_state = 'Finished'
    and (
        winner_side is null
        or home_sets is null
        or away_sets is null
        or (
            not home_wo
            and not guest_wo
            and not home_penalty
            and not guest_penalty
            and (
                home_player_1_id is null
                or away_player_1_id is null
                or (
                    discipline = 'doubles'
                    and (home_player_2_id is null or away_player_2_id is null)
                )
            )
        )
    )
