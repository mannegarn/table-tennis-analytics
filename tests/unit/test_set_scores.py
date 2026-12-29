"""The points of every set of a match (app/lib/set_scores.py)."""

from __future__ import annotations

import polars as pl
from app.lib.set_scores import set_scores


def _matches(score: tuple[int, int] = (2, 1)) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "match_sk": [1],
            "p1_player_sk": [10],
            "p2_player_sk": [20],
            "games_won_p1": [score[0]],
            "games_won_p2": [score[1]],
        }
    )


def _games(valid: bool = True) -> pl.DataFrame:
    # Out of order on purpose.
    return pl.DataFrame(
        {
            "match_sk": [1, 1, 1],
            "game_number": [3, 1, 2],
            "p1_points": [12, 11, 9],
            "p2_points": [10, 8, 11],
            "winner_side": [1, 1, 2],
            "is_valid_game_score": [valid, True, True],
        }
    )


def _by_player(found: pl.DataFrame) -> dict[int, str]:
    return dict(zip(found["player_sk"], found["sets"], strict=True))


def test_each_player_reads_the_sets_from_their_own_side() -> None:
    assert _by_player(set_scores(_matches(), _games())) == {
        10: "11-8 9-11 12-10",
        20: "8-11 11-9 10-12",
    }


def test_a_match_with_a_set_missing_is_left_out() -> None:
    assert set_scores(_matches(), _games(valid=False)).is_empty()
    assert set_scores(_matches((3, 1)), _games()).is_empty()
