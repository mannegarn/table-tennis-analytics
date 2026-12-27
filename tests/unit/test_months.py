"""Unit tests for the past months of the web demo (app/lib/months.py)."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
from app.lib.glicko import build_glicko_leaderboard
from app.lib.months import MONTH_COLUMNS, month_leaderboards, past_months

JANUARY, FEBRUARY = date(2026, 1, 31), date(2026, 2, 28)


def _match(
    seq: int, day: date, p1: int, p2: int, *, p1_rating: float, **changes: Any
) -> dict[str, Any]:
    """Player 1 beats player 2, and is on ``p1_rating`` after it."""
    return {
        "match_sk": seq,
        "event_sk": 1,
        "gender_category": "men",
        "rating_date": day,
        "rating_seq": seq,
        "p1_player_sk": p1,
        "p2_player_sk": p2,
        "p1_pre_rating": 1500.0,
        "p1_pre_rd": 80.0,
        "p1_pre_vol": 0.06,
        "p1_post_rating": p1_rating,
        "p1_post_rd": 70.0,
        "p1_post_vol": 0.06,
        "p2_pre_rating": 1500.0,
        "p2_pre_rd": 80.0,
        "p2_pre_vol": 0.06,
        "p2_post_rating": 1400.0,
        "p2_post_rd": 70.0,
        "p2_post_vol": 0.06,
        "p1_expected_win_prob": 0.5,
        "p1_actual_score": 1.0,
        **changes,
    }


def _ratings() -> pl.DataFrame:
    return pl.DataFrame(
        [
            _match(1, date(2026, 1, 10), 1, 2, p1_rating=1600.0),
            _match(2, JANUARY, 1, 2, p1_rating=1650.0),  # On the last day itself.
            _match(3, date(2026, 2, 1), 3, 1, p1_rating=1700.0),
            _match(
                4, date(2026, 2, 9), 5, 6, p1_rating=1800.0, gender_category="women"
            ),
            _match(5, date(2026, 3, 1), 2, 3, p1_rating=1900.0),
        ]
    )


def _players() -> pl.DataFrame:
    sks = [1, 2, 3, 5, 6]
    unknown = [None] * len(sks)
    return pl.DataFrame(
        {
            "player_sk": sks,
            "player_name": [f"Player {sk}" for sk in sks],
            "organization_code": ["GER"] * len(sks),
            "country_code": ["GER"] * len(sks),
            "style": unknown,
            "grip": unknown,
            "hand": unknown,
            "age": [20, 21, 22, 23, 24],
            "head_shot": unknown,
            "gender": ["M", "M", "M", "F", "F"],
        }
    )


def test_past_months_stops_before_the_month_that_still_runs() -> None:
    assert past_months(_ratings(), since=JANUARY) == [JANUARY, FEBRUARY]


def test_a_month_is_over_only_with_a_match_after_it() -> None:
    on_the_last_day = _ratings().filter(pl.col("rating_date") <= JANUARY)
    assert past_months(on_the_last_day, since=JANUARY) == []
    assert past_months(_ratings().clear(), since=JANUARY) == []


def test_a_past_list_has_only_the_matches_up_to_that_day() -> None:
    boards = dict(
        month_leaderboards(_ratings(), _players(), [JANUARY, FEBRUARY], gender="men")
    )
    january, february = boards[JANUARY], boards[FEBRUARY]
    assert january.select("player_sk", "rating", "matches", "wins").rows() == [
        (1, 1650.0, 2, 2),
        (2, 1400.0, 2, 0),
    ]
    # Player 3 comes in on top. Player 1 lost, but keeps the peak of January.
    assert february["player_sk"].to_list() == [3, 1, 2]
    first = february.row(by_predicate=pl.col("player_sk") == 1, named=True)
    assert (first["rating"], first["peak_rating"], first["peak_date"]) == (
        1400.0,
        1650.0,
        JANUARY,
    )
    assert first["last_match_date"] == date(2026, 2, 1)


def test_a_past_list_is_worked_out_like_the_list_of_that_day() -> None:
    """Also after going through later months first, as the export does."""
    ends = [JANUARY, FEBRUARY]
    for end, board in month_leaderboards(_ratings(), _players(), ends, gender="men"):
        alone = build_glicko_leaderboard(
            _ratings(), _players(), gender="men", as_of_date=end
        )
        assert board.rows() == alone.select(MONTH_COLUMNS).rows()


def test_the_other_gender_stays_out() -> None:
    ((_, board),) = month_leaderboards(
        _ratings(), _players(), [FEBRUARY], gender="women"
    )
    assert board["player_sk"].to_list() == [5, 6]


def test_a_month_has_no_age_and_no_name() -> None:
    """Ages at many month ends would give away the month of birth."""
    ((_, board),) = month_leaderboards(_ratings(), _players(), [JANUARY], gender="men")
    assert board.columns == list(MONTH_COLUMNS)
    assert not {"age", "player_name", "photo_url"} & set(board.columns)
