"""Tests for the best players of a tournament series."""

from __future__ import annotations

import polars as pl
from app.lib.series import rate_minimum, series_records, series_slug


def _match(event: int, p1: int, p2: int, score: float = 1.0) -> dict[str, object]:
    return {
        "event_sk": event,
        "gender_category": "men",
        "p1_player_sk": p1,
        "p2_player_sk": p2,
        "p1_actual_score": score,
    }


def test_an_event_counts_once_for_a_player() -> None:
    played = pl.DataFrame(
        [_match(1, 1, 2), _match(1, 3, 1), _match(2, 1, 3), _match(2, 2, 3, 0.5)]
    )
    found = series_records(played)
    columns = ("player_sk", "matches", "wins", "losses", "events")
    assert found.select(columns).rows() == [
        (1, 3, 2, 1, 2),
        (3, 3, 1, 1, 2),
        (2, 2, 0, 1, 2),
    ]


def _records(men: list[int], women: list[int]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "gender_category": ["men"] * len(men) + ["women"] * len(women),
            "matches": men + women,
        }
    )


def test_the_minimum_leaves_a_list_for_the_men_and_the_women() -> None:
    assert rate_minimum(_records([25] * 10, [25] * 10)) == 20
    assert rate_minimum(_records([25] * 10, [12] * 10)) == 10
    assert rate_minimum(_records([25] * 10, [25] * 9)) == 5
    # A league of only the men does not wait for the women.
    assert rate_minimum(_records([25] * 10, [])) == 20
    assert rate_minimum(_records([1], [1])) == 5


def test_the_name_of_a_file_has_only_plain_letters() -> None:
    assert series_slug("WTT Champions") == "wtt-champions"
    assert series_slug("Superdivisión") == "superdivision"
    assert series_slug("Korean President's Cup") == "korean-president-s-cup"
