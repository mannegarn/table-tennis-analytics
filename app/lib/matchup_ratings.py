"""How strong a player is against one kind of opponent: left-handers, penholders,
choppers and Chinese players.

A win rate does not know how strong the opponents were. The normal rating does, but
it treats all opponents alike. So this starts from the normal rating and learns a
change for each kind (``rating_change.py``).

A rating from only those matches, as for finals (``strongest.py``), was tried first.
There are too few matches for it: on the newest fifth of the data it predicted worse
than the normal rating for all four kinds (ADR 0038).

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import polars as pl

from .clutch import counted_matches
from .rating_change import Change, adjusted_ratings, after_match
from .win_rates_against import OpponentGroup, opponent_group_members

# How far apart players are against each kind, in rating points: about two in three
# have a real change smaller than this. It decides how fast the change moves. Chosen
# from 25 to 200 on the older 80% of the matches, then tried on the newest 20%.
SPREADS: dict[OpponentGroup, float] = {
    "left_handers": 35.0,
    "penholders": 50.0,
    "choppers": 100.0,
    "chinese": 50.0,
}


def replay_changes(
    rows: Iterable[Mapping[str, Any]],
) -> dict[tuple[str, OpponentGroup, int], Change]:
    """The change of every player and kind, from their matches in rating order."""
    changes: dict[tuple[str, OpponentGroup, int], Change] = {}
    for row in rows:
        kind: OpponentGroup = row["kind"]
        key = (row["gender_category"], kind, row["player_sk"])
        changes[key] = after_match(
            changes.get(key, Change(points=0.0, unsure=SPREADS[kind])),
            rating=row["rating"],
            rd=row["rd"],
            opponent_rating=row["opponent_rating"],
            opponent_rd=row["opponent_rd"],
            score=float(row["won"]),
        )
    return changes


def _matches_against(
    matches: pl.DataFrame, players: pl.DataFrame, ratings: pl.DataFrame
) -> pl.DataFrame:
    """One row per match, player and kind of opponent, in rating order.

    The same matches as the win rates on that page.
    """
    rated = ratings.join(
        counted_matches(matches).select("match_sk", "winner_side"), on="match_sk"
    )
    sides = pl.concat(
        rated.select(
            "gender_category",
            "rating_seq",
            pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("player_sk"),
            pl.col(f"p{other}_player_sk").cast(pl.Int64).alias("opponent_sk"),
            pl.col(f"p{own}_pre_rating").alias("rating"),
            pl.col(f"p{own}_pre_rd").alias("rd"),
            pl.col(f"p{other}_pre_rating").alias("opponent_rating"),
            pl.col(f"p{other}_pre_rd").alias("opponent_rd"),
            (pl.col("winner_side") == own).alias("won"),
        )
        for own, other in ((1, 2), (2, 1))
    )
    return sides.join(
        opponent_group_members(players).rename({"player_sk": "opponent_sk"}),
        on="opponent_sk",
    ).sort("rating_seq", "player_sk", "kind")


def matchup_ratings(
    matches: pl.DataFrame, players: pl.DataFrame, ratings: pl.DataFrame
) -> pl.DataFrame:
    """One row per kind and player of the Ratings page who met that kind.

    ``rating`` is the normal rating of today plus the change (``adjusted_ratings``).
    """
    changes = replay_changes(
        _matches_against(matches, players, ratings).iter_rows(named=True)
    )
    return adjusted_ratings(changes, ratings, players)
