"""Sorted rating and consistency distributions across active players.

Collects the full active pool for every rating and consistency metric shown on the
web demo so the Distributions page can overlay density curves and compare spreads.

Pure Polars and Python, no Streamlit, so it can be unit-tested directly.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import polars as pl

from .consistency import GENDERS, consistency_leaderboard
from .other_ranks import Unit, usual_board
from .records import ACTIVE_DAYS

DistributionKind = Literal[
    "match",
    "sets",
    "points",
    "serve",
    "receive",
    "left_handers",
    "choppers",
    "chinese",
    "finals",
    "deciders",
    "deuce",
    "consistency",
]

DISTRIBUTION_KINDS: tuple[DistributionKind, ...] = (
    "match",
    "sets",
    "points",
    "serve",
    "receive",
    "left_handers",
    "choppers",
    "chinese",
    "finals",
    "deciders",
    "deuce",
    "consistency",
)

_BEST_LIST_KINDS: tuple[DistributionKind, ...] = (
    "serve",
    "receive",
    "left_handers",
    "choppers",
    "chinese",
    "finals",
    "deciders",
    "deuce",
)


def _rounded(value: float, decimals: int) -> float:
    return round(value, decimals) + 0.0


def distribution_series(
    values: Sequence[float],
    *,
    decimals: int = 1,
) -> dict[str, Any]:
    """Sort values ascending and return summary stats with rounded values.

    Summary statistics are computed from the unrounded values, using population
    standard deviation (ddof=0), and rounded to ``decimals``.
    """
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return {
            "values": [],
            "n": 0,
            "mean": 0.0,
            "median": 0.0,
            "sd": 0.0,
            "min": 0.0,
            "max": 0.0,
        }
    mean_val = statistics.fmean(ordered)
    median_val = statistics.median(ordered)
    sd_val = statistics.pstdev(ordered, mean_val)
    return {
        "values": [_rounded(value, decimals) for value in ordered],
        "n": len(ordered),
        "mean": _rounded(mean_val, decimals),
        "median": _rounded(median_val, decimals),
        "sd": _rounded(sd_val, decimals),
        "min": _rounded(ordered[0], decimals),
        "max": _rounded(ordered[-1], decimals),
    }


def build_rating_distributions(
    ratings: pl.DataFrame,
    players: pl.DataFrame,
    unit_ratings: Mapping[Unit, pl.DataFrame],
    best: Mapping[str, Any],
    consistency_stats: pl.DataFrame,
) -> dict[str, Any]:
    """Build the distributions.json payload for all 12 metrics per gender.

    ``match``, ``sets``, and ``points`` use the full active pool from
    ``usual_board`` (not capped at top 100). The eight Best against kinds reuse
    ``best["lists"]`` so their pools match Best against exactly. ``consistency``
    uses the qualified active consistency leaderboard.
    """
    best_lists = best.get("lists", {})
    payload: dict[str, Any] = {"active_days": ACTIVE_DAYS}
    for gender in GENDERS:
        per_gender: dict[str, dict[str, Any]] = {
            "match": distribution_series(
                usual_board(ratings, players, gender=gender)["rating"].to_list(),
                decimals=1,
            ),
            "sets": distribution_series(
                usual_board(unit_ratings["sets"], players, gender=gender)[
                    "rating"
                ].to_list(),
                decimals=1,
            ),
            "points": distribution_series(
                usual_board(unit_ratings["points"], players, gender=gender)[
                    "rating"
                ].to_list(),
                decimals=1,
            ),
        }
        for kind in _BEST_LIST_KINDS:
            rows = best_lists.get(kind, {}).get(gender, [])
            rated_values = [
                float(row["rating"])
                for row in rows
                if "rating" in row and row["rating"] is not None
            ]
            per_gender[kind] = distribution_series(rated_values, decimals=1)
        per_gender["consistency"] = distribution_series(
            consistency_leaderboard(consistency_stats, gender=gender)[
                "ratio"
            ].to_list(),
            decimals=3,
        )
        payload[gender] = per_gender
    return payload
