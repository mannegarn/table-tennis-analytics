"""Sets and points a player won and lost, over all rated matches.

The counts come from the tables behind the set-rating and the points-rating, so the
win rates and those ratings are about the same sets and points. The points are the
ones really played: some T.League deciding sets start at 6-6, and those six each do
not count.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import polars as pl

from .other_ranks import Unit
from .strongest import UNIT_COLUMN


def unit_totals(
    unit_ratings: dict[Unit, pl.DataFrame],
) -> dict[int, dict[Unit, dict[str, int]]]:
    """``{player_sk: {"sets": {"matches": 2, "won": 6, "lost": 1}, "points": ...}}``.

    ``matches`` is how many matches the count is from: the points of some matches are
    not known. A unit is left out for a player without any.
    """
    totals: dict[int, dict[Unit, dict[str, int]]] = {}
    for unit, ratings in unit_ratings.items():
        column = UNIT_COLUMN[unit]
        sides = pl.concat(
            ratings.select(
                pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(f"{column}_p{own}").cast(pl.Int64).alias("won"),
                pl.col(f"{column}_p{other}").cast(pl.Int64).alias("lost"),
            )
            for own, other in ((1, 2), (2, 1))
        )
        counted = sides.group_by("player_sk").agg(
            pl.len().alias("matches"), pl.col("won").sum(), pl.col("lost").sum()
        )
        for row in counted.iter_rows(named=True):
            player_sk = row.pop("player_sk")
            totals.setdefault(player_sk, {})[unit] = row
    return totals
