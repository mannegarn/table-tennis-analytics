"""Player consistency metrics and leaderboards (app/lib/consistency.py)."""

from __future__ import annotations

import math
from datetime import date, timedelta

import polars as pl
import pytest
from app.lib.consistency import (
    ACTIVE_DAYS,
    MAX_RD,
    MIN_MATCHES,
    MIN_PLAYER_MATCHES,
    PRIOR_VARIANCE,
    consistency_leaderboard,
    consistency_row,
    player_consistency,
    player_consistency_map,
)

TODAY = date(2026, 12, 1)


def _players(sks: list[int], *, gender: str = "F") -> pl.DataFrame:
    n = len(sks)
    return pl.DataFrame(
        {
            "player_sk": sks,
            "player_name": [f"Player {sk}" for sk in sks],
            "organization_code": ["GER"] * n,
            "country_code": ["GER"] * n,
            "style": [None] * n,
            "grip": [None] * n,
            "hand": [None] * n,
            "age": [25] * n,
            "head_shot": [None] * n,
            "gender": [gender] * n,
        },
        schema_overrides=dict.fromkeys(
            ("style", "grip", "hand", "head_shot"), pl.String
        ),
    )


def _matches(
    rows: list[tuple[str, date, int, int, float, float, float, float]],
) -> pl.DataFrame:
    """Build ratings rows from (gender, date, p1, p2, p1_rd, p2_rd, p1_prob, p1_y)."""
    n = len(rows)
    return pl.DataFrame(
        {
            "match_sk": list(range(1, n + 1)),
            "event_sk": [1] * n,
            "gender_category": [r[0] for r in rows],
            "rating_date": [r[1] for r in rows],
            "rating_seq": list(range(1, n + 1)),
            "p1_player_sk": [r[2] for r in rows],
            "p2_player_sk": [r[3] for r in rows],
            "p1_pre_rating": [1600.0] * n,
            "p1_pre_rd": [r[4] for r in rows],
            "p1_pre_vol": [0.06] * n,
            "p1_post_rating": [1600.0] * n,
            "p1_post_rd": [r[4] for r in rows],
            "p1_post_vol": [0.06] * n,
            "p2_pre_rating": [1600.0] * n,
            "p2_pre_rd": [r[5] for r in rows],
            "p2_pre_vol": [0.06] * n,
            "p2_post_rating": [1600.0] * n,
            "p2_post_rd": [r[5] for r in rows],
            "p2_post_vol": [0.06] * n,
            "p1_expected_win_prob": [r[6] for r in rows],
            "p1_actual_score": [r[7] for r in rows],
        }
    )


def test_player_consistency_exact_math_and_side_stacking() -> None:
    # Player 1 plays as p1 (p=0.8, win) and as p2 (p=0.3, loss) and as p1 (p=0.5, win).
    rows = [
        # 4 matches as favourite p1 (p=0.8, won 4/4)
        *[("women", TODAY, 1, 2, 60.0, 60.0, 0.8, 1.0) for _ in range(4)],
        # 3 matches as underdog p2 (p2_prob=0.3, p2_y=0.0)
        *[("women", TODAY, 2, 1, 70.0, 70.0, 0.7, 1.0) for _ in range(3)],
        # 1 even match as p1 (p=0.5, win): counted in matches, neither fav nor dog.
        ("women", TODAY, 1, 2, MAX_RD, MAX_RD, 0.5, 1.0),
    ]
    stats = player_consistency(_matches(rows), _players([1, 2]))
    p1 = stats.filter(pl.col("player_sk") == 1).row(0, named=True)
    p2 = stats.filter(pl.col("player_sk") == 2).row(0, named=True)

    # For player 1:
    # 4 * (1 - 0.8)^2 = 0.16, 4 * 0.16 = 0.64
    # 3 * (0 - 0.3)^2 = 0.27, 3 * 0.21 = 0.63
    # 1 * (1 - 0.5)^2 = 0.25, 1 * 0.25 = 0.25
    sum_sq = 4 * 0.04 + 3 * 0.09 + 0.25
    sum_ev = 4 * 0.16 + 3 * 0.21 + 0.25
    assert p1["matches"] == 8
    assert p1["rmse"] == pytest.approx(math.sqrt(sum_sq / 8))
    assert p1["expected_rmse"] == pytest.approx(math.sqrt(sum_ev / 8))
    assert p1["raw_ratio"] == pytest.approx(math.sqrt(sum_sq / sum_ev))
    assert p1["ratio"] == pytest.approx(
        math.sqrt((sum_sq + PRIOR_VARIANCE) / (sum_ev + PRIOR_VARIANCE))
    )
    # Consistent player: raw_ratio < ratio < 1.0 (shrinkage pulls toward 1.0).
    assert p1["raw_ratio"] < p1["ratio"] < 1.0
    assert (p1["fav_played"], p1["fav_won"]) == (4, 4)
    assert p1["fav_expected"] == pytest.approx(3.2)
    assert (p1["dog_played"], p1["dog_won"]) == (3, 0)
    assert p1["dog_expected"] == pytest.approx(0.9)
    assert p1["is_active"] is True

    # Player 2 played the exact opposite sides:
    # 3 fav matches (p=0.7, won 3/3), 4 dog matches (p=0.2, won 0/4), 1 even loss.
    assert (p2["fav_played"], p2["fav_won"]) == (3, 3)
    assert p2["fav_expected"] == pytest.approx(2.1)
    assert (p2["dog_played"], p2["dog_won"]) == (4, 0)
    assert p2["dog_expected"] == pytest.approx(0.8)
    assert p2["ratio"] == pytest.approx(p1["ratio"])


def test_streaky_player_has_ratio_above_one_and_shrinks_toward_one() -> None:
    # Player 1 loses as heavy favourite (p=0.8) and wins as heavy underdog (p=0.2).
    rows = [
        *[("men", TODAY, 1, 2, 50.0, 50.0, 0.8, 0.0) for _ in range(15)],
        *[("men", TODAY, 1, 2, 50.0, 50.0, 0.2, 1.0) for _ in range(15)],
    ]
    stats = player_consistency(_matches(rows), _players([1, 2], gender="M"))
    p1 = stats.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1["raw_ratio"] > p1["ratio"] > 1.0
    assert (p1["fav_played"], p1["fav_won"]) == (15, 0)
    assert (p1["dog_played"], p1["dog_won"]) == (15, 15)


def test_filters_out_draws_and_high_pre_rd() -> None:
    rows = [
        # Valid match right at MAX_RD boundary.
        ("women", TODAY, 1, 2, MAX_RD, MAX_RD, 0.7, 1.0),
        # Draw must be excluded.
        ("women", TODAY, 1, 2, 50.0, 50.0, 0.7, 0.5),
        # p1_pre_rd above MAX_RD must be excluded.
        ("women", TODAY, 1, 2, MAX_RD + 0.1, 50.0, 0.7, 1.0),
        # p2_pre_rd above MAX_RD must be excluded.
        ("women", TODAY, 1, 2, 50.0, MAX_RD + 0.1, 0.7, 1.0),
    ]
    stats = player_consistency(_matches(rows), _players([1, 2]))
    assert stats.height == 2
    assert stats["matches"].to_list() == [1, 1]


def test_zero_expected_variance_guards_raw_ratio_and_empty_input() -> None:
    # p=1.0 -> ev=0.0, raw_ratio should fall back cleanly to 1.0.
    rows = [("women", TODAY, 1, 2, 50.0, 50.0, 1.0, 1.0)]
    stats = player_consistency(_matches(rows), _players([1, 2]))
    p1 = stats.filter(pl.col("player_sk") == 1).row(0, named=True)
    assert p1["expected_rmse"] == 0.0
    assert p1["raw_ratio"] == 1.0
    assert p1["ratio"] == pytest.approx(1.0)

    # All matches excluded -> empty result with full schema.
    only_draws = _matches([("women", TODAY, 1, 2, 50.0, 50.0, 0.5, 0.5)])
    empty = player_consistency(only_draws, _players([1, 2]))
    assert empty.is_empty()
    assert consistency_leaderboard(empty, gender="women").is_empty()
    assert player_consistency_map(empty) == {}


def test_leaderboard_filtering_tie_breaks_and_player_map_parity() -> None:
    old = TODAY - timedelta(days=ACTIVE_DAYS + 10)
    # Active players with >= 30 sure matches:
    # - Player 10: steady (ratio < 1), 35 matches
    # - Player 20 and 30: exact tie on ratio and matches -> lower player_sk (20) first
    # - Player 40: same ratio as 20/30, fewer matches (30 vs 32) -> comes after 20/30
    # - Player 50: active, 15 matches -> in player_map without place/of, not leaderboard
    # - Player 60: active, 9 matches -> not in player_map (< MIN_PLAYER_MATCHES)
    # - Player 70: inactive (played > 365 days ago), 30 matches -> in player_map
    #   without place/of, not leaderboard.
    # Opponent pool player 99 anchors all matches.
    rows: list[tuple[str, date, int, int, float, float, float, float]] = []
    # Player 10: 35 matches, always wins at p=0.75 (very steady)
    rows.extend([("women", TODAY, 10, 99, 50.0, 50.0, 0.75, 1.0)] * 35)
    # Players 20 & 30: identical 32 matches at p=0.5 (16 wins, 16 losses -> ratio == 1)
    for sk in (30, 20):
        rows.extend([("women", TODAY, sk, 99, 50.0, 50.0, 0.5, 1.0)] * 16)
        rows.extend([("women", TODAY, sk, 99, 50.0, 50.0, 0.5, 0.0)] * 16)
    # Player 40: 30 matches at p=0.5 (15 wins, 15 losses -> ratio == 1, fewer matches)
    rows.extend([("women", TODAY, 40, 99, 50.0, 50.0, 0.5, 1.0)] * 15)
    rows.extend([("women", TODAY, 40, 99, 50.0, 50.0, 0.5, 0.0)] * 15)
    # Player 50: 15 matches (>= MIN_PLAYER_MATCHES, < MIN_MATCHES)
    rows.extend([("women", TODAY, 50, 99, 50.0, 50.0, 0.6, 1.0)] * 15)
    # Player 60: 9 matches (< MIN_PLAYER_MATCHES)
    rows.extend([("women", TODAY, 60, 99, 50.0, 50.0, 0.6, 1.0)] * 9)
    # Player 70: 30 matches long ago (inactive)
    rows.extend([("women", old, 70, 99, 50.0, 50.0, 0.75, 1.0)] * MIN_MATCHES)
    # One men's match so men's board is distinct and empty on leaderboard.
    rows.extend([("men", TODAY, 80, 81, 50.0, 50.0, 0.6, 1.0)] * MIN_PLAYER_MATCHES)

    players = _players([10, 20, 30, 40, 50, 60, 70, 99], gender="F").vstack(
        _players([80, 81], gender="M")
    )
    stats = player_consistency(_matches(rows), players)

    women_board = consistency_leaderboard(stats, gender="women")
    men_board = consistency_leaderboard(stats, gender="men")
    assert men_board.is_empty()
    # Player 99 has 35+32+32+30+15+9+30=183 matches and is active; check ordering
    # among our explicit test players (10, 20, 30, 40).
    ordered = women_board["player_sk"].to_list()
    assert 50 not in ordered
    assert 60 not in ordered
    assert 70 not in ordered
    assert ordered.index(10) < ordered.index(20)
    assert ordered.index(20) < ordered.index(30)
    assert ordered.index(30) < ordered.index(40)

    pmap = player_consistency_map(stats)
    assert 60 not in pmap
    for sk in (50, 70, 80):
        assert sk in pmap
        assert "place" not in pmap[sk]
        assert "of" not in pmap[sk]

    # Exact parity between leaderboard rows and player history map.
    for place, row in enumerate(women_board.iter_rows(named=True), start=1):
        sk = int(row["player_sk"])
        assert pmap[sk] == {
            **consistency_row(row),
            "place": place,
            "of": women_board.height,
        }
