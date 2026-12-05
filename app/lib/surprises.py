"""Most surprising head-to-head records under Glicko-2.

For each pair of players who met often enough, compare how many matches each
won with how many Glicko-2 expected, using the win chance stored before each
match (``p1_expected_win_prob``).

Two measures:

- ``chance``: if Glicko-2 were right, the chance of a record at least this
  one-sided, in the same direction. Each match is a coin with its own chance,
  so the number of wins follows a Poisson-binomial distribution. This is the
  ranking measure, because it stays right for short series.
- ``z``: (wins - expected wins) / sqrt(sum of p (1 - p)). Kept for reference.
  With few matches and one-sided odds it overstates how rare a record is.

Matches with no winner (an actual score of 0.5) are left out of both.
Pure Polars and Python, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import polars as pl

# Fewest decided matches between two players before the pair is ranked.
# At 4 meetings a 4-0 between equal players is 1 in 16, which is common;
# at 5 it is 1 in 32.
MIN_MEETINGS = 5

_SCHEMA: dict[str, type[pl.DataType] | pl.DataType] = {
    "gender_category": pl.String,
    "player_a_sk": pl.Int64,
    "player_b_sk": pl.Int64,
    "meetings": pl.Int64,
    "no_winner": pl.Int64,
    "wins_a": pl.Int64,
    "wins_b": pl.Int64,
    "expected_a": pl.Float64,
    "expected_b": pl.Float64,
    "chance": pl.Float64,
    "z": pl.Float64,
    "last_meeting_date": pl.Date,
    "surprise_rank": pl.Int64,
}


def wins_distribution(chances: Sequence[float]) -> list[float]:
    """Chance of each number of wins (0 to n) when match i is won with chances[i]."""
    dist = [1.0]
    for p in chances:
        nxt = [0.0] * (len(dist) + 1)
        for wins, q in enumerate(dist):
            nxt[wins] += q * (1.0 - p)
            nxt[wins + 1] += q * p
        dist = nxt
    return dist


def record_chance(chances: Sequence[float], wins: int) -> float:
    """Chance of a record at least this far from expected, on the same side.

    At or above the expected number of wins this is P(W >= wins); below it,
    P(W <= wins).
    """
    if not 0 <= wins <= len(chances):
        raise ValueError(f"wins must be between 0 and {len(chances)}, got {wins}")
    dist = wins_distribution(chances)
    tail = sum(dist[wins:]) if wins >= sum(chances) else sum(dist[: wins + 1])
    # Rounding can push the sum a hair past 1.
    return min(tail, 1.0)


def record_z(chances: Sequence[float], wins: int) -> float | None:
    """(wins - expected) / sqrt(variance), or None when the variance is 0."""
    variance = sum(p * (1.0 - p) for p in chances)
    if variance <= 0.0:
        return None
    return (wins - sum(chances)) / math.sqrt(variance)


def pair_surprises(
    ratings: pl.DataFrame, *, min_meetings: int = MIN_MEETINGS
) -> pl.DataFrame:
    """One row per pair with ``min_meetings`` or more decided matches.

    ``ratings`` has the columns of ``fct_glicko_match_ratings``. Player A is
    the pair's smaller ``player_sk``, so each pair appears once whichever side
    each player was on. Rows are sorted rarest first within each gender, and
    ``surprise_rank`` numbers them from 1 per gender.
    """
    if ratings.is_empty():
        return pl.DataFrame(schema=_SCHEMA)

    a_is_p1 = pl.col("p1_player_sk") < pl.col("p2_player_sk")
    matches = ratings.select(
        pl.col("gender_category").cast(pl.String),
        pl.col("rating_date").cast(pl.Date),
        pl.min_horizontal("p1_player_sk", "p2_player_sk")
        .cast(pl.Int64)
        .alias("player_a_sk"),
        pl.max_horizontal("p1_player_sk", "p2_player_sk")
        .cast(pl.Int64)
        .alias("player_b_sk"),
        pl.when(a_is_p1)
        .then(pl.col("p1_expected_win_prob"))
        .otherwise(1.0 - pl.col("p1_expected_win_prob"))
        .cast(pl.Float64)
        .alias("chance_a"),
        pl.when(a_is_p1)
        .then(pl.col("p1_actual_score"))
        .otherwise(1.0 - pl.col("p1_actual_score"))
        .cast(pl.Float64)
        .alias("score_a"),
    )
    decided = pl.col("score_a") != 0.5
    pairs = (
        matches.group_by("gender_category", "player_a_sk", "player_b_sk")
        .agg(
            decided.sum().cast(pl.Int64).alias("meetings"),
            (~decided).sum().cast(pl.Int64).alias("no_winner"),
            (pl.col("score_a") == 1.0).sum().cast(pl.Int64).alias("wins_a"),
            (pl.col("score_a") == 0.0).sum().cast(pl.Int64).alias("wins_b"),
            pl.col("chance_a").filter(decided).alias("chances"),
            pl.col("rating_date").max().alias("last_meeting_date"),
        )
        .filter(pl.col("meetings") >= min_meetings)
    )
    if pairs.is_empty():
        return pl.DataFrame(schema=_SCHEMA)

    chance: list[float] = []
    z: list[float | None] = []
    expected_a: list[float] = []
    for chances, wins in zip(
        pairs["chances"].to_list(), pairs["wins_a"].to_list(), strict=True
    ):
        chance.append(record_chance(chances, wins))
        z.append(record_z(chances, wins))
        expected_a.append(sum(chances))

    return (
        pairs.with_columns(
            pl.Series("expected_a", expected_a, dtype=pl.Float64),
            pl.Series("chance", chance, dtype=pl.Float64),
            pl.Series("z", z, dtype=pl.Float64),
        )
        .with_columns(
            (pl.col("meetings") - pl.col("expected_a")).alias("expected_b"),
            pl.col("z").abs().fill_null(0.0).alias("_abs_z"),
        )
        # Rarest first; a bigger |z| breaks ties, then the IDs keep it stable.
        .sort(
            ["gender_category", "chance", "_abs_z", "player_a_sk", "player_b_sk"],
            descending=[False, False, True, False, False],
        )
        .with_columns(
            (pl.int_range(pl.len()).over("gender_category") + 1)
            .cast(pl.Int64)
            .alias("surprise_rank")
        )
        .select(list(_SCHEMA))
    )
