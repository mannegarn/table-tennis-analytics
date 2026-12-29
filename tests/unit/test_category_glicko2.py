"""Unit tests for the ratings per category: finals, deciding sets and deuce."""

from __future__ import annotations

from datetime import date

import pytest

from tt_stats.analytics.category_matches import (
    RATING_CATEGORIES,
    CategoryMatchInput,
    RatingCategory,
    category_inputs,
)
from tt_stats.analytics.glicko2 import (
    Glicko2Config,
    MatchInput,
    compute_category_glicko2_ratings,
)

ANNA, BEA, CARA = 101, 102, 103


def _match(match_sk: int, day: int) -> MatchInput:
    return MatchInput(
        match_sk=match_sk,
        event_sk=1,
        gender_category="women",
        rating_date=date(2026, 1, day),
        p1_player_sk=ANNA,
        p2_player_sk=BEA,
        winner_side=1,
    )


def _result(
    category: str, match_sk: int, p1: int, p2: int, won: tuple[int, int]
) -> dict[str, object]:
    return {
        "category": category,
        "match_sk": match_sk,
        "p1_player_sk": p1,
        "p2_player_sk": p2,
        "won_p1": won[0],
        "won_p2": won[1],
    }


def _input(
    category: RatingCategory, match_sk: int, p1: int, p2: int, won: tuple[int, int]
) -> CategoryMatchInput:
    return CategoryMatchInput(
        category=category,
        match_sk=match_sk,
        event_sk=1,
        gender_category="women",
        rating_date=date(2026, 1, match_sk),
        p1_player_sk=p1,
        p2_player_sk=p2,
        won_p1=won[0],
        won_p2=won[1],
    )


def test_results_follow_the_order_of_the_main_rating() -> None:
    # The smaller match number was played later.
    found = category_inputs(
        [
            _result("finals", 5, ANNA, BEA, (1, 0)),
            _result("finals", 9, ANNA, BEA, (0, 1)),
            _result("finals", 77, ANNA, BEA, (1, 0)),  # Not a rated match.
        ],
        [_match(9, 1), _match(5, 2)],
    )
    assert tuple(found) == RATING_CATEGORIES
    assert [m.match_sk for m in found["finals"]] == [9, 5]
    assert [m.rating_date for m in found["finals"]] == [
        date(2026, 1, 1),
        date(2026, 1, 2),
    ]
    assert found["deuce"] == []


def test_the_same_result_against_a_stronger_player_counts_for_more() -> None:
    strong_bea = [_input("deuce", d, BEA, CARA, (3, 0)) for d in (1, 2, 3)]
    rows, _ = compute_category_glicko2_ratings(
        [
            *strong_bea,
            _input("deuce", 4, BEA, ANNA, (1, 1)),
            _input("deuce", 5, 104, 105, (1, 1)),
        ],
        Glicko2Config(),
    )
    against_strong, against_unknown = rows[3], rows[4]
    assert against_strong.p2_post_rating > against_unknown.p2_post_rating


def test_deuce_is_scored_by_the_share_of_games() -> None:
    rows, _ = compute_category_glicko2_ratings(
        [_input("deuce", 1, ANNA, BEA, (2, 1))], Glicko2Config()
    )
    assert rows[0].p1_actual_score == pytest.approx(2 / 3)
    assert rows[0].as_tuple()[:4] == ("deuce", 1, 1, "women")


def test_two_categories_at_once_are_refused() -> None:
    with pytest.raises(ValueError, match="one category"):
        compute_category_glicko2_ratings(
            [
                _input("finals", 1, ANNA, BEA, (1, 0)),
                _input("deuce", 1, ANNA, BEA, (1, 0)),
            ],
            Glicko2Config(),
        )


def test_no_matches_give_no_ratings() -> None:
    assert compute_category_glicko2_ratings([], Glicko2Config()) == ([], 0)
