"""Tests for how many matches there are per year, and what is known of them."""

from __future__ import annotations

from datetime import date

import polars as pl
from app.lib.coverage import yearly_coverage


def test_each_match_counts_once_in_its_year_and_gender() -> None:
    ratings = pl.DataFrame(
        {
            "match_sk": [1, 2, 3, 4],
            "gender_category": ["men", "men", "men", "women"],
            "rating_date": [
                date(2024, 12, 31),
                date(2025, 1, 1),
                date(2025, 6, 1),
                date(2025, 3, 1),
            ],
        }
    )
    # Match 2 has two sets with a score, and the set of match 3 does not count.
    games = pl.DataFrame(
        {
            "match_sk": [2, 2, 3, 4, 9],
            "is_rating_eligible": [True, True, False, True, True],
        }
    )
    # One row per server. Match 9 is not rated, so it is left out.
    serves = pl.DataFrame({"match_sk": [2, 2, 9, 9]})

    rows = yearly_coverage(ratings, games, serves).rows()

    assert rows == [
        ("men", 2024, date(2024, 12, 31), date(2024, 12, 31), 1, 0, 0),
        ("men", 2025, date(2025, 1, 1), date(2025, 6, 1), 2, 1, 1),
        ("women", 2025, date(2025, 3, 1), date(2025, 3, 1), 1, 1, 0),
    ]
