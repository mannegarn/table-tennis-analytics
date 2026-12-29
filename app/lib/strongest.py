"""Who is strongest, for the tab "Strongest" of the web page "Best against".

A win rate does not know who the opponents were. A rating does. Two kinds are shown:

- the ratings per category (serve, receive, finals, deciding sets, deuce), for the same
  players as the win rates on that page (``best_against.py`` and ``serve_points.py``),
- the ratings by sets and by points, in the order of ``other_ranks.py``.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from typing import Literal

import polars as pl

from .glicko import (
    decay_inactivity_rd,
    glicko2_win_probability,
)
from .other_ranks import Unit, usual_board, usual_ranks

# "Against an average player of the top 100" of the Ratings page.
TOP_PLAYERS = 100
# So many of the ratings by sets and by points are shown. Below that nobody looks, and
# every player would double the size of the file.
UNIT_PLAYERS = 100

_OTHER_SIDE = {"serve": "receive", "receive": "serve"}
_UNIT_COLUMN: dict[Unit, str] = {"sets": "games_won", "points": "points_won"}


def rated_categories(
    qualified: pl.DataFrame,
    category_ratings: pl.DataFrame,
    ratings: pl.DataFrame,
    players: pl.DataFrame,
) -> pl.DataFrame:
    """The rating of every player on a list of win rates, one row per kind and player.

    ``qualified`` are the rows of those lists. ``rd`` is grown for the time since the
    last match of that kind, as on the Ratings page. ``against_top`` is only there for
    serve and receive: the percentage of points won against an average player of the
    top 100. Without enough of those to compare with it is null.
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
    average = _top_average(rated, ratings, players)
    return rated.with_columns(
        pl.Series(
            "against_top",
            [
                None
                if (top := average.get((row["gender_category"], row["kind"]))) is None
                else round(
                    100.0 * glicko2_win_probability(row["rating"], row["rd"], *top), 1
                )
                for row in rated.iter_rows(named=True)
            ],
            dtype=pl.Float64,
        )
    ).select("gender_category", "kind", "player_sk", "rating", "rd", "against_top")


def _top_average(
    rated: pl.DataFrame, ratings: pl.DataFrame, players: pl.DataFrame
) -> dict[tuple[str, str], tuple[float, float]]:
    """``{("men", "serve"): (rating, rd)}``: the average receiver a server meets."""
    genders: tuple[Literal["men", "women"], ...] = ("men", "women")
    found: dict[tuple[str, str], tuple[float, float]] = {}
    for gender in genders:
        ranks = usual_ranks(ratings, players, gender=gender)
        top = [sk for sk, place in ranks.items() if place <= TOP_PLAYERS]
        for kind, other in _OTHER_SIDE.items():
            opponents = rated.filter(
                (pl.col("gender_category") == gender)
                & (pl.col("kind") == other)
                & pl.col("player_sk").is_in(top)
            )
            if not opponents.is_empty():
                found[gender, kind] = (
                    float(opponents.select(pl.col("rating").mean()).item()),
                    float(opponents.select(pl.col("rd").mean()).item()),
                )
    return found


def strongest_by_unit(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    *,
    unit: Unit,
    gender: Literal["men", "women"],
) -> pl.DataFrame:
    """The best by sets or by points: rating, and sets or points won and played."""
    column = _UNIT_COLUMN[unit]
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
