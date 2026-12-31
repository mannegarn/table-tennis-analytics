"""The usual list of a rating: the one the Ratings page starts with.

The ratings of the site count matches. The same sums are done for sets and for points,
and their lists have the same rules. ``standings.py`` counts the places on them, and
``strongest.py`` takes the best for the page "Best against".

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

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
