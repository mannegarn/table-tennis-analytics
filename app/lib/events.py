"""The rated matches of every event, for the event pages of the web demo.

The page adds up wins, upsets and rating changes itself. What is here is what it
cannot see in the matches: who won, and whose rating was sure enough.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from .match_odds import winner_odds
from .recent import MAX_RD, singles_titles


def event_matches(
    matches: pl.DataFrame, ratings: pl.DataFrame, *, max_rd: float = MAX_RD
) -> pl.DataFrame:
    """Every rated match in the order it was played, the winner first.

    A draw has no winner. It keeps the two players as they are in the data, with
    ``is_draw``. ``chance`` is the win chance of the first player before the match.
    ``is_sure`` is true if both had an RD of ``max_rd`` or less before it, the same
    limit as for the upsets of the last 30 days.
    """
    p2_won = pl.col("p1_actual_score") == 0.0

    def first(p1: pl.Expr, p2: pl.Expr) -> pl.Expr:
        return pl.when(p2_won).then(p2).otherwise(p1)

    def second(p1: pl.Expr, p2: pl.Expr) -> pl.Expr:
        return pl.when(p2_won).then(p1).otherwise(p2)

    p1_sk, p2_sk = (pl.col(f"p{side}_player_sk").cast(pl.Int64) for side in (1, 2))
    p1_sets, p2_sets = pl.col("games_won_p1"), pl.col("games_won_p2")
    p1_change, p2_change = (
        pl.col(f"p{side}_post_rating") - pl.col(f"p{side}_pre_rating")
        for side in (1, 2)
    )
    return (
        ratings.join(winner_odds(ratings), on="match_sk")
        .join(
            matches.select(
                "match_sk",
                "round_code",
                "is_team_rubber",
                "games_won_p1",
                "games_won_p2",
            ),
            on="match_sk",
            how="left",
        )
        .sort("rating_seq")
        .select(
            "match_sk",
            "event_sk",
            "gender_category",
            "rating_date",
            "round_code",
            pl.col("is_team_rubber").fill_null(False),
            first(p1_sk, p2_sk).alias("first_sk"),
            second(p1_sk, p2_sk).alias("second_sk"),
            (pl.col("p1_actual_score") == 0.5).alias("is_draw"),
            first(p1_sets, p2_sets).alias("sets_won"),
            second(p1_sets, p2_sets).alias("sets_lost"),
            pl.col("winner_chance").alias("chance"),
            pl.col("winner_rating").alias("first_rating"),
            pl.col("loser_rating").alias("second_rating"),
            first(p1_change, p2_change).alias("first_change"),
            second(p1_change, p2_change).alias("second_change"),
            (pl.max_horizontal("p1_pre_rd", "p2_pre_rd") <= max_rd).alias("is_sure"),
        )
    )


def sure_players(ratings: pl.DataFrame, *, max_rd: float = MAX_RD) -> pl.DataFrame:
    """Who had a sure rating before their first match of an event.

    One row (``event_sk``, ``player_sk``) for each player with an RD of ``max_rd``
    or less there. Only their gain at the event says something, as in
    ``rating_changes``: a new player can gain hundreds of points in one match.
    """
    sides = pl.concat(
        [
            ratings.select(
                "event_sk",
                "rating_seq",
                pl.col(f"p{side}_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(f"p{side}_pre_rd").alias("rd"),
            )
            for side in (1, 2)
        ]
    )
    return (
        sides.sort("rating_seq")
        .group_by("event_sk", "player_sk", maintain_order=True)
        .agg(pl.col("rd").first())
        .filter(pl.col("rd") <= max_rd)
        .select("event_sk", "player_sk")
    )


def all_singles_titles(matches: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """The singles winners of every event, as ``singles_titles`` finds them.

    A final that was not played or not finished is not rated, so it is not in
    ``event_matches``. It does give a winner, and it is here, without sets.
    """
    return singles_titles(matches, events, date.min, date.max)
