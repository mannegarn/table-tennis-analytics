"""The best of each year: most titles, most wins, best win rates and biggest rises.

A match belongs to the year it was played in. A rise is worked out as on the "Last 30
days" page (``rating_rises``), and a title is a won final of the "Finals" page
(``singles_finals``), so the pages never disagree.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from .recent import rating_rises

# For win rates and rises: one good week should not win a year.
MIN_MATCHES = 30
TOP_N = 20


def rated_years(ratings: pl.DataFrame) -> list[int]:
    """Every year with a rated match, newest first."""
    years: list[int] = ratings["rating_date"].dt.year().unique().sort().to_list()
    return years[::-1]


def in_year(rows: pl.DataFrame, year: int) -> pl.DataFrame:
    """The matches or finals played in ``year``."""
    return rows.filter(pl.col("rating_date").dt.year() == year)


def match_counts(ratings: pl.DataFrame) -> pl.DataFrame:
    """Matches, wins and losses per player. The rest of the matches had no winner."""
    sides = pl.concat(
        [
            ratings.select(
                "gender_category",
                pl.col("p1_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("p1_actual_score").alias("score"),
            ),
            ratings.select(
                "gender_category",
                pl.col("p2_player_sk").cast(pl.Int64).alias("player_sk"),
                (1 - pl.col("p1_actual_score")).alias("score"),
            ),
        ]
    )
    return sides.group_by("gender_category", "player_sk").agg(
        pl.len().cast(pl.Int64).alias("matches"),
        (pl.col("score") == 1).sum().cast(pl.Int64).alias("wins"),
        (pl.col("score") == 0).sum().cast(pl.Int64).alias("losses"),
    )


def _best(rows: pl.DataFrame, *order: str, top_n: int) -> pl.DataFrame:
    """The first ``top_n`` per gender, highest first. The ID makes the order stable."""
    return (
        rows.sort(
            ["gender_category", *order, "player_sk"],
            descending=[False, *[True] * len(order), False],
        )
        .group_by("gender_category", maintain_order=True)
        .head(top_n)
    )


def most_wins(counts: pl.DataFrame, *, top_n: int = TOP_N) -> pl.DataFrame:
    """Most wins first. With as many wins, fewer losses is better."""
    return _best(
        counts.filter(pl.col("wins") > 0).with_columns(
            (-pl.col("losses")).alias("fewer_losses")
        ),
        "wins",
        "fewer_losses",
        top_n=top_n,
    ).drop("fewer_losses")


def best_win_rates(
    counts: pl.DataFrame, *, min_matches: int = MIN_MATCHES, top_n: int = TOP_N
) -> pl.DataFrame:
    """Highest share of won matches first. Matches without a winner do not count."""
    decided = pl.col("wins") + pl.col("losses")
    return _best(
        counts.filter((pl.col("matches") >= min_matches) & (decided > 0)).with_columns(
            (pl.col("wins") / decided).alias("rate")
        ),
        "rate",
        "wins",
        top_n=top_n,
    )


def biggest_rises(
    ratings: pl.DataFrame,
    year: int,
    *,
    min_matches: int = MIN_MATCHES,
    top_n: int = TOP_N,
) -> pl.DataFrame:
    """From the rating before the first match of the year to the one after the last."""
    return rating_rises(
        in_year(ratings, year), date(year, 1, 1), min_matches=min_matches, top_n=top_n
    )


def most_titles(
    finals: pl.DataFrame, counts: pl.DataFrame, *, top_n: int = TOP_N
) -> pl.DataFrame:
    """Most won finals first. Then more finals played, then more wins in the year."""
    players = pl.concat(
        [
            finals.select(
                "gender_category",
                pl.col(f"{side}_sk").alias("player_sk"),
                pl.lit(side == "winner").alias("won"),
            )
            for side in ("winner", "loser")
        ]
    )
    return _best(
        players.group_by("gender_category", "player_sk")
        .agg(
            pl.col("won").sum().cast(pl.Int64).alias("titles"),
            pl.len().cast(pl.Int64).alias("finals"),
        )
        .filter(pl.col("titles") > 0)
        .join(counts, on=["gender_category", "player_sk"], how="left"),
        "titles",
        "finals",
        "wins",
        top_n=top_n,
    )
