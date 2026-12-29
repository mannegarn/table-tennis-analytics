"""Where a player stands in the ratings by sets and by points.

The ratings of the site count matches. The same sums can be done for sets and for
points. The player page of the web demo shows only the place in those lists, as one
line: three ratings for one player confuse more than they tell. The lists themselves
are on the page "Best against" (``strongest.py``).

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

import polars as pl

from .glicko import build_glicko_leaderboard
from .records import ACTIVE_DAYS, MIN_MATCHES

# The volume leaderboards of the Streamlit site add totals that are not needed here.
# The rating, and so the order, comes from the same function.
Unit = Literal["sets", "points"]


def usual_board(
    ratings: pl.DataFrame, players: pl.DataFrame, *, gender: Literal["men", "women"]
) -> pl.DataFrame:
    """The list as the Ratings page first shows it, best rating first.

    That is: enough matches, and one in the last year (as in ``records.py``).
    """
    board = build_glicko_leaderboard(
        ratings, players, gender=gender, min_matches=MIN_MATCHES
    )
    latest = pl.col("last_match_date").max()
    return board.filter(
        pl.col("last_match_date") >= latest - timedelta(days=ACTIVE_DAYS)
    ).sort("rating", descending=True)


def usual_ranks(
    ratings: pl.DataFrame, players: pl.DataFrame, *, gender: Literal["men", "women"]
) -> dict[int, int]:
    """The place of each player on that list."""
    active = usual_board(ratings, players, gender=gender)
    return {
        int(player_sk): place
        for place, player_sk in enumerate(active["player_sk"].to_list(), start=1)
    }


def other_ranks(
    unit_ratings: dict[Unit, pl.DataFrame], players: pl.DataFrame
) -> dict[int, dict[str, Any]]:
    """``{player_sk: {"sets": 4, "points": 2}}``, for players on at least one list."""
    genders: tuple[Literal["men", "women"], ...] = ("men", "women")
    found: dict[int, dict[str, Any]] = {}
    for unit, ratings in unit_ratings.items():
        for gender in genders:
            for sk, place in usual_ranks(ratings, players, gender=gender).items():
                found.setdefault(sk, {})[unit] = place
    return found
