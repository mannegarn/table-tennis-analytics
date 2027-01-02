"""How steadily each player matches what their Glicko-2 win chances expect.

For every decided match where both players had a sure pre-match RD (at most
``MAX_RD``), compare the squared outcome error ``(y - p)^2`` against the expected
variance ``p * (1 - p)``. A ratio of 1.00 matches expectations, below 1.00 is more
consistent (winning as favourite and losing as underdog), and above 1.00 is more
streaky. Empirical Bayes shrinkage with weight ``PRIOR_VARIANCE`` pulls small samples
lightly toward 1.00.

Pure Polars, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

import polars as pl

from .other_ranks import usual_board
from .recent import MAX_RD
from .records import ACTIVE_DAYS

Gender = Literal["men", "women"]
GENDERS: tuple[Gender, ...] = ("men", "women")

# Leaderboard minimum: enough sure matches to avoid noisy rankings.
MIN_MATCHES = 30
# Minimum to show consistency on a player's own history file.
MIN_PLAYER_MATCHES = 10
# Empirical Bayes shrinkage weight k, in expected-variance units.
PRIOR_VARIANCE = 10.0

__all__ = [
    "ACTIVE_DAYS",
    "GENDERS",
    "MAX_RD",
    "MIN_MATCHES",
    "MIN_PLAYER_MATCHES",
    "PRIOR_VARIANCE",
    "Gender",
    "consistency_leaderboard",
    "consistency_row",
    "player_consistency",
    "player_consistency_map",
]


def _empty_consistency() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "gender_category": pl.String,
            "player_sk": pl.Int64,
            "matches": pl.Int64,
            "rmse": pl.Float64,
            "expected_rmse": pl.Float64,
            "raw_ratio": pl.Float64,
            "ratio": pl.Float64,
            "fav_played": pl.Int64,
            "fav_won": pl.Int64,
            "fav_expected": pl.Float64,
            "dog_played": pl.Int64,
            "dog_won": pl.Int64,
            "dog_expected": pl.Float64,
            "is_active": pl.Boolean,
        }
    )


def player_consistency(ratings: pl.DataFrame, players: pl.DataFrame) -> pl.DataFrame:
    """Compute consistency metrics for every player with at least one sure match.

    Counts only decided matches (excluding draws) where both players had a pre-match
    RD of ``MAX_RD`` or less. ``is_active`` marks players who are on ``usual_board``
    for their gender (active in the last ``ACTIVE_DAYS`` days with 5+ total matches).
    """
    sure = ratings.filter(
        pl.col("p1_actual_score").is_in([0.0, 1.0])
        & (pl.col("p1_pre_rd") <= MAX_RD)
        & (pl.col("p2_pre_rd") <= MAX_RD)
    )
    if sure.is_empty():
        return _empty_consistency()

    sides = pl.concat(
        [
            sure.select(
                pl.col("gender_category").cast(pl.String),
                pl.col("p1_player_sk").cast(pl.Int64).alias("player_sk"),
                pl.col("p1_expected_win_prob").cast(pl.Float64).alias("p"),
                pl.col("p1_actual_score").cast(pl.Float64).alias("y"),
            ),
            sure.select(
                pl.col("gender_category").cast(pl.String),
                pl.col("p2_player_sk").cast(pl.Int64).alias("player_sk"),
                (1.0 - pl.col("p1_expected_win_prob")).cast(pl.Float64).alias("p"),
                (1.0 - pl.col("p1_actual_score")).cast(pl.Float64).alias("y"),
            ),
        ]
    ).with_columns(
        ((pl.col("y") - pl.col("p")) ** 2).alias("sq"),
        (pl.col("p") * (1.0 - pl.col("p"))).alias("ev"),
    )

    sum_sq = pl.col("sq").sum()
    sum_ev = pl.col("ev").sum()
    is_fav = pl.col("p") > 0.5
    is_dog = pl.col("p") < 0.5
    won = pl.col("y") == 1.0

    grouped = sides.group_by("gender_category", "player_sk").agg(
        pl.len().cast(pl.Int64).alias("matches"),
        pl.col("sq").mean().sqrt().alias("rmse"),
        pl.col("ev").mean().sqrt().alias("expected_rmse"),
        pl.when(sum_ev > 0.0)
        .then((sum_sq / sum_ev).sqrt())
        .otherwise(pl.lit(1.0))
        .alias("raw_ratio"),
        ((sum_sq + PRIOR_VARIANCE) / (sum_ev + PRIOR_VARIANCE)).sqrt().alias("ratio"),
        is_fav.sum().cast(pl.Int64).alias("fav_played"),
        (is_fav & won).sum().cast(pl.Int64).alias("fav_won"),
        pl.when(is_fav)
        .then(pl.col("p"))
        .otherwise(0.0)
        .sum()
        .cast(pl.Float64)
        .alias("fav_expected"),
        is_dog.sum().cast(pl.Int64).alias("dog_played"),
        (is_dog & won).sum().cast(pl.Int64).alias("dog_won"),
        pl.when(is_dog)
        .then(pl.col("p"))
        .otherwise(0.0)
        .sum()
        .cast(pl.Float64)
        .alias("dog_expected"),
    )

    active = pl.concat(
        [
            usual_board(ratings, players, gender=gender).select(
                pl.lit(gender).cast(pl.String).alias("gender_category"),
                pl.col("player_sk").cast(pl.Int64),
                pl.lit(True).alias("is_active"),
            )
            for gender in GENDERS
        ]
    )

    return (
        grouped.join(active, on=["gender_category", "player_sk"], how="left")
        .with_columns(pl.col("is_active").fill_null(False))
        .sort(
            ["gender_category", "ratio", "matches", "player_sk"],
            descending=[False, False, True, False],
        )
    )


def consistency_leaderboard(stats: pl.DataFrame, *, gender: Gender) -> pl.DataFrame:
    """Active players of one gender with enough sure matches, steadiest first."""
    return stats.filter(
        (pl.col("gender_category") == gender)
        & pl.col("is_active")
        & (pl.col("matches") >= MIN_MATCHES)
    ).sort(
        ["ratio", "matches", "player_sk"],
        descending=[False, True, False],
    )


def consistency_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """Format one player's consistency numbers for JSON export.

    Shared by ``player_consistency_map`` and ``build_consistency`` so both files
    report identical rounded values for every player on the leaderboard.
    """
    return {
        "ratio": round(float(row["ratio"]), 3),
        "raw_ratio": round(float(row["raw_ratio"]), 3),
        "rmse": round(float(row["rmse"]), 3),
        "expected_rmse": round(float(row["expected_rmse"]), 3),
        "matches": int(row["matches"]),
        "fav_won": int(row["fav_won"]),
        "fav_played": int(row["fav_played"]),
        "fav_expected": round(float(row["fav_expected"]), 1),
        "dog_won": int(row["dog_won"]),
        "dog_played": int(row["dog_played"]),
        "dog_expected": round(float(row["dog_expected"]), 1),
    }


def player_consistency_map(stats: pl.DataFrame) -> dict[int, dict[str, Any]]:
    """Consistency stats keyed by ``player_sk`` for players with enough matches.

    Players who also qualify for their gender's active leaderboard receive 1-based
    ``place`` and leaderboard size ``of``.
    """
    places: dict[tuple[str, int], tuple[int, int]] = {}
    for gender in GENDERS:
        board = consistency_leaderboard(stats, gender=gender)
        total = board.height
        for place, player_sk in enumerate(board["player_sk"].to_list(), start=1):
            places[(gender, int(player_sk))] = (place, total)

    found: dict[int, dict[str, Any]] = {}
    eligible = stats.filter(pl.col("matches") >= MIN_PLAYER_MATCHES)
    for row in eligible.iter_rows(named=True):
        player_sk = int(row["player_sk"])
        entry = consistency_row(row)
        standing = places.get((str(row["gender_category"]), player_sk))
        if standing is not None:
            entry["place"], entry["of"] = standing
        found[player_sk] = entry
    return found
