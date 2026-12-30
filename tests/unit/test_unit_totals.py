"""Sets and points won and lost per player (app/lib/unit_totals.py)."""

from __future__ import annotations

import polars as pl
from app.lib.unit_totals import unit_totals


def _counts(column: str, rows: list[tuple[int, int, int, int]]) -> pl.DataFrame:
    names = ("p1_player_sk", "p2_player_sk", f"{column}_p1", f"{column}_p2")
    return pl.DataFrame(rows, schema=names, orient="row")


def test_adds_up_both_sides_of_the_table() -> None:
    totals = unit_totals(
        {
            "sets": _counts("games_won", [(1, 2, 3, 1), (3, 1, 0, 3)]),
            "points": _counts("points_won", [(1, 2, 44, 30)]),
        }
    )

    assert totals[1] == {
        "sets": {"matches": 2, "won": 6, "lost": 1},
        "points": {"matches": 1, "won": 44, "lost": 30},
    }
    assert totals[2]["points"] == {"matches": 1, "won": 30, "lost": 44}
    # The points of the only match of player 3 are not known.
    assert totals[3] == {"sets": {"matches": 1, "won": 0, "lost": 3}}
