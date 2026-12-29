"""Points on serve and when receiving (app/lib/serve_points.py)."""

from __future__ import annotations

from datetime import date

import polars as pl
from app.lib.serve_points import average_serve_rate, qualified_servers, serve_points


def _row(
    player_sk: int, source: str, serve: tuple[int, int], receive: tuple[int, int]
) -> dict[str, object]:
    return {
        "player_sk": player_sk,
        "source_system": source,
        "Gender": "Men",
        "Matches": 10,
        "Serve Won": serve[0],
        "Serve Points": serve[1],
        "Receive Won": receive[0],
        "Receive Points": receive[1],
    }


def _points() -> pl.DataFrame:
    return serve_points(
        pl.DataFrame(
            [
                _row(1, "wtt", (300, 500), (200, 500)),
                _row(1, "ttbl", (330, 500), (250, 500)),
                _row(2, "wtt", (900, 1500), (900, 1500)),
                _row(3, "wtt", (99, 100), (99, 100)),
                _row(4, "wtt", (990, 1000), (500, 1000)),
            ]
        )
    )


def _ratings() -> pl.DataFrame:
    """Players 1, 2 and 3 played this year, player 4 two years ago."""
    return pl.DataFrame(
        {
            "gender_category": ["men"] * 3,
            "p1_player_sk": [1, 3, 4],
            "p2_player_sk": [2, 1, 4],
            "rating_date": [date(2026, 5, 1), date(2026, 5, 2), date(2024, 5, 2)],
        }
    )


def test_sources_are_added_up() -> None:
    first = _points().row(0, named=True)
    assert (first["matches"], first["serve_won"], first["serve_played"]) == (
        20,
        630,
        1000,
    )
    assert (first["receive_won"], first["receive_played"]) == (450, 1000)


def test_lists_need_enough_points_and_a_match_in_the_last_year() -> None:
    lists = qualified_servers(_points(), _ratings(), min_points=1000)
    names = {
        kind: lists.filter(pl.col("kind") == kind)["player_sk"].to_list()
        for kind in ("serve", "receive")
    }
    # Best rate first. Player 3 has too few points, player 4 no match this year.
    assert names == {"serve": [1, 2], "receive": [2, 1]}
    top = lists.row(0, named=True)
    assert (top["vs_win_pct"], top["baseline_win_pct"]) == (63.0, 45.0)


def test_average_is_over_all_points() -> None:
    won = 630 + 900 + 99 + 990
    assert average_serve_rate(_points(), "men") == round(100 * won / 3600, 1)


def test_a_player_of_unknown_gender_does_not_stop_the_export() -> None:
    known = _row(1, "wtt", (300, 500), (200, 500))
    unknown = _row(2, "wtt", (300, 500), (200, 500)) | {"Gender": "Unknown"}
    points = serve_points(pl.DataFrame([known, unknown]))
    assert points["player_sk"].to_list() == [1]
