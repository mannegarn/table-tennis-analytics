"""A rating plus a learned change (app/lib/rating_change.py)."""

from __future__ import annotations

import pytest
from app.lib.glicko import glicko2_win_probability
from app.lib.rating_change import Change, after_match

START = Change(points=0.0, unsure=100.0)
EVEN: dict[str, float] = {
    "rating": 1800.0,
    "rd": 60.0,
    "opponent_rating": 1800.0,
    "opponent_rd": 60.0,
}


def test_a_win_counts_for_more_against_a_stronger_opponent() -> None:
    weak = after_match(START, **{**EVEN, "opponent_rating": 1500.0}, score=1.0)
    strong = after_match(START, **{**EVEN, "opponent_rating": 2100.0}, score=1.0)
    assert 0.0 < weak.points < strong.points


def test_a_loss_is_the_mirror_of_a_win_and_both_make_it_surer() -> None:
    won, lost = (after_match(START, **EVEN, score=score) for score in (1.0, 0.0))
    assert won.points == pytest.approx(-lost.points)
    assert won.unsure == pytest.approx(lost.unsure)
    assert won.unsure < START.unsure


def test_results_as_expected_change_nothing() -> None:
    """The share of points the ratings expect, and one win weighed against one loss."""
    ratings = {**EVEN, "opponent_rating": 1650.0}
    chance = glicko2_win_probability(1800.0, 60.0, 1650.0, 60.0)
    share = after_match(START, **ratings, score=chance, weight=40.0)
    assert share.points == pytest.approx(0.0, abs=1e-9)
    won, lost = (after_match(START, **ratings, score=score) for score in (1.0, 0.0))
    average = chance * won.points + (1.0 - chance) * lost.points
    assert average == pytest.approx(0.0, abs=1e-9)


def test_the_same_share_of_more_points_says_more() -> None:
    few, many = (
        after_match(START, **EVEN, score=0.6, weight=points) for points in (10.0, 40.0)
    )
    assert 0.0 < few.points < many.points
    assert few.unsure > many.unsure
