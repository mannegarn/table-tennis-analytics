"""The short lists of the web page "Best against": who wins most often against
left-handers, penholders, choppers and Chinese players, and who wins most often in
finals, deciding sets and sets at deuce.

The win rates come from ``win_rates_against.py`` (the Streamlit page) and
``clutch.py``. This module picks who is on a list, and
which matches count for one.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

import polars as pl

from .clutch import (
    ClutchKind,
    clutch_expected,
    clutch_matches,
    clutch_records,
    counted_matches,
)
from .records import ACTIVE_DAYS
from .win_rates_against import (
    OpponentGroup,
    build_win_rates_against_table,
    filter_win_rates_against_rows,
    opponent_group_members,
)

BestKind = OpponentGroup | ClutchKind

# Fewest matches (sets for deuce) for a place on a list, the same for men and women.
# High enough that well-known players lead most lists, low enough to have ten of each.
# Penholders, choppers and finals are rare, so their lists rest on fewer matches.
MINIMUMS: dict[BestKind, int] = {
    "left_handers": 30,
    "penholders": 8,
    "choppers": 8,
    "chinese": 15,
    "finals": 8,
    "deciders": 30,
    "deuce": 100,
}
# "Much better than usual" is only listed for left-handers. Penholders and choppers are
# too few and Chinese players are stronger than most, so a gap there says little.
GAP_KIND: OpponentGroup = "left_handers"
TOP_GAPS = 5


def _active_players(ratings: pl.DataFrame) -> pl.DataFrame:
    """Who is on the default list of the Ratings page: a match in the last year."""
    last = pl.concat(
        [
            ratings.select(
                "gender_category",
                pl.col(f"{side}_player_sk").cast(pl.Int64).alias("player_sk"),
                "rating_date",
            )
            for side in ("p1", "p2")
        ]
    )
    latest = pl.col("rating_date").max().over("gender_category")
    return (
        last.filter(pl.col("rating_date") >= latest - timedelta(days=ACTIVE_DAYS))
        .select("gender_category", "player_sk")
        .unique()
    )


def _clutch_table(clutch: pl.DataFrame) -> pl.DataFrame:
    """``clutch_records`` rows with the columns of ``build_win_rates_against_table``.

    The rate to compare with is the expected one, not that of the other matches:
    close matches pull everyone towards 50%, so the best would always seem to drop.
    ``expected`` is rounded first, as on the player page, so both show the same rate.
    """
    expected = pl.col("expected").round(2)
    return clutch.select(
        "player_sk",
        pl.col("played").alias("vs_matches"),
        pl.col("won").alias("vs_wins"),
        (100.0 * pl.col("won") / pl.col("played")).round(1).alias("vs_win_pct"),
        pl.col("played").alias("baseline_matches"),
        expected.alias("baseline_wins"),
        (100.0 * expected / pl.col("played")).round(1).alias("baseline_win_pct"),
        pl.lit(False).alias("is_same_group"),
    )


def qualified_players(
    matches: pl.DataFrame,
    games: pl.DataFrame,
    players: pl.DataFrame,
    ratings: pl.DataFrame,
) -> pl.DataFrame:
    """Everyone with enough matches for a list, best win rate first.

    One row per gender, kind and player. The order is that of the Streamlit page:
    win rate, then number of matches. ``baseline_win_pct`` is the rate to compare with:
    against the counterpart, or the expected one in finals, deciding sets and at deuce.
    ``diff_pp`` is the gap between the two. ``is_same_group`` marks a left-hander on the
    list against left-handers and so on. The page can hide them.
    """
    active = _active_players(ratings)
    clutch = clutch_records(matches, games).join(
        clutch_expected(matches, games, ratings),
        on=["gender_category", "player_sk", "kind"],
    )
    genders: tuple[Literal["men", "women"], ...] = ("men", "women")
    tables: list[pl.DataFrame] = []
    for gender in genders:
        for kind, minimum in MINIMUMS.items():
            if kind == "finals" or kind == "deciders" or kind == "deuce":
                table = _clutch_table(
                    clutch.filter(
                        (pl.col("gender_category") == gender) & (pl.col("kind") == kind)
                    )
                )
            else:
                table = build_win_rates_against_table(
                    matches, players, gender=gender, opponent_group=kind
                )
            listed = filter_win_rates_against_rows(table, min_matches=minimum).join(
                active.filter(pl.col("gender_category") == gender),
                on="player_sk",
                how="semi",
                maintain_order="left",
            )
            tables.append(
                listed.select(
                    pl.lit(gender).alias("gender_category"),
                    pl.lit(kind).alias("kind"),
                    "player_sk",
                    "vs_matches",
                    "vs_wins",
                    "vs_win_pct",
                    "baseline_matches",
                    "baseline_win_pct",
                    "is_same_group",
                    (pl.col("vs_win_pct") - pl.col("baseline_win_pct"))
                    .round(1)
                    .alias("diff_pp"),
                )
            )
    return pl.concat(tables)


def match_kinds(
    matches: pl.DataFrame, games: pl.DataFrame, players: pl.DataFrame
) -> pl.DataFrame:
    """Which lists a match counts for: one row per match and player on at least one.

    ``kinds`` is in the order of ``MINIMUMS``, without deuce, which counts games:
    ``deuce_played`` and ``deuce_won`` are those of this match, or null.
    """
    counted = counted_matches(matches)
    sides = pl.concat(
        counted.select(
            "match_sk",
            pl.col(f"p{own}_player_sk").cast(pl.Int64).alias("player_sk"),
            pl.col(f"p{other}_player_sk").cast(pl.Int64).alias("opponent_sk"),
        )
        for own, other in ((1, 2), (2, 1))
    )
    against = sides.join(
        opponent_group_members(players).rename({"player_sk": "opponent_sk"}),
        on="opponent_sk",
    ).select("match_sk", "player_sk", "kind")
    clutch = clutch_matches(matches, games)
    is_deuce = pl.col("kind") == "deuce"
    order = pl.col("kind").replace_strict(
        {kind: place for place, kind in enumerate(MINIMUMS)}, return_dtype=pl.Int64
    )
    kinds = (
        pl.concat(
            [against, clutch.filter(~is_deuce).select("match_sk", "player_sk", "kind")]
        )
        .group_by("match_sk", "player_sk")
        .agg(pl.col("kind").sort_by(order).alias("kinds"))
    )
    deuce = clutch.filter(is_deuce).select(
        "match_sk",
        "player_sk",
        pl.col("played").alias("deuce_played"),
        pl.col("won").alias("deuce_won"),
    )
    return kinds.join(deuce, on=["match_sk", "player_sk"], how="full", coalesce=True)


def biggest_gaps(qualified: pl.DataFrame, *, top_n: int = TOP_GAPS) -> pl.DataFrame:
    """Who does most better in ``GAP_KIND`` than against everyone else, per gender.

    The other rate needs the same number of matches, or the gap could come from there.
    """
    return (
        qualified.filter(
            (pl.col("kind") == GAP_KIND)
            & (pl.col("baseline_matches") >= MINIMUMS[GAP_KIND])
            & (pl.col("diff_pp") > 0)
        )
        .sort(
            "gender_category",
            "diff_pp",
            "vs_matches",
            "player_sk",
            descending=[False, True, True, False],
        )
        .group_by("gender_category", maintain_order=True)
        .head(top_n)
    )
