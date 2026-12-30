"""The best of each year: titles, wins, matches, win rates and rating changes.

A match belongs to the year it was played in. A change is worked out as on the "Last 30
days" page (``rating_changes``), and a title is a won final of the "Finals" page
(``singles_finals``), so the pages never disagree.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import date

import polars as pl

from .recent import rating_changes

# One good week should not win a year.
MIN_MATCHES = 30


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


def player_years(
    ratings: pl.DataFrame, year: int, *, min_matches: int = MIN_MATCHES
) -> pl.DataFrame:
    """Everyone with enough matches in ``year``, with their rating before and after it.

    One row per player is enough for most wins, most matches, best win rate, biggest
    rise and biggest drop: the page sorts them (web/src/pages/years/year-lists.ts). The
    two ratings are from before the first match of the year and after the last, and are
    null if the first was still a rough guess.
    """
    played = in_year(ratings, year)
    changes = rating_changes(played, date(year, 1, 1), min_matches=min_matches)
    return (
        match_counts(played)
        .filter(pl.col("matches") >= min_matches)
        .join(
            changes.select("player_sk", "rating_before", "rating_after"),
            on="player_sk",
            how="left",
        )
        .sort("gender_category", "player_sk")
    )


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
