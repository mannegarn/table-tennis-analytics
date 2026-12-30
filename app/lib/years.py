"""The best of each year: titles, wins, matches, win rates and rating changes.

A match belongs to the year it was played in. A change is worked out as on the "Last 30
days" page (``player_records``), and a title is a won final of the "Finals" page
(``singles_finals``), so the pages never disagree.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from .recent import player_records

# One good week should not win a year.
MIN_MATCHES = 30


def rated_years(ratings: pl.DataFrame) -> list[int]:
    """Every year with a rated match, newest first."""
    years: list[int] = ratings["rating_date"].dt.year().unique().sort().to_list()
    return years[::-1]


def in_year(rows: pl.DataFrame, year: int) -> pl.DataFrame:
    """The matches or finals played in ``year``."""
    return rows.filter(pl.col("rating_date").dt.year() == year)


def player_years(
    ratings: pl.DataFrame, year: int, *, min_matches: int = MIN_MATCHES
) -> pl.DataFrame:
    """Everyone with enough matches in ``year``, one row each (``player_records``)."""
    played = in_year(ratings, year)
    return player_records(played, date(year, 1, 1), min_matches=min_matches)


def most_titles(finals: pl.DataFrame, counts: pl.DataFrame) -> pl.DataFrame:
    """Everyone with a won final, most first. Then more finals, then more wins."""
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
    return (
        players.group_by("gender_category", "player_sk")
        .agg(
            pl.col("won").sum().cast(pl.Int64).alias("titles"),
            pl.len().cast(pl.Int64).alias("finals"),
        )
        .filter(pl.col("titles") > 0)
        .join(counts, on=["gender_category", "player_sk"], how="left")
        .sort(
            ["gender_category", "titles", "finals", "wins", "player_sk"],
            descending=[False, True, True, True, False],
        )
    )
