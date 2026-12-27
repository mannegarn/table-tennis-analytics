"""The ratings list at the end of every past month, for the web demo.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Literal

import polars as pl

from .glicko import build_glicko_leaderboard
from .records import NUMBER_ONE_SINCE, month_ends

# What changes from month to month. Name, flag, photo, country and style are the same
# in every month, so they are not here. Nor is the age, on purpose: the age at many
# month ends would give away the month of birth.
MONTH_COLUMNS: tuple[str, ...] = (
    "player_sk",
    "rating",
    "rd",
    "trend_delta",
    "peak_rating",
    "peak_date",
    "matches",
    "wins",
    "losses",
    "win_pct",
    "last_match_date",
)


def past_months(ratings: pl.DataFrame, *, since: date = NUMBER_ONE_SINCE) -> list[date]:
    """The last day of every month that is over, the oldest first.

    A month is over once there is a rated match after it. The month that still runs
    is not listed: its list is the list of today.
    """
    latest = ratings["rating_date"].max()
    if not isinstance(latest, date):
        return []
    return [end for end in month_ends(since, latest) if end < latest]


def month_leaderboards(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    ends: list[date],
    *,
    gender: Literal["men", "women"],
    min_matches: int = 1,
    trend_days: int = 90,
) -> Iterator[tuple[date, pl.DataFrame]]:
    """The list as it stood on each of these days, the newest first.

    ``build_glicko_leaderboard`` works out every one of them, so a past list follows
    the same rules as the list of today. Newest first, because each list then only
    has to look through the matches of the one before it.
    """
    played = ratings.filter(pl.col("gender_category") == gender)
    for end in sorted(ends, reverse=True):
        played = played.filter(pl.col("rating_date") <= end)
        board = build_glicko_leaderboard(
            played,
            players,
            gender=gender,
            as_of_date=end,
            min_matches=min_matches,
            trend_days=trend_days,
        )
        yield end, board.select(MONTH_COLUMNS)
