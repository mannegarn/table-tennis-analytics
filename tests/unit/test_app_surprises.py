"""Unit tests for the most surprising head-to-head records under Glicko-2."""

from __future__ import annotations

import math
from datetime import date

import polars as pl
import pytest
from app.lib.surprises import (
    MIN_MEETINGS,
    pair_surprises,
    record_chance,
    record_z,
    wins_distribution,
)

# KUAI Man's chance before each of her 5 matches against Satsuki ODO
# (2024-11-01 to 2025-12-12). She won all 5. Worked example in the plan.
KUAI_CHANCES = [0.2751, 0.3665, 0.4849, 0.6231, 0.6372]


def _ratings(rows: list[tuple[str, date, int, int, float, float]]) -> pl.DataFrame:
    """Rows of (gender, date, p1, p2, p1 chance, p1 score).

    The same columns as fct_glicko_match_ratings.
    """
    gender, day, p1, p2, chance, score = zip(*rows, strict=True)
    return pl.DataFrame(
        {
            "gender_category": list(gender),
            "rating_date": list(day),
            "p1_player_sk": list(p1),
            "p2_player_sk": list(p2),
            "p1_expected_win_prob": list(chance),
            "p1_actual_score": list(score),
        }
    )


def _series(
    gender: str,
    a: int,
    b: int,
    chances_a: list[float],
    wins_a: list[bool],
    *,
    year: int = 2025,
) -> list[tuple[str, date, int, int, float, float]]:
    """A series between a and b, with b listed as player 1 on every second match."""
    rows: list[tuple[str, date, int, int, float, float]] = []
    for i, (p, won) in enumerate(zip(chances_a, wins_a, strict=True)):
        day = date(year, 1, i + 1)
        if i % 2 == 0:
            rows.append((gender, day, a, b, p, 1.0 if won else 0.0))
        else:
            rows.append((gender, day, b, a, 1.0 - p, 0.0 if won else 1.0))
    return rows


def test_wins_distribution_adds_up_to_one() -> None:
    dist = wins_distribution(KUAI_CHANCES)
    assert len(dist) == 6
    assert sum(dist) == pytest.approx(1.0)
    assert dist[5] == pytest.approx(math.prod(KUAI_CHANCES))


def test_record_chance_of_a_clean_sweep_is_the_product() -> None:
    # 0.2751 x 0.3665 x 0.4849 x 0.6231 x 0.6372, about 1 in 52.
    assert record_chance(KUAI_CHANCES, 5) == pytest.approx(0.019411, abs=1e-6)
    all_lost = math.prod(1 - p for p in KUAI_CHANCES)
    assert record_chance(KUAI_CHANCES, 0) == pytest.approx(all_lost)


def test_record_chance_looks_at_the_side_of_the_result() -> None:
    # At or above expected: P(W >= wins). Two coin flips, at least 1 win.
    assert record_chance([0.5, 0.5], 1) == pytest.approx(0.75)
    # Below expected: P(W <= wins). Expected 2.4, won 1: 0.2^3 + 3 x 0.8 x 0.2^2.
    assert record_chance([0.8, 0.8, 0.8], 1) == pytest.approx(0.104)


def test_record_chance_rejects_impossible_wins() -> None:
    with pytest.raises(ValueError, match="between 0 and 2"):
        record_chance([0.5, 0.5], 3)
    with pytest.raises(ValueError, match="got -1"):
        record_chance([0.5], -1)


def test_record_z() -> None:
    assert record_z(KUAI_CHANCES, 5) == pytest.approx(2.44, abs=0.005)
    assert record_z([0.5, 0.5], 1) == pytest.approx(0.0)
    # Certain results have no spread, so no z.
    assert record_z([1.0, 0.0], 1) is None


def test_pair_surprises_works_out_one_pair_from_either_side() -> None:
    rows = _series("women", 10, 20, KUAI_CHANCES, [True] * 5)
    # A match with no winner is listed but left out of the maths.
    rows.append(("women", date(2026, 1, 1), 20, 10, 0.4, 0.5))
    result = pair_surprises(_ratings(rows))

    assert result.height == 1
    row = result.row(0, named=True)
    assert row["player_a_sk"] == 10
    assert row["player_b_sk"] == 20
    assert row["meetings"] == 5
    assert row["no_winner"] == 1
    assert (row["wins_a"], row["wins_b"]) == (5, 0)
    assert row["expected_a"] == pytest.approx(sum(KUAI_CHANCES))
    assert row["expected_a"] + row["expected_b"] == pytest.approx(5.0)
    assert row["chance"] == pytest.approx(0.019411, abs=1e-6)
    assert row["z"] == pytest.approx(2.44, abs=0.005)
    assert row["last_meeting_date"] == date(2026, 1, 1)
    assert row["surprise_rank"] == 1


def test_pair_surprises_needs_enough_decided_meetings() -> None:
    four = _series("men", 1, 2, [0.5] * 4, [True] * 4)
    four.append(("men", date(2026, 1, 1), 1, 2, 0.5, 0.5))  # No winner: not a meeting.
    assert pair_surprises(_ratings(four)).is_empty()
    assert pair_surprises(_ratings(four), min_meetings=4).height == 1
    assert MIN_MEETINGS == 5


def test_pair_surprises_ranks_rarest_first_within_each_gender() -> None:
    rows = [
        # Men: as expected (3 of 5 at 60%), a sweep at 50%, and an upset run.
        *_series("men", 1, 2, [0.6] * 5, [True, True, True, False, False]),
        *_series("men", 3, 4, [0.5] * 5, [True] * 5),
        *_series("men", 5, 6, [0.8] * 5, [False] * 5),
        # Women: one pair, so it is number 1 on its own list.
        *_series("women", 7, 8, [0.5] * 5, [False] * 5),
    ]
    result = pair_surprises(_ratings(rows))

    men = result.filter(pl.col("gender_category") == "men")
    assert men["player_a_sk"].to_list() == [5, 3, 1]
    assert men["surprise_rank"].to_list() == [1, 2, 3]
    # Player 5 had an 80% chance each time and lost all 5: 0.2^5.
    assert men["chance"][0] == pytest.approx(0.2**5)
    assert men["chance"][1] == pytest.approx(0.5**5)

    women = result.filter(pl.col("gender_category") == "women")
    assert women["surprise_rank"].to_list() == [1]
    assert (women["wins_a"][0], women["wins_b"][0]) == (0, 5)


def test_pair_surprises_handles_no_data() -> None:
    empty = _ratings([("men", date(2025, 1, 1), 1, 2, 0.5, 1.0)]).clear()
    result = pair_surprises(empty)
    assert result.is_empty()
    assert "surprise_rank" in result.columns
