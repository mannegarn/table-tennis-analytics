"""The ratings of both players just before a match, and the winner's chance.

Every list of matches in the web demo shows these three small under the match, so they
come from one place.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import polars as pl


def winner_odds(ratings: pl.DataFrame) -> pl.DataFrame:
    """One row per rated match: ``winner_rating``, ``loser_rating``, ``winner_chance``.

    A draw has no winner. It keeps the two players in the order of the data.
    """
    p2_won = pl.col("p1_actual_score") == 0.0
    p1, p2 = pl.col("p1_pre_rating"), pl.col("p2_pre_rating")
    chance = pl.col("p1_expected_win_prob")
    return ratings.select(
        "match_sk",
        pl.when(p2_won).then(p2).otherwise(p1).alias("winner_rating"),
        pl.when(p2_won).then(p1).otherwise(p2).alias("loser_rating"),
        pl.when(p2_won).then(1 - chance).otherwise(chance).alias("winner_chance"),
    )
