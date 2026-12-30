"""The best players of each tournament series, such as WTT Champions or the Bundesliga.

A title is a won final of the "Winners" page (``singles_finals``) and a win is counted
as on "By year" (``match_counts``), so the pages never disagree.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import re
import unicodedata

import polars as pl

from .recent import match_counts

# Fewest matches for the list of win rates. A series can have 45 events or only two, so
# the highest of these that still leaves a real list counts.
RATE_MINIMUMS = (20, 10, 5)
MIN_LIST = 10


def series_slug(name: str) -> str:
    """The name of a series for a file: "Superdivisión" becomes "superdivision"."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")


def series_records(played: pl.DataFrame) -> pl.DataFrame:
    """Everyone with a match in ``played``: matches, wins, losses and events.

    An event counts once for a player, however many matches they had there. The season
    of a league is one event.
    """
    sides = pl.concat(
        [
            played.select(
                "gender_category",
                "event_sk",
                pl.col(f"{side}_player_sk").cast(pl.Int64).alias("player_sk"),
            )
            for side in ("p1", "p2")
        ]
    )
    events = sides.group_by("gender_category", "player_sk").agg(
        pl.col("event_sk").n_unique().cast(pl.Int64).alias("events")
    )
    return (
        match_counts(played)
        .join(events, on=["gender_category", "player_sk"], how="left")
        .sort(
            ["gender_category", "wins", "losses", "player_sk"],
            descending=[False, True, False, False],
        )
    )


def rate_minimum(records: pl.DataFrame) -> int:
    """Fewest matches for a win rate: the same number for the men and the women."""
    for minimum in RATE_MINIMUMS:
        enough = records.group_by("gender_category").agg(
            (pl.col("matches") >= minimum).sum().alias("players")
        )
        if enough.height > 0 and enough["players"].min() >= MIN_LIST:  # type: ignore[operator]
            return minimum
    return RATE_MINIMUMS[-1]
