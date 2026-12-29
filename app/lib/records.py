"""Records of the whole data set: number ones, unlikely titles and winning streaks.

The biggest upsets come from ``upsets`` in ``recent.py``, with an earlier start.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterator
from datetime import date, timedelta

import polars as pl

from .recent import MAX_RD
from .unlikely_winners import ELIGIBLE_ROUND_STAGES, build_unlikely_winners_table

# The first month end where the number one of the men and of the women both have
# an RD of MAX_RD or less. Before it, too few matches were played to be sure.
NUMBER_ONE_SINCE = date(2022, 3, 31)
# Who can be number one: the same as DEFAULT_MIN_MATCHES and INACTIVE_DAYS in
# web/src/stats/players.ts, the default list on the Ratings page.
MIN_MATCHES = 5
ACTIVE_DAYS = 365

# The biggest singles events: dim_events.event_type.
BIG_EVENT_TYPES: tuple[str, ...] = (
    "Olympic Games",
    "WTTC",
    "World Championships",
    "Singles World Cup",
    "WTT Grand Smash",
    "WTT Finals",
    "WTT Cup Finals",
    "WTT Champions",
)

# Shorter streaks and likelier upsets would make lists of hundreds of lines.
MIN_STREAK = 10
MAX_UPSET_CHANCE = 0.1


def _sides(ratings: pl.DataFrame) -> pl.DataFrame:
    """One row per player per match, in match order."""
    p1_score = pl.col("p1_actual_score")
    return pl.concat(
        [
            ratings.select(
                "gender_category",
                "rating_seq",
                "rating_date",
                pl.col(f"{own}_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col(f"{other}_player_sk").cast(pl.Int64).alias("opponent_sk"),
                pl.col(f"{own}_post_rating").alias("rating"),
                pl.col(f"{own}_post_rd").alias("rd"),
                score.alias("score"),
            )
            for own, other, score in (
                ("p1", "p2", p1_score),
                ("p2", "p1", 1 - p1_score),
            )
        ]
    ).sort("rating_seq")


def month_ends(start: date, latest: date) -> Iterator[date]:
    """Every month end from ``start``, and ``latest`` for the month that is not over."""
    year, month = start.year, start.month
    while (year, month) <= (latest.year, latest.month):
        yield min(date(year, month, calendar.monthrange(year, month)[1]), latest)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def number_ones(
    ratings: pl.DataFrame, *, since: date = NUMBER_ONE_SINCE
) -> pl.DataFrame:
    """Who was first on the default list, as one row per unbroken spell.

    The list is worked out on the last day of each month, from the matches up to
    that day. ``months`` counts those days.
    """
    sides = _sides(ratings)
    latest = sides["rating_date"].max()
    if not isinstance(latest, date):
        raise ValueError("ratings has no dated matches")
    months = []
    for end in month_ends(since, latest):
        months.append(
            sides.filter(pl.col("rating_date") <= end)
            .group_by("gender_category", "player_sk", maintain_order=True)
            .agg(
                pl.len().alias("matches"),
                pl.col("rating_date").last(),
                pl.col("rating").last(),
            )
            .filter(
                (pl.col("matches") >= MIN_MATCHES)
                & (pl.col("rating_date") >= end - timedelta(days=ACTIVE_DAYS))
            )
            .sort("rating", descending=True)
            .group_by("gender_category", maintain_order=True)
            .first()
            .select("gender_category", "player_sk", pl.lit(end).alias("month_end"))
        )
    return (
        pl.concat(months)
        .sort("gender_category", "month_end")
        .with_columns(
            pl.col("player_sk").rle_id().over("gender_category").alias("spell")
        )
        .group_by("gender_category", "spell", maintain_order=True)
        .agg(
            pl.col("player_sk").first(),
            pl.col("month_end").first().alias("first_month"),
            pl.col("month_end").last().alias("last_month"),
            pl.len().cast(pl.Int64).alias("months"),
        )
    )


def highest_ratings(ratings: pl.DataFrame, *, max_rd: float = MAX_RD) -> pl.DataFrame:
    """The highest rating anyone has had, per gender, with the day it was reached."""
    return (
        _sides(ratings)
        .filter(pl.col("rd") <= max_rd)
        .sort("rating", descending=True, maintain_order=True)
        .group_by("gender_category", maintain_order=True)
        .first()
        .select("gender_category", "player_sk", "rating", "rating_date")
    )


def winning_streaks(
    ratings: pl.DataFrame, *, min_wins: int = MIN_STREAK
) -> pl.DataFrame:
    """The most rated matches won in a row, one streak per player.

    With the same number of wins, the streak that came first is listed first.
    ``ended_by_sk`` is the opponent of the next match, or null if there is none yet.
    The matches are in the player's history, where ``longestStreak`` in
    web/src/pages/records/streaks.ts finds the same streak.
    """
    sides = _sides(ratings).with_columns(
        (pl.col("score") < 1).cum_sum().over("player_sk").alias("run")
    )
    # The match that is not won opens the next run, so it ended the run before it.
    ends = sides.filter(pl.col("score") < 1).select(
        "player_sk",
        (pl.col("run") - 1).alias("run"),
        pl.col("opponent_sk").alias("ended_by_sk"),
    )
    return (
        sides.filter(pl.col("score") == 1)
        .group_by("gender_category", "player_sk", "run")
        .agg(
            pl.len().cast(pl.Int64).alias("wins"),
            pl.col("rating_date").min().alias("start"),
            pl.col("rating_date").max().alias("end"),
            pl.col("rating_seq").max().alias("last_seq"),
        )
        .filter(pl.col("wins") >= min_wins)
        .join(ends, on=["player_sk", "run"], how="left")
        .sort(["wins", "last_seq"], descending=[True, False])
        .unique(["gender_category", "player_sk"], keep="first", maintain_order=True)
        .sort(["gender_category", "wins", "last_seq"], descending=[False, True, False])
        .drop("run", "last_seq")
    )


def unlikely_titles(
    matches: pl.DataFrame,
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    *,
    max_rd: float = MAX_RD,
) -> pl.DataFrame:
    """The big singles titles, lowest chance first, one row per match won on the way.

    ``title_chance`` comes from ``build_unlikely_winners_table``, as on Streamlit:
    the win chances of all knock-out and qualifying matches times each other. A
    title only counts if every one of those matches was rated and no rating in
    them was a rough guess, so the chance is never made up of missing parts.
    """
    big = events.filter(pl.col("event_type").is_in(BIG_EVENT_TYPES))
    scoped = matches.filter(pl.col("event_sk").is_in(big["event_sk"].to_list()))
    keys = ["event_sk", "gender_category", "winner_player_sk"]
    titles = (
        build_unlikely_winners_table(scoped, ratings, players, big, min_prior_matches=0)
        .filter(pl.col("wins_count") == pl.col("rated_wins"))
        .select(
            *keys,
            "final_date",
            (pl.col("tournament_win_prob_pct") / 100).alias("title_chance"),
        )
    )
    p1_won = pl.col("winner_player_sk") == pl.col("p1_player_sk")
    rated_p1_won = pl.col("winner_player_sk") == pl.col("rated_p1_sk")
    chance = pl.col("p1_expected_win_prob")
    wins = (
        scoped.filter(
            pl.col("round_stage").is_in(ELIGIBLE_ROUND_STAGES)
            & ~pl.col("is_team_rubber").fill_null(False)
        )
        .join(titles, on=keys, how="inner")
        .join(
            ratings.select(
                "match_sk",
                pl.col("p1_player_sk").alias("rated_p1_sk"),
                "p1_expected_win_prob",
                pl.max_horizontal("p1_pre_rd", "p2_pre_rd").alias("match_rd"),
            ),
            on="match_sk",
            how="inner",
        )
    )
    return (
        wins.filter(pl.col("match_rd").max().over(keys) <= max_rd)
        .select(
            *keys,
            "final_date",
            "title_chance",
            "round_code",
            "round_order",
            "match_sk",
            pl.col("loser_player_sk").cast(pl.Int64),
            pl.when(rated_p1_won).then(chance).otherwise(1 - chance).alias("chance"),
            pl.when(p1_won)
            .then("games_won_p1")
            .otherwise("games_won_p2")
            .alias("sets_won"),
            pl.when(p1_won)
            .then("games_won_p2")
            .otherwise("games_won_p1")
            .alias("sets_lost"),
        )
        .with_columns(
            pl.struct("title_chance", "event_sk")
            .rank("dense")
            .over("gender_category")
            .alias("title_rank")
        )
        .sort("gender_category", "title_rank", "round_order", "match_sk")
    )
