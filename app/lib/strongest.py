"""Who is strongest, for the tab "Strongest" of the web page "Best against".

Against left-handers and so on and in finals is in ``matchup_ratings.py``, and serving
and receiving in ``serve_ratings.py``.

A win rate does not know who the opponents were. A rating does. Two kinds are shown:

- the ratings per category (deciding sets, deuce), for the same players as the
  win rates on that page (``best_against.py``),
- the ratings by sets and by points, in the order of ``other_ranks.py``.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from typing import Literal

import polars as pl

from .glicko import decay_inactivity_rd
from .other_ranks import Unit, usual_board

# So many of the ratings by sets and by points are shown. Below that nobody looks, and
# every player would double the size of the file.
UNIT_PLAYERS = 100

# What a player won, in the tables of those two ratings.
UNIT_COLUMN: dict[Unit, str] = {"sets": "games_won", "points": "points_won"}


def rated_categories(
    qualified: pl.DataFrame,
    category_ratings: pl.DataFrame,
    ratings: pl.DataFrame,
) -> pl.DataFrame:
    """The rating of every player on a list of win rates, one row per kind and player.

    ``qualified`` are the rows of those lists. ``rd`` is grown for the time since the
    last match of that kind, as on the Ratings page.
    """
    rated = qualified.select("gender_category", "kind", "player_sk").join(
        category_ratings.rename({"category": "kind"}),
        on=["gender_category", "kind", "player_sk"],
    )
    today = {
        str(gender): last
        for gender, last in ratings.group_by("gender_category")
        .agg(pl.col("rating_date").max())
        .iter_rows()
    }
    rated = rated.with_columns(
        pl.Series(
            "rd",
            [
                decay_inactivity_rd(
                    row["rd"],
                    row["vol"],
                    row["last_match_date"],
                    today.get(row["gender_category"]),
                )
                for row in rated.iter_rows(named=True)
            ],
            dtype=pl.Float64,
        )
    )
    return rated.select("gender_category", "kind", "player_sk", "rating", "rd")


def strongest_by_unit(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    *,
    unit: Unit,
    gender: Literal["men", "women"],
) -> pl.DataFrame:
    """The best by sets or by points: rating, and sets or points won and played."""
    column = UNIT_COLUMN[unit]
    scoped = ratings.filter(pl.col("gender_category") == gender)
    won = pl.concat(
        scoped.select(
            pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("player_sk"),
            pl.col(f"{column}_p{own}").cast(pl.Int64).alias("won"),
            pl.col(f"{column}_p{other}").cast(pl.Int64).alias("lost"),
        )
        for own, other in ((1, 2), (2, 1))
    )
    totals = won.group_by("player_sk").agg(
        pl.col("won").sum(), (pl.col("won") + pl.col("lost")).sum().alias("played")
    )
    return (
        usual_board(ratings, players, gender=gender)
        .head(UNIT_PLAYERS)
        .select("player_sk", "rating")
        .join(totals, on="player_sk", how="left", maintain_order="left")
    )
