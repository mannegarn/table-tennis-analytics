"""Finals, deciding games and games at deuce (app/lib/clutch.py)."""

from __future__ import annotations

from typing import Any

import polars as pl
from app.lib.clutch import clutch_records


def _match(match_sk: int, score: tuple[int, int], **changes: Any) -> dict[str, Any]:
    return {
        "match_sk": match_sk,
        "gender_category": "men",
        "p1_player_sk": 1,
        "p2_player_sk": 2,
        "winner_side": 1 if score[0] > score[1] else 2,
        "games_won_p1": score[0],
        "games_won_p2": score[1],
        "round_code": "R16",
        "is_team_rubber": False,
        "is_rating_eligible": True,
        "has_result": True,
        "is_default_result": False,
        "result_type": "played",
        **changes,
    }


def _records(
    matches: list[dict[str, Any]], games: list[tuple[int, int, int]]
) -> dict[tuple[int, str], tuple[int, int, int, int]]:
    game_rows = pl.DataFrame(
        [
            {
                "match_sk": match_sk,
                "p1_points": p1,
                "p2_points": p2,
                "winner_side": 1 if p1 > p2 else 2,
                "is_valid_game_score": True,
            }
            for match_sk, p1, p2 in games
        ]
    )
    return {
        (row["player_sk"], row["kind"]): (
            row["played"],
            row["won"],
            row["other_played"],
            row["other_won"],
        )
        for row in clutch_records(pl.DataFrame(matches), game_rows).iter_rows(
            named=True
        )
    }


def test_finals_only_count_in_singles_events() -> None:
    records = _records(
        [
            _match(1, (4, 1), round_code="F"),
            _match(2, (3, 0)),
            _match(3, (3, 0), round_code="F", is_team_rubber=True),
        ],
        [(1, 11, 5)],
    )
    assert records[(1, "finals")] == (1, 1, 1, 1)
    assert records[(2, "finals")] == (1, 0, 1, 0)


def test_a_decider_is_a_match_won_by_one_game() -> None:
    records = _records(
        [_match(1, (3, 2)), _match(2, (3, 4)), _match(3, (3, 1)), _match(4, (1, 0))],
        [(1, 11, 5)],
    )
    # 1-0 is one game apart, but no last game of several.
    assert records[(1, "deciders")] == (2, 1, 2, 2)


def test_deuce_counts_games_from_ten_all() -> None:
    records = _records(
        [_match(1, (3, 1))], [(1, 12, 10), (1, 11, 9), (1, 14, 16), (1, 11, 10)]
    )
    # 11-10 is a sudden death game: it was 10-10 too.
    assert records[(1, "deuce")] == (3, 2, 1, 1)
    assert records[(2, "deuce")] == (3, 1, 1, 0)


def test_walkovers_and_unrated_matches_do_not_count() -> None:
    records = _records(
        [
            _match(1, (3, 2), is_default_result=True),
            _match(2, (3, 2), is_rating_eligible=False),
            _match(3, (3, 2), result_type="retired"),
        ],
        [(1, 12, 10), (2, 12, 10), (3, 12, 10)],
    )
    assert records == {}
