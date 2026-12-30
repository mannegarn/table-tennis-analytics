"""What happened in the last 30 days: rating rises, upsets and singles titles.

The period ends on the day of the last rated match, not today, so it is never
empty just because no new matches were collected.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

import polars as pl

logger = logging.getLogger(__name__)

PERIOD_DAYS = 30
# Above this RD a rating is still a rough guess, so its rises and upsets say
# little. The same limit as MAX_UPSET_RD in web/src/pages/player/player-record.ts.
MAX_RD = 100.0
# One lucky win is not a rise in form.
MIN_RISE_MATCHES = 5
# Every win of an outsider would be a list of hundreds.
MAX_UPSET_CHANCE = 0.25


def period(ratings: pl.DataFrame, *, days: int = PERIOD_DAYS) -> tuple[date, date]:
    """First and last day of the period, both included."""
    latest = ratings["rating_date"].max()
    if not isinstance(latest, date):
        raise ValueError("ratings has no dated matches")
    return latest - timedelta(days=days - 1), latest


def rating_changes(
    ratings: pl.DataFrame,
    start: date,
    *,
    min_matches: int = MIN_RISE_MATCHES,
    max_rd: float = MAX_RD,
) -> pl.DataFrame:
    """How far everyone's rating went up or down since ``start``, in no set order.

    The change runs from the rating before the first match of the period to the
    rating after the last one. ``max_rd`` applies to the RD before that first
    match.
    """
    recent = ratings.filter(pl.col("rating_date") >= start)
    sides = pl.concat(
        [
            recent.select(
                "gender_category",
                "rating_seq",
                pl.col(f"{side}_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(f"{side}_pre_rating").alias("rating_before"),
                pl.col(f"{side}_pre_rd").alias("rd_before"),
                pl.col(f"{side}_post_rating").alias("rating_after"),
            )
            for side in ("p1", "p2")
        ]
    )
    return (
        sides.sort("rating_seq")
        .group_by("gender_category", "player_sk", maintain_order=True)
        .agg(
            pl.len().cast(pl.Int64).alias("matches"),
            pl.col("rating_before").first(),
            pl.col("rd_before").first(),
            pl.col("rating_after").last(),
        )
        .with_columns(
            (pl.col("rating_after") - pl.col("rating_before")).alias("change")
        )
        .filter((pl.col("matches") >= min_matches) & (pl.col("rd_before") <= max_rd))
    )


def rating_rises(
    ratings: pl.DataFrame,
    start: date,
    *,
    min_matches: int = MIN_RISE_MATCHES,
    max_rd: float = MAX_RD,
) -> pl.DataFrame:
    """Everyone whose rating rose since ``start``, the biggest rise first per gender."""
    return (
        rating_changes(ratings, start, min_matches=min_matches, max_rd=max_rd)
        .rename({"change": "rise"})
        .filter(pl.col("rise") > 0)
        .sort(["gender_category", "rise", "player_sk"], descending=[False, True, False])
    )


def upsets(
    ratings: pl.DataFrame,
    matches: pl.DataFrame,
    start: date,
    *,
    max_rd: float = MAX_RD,
    max_chance: float = MAX_UPSET_CHANCE,
) -> pl.DataFrame:
    """Wins with a chance of ``max_chance`` or less since ``start``, lowest first."""
    p1_won = pl.col("p1_actual_score") == 1.0
    chance = pl.col("p1_expected_win_prob")
    return (
        ratings.filter(
            (pl.col("rating_date") >= start)
            & (pl.col("p1_actual_score") != 0.5)
            & (pl.max_horizontal("p1_pre_rd", "p2_pre_rd") <= max_rd)
        )
        .join(
            matches.select("match_sk", "games_won_p1", "games_won_p2"),
            on="match_sk",
            how="left",
        )
        .select(
            "gender_category",
            "match_sk",
            "event_sk",
            "rating_date",
            pl.when(p1_won)
            .then("p1_player_sk")
            .otherwise("p2_player_sk")
            .cast(pl.Int64)
            .alias("winner_sk"),
            pl.when(p1_won)
            .then("p2_player_sk")
            .otherwise("p1_player_sk")
            .cast(pl.Int64)
            .alias("loser_sk"),
            pl.when(p1_won).then(chance).otherwise(1 - chance).alias("chance"),
            pl.max_horizontal("games_won_p1", "games_won_p2").alias("sets_won"),
            pl.min_horizontal("games_won_p1", "games_won_p2").alias("sets_lost"),
        )
        .filter(pl.col("chance") <= max_chance)
        .sort(["gender_category", "chance", "match_sk"])
    )


def singles_titles(
    matches: pl.DataFrame, events: pl.DataFrame, start: date, end: date
) -> pl.DataFrame:
    """Singles finals of events that ended in the period, newest event first.

    One row per event and gender. Finals inside team matches do not count: there
    a player can win their match and still lose the final. An event with more
    than one final for a gender is left out, as it is unclear which one gives
    the title.
    """
    p1_won = pl.col("winner_player_sk") == pl.col("p1_player_sk")
    finals = (
        matches.filter(
            (pl.col("round_code") == "F")
            & ~pl.col("is_team_rubber")
            & pl.col("winner_player_sk").is_not_null()
        )
        .join(
            events.select(
                "event_sk", "event_name", "start_date", "end_date", "city", "country"
            ),
            on="event_sk",
            how="inner",
        )
        .filter(pl.col("end_date").is_between(start, end))
        .with_columns(pl.len().over("event_sk", "gender_category").alias("finals"))
    )
    unclear = finals.filter(pl.col("finals") > 1)["event_name"].unique().to_list()
    if unclear:
        logger.warning("More than one singles final, left out: %s", unclear)
    return (
        finals.filter(pl.col("finals") == 1)
        .select(
            "event_sk",
            "event_name",
            "start_date",
            "end_date",
            "city",
            "country",
            "gender_category",
            pl.col("winner_player_sk").cast(pl.Int64).alias("winner_sk"),
            pl.when(p1_won)
            .then("p2_player_sk")
            .otherwise("p1_player_sk")
            .cast(pl.Int64)
            .alias("loser_sk"),
            pl.when(p1_won)
            .then("games_won_p1")
            .otherwise("games_won_p2")
            .alias("sets_won"),
            pl.when(p1_won)
            .then("games_won_p2")
            .otherwise("games_won_p1")
            .alias("sets_lost"),
        )
        .sort(
            ["end_date", "event_name", "gender_category"],
            descending=[True, False, False],
        )
    )
