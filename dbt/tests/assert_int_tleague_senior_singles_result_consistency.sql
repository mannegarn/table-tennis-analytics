-- Assert result, score, and rating-eligibility consistency in
-- int_tleague_senior_singles (including Victory Match, Tie 400 handicap,
-- and OMIT score-override rules).
select
    rubber_id,
    result_type,
    is_victory_match,
    has_handicap_advantage,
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
from {{ ref('int_tleague_senior_singles') }}
where
    has_score_anomaly
    or has_invalid_game_score
    or (is_victory_match and is_rating_eligible)
    or (has_handicap_advantage and is_rating_eligible)
    or (
        result_type = 'played'
        and (
            (
                not is_victory_match
                and not has_handicap_advantage
                and not is_rating_eligible
            )
            or winner_side is null
            or defaulting_side is not null
            or games_won_p1 is null
            or games_won_p2 is null
            or (
                derived_games_p1 is not null
                and (
                    derived_games_p1 <> games_won_p1
                    or derived_games_p2 <> games_won_p2
                    or points_won_p1 is null
                    or points_won_p2 is null
                )
            )
        )
    )
    or (
        is_default_result
        and (
            is_rating_eligible
            or defaulting_side is null
            or games_won_p1 is not null
            or games_won_p2 is not null
            or derived_games_p1 is not null
            or derived_games_p2 is not null
            or points_won_p1 is not null
            or points_won_p2 is not null
        )
    )
