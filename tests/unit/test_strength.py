"""Unit tests for the strength of competitions (app/lib/strength.py)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import polars as pl
import pytest
from app.lib.strength import competition_strength

LATEST = date(2026, 6, 30)
COMPETITIONS = pl.DataFrame(
    {
        "event_sk": [1, 2, 3],
        "league": ["ttbl", "ttbl", "uk"],
        "competition": ["Bundesliga", "Bundesliga", "Premier"],
    }
)


def _match(p1: int, r1: float, p2: int, r2: float, **changes: Any) -> dict[str, Any]:
    return {
        "event_sk": 1,
        "gender_category": "men",
        "rating_date": LATEST,
        "p1_player_sk": p1,
        "p1_pre_rating": r1,
        "p1_pre_rd": 60.0,
        "p2_player_sk": p2,
        "p2_pre_rating": r2,
        "p2_pre_rd": 60.0,
        **changes,
    }


def _strength(rows: list[dict[str, Any]], min_matches: int = 1) -> list[dict[str, Any]]:
    found = competition_strength(
        pl.DataFrame(rows), COMPETITIONS, min_matches=min_matches
    )
    return found.to_dicts()


def test_a_match_counts_each_time_but_a_player_only_once() -> None:
    # Player 1 plays twice, in two seasons of the same league.
    rows = [_match(1, 2000, 2, 1800), _match(1, 2100, 3, 1500, event_sk=2)]
    [row] = _strength(rows)

    assert (row["matches"], row["players"]) == (2, 3)
    assert row["match_average"] == pytest.approx((1900 + 1800) / 2)
    assert row["average"] == pytest.approx((2050 + 1800 + 1500) / 3)
    assert (row["lowest"], row["highest"]) == (1500, 2050)


def test_a_match_with_an_unsure_rating_is_played_but_does_not_count() -> None:
    rows = [_match(1, 2000, 2, 1800), _match(1, 2000, 9, 1500, p2_pre_rd=100.1)]
    [row] = _strength(rows)

    assert (row["matches"], row["played"], row["players"]) == (1, 2, 2)
    assert row["lowest"] == 1800


def test_the_last_365_days_count_with_the_first_day() -> None:
    first = LATEST - timedelta(days=365)
    rows = [
        _match(1, 2000, 2, 2000),
        _match(1, 1000, 2, 1000, rating_date=first),
        _match(1, 100, 2, 100, rating_date=first - timedelta(days=1)),
    ]
    [row] = _strength(rows)

    assert row["match_average"] == 1500


def test_few_matches_are_left_out_and_the_strongest_is_first() -> None:
    weak = [_match(1, 1500, 2, 1500)] * 2
    strong = [_match(3, 1900, 4, 1900, event_sk=3)] * 2
    single = [_match(5, 2500, 6, 2500, gender_category="women")]
    rows = _strength(weak + strong + single, min_matches=2)

    assert [row["competition"] for row in rows] == ["Premier", "Bundesliga"]
