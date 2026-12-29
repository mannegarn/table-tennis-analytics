"""The place in the ratings by sets and by points (app/lib/other_ranks.py)."""

from __future__ import annotations

from datetime import date

import polars as pl
from app.lib.other_ranks import other_ranks

# (player, rating, last match). All have five matches, player 4 has one.
PLAYERS = [
    (1, 1900.0, date(2026, 5, 1)),
    (2, 2000.0, date(2026, 5, 1)),
    (3, 2500.0, date(2024, 5, 1)),
    (4, 2600.0, date(2026, 5, 1)),
]


def _ratings() -> pl.DataFrame:
    """Everyone played the same unlisted player 99."""
    rows = []
    for player, rating, day in PLAYERS:
        for number in range(1 if player == 4 else 5):
            rows.append(
                {
                    "match_sk": player * 100 + number,
                    "event_sk": 1,
                    "gender_category": "men",
                    "rating_date": day,
                    "rating_seq": player * 100 + number,
                    "p1_player_sk": player,
                    "p2_player_sk": 99,
                    "p1_pre_rating": 1500.0,
                    "p1_pre_rd": 80.0,
                    "p1_pre_vol": 0.06,
                    "p1_post_rating": rating,
                    "p1_post_rd": 80.0,
                    "p1_post_vol": 0.06,
                    "p2_pre_rating": 1500.0,
                    "p2_pre_rd": 80.0,
                    "p2_pre_vol": 0.06,
                    "p2_post_rating": 1000.0,
                    "p2_post_rd": 80.0,
                    "p2_post_vol": 0.06,
                    "p1_expected_win_prob": 0.5,
                    "p1_actual_score": 0.75,
                }
            )
    return pl.DataFrame(rows)


def _names() -> pl.DataFrame:
    sks = [*(sk for sk, _, _ in PLAYERS), 99]
    unknown = (
        "organization_code",
        "organization_name",
        "country_code",
        "country_name",
        "style",
        "grip",
        "hand",
        "head_shot",
    )
    return pl.DataFrame({"player_sk": sks}).with_columns(
        pl.format("Player {}", "player_sk").alias("player_name"),
        pl.lit("M").alias("gender"),
        pl.lit(None, dtype=pl.Int64).alias("age"),
        *(pl.lit(None, dtype=pl.String).alias(name) for name in unknown),
    )


def test_only_active_players_with_enough_matches_have_a_place() -> None:
    ranks = other_ranks({"sets": _ratings()}, _names())
    assert ranks == {2: {"sets": 1}, 1: {"sets": 2}, 99: {"sets": 3}}


def test_a_list_without_the_player_is_left_out() -> None:
    without = _ratings().filter(pl.col("p1_player_sk") != 1)
    ranks = other_ranks({"sets": _ratings(), "points": without}, _names())
    assert ranks[1] == {"sets": 2}
    assert ranks[2] == {"sets": 1, "points": 1}
