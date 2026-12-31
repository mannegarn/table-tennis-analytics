"""The ratings before a match, the winner first (app/lib/match_odds.py)."""

from __future__ import annotations

import polars as pl
import pytest
from app.lib.match_odds import winner_odds


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (1.0, (2100.0, 1900.0, 0.75)),
        (0.0, (1900.0, 2100.0, 0.25)),
        # A draw has no winner, so the order of the data stays.
        (0.5, (2100.0, 1900.0, 0.75)),
    ],
)
def test_the_winner_comes_first(
    score: float, expected: tuple[float, float, float]
) -> None:
    ratings = pl.DataFrame(
        {
            "match_sk": [1],
            "p1_pre_rating": [2100.0],
            "p2_pre_rating": [1900.0],
            "p1_expected_win_prob": [0.75],
            "p1_actual_score": [score],
        }
    )
    assert winner_odds(ratings).row(0)[1:] == expected
