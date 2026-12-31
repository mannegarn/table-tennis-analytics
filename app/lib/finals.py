"""Every singles final, for the "Finals" page of the web demo.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import polars as pl

from .clutch import counted_matches
from .match_odds import winner_odds


def singles_finals(matches: pl.DataFrame, ratings: pl.DataFrame) -> pl.DataFrame:
    """Finals of singles events with a winner, newest first.

    The same finals as the "finals" of ``clutch_records``, so the record on a
    player's page and the list behind it always agree. Finals inside team matches
    do not count, nor do finals that were not played to the end.
    """
    p1_won = pl.col("winner_side") == 1
    return (
        counted_matches(matches)
        .filter(
            (pl.col("round_code") == "F") & ~pl.col("is_team_rubber").fill_null(False)
        )
        .join(
            ratings.select("match_sk", "rating_date", "rating_seq"),
            on="match_sk",
            how="inner",
        )
        .join(winner_odds(ratings), on="match_sk")
        .sort("rating_seq", descending=True)
        .select(
            "event_sk",
            "gender_category",
            "rating_date",
            pl.when(p1_won)
            .then("p1_player_sk")
            .otherwise("p2_player_sk")
            .cast(pl.Int64)
            .alias("winner_sk"),
            pl.when(p1_won)
            .then("p2_player_sk")
            .otherwise("p1_player_sk")
            .cast(pl.Int64)
            .alias("loser_sk"),
            pl.when(p1_won)
            .then("games_won_p1")
            .otherwise("games_won_p2")
            .alias("sets_won"),
            pl.when(p1_won)
            .then("games_won_p2")
            .otherwise("games_won_p1")
            .alias("sets_lost"),
            "winner_rating",
            "loser_rating",
            pl.col("winner_chance").alias("chance"),
        )
    )
