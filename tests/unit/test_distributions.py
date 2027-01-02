"""Rating and consistency distributions (app/lib/distributions.py)."""

from __future__ import annotations

import math
from datetime import date

import polars as pl
import pytest
from app.lib.consistency import MIN_MATCHES, player_consistency
from app.lib.distributions import (
    DISTRIBUTION_KINDS,
    build_rating_distributions,
    distribution_series,
)
from app.lib.other_ranks import Unit
from app.lib.records import ACTIVE_DAYS

TODAY = date(2026, 12, 1)


def _players(sks: list[int], *, gender: str = "F") -> pl.DataFrame:
    n = len(sks)
    return pl.DataFrame(
        {
            "player_sk": sks,
            "player_name": [f"Player {sk}" for sk in sks],
            "organization_code": ["JPN"] * n,
            "country_code": ["JPN"] * n,
            "style": [None] * n,
            "grip": [None] * n,
            "hand": [None] * n,
            "age": [23] * n,
            "head_shot": [None] * n,
            "gender": [gender] * n,
        },
        schema_overrides=dict.fromkeys(
            ("style", "grip", "hand", "head_shot"), pl.String
        ),
    )


def _rating_rows(
    pairs: list[tuple[int, int, float, float]],
    *,
    gender: str = "women",
) -> pl.DataFrame:
    """One match per (p1, p2, p1_rating, p2_rating) tuple."""
    n = len(pairs)
    return pl.DataFrame(
        {
            "match_sk": list(range(1, n + 1)),
            "event_sk": [1] * n,
            "gender_category": [gender] * n,
            "rating_date": [TODAY] * n,
            "rating_seq": list(range(1, n + 1)),
            "p1_player_sk": [p[0] for p in pairs],
            "p2_player_sk": [p[1] for p in pairs],
            "p1_pre_rating": [p[2] for p in pairs],
            "p1_pre_rd": [60.0] * n,
            "p1_pre_vol": [0.06] * n,
            "p1_post_rating": [p[2] for p in pairs],
            "p1_post_rd": [60.0] * n,
            "p1_post_vol": [0.06] * n,
            "p2_pre_rating": [p[3] for p in pairs],
            "p2_pre_rd": [60.0] * n,
            "p2_pre_vol": [0.06] * n,
            "p2_post_rating": [p[3] for p in pairs],
            "p2_post_rd": [60.0] * n,
            "p2_post_vol": [0.06] * n,
            "p1_expected_win_prob": [0.7] * n,
            "p1_actual_score": [1.0] * n,
        }
    )


def test_distribution_series_sorts_and_computes_population_stats() -> None:
    # Even count: median is average of the two middle values.
    series = distribution_series([1800.44, 1500.12, 1700.96, 1600.0])
    assert series["n"] == 4
    assert series["values"] == [1500.1, 1600.0, 1701.0, 1800.4]
    raw = [1500.12, 1600.0, 1700.96, 1800.44]
    mean = sum(raw) / 4
    sd = math.sqrt(sum((v - mean) ** 2 for v in raw) / 4)
    assert series["mean"] == round(mean, 1)
    assert series["median"] == round((1600.0 + 1700.96) / 2, 1)
    assert series["sd"] == round(sd, 1)
    assert series["min"] == 1500.1
    assert series["max"] == 1800.4


def test_distribution_series_uses_unrounded_values_for_summary() -> None:
    # Rounded to 1 decimal these become [0.0, 0.0, 0.1] (mean 0.033 -> 0.0),
    # whereas the raw mean is 0.22 / 3 = 0.0733 -> 0.1.
    series = distribution_series([0.04, 0.14, 0.04], decimals=1)
    assert series["values"] == [0.0, 0.0, 0.1]
    assert series["mean"] == 0.1
    assert series["median"] == 0.0


def test_distribution_series_handles_empty_single_and_three_decimals() -> None:
    assert distribution_series([]) == {
        "values": [],
        "n": 0,
        "mean": 0.0,
        "median": 0.0,
        "sd": 0.0,
        "min": 0.0,
        "max": 0.0,
    }
    single = distribution_series([0.9126], decimals=3)
    assert single == {
        "values": [0.913],
        "n": 1,
        "mean": 0.913,
        "median": 0.913,
        "sd": 0.0,
        "min": 0.913,
        "max": 0.913,
    }


def test_build_rating_distributions_uses_full_unit_pools_and_best_lists() -> None:
    # 105 active women players (more than strongest.UNIT_PLAYERS=100) to confirm
    # sets and points are NOT capped at 100.
    n_players = 105
    sks = list(range(1, n_players + 1))
    players = _players(sks, gender="F")

    # Anchor player 1 plays 30 times against player 2 (so both qualify for
    # consistency) and 5 times against every other player so all 105 are active.
    pairs: list[tuple[int, int, float, float]] = [
        (1, 2, 2000.0, 1990.0) for _ in range(MIN_MATCHES)
    ]
    for sk in range(3, n_players + 1):
        rating = 1500.0 + float(sk)
        pairs.extend([(1, sk, 2000.0, rating)] * 5)

    match_ratings = _rating_rows(pairs, gender="women")
    set_ratings = _rating_rows(
        [(p1, p2, r1 + 10.0, r2 + 10.0) for p1, p2, r1, r2 in pairs], gender="women"
    )
    point_ratings = _rating_rows(
        [(p1, p2, r1 + 20.0, r2 + 20.0) for p1, p2, r1, r2 in pairs], gender="women"
    )
    unit_ratings: dict[Unit, pl.DataFrame] = {
        "sets": set_ratings,
        "points": point_ratings,
    }

    best = {
        "lists": {
            "serve": {
                "men": [],
                "women": [{"player": "1", "rating": 1820}, {"player": "2"}],
            },
            "receive": {"men": [], "women": [{"player": "1", "rating": 1790}]},
            "left_handers": {"men": [], "women": [{"player": "1", "rating": 1850}]},
            "choppers": {"men": [], "women": [{"player": "1", "rating": 1810}]},
            "chinese": {"men": [], "women": [{"player": "1", "rating": 1900}]},
            "finals": {"men": [], "women": [{"player": "1", "rating": 1920}]},
            "deciders": {"men": [], "women": [{"player": "1", "rating": 1780}]},
            # Leave deuce missing to verify graceful empty series fallback.
        }
    }

    consistency_stats = player_consistency(match_ratings, players)
    result = build_rating_distributions(
        match_ratings, players, unit_ratings, best, consistency_stats
    )

    assert result["active_days"] == ACTIVE_DAYS
    assert tuple(result["women"]) == DISTRIBUTION_KINDS
    assert tuple(result["men"]) == DISTRIBUTION_KINDS

    women = result["women"]
    assert women["match"]["n"] == n_players
    assert women["sets"]["n"] == n_players
    assert women["points"]["n"] == n_players
    assert women["sets"]["mean"] == pytest.approx(women["match"]["mean"] + 10.0)
    assert women["points"]["mean"] == pytest.approx(women["match"]["mean"] + 20.0)

    # Row without "rating" in serve is ignored; missing deuce yields empty series.
    assert women["serve"]["values"] == [1820.0]
    assert women["serve"]["n"] == 1
    assert women["deuce"]["n"] == 0
    assert women["deuce"]["values"] == []

    # Players 1 and 2 both played >= 30 sure matches and are active.
    assert women["consistency"]["n"] == 2
    assert women["consistency"]["values"] == sorted(women["consistency"]["values"])
    assert result["men"]["match"]["n"] == 0
