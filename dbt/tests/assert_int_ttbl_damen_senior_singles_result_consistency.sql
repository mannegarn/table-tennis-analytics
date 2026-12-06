-- Mirror WTT/TTBL ADR 0013 consistency checks on int_ttbl_damen_senior_singles:
-- 0 score anomalies, 0 invalid game scores, NULL game/point totals on defaults,
-- valid best-of-5 scores on played rubbers, and full reconciliation with unpacked games.
select
    rubber_id,
    meeting_id,
    season,
    rubber_number,
    result_code,
    result_type,
    is_default_result,
    is_rating_eligible,
    winner_side,
    defaulting_side,
    games_won_p1,
    games_won_p2,
    derived_games_p1,
    derived_games_p2,
    points_won_p1,
    points_won_p2,
    has_score_anomaly,
    has_invalid_game_score
from {{ ref('int_ttbl_damen_senior_singles') }}
where
    has_score_anomaly
    or has_invalid_game_score
    or (
        result_type = 'played'
        and (
            not is_rating_eligible
            or winner_side is null
            or defaulting_side is not null
            or games_won_p1 is null
            or games_won_p2 is null
            or greatest(games_won_p1, games_won_p2) <> 3
            or least(games_won_p1, games_won_p2) not between 0 and 2
            or (
                derived_games_p1 is not null
                and (
                    derived_games_p1 <> games_won_p1
                    or derived_games_p2 <> games_won_p2
                )
            )
        )
    )
    or (
        is_default_result
        and (
            is_rating_eligible
            or games_won_p1 is not null
            or games_won_p2 is not null
            or points_won_p1 is not null
            or points_won_p2 is not null
            or derived_games_p1 is not null
            or derived_games_p2 is not null
            or (winner_side is not null and defaulting_side is null)
        )
    )
