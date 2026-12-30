"""Records of the whole data set: number ones, unlikely titles and streaks.

The biggest upsets come from ``upsets`` in ``recent.py``, with an earlier start.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Literal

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

# The titles that count as the biggest ("Major titles" on the web demo). The two
# strongest continents only: the others are far below the level of the rest.
MAJOR_EVENT_TYPES: tuple[str, ...] = (
    "Olympic Games",
    "WTTC",
    "World Championships",
    "Singles World Cup",
    "WTT Grand Smash",
    "WTT Finals",
    "WTT Cup Finals",
)
MAJOR_CONTINENTS: tuple[str, ...] = ("asia", "europe")

# The rounds of the main draw, in order. Qualifying comes before them.
DRAW_ROUNDS: tuple[str, ...] = ("R128", "R64", "R32", "R16", "QF", "SF", "F")

# A win here is a place in another event, or a show, and not a title.
NOT_TITLE_EVENT_TYPES: tuple[str, ...] = (
    "WTTC Qualification",
    "Olympic Qualification",
    "WTT Exhibition",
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


def longest_streaks(
    ratings: pl.DataFrame,
    result: Literal["win", "loss"],
    *,
    min_length: int = MIN_STREAK,
) -> pl.DataFrame:
    """The most rated matches won, or lost, in a row: one streak per player.

    Of two as long, the streak that came first is listed first. ``ended_by_sk`` is the
    opponent of the next match, or null if there is none yet. A draw ends both kinds.
    The matches are in the player's history, where ``longestStreak`` in
    web/src/pages/records/streaks.ts finds the same streak.
    """
    goes_on = pl.col("score") == (1 if result == "win" else 0)
    sides = _sides(ratings).with_columns(
        (~goes_on).cum_sum().over("player_sk").alias("run")
    )
    # The match that is no part of it opens the next run, so it ended the run before it.
    ends = sides.filter(~goes_on).select(
        "player_sk",
        (pl.col("run").cast(pl.Int64) - 1).alias("run"),
        pl.col("opponent_sk").alias("ended_by_sk"),
    )
    return (
        sides.filter(goes_on)
        .with_columns(pl.col("run").cast(pl.Int64))
        .group_by("gender_category", "player_sk", "run")
        .agg(
            pl.len().cast(pl.Int64).alias("length"),
            pl.col("rating_date").min().alias("start"),
            pl.col("rating_date").max().alias("end"),
            pl.col("rating_seq").max().alias("last_seq"),
        )
        .filter(pl.col("length") >= min_length)
        .join(ends, on=["player_sk", "run"], how="left")
        .sort(["length", "last_seq"], descending=[True, False])
        .unique(["gender_category", "player_sk"], keep="first", maintain_order=True)
        .sort(
            ["gender_category", "length", "last_seq"], descending=[False, True, False]
        )
        .drop("run", "last_seq")
    )


def _titles_with_every_round(rated: pl.DataFrame) -> pl.DataFrame:
    """The finals won by a player with one rated match in each round of their way.

    A gap means that a match is not in the data, for example because the opponent
    did not come, and then the chance would be made up of missing parts. The first
    round can be missing too: top players who start later do so together, so one
    player alone in a round had an opponent who did not come. The event page has
    the same rule (``everyRound`` in ``web/src/pages/event/title-chance.ts``).

    ``rated`` has the rated singles matches only.
    """
    draw = ["event_sk", "gender_category"]
    main = rated.filter(pl.col("round_code").is_in(DRAW_ROUNDS)).with_columns(
        pl.col("round_code")
        .replace_strict(
            {code: place for place, code in enumerate(DRAW_ROUNDS)},
            return_dtype=pl.Int64,
        )
        .alias("place")
    )
    last = len(DRAW_ROUNDS) - 1
    ways = (
        main.filter(pl.col("winner_player_sk").is_not_null())
        .group_by(*draw, "winner_player_sk")
        .agg(
            pl.col("place").min().alias("start"),
            pl.col("place").max().alias("end"),
            pl.col("place").n_unique().alias("rounds"),
            pl.len().alias("wins"),
        )
        .filter(
            (pl.col("end") == last)
            & (pl.col("start") < last)
            & (pl.col("rounds") == pl.col("wins"))
            & (pl.col("rounds") == last - pl.col("start") + 1)
        )
    )
    seen = pl.concat(
        [
            main.select(*draw, "place", pl.col(side).alias("player"))
            for side in ("p1_player_sk", "p2_player_sk")
        ]
    ).unique()
    before = seen.with_columns(pl.col("place") + 1)
    new_in_round = (
        seen.join(before, on=[*draw, "place", "player"], how="anti")
        .group_by(*draw, "place")
        .agg(pl.len().alias("new_players"))
    )
    has_before = before.select(*draw, "place", had_before=pl.lit(True)).unique()
    left, right = [*draw, "start"], [*draw, "place"]
    return (
        ways.join(new_in_round, how="left", left_on=left, right_on=right)
        .join(has_before, how="left", left_on=left, right_on=right)
        .filter(pl.col("had_before").is_null() | (pl.col("new_players") > 1))
        .select(*draw, "winner_player_sk")
    )


def unlikely_titles(
    matches: pl.DataFrame,
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    events: pl.DataFrame,
    *,
    max_rd: float = MAX_RD,
) -> pl.DataFrame:
    """The singles titles, lowest chance first, one row per match won on the way.

    ``title_chance`` comes from ``build_unlikely_winners_table``, as on Streamlit:
    the win chances of all knock-out and qualifying matches times each other. A
    title only counts if every one of those matches is there and was rated
    (``_titles_with_every_round``), and no rating in them was a rough guess, so the
    chance is never made up of missing parts. An event with more than one final for
    a gender is left out, as in ``singles_titles`` in ``recent.py``.

    ``is_major`` and ``is_wtt`` are the groups to choose from on the page.
    """
    event_type = pl.col("event_type").fill_null("")
    counted = events.filter(~event_type.is_in(NOT_TITLE_EVENT_TYPES))
    one_final = (
        matches.filter(
            (pl.col("round_code") == "F")
            & ~pl.col("is_team_rubber").fill_null(False)
            & pl.col("winner_player_sk").is_not_null()
        )
        .group_by("event_sk", "gender_category")
        .len()
        .filter(pl.col("len") == 1)
    )
    scoped = matches.filter(
        pl.col("event_sk").is_in(counted["event_sk"].to_list())
    ).join(one_final, on=["event_sk", "gender_category"], how="semi")
    groups = counted.select(
        "event_sk",
        (
            event_type.is_in(MAJOR_EVENT_TYPES)
            | (
                (event_type == "Continental Championships")
                & pl.col("continent_code").is_in(MAJOR_CONTINENTS)
            )
        )
        .fill_null(False)
        .alias("is_major"),
        event_type.str.starts_with("WTT ").alias("is_wtt"),
    )
    keys = ["event_sk", "gender_category", "winner_player_sk"]
    rated_singles = scoped.filter(~pl.col("is_team_rubber").fill_null(False)).join(
        ratings.select("match_sk"), on="match_sk", how="semi"
    )
    titles = (
        build_unlikely_winners_table(
            scoped, ratings, players, counted, min_prior_matches=0
        )
        .filter(pl.col("wins_count") == pl.col("rated_wins"))
        .join(_titles_with_every_round(rated_singles), on=keys, how="semi")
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
        .join(groups, on="event_sk", how="inner")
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
            "is_major",
            "is_wtt",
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
