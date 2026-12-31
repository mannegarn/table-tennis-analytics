"""Unit tests for the finals of the web demo (app/lib/finals.py)."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
from app.lib.finals import singles_finals


def _match(
    match_sk: int, winner_side: int | None = 1, **changes: Any
) -> dict[str, Any]:
    """A played singles final that player 1 or 2 won 4-1."""
    return {
        "match_sk": match_sk,
        "event_sk": 7,
        "gender_category": "men",
        "round_code": "F",
        "is_team_rubber": False,
        "is_rating_eligible": True,
        "has_result": True,
        "is_default_result": False,
        "result_type": "played",
        "winner_side": winner_side,
        "p1_player_sk": 1,
        "p2_player_sk": 2,
        "games_won_p1": 4 if winner_side == 1 else 1,
        "games_won_p2": 4 if winner_side == 2 else 1,
        **changes,
    }


def _finals(rows: list[dict[str, Any]]) -> pl.DataFrame:
    matches = pl.DataFrame(rows)
    ratings = matches.select("match_sk").with_columns(
        rating_date=pl.lit(date(2026, 1, 10)),
        rating_seq=pl.col("match_sk"),
        p1_pre_rating=pl.lit(2100.0),
        p2_pre_rating=pl.lit(2000.0),
        p1_expected_win_prob=pl.lit(0.6),
        p1_actual_score=(matches["winner_side"] == 1).cast(pl.Float64),
    )
    return singles_finals(matches, ratings)


def test_the_winner_and_their_sets_come_first_and_the_newest_final_on_top() -> None:
    found = _finals([_match(1, winner_side=1), _match(2, winner_side=2)])
    assert found.select("winner_sk", "loser_sk", "sets_won", "sets_lost").rows() == [
        (2, 1, 4, 1),
        (1, 2, 4, 1),
    ]
    assert found.select("winner_rating", "loser_rating", "chance").rows() == [
        (2000.0, 2100.0, 0.4),
        (2100.0, 2000.0, 0.6),
    ]


def test_leaves_out_other_rounds_team_matches_and_finals_that_were_not_played() -> None:
    found = _finals(
        [
            _match(1, round_code="SF"),
            _match(2, round_code=None),
            _match(3, is_team_rubber=True),
            _match(4, result_type="walkover", is_default_result=True),
            _match(5, winner_side=None),
            _match(6),
        ]
    )
    assert found.height == 1
