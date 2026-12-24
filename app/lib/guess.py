"""Matches for the game "Guess the winner" on the web demo.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import polars as pl

from .recent import MAX_RD
from .records import BIG_EVENT_TYPES

# The matches a fan is most likely to remember.
ROUNDS = ("SF", "F")
# With a bigger favourite there is not much to guess. Below 51% the page would show
# 50% for both, and then nobody can see which player the ratings had in front.
MIN_FAVOURITE = 0.51
MAX_FAVOURITE = 0.8


def guess_matches(
    matches: pl.DataFrame,
    ratings: pl.DataFrame,
    events: pl.DataFrame,
    *,
    max_rd: float = MAX_RD,
    min_favourite: float = MIN_FAVOURITE,
    max_favourite: float = MAX_FAVOURITE,
) -> pl.DataFrame:
    """Semi-finals and finals of the biggest singles events, oldest first.

    Only matches with a winner, with a small favourite, and with two sure ratings.
    Player A is the one with the lower ID, which says nothing about who won.
    """
    big = events.filter(pl.col("event_type").is_in(BIG_EVENT_TYPES))
    a_is_p1 = pl.col("p1_player_sk") < pl.col("p2_player_sk")
    a_won = pl.col("winner_player_sk") == pl.min_horizontal(
        "p1_player_sk", "p2_player_sk"
    )
    p1_won = pl.col("winner_player_sk") == pl.col("p1_player_sk")
    chance = pl.col("p1_expected_win_prob")
    return (
        matches.filter(
            pl.col("round_code").is_in(ROUNDS)
            & ~pl.col("is_team_rubber").fill_null(False)
            & pl.col("event_sk").is_in(big["event_sk"].to_list())
        )
        .join(
            ratings.select(
                "match_sk",
                "rating_date",
                "rating_seq",
                "p1_actual_score",
                pl.col("p1_player_sk").alias("rated_p1_sk"),
                pl.max_horizontal("p1_pre_rd", "p2_pre_rd").alias("match_rd"),
                "p1_expected_win_prob",
            ),
            on="match_sk",
            how="inner",
        )
        .filter(
            (pl.col("match_rd") <= max_rd)
            & (pl.col("p1_actual_score") != 0.5)
            & pl.max_horizontal(chance, 1 - chance).is_between(
                min_favourite, max_favourite
            )
        )
        .sort("rating_seq")
        .select(
            pl.col("match_sk").cast(pl.Int64),
            "event_sk",
            "gender_category",
            "round_code",
            "rating_date",
            pl.min_horizontal("p1_player_sk", "p2_player_sk")
            .cast(pl.Int64)
            .alias("a_sk"),
            pl.max_horizontal("p1_player_sk", "p2_player_sk")
            .cast(pl.Int64)
            .alias("b_sk"),
            # The two tables can list the players the other way round.
            pl.when(a_is_p1 == (pl.col("rated_p1_sk") == pl.col("p1_player_sk")))
            .then(chance)
            .otherwise(1 - chance)
            .alias("chance_a"),
            pl.when(a_won).then(pl.lit("a")).otherwise(pl.lit("b")).alias("winner"),
            pl.when(p1_won)
            .then("games_won_p1")
            .otherwise("games_won_p2")
            .alias("sets_won"),
            pl.when(p1_won)
            .then("games_won_p2")
            .otherwise("games_won_p1")
            .alias("sets_lost"),
        )
    )
