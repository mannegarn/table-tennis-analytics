"""How many rated matches there are per year, and how much is known about each.

For the Data page of the web demo. Pure Polars, no Streamlit, so it can be
unit-tested directly.
"""

from __future__ import annotations

import polars as pl


def yearly_coverage(
    ratings: pl.DataFrame, games: pl.DataFrame, serves: pl.DataFrame
) -> pl.DataFrame:
    """One row per gender and year with a rated match, oldest year first.

    ``ratings`` has one row per rated match. ``set_scores`` counts those with the
    points of their sets (``games``, one row per set), and ``every_point`` those with
    a record of each point (``serves``, one row per match and server).
    """
    scored = games.filter("is_rating_eligible").select("match_sk").unique()
    recorded = serves.select("match_sk").unique()
    return (
        ratings.select(
            "gender_category",
            "rating_date",
            pl.col("match_sk").is_in(scored["match_sk"].implode()).alias("set_scores"),
            pl.col("match_sk")
            .is_in(recorded["match_sk"].implode())
            .alias("every_point"),
        )
        .group_by("gender_category", pl.col("rating_date").dt.year().alias("year"))
        .agg(
            pl.col("rating_date").min().alias("first"),
            pl.col("rating_date").max().alias("last"),
            pl.len().alias("matches"),
            pl.col("set_scores").sum(),
            pl.col("every_point").sum(),
        )
        .sort("gender_category", "year")
    )
