"""Tests for the best of each year: the numbers of the regulars, and the titles."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
from app.lib.years import (
    in_year,
    match_counts,
    most_titles,
    player_years,
    rated_years,
)


def _match(seq: int, day: date, p1: int, p2: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "gender_category": "men",
        "rating_date": day,
        "rating_seq": seq,
        "p1_player_sk": p1,
        "p2_player_sk": p2,
        "p1_pre_rating": 1500.0,
        "p1_pre_rd": 60.0,
        "p1_post_rating": 1500.0,
        "p2_pre_rating": 1500.0,
        "p2_pre_rd": 60.0,
        "p2_post_rating": 1500.0,
        "p1_actual_score": 1.0,
    }
    return row | extra


def _final(winner: int, loser: int, gender: str = "men") -> dict[str, Any]:
    return {"gender_category": gender, "winner_sk": winner, "loser_sk": loser}


LAST_DAY = date(2025, 12, 31)
FIRST_DAY = date(2026, 1, 1)


def test_a_match_belongs_to_the_year_it_was_played_in() -> None:
    ratings = pl.DataFrame([_match(1, LAST_DAY, 1, 2), _match(2, FIRST_DAY, 1, 2)])
    assert rated_years(ratings) == [2026, 2025]
    assert in_year(ratings, 2025)["rating_seq"].to_list() == [1]
    assert in_year(ratings, 2026)["rating_seq"].to_list() == [2]


def test_match_counts_has_both_sides_and_matches_without_a_winner() -> None:
    ratings = pl.DataFrame(
        [
            _match(1, FIRST_DAY, 1, 2),
            _match(2, FIRST_DAY, 2, 1, p1_actual_score=0.0),
            _match(3, FIRST_DAY, 1, 2, p1_actual_score=0.5),
        ]
    )
    counts = match_counts(ratings).sort("player_sk")
    assert counts.select("player_sk", "matches", "wins", "losses").rows() == [
        (1, 3, 2, 0),
        (2, 3, 0, 2),
    ]


def test_player_years_needs_enough_matches_in_that_year() -> None:
    ratings = pl.DataFrame(
        [
            _match(1, LAST_DAY, 2, 3),
            _match(2, FIRST_DAY, 1, 2),
            _match(3, FIRST_DAY, 1, 3),
        ]
    )
    found = player_years(ratings, 2026, min_matches=2)
    assert found.select("player_sk", "matches", "wins").rows() == [(1, 2, 2)]


def test_a_change_starts_with_the_first_match_of_the_year() -> None:
    ratings = pl.DataFrame(
        [
            _match(1, LAST_DAY, 1, 2, p1_post_rating=1700.0),
            _match(
                2,
                FIRST_DAY,
                1,
                2,
                p1_pre_rating=1700.0,
                p1_post_rating=1720.0,
                p2_post_rating=1480.0,
            ),
            # A rough guess before the first match says nothing about the year.
            _match(3, FIRST_DAY, 3, 4, p1_pre_rd=101.0, p1_post_rating=1400.0),
            # The next year must not count either.
            _match(4, date(2027, 1, 1), 1, 2, p1_post_rating=2000.0),
        ]
    )
    found = player_years(ratings, 2026, min_matches=1)
    assert found.select("player_sk", "rating_before", "rating_after").rows() == [
        (1, 1700.0, 1720.0),
        (2, 1500.0, 1480.0),
        (3, None, None),
        (4, 1500.0, 1500.0),
    ]


def test_most_titles_breaks_ties_by_finals_and_then_wins() -> None:
    finals = pl.DataFrame([_final(1, 2), _final(3, 2), _final(2, 4), _final(5, 6)])
    counts = pl.DataFrame(
        {
            "gender_category": ["men"] * 6,
            "player_sk": [1, 2, 3, 4, 5, 6],
            "matches": [50] * 6,
            "wins": [10, 20, 30, 40, 5, 1],
            "losses": [0] * 6,
        }
    )
    found = most_titles(finals, counts)
    # Everyone has one title. Player 2 was in three finals, and player 4 won none.
    assert found.select("player_sk", "titles", "finals").rows() == [
        (2, 1, 3),
        (3, 1, 1),
        (1, 1, 1),
        (5, 1, 1),
    ]
