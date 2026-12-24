"""Finals, deciding games and games at deuce (app/lib/clutch.py)."""

from __future__ import annotations

from typing import Any

import polars as pl
import pytest
from app.lib.clutch import clutch_expected, clutch_records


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


def test_fixed_game_formats_are_excluded_from_deciders_but_keep_deuce() -> None:
    match_rows = [
        _match(1, (2, 1), match_format="fixed_3_games"),
        _match(2, (3, 0), match_format="fixed_3_games"),
        _match(3, (3, 1), match_format="fixed_4_games"),
        _match(4, (2, 1), match_format="best_of_3"),
        _match(5, (2, 0), match_format="best_of_3"),
        _match(6, (3, 2), match_format=None),
    ]
    games = pl.DataFrame(
        [
            {
                "match_sk": 1,
                "p1_points": p1,
                "p2_points": p2,
                "winner_side": 1 if p1 > p2 else 2,
                "is_valid_game_score": True,
            }
            for p1, p2 in ((11, 10), (11, 8), (9, 11))
        ]
    )
    matches = pl.DataFrame(match_rows)
    records = {
        (row["player_sk"], row["kind"]): (
            row["played"],
            row["won"],
            row["other_played"],
            row["other_won"],
        )
        for row in clutch_records(matches, games).iter_rows(named=True)
    }
    # Only best_of_3 and NULL-format Bo5 enter deciders; fixed_3_games and
    # fixed_4_games stay out, while MLTT 11-10 Golden Point still counts in deuce.
    assert records[(1, "deciders")] == (2, 2, 1, 1)
    assert records[(1, "deuce")] == (1, 1, 2, 1)

    ratings = pl.DataFrame(
        {
            "match_sk": [1, 2, 3, 4, 5, 6],
            "p1_expected_win_prob": [0.6] * 6,
        }
    )
    expected = {
        (row["player_sk"], row["kind"]): row["expected"]
        for row in clutch_expected(matches, games, ratings).iter_rows(named=True)
    }
    # Both decider matches (4 and 6) were won by p1 in the same chance band -> 2.0.
    assert expected[(1, "deciders")] == pytest.approx(2.0)
    assert expected[(1, "deuce")] == pytest.approx(1.0)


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


def test_expected_wins_follow_the_chance_before_the_match() -> None:
    matches = pl.DataFrame(
        [
            _match(1, (4, 1), round_code="F"),
            # Four deciders with an 81% favourite, who wins three of them.
            *[_match(sk, (3, 2)) for sk in (2, 3, 4)],
            _match(5, (2, 3)),
            # Not a decider, so it changes nothing for the ones above.
            _match(6, (3, 0)),
        ]
    )
    games = pl.DataFrame(
        {
            "match_sk": [6, 6],
            "p1_points": [12, 11],
            "p2_points": [10, 3],
            "winner_side": [1, 1],
            "is_valid_game_score": [True, True],
        }
    )
    ratings = pl.DataFrame(
        {
            "match_sk": [1, 2, 3, 4, 5, 6],
            "p1_expected_win_prob": [0.7, 0.81, 0.81, 0.82, 0.82, 1.0],
        }
    )

    expected = {
        (row["player_sk"], row["kind"]): row["expected"]
        for row in clutch_expected(matches, games, ratings).iter_rows(named=True)
    }

    # A final: the chance itself.
    assert expected[(1, "finals")] == pytest.approx(0.7)
    assert expected[(2, "finals")] == pytest.approx(0.3)
    # A decider: what players with about that chance win, here 3 of 4.
    assert expected[(1, "deciders")] == pytest.approx(3.0)
    assert expected[(2, "deciders")] == pytest.approx(1.0)
    # A chance of exactly 100% falls in the highest group, not above it.
    assert expected[(1, "deuce")] == pytest.approx(1.0)
    assert len(expected) == 6
