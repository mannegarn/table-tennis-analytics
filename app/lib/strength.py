"""How strong each competition is, for the Leagues page of the web demo.

Ratings are from before each match, so the result of a match does not count for
its own strength. Only the last ``ACTIVE_DAYS`` count: all ratings started low in
2021, so older matches would make a competition look weaker than it is now.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from .recent import MAX_RD, period
from .records import ACTIVE_DAYS

# With fewer matches the average says more about one draw than about the league.
MIN_STRENGTH_MATCHES = 20


def strength_period(ratings: pl.DataFrame) -> tuple[date, date]:
    """First and last day that count: whoever played in it is an active player."""
    return period(ratings, days=ACTIVE_DAYS + 1)


def competition_strength(
    ratings: pl.DataFrame,
    competitions: pl.DataFrame,
    *,
    max_rd: float = MAX_RD,
    min_matches: int = MIN_STRENGTH_MATCHES,
) -> pl.DataFrame:
    """One row per gender and competition, the strongest matches first.

    ``competitions`` has ``event_sk``, ``league`` and ``competition``. Only matches
    where both players had an RD of ``max_rd`` or less count: a new player starts at
    1500, whatever their level.

    ``match_average`` is the average rating of the two players, over all matches, so
    who plays more counts more. ``average``, ``lowest`` and ``highest`` count each
    player once, with their average rating there.
    """
    by = ["gender_category", "league", "competition"]
    start, _ = strength_period(ratings)
    played = ratings.filter(pl.col("rating_date") >= start).join(
        competitions, on="event_sk", how="inner"
    )
    sure = played.filter(pl.max_horizontal("p1_pre_rd", "p2_pre_rd") <= max_rd)
    per_match = sure.group_by(by).agg(
        pl.len().alias("matches"),
        ((pl.col("p1_pre_rating") + pl.col("p2_pre_rating")) / 2)
        .mean()
        .alias("match_average"),
    )
    sides = pl.concat(
        [
            sure.select(
                *by,
                pl.col(f"p{side}_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(f"p{side}_pre_rating").alias("rating"),
            )
            for side in (1, 2)
        ]
    )
    per_player = (
        sides.group_by(*by, "player_sk")
        .agg(pl.col("rating").mean())
        .group_by(by)
        .agg(
            pl.len().alias("players"),
            pl.col("rating").mean().alias("average"),
            pl.col("rating").min().alias("lowest"),
            pl.col("rating").max().alias("highest"),
        )
    )
    return (
        per_match.filter(pl.col("matches") >= min_matches)
        .join(per_player, on=by, how="inner")
        .join(played.group_by(by).agg(pl.len().alias("played")), on=by, how="inner")
        .sort(
            ["match_average", "league", "competition"], descending=[True, False, False]
        )
    )
