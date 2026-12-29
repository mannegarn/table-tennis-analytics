"""How strong a player is on their own serve, and when receiving.

This starts from the rating by points, which counts every point of every match, and
learns a change for serving and one for receiving (``rating_change.py``). The server is
compared with how good the opponent is at receiving, and the other way round.

A rating from these points alone was tried first. It predicted the points of later
matches worse than the rating by points does (ADR 0039).

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

import polars as pl

from .glicko import GLICKO2_SCALE
from .rating_change import Change, adjusted_ratings, after_match
from .serve_points import ServeKind

# How far apart players of the same level are, in rating points: about two in three
# have a real change smaller than this. It decides how fast the change moves. Chosen
# from 5 to 40 on older matches, then tried on the newest 20% (ADR 0039).
SPREAD = 12.0

ServeChanges = dict[tuple[str, ServeKind, int], Change]


def serve_advantage(rows: pl.DataFrame) -> dict[str, float]:
    """What serving is worth in rating points, for the men and for the women."""
    totals = rows.group_by("gender_category").agg(
        pl.col("serve_won").sum(), pl.col("serve_lost").sum()
    )
    return {
        gender: math.log(won / lost) * GLICKO2_SCALE
        for gender, won, lost in totals.iter_rows()
    }


def replay_serves(
    rows: Iterable[Mapping[str, Any]], advantage: Mapping[str, float]
) -> ServeChanges:
    """The changes of every player, from the serves of each match in rating order."""
    changes: ServeChanges = {}
    start = Change(points=0.0, unsure=SPREAD)
    for row in rows:
        gender = row["gender_category"]
        server: tuple[str, ServeKind, int] = (gender, "serve", row["server_sk"])
        receiver: tuple[str, ServeKind, int] = (gender, "receive", row["receiver_sk"])
        serving = changes.get(server, start)
        receiving = changes.get(receiver, start)
        points = row["serve_won"] + row["serve_lost"]
        share = row["serve_won"] / points
        # The server plays as if rated a little higher.
        server_rating = row["server_rating"] + advantage[gender]
        changes[server] = after_match(
            serving,
            rating=server_rating,
            rd=row["server_rd"],
            opponent_rating=row["receiver_rating"] + receiving.points,
            opponent_rd=row["receiver_rd"],
            score=share,
            weight=points,
        )
        changes[receiver] = after_match(
            receiving,
            rating=row["receiver_rating"],
            rd=row["receiver_rd"],
            opponent_rating=server_rating + serving.points,
            opponent_rd=row["server_rd"],
            score=1.0 - share,
            weight=points,
        )
    return changes


def serves_with_ratings(
    serves: pl.DataFrame, point_ratings: pl.DataFrame
) -> pl.DataFrame:
    """The serves of each player in each match, with both ratings by points before it.

    ``serves`` has one row per match and server (``fct_match_serve_points.parquet``).
    """
    sides = pl.concat(
        point_ratings.select(
            "match_sk",
            "gender_category",
            "rating_seq",
            pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("server_sk"),
            pl.col(f"p{other}_player_sk").cast(pl.Int64).alias("receiver_sk"),
            pl.col(f"p{own}_pre_rating").alias("server_rating"),
            pl.col(f"p{own}_pre_rd").alias("server_rd"),
            pl.col(f"p{other}_pre_rating").alias("receiver_rating"),
            pl.col(f"p{other}_pre_rd").alias("receiver_rd"),
        )
        for own, other in ((1, 2), (2, 1))
    )
    return serves.join(sides, on=["match_sk", "server_sk"]).sort(
        "gender_category", "rating_seq", "server_sk"
    )


def serve_ratings(
    serves: pl.DataFrame, players: pl.DataFrame, point_ratings: pl.DataFrame
) -> pl.DataFrame:
    """One row per player for "serve" and for "receive" (see ``adjusted_ratings``)."""
    rows = serves_with_ratings(serves, point_ratings)
    changes = replay_serves(rows.iter_rows(named=True), serve_advantage(rows))
    return adjusted_ratings(changes, point_ratings, players)
