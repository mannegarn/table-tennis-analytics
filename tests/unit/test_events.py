"""Unit tests for the event pages of the web demo (app/lib/events.py)."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
from app.lib.events import all_singles_titles, event_matches, sure_players

DAY = date(2026, 1, 10)


def _match(seq: int, p1: int, p2: int, **changes: Any) -> dict[str, Any]:
    """A rated match that player 1 won 3-1, with sure ratings."""
    return {
        "match_sk": seq,
        "event_sk": 7,
        "gender_category": "men",
        "rating_date": DAY,
        "rating_seq": seq,
        "p1_player_sk": p1,
        "p2_player_sk": p2,
        "p1_pre_rating": 1500.0,
        "p1_pre_rd": 60.0,
        "p1_post_rating": 1510.0,
        "p2_pre_rating": 1600.0,
        "p2_pre_rd": 70.0,
        "p2_post_rating": 1588.0,
        "p1_expected_win_prob": 0.25,
        "p1_actual_score": 1.0,
        "round_code": "SF",
        "is_team_rubber": False,
        "games_won_p1": 3,
        "games_won_p2": 1,
        **changes,
    }


def _event_matches(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    both = pl.DataFrame(rows)
    of_match = ["round_code", "is_team_rubber", "games_won_p1", "games_won_p2"]
    found = event_matches(both.select("match_sk", *of_match), both.drop(of_match))
    return list(found.iter_rows(named=True))


def test_the_winner_comes_first_with_their_own_sets_chance_and_change() -> None:
    # The rows come in the wrong order: the match played first must be on top.
    lost = {"p1_actual_score": 0.0, "games_won_p1": 1, "games_won_p2": 3}
    second, first = _match(2, 3, 4, **lost), _match(1, 1, 2)
    won_by_1, won_by_4 = _event_matches([second, first])

    assert (won_by_1["first_sk"], won_by_1["second_sk"]) == (1, 2)
    assert (won_by_1["chance"], won_by_1["first_change"]) == (0.25, 10.0)
    assert (won_by_4["first_sk"], won_by_4["second_sk"]) == (4, 3)
    assert (won_by_4["sets_won"], won_by_4["sets_lost"]) == (3, 1)
    assert won_by_4["chance"] == 0.75
    assert (won_by_4["first_change"], won_by_4["second_change"]) == (-12.0, 10.0)
    assert not won_by_4["is_draw"]


def test_a_draw_keeps_the_two_players_as_they_are() -> None:
    (draw,) = _event_matches(
        [_match(1, 5, 6, p1_actual_score=0.5, games_won_p1=2, games_won_p2=2)]
    )
    assert draw["is_draw"]
    assert (draw["first_sk"], draw["second_sk"], draw["chance"]) == (5, 6, 0.25)


def test_a_match_is_sure_only_if_both_ratings_are() -> None:
    found = _event_matches(
        [
            _match(1, 1, 2, p1_pre_rd=100.0),
            _match(2, 1, 2, p1_pre_rd=100.1),
            _match(3, 1, 2, p2_pre_rd=250.0),
        ]
    )
    assert [match["is_sure"] for match in found] == [True, False, False]


def test_sure_players_looks_at_the_first_match_of_each_event() -> None:
    ratings = pl.DataFrame(
        [
            # Player 1 starts event 7 as a new player. Later the rating is sure.
            _match(1, 1, 2, p1_pre_rd=200.0),
            _match(2, 3, 1, p2_pre_rd=90.0),
            # So it is from the start of event 8.
            _match(3, 1, 2, event_sk=8, p1_pre_rd=90.0),
        ]
    )
    found = sure_players(ratings).sort("event_sk", "player_sk")
    assert found.rows() == [(7, 2), (7, 3), (8, 1), (8, 2)]


def test_a_final_that_was_not_played_still_gives_a_winner() -> None:
    events = pl.DataFrame(
        {
            "event_sk": [7],
            "event_name": ["Open"],
            "start_date": [DAY],
            "end_date": [DAY],
            "city": ["Doha"],
            "country": ["Qatar"],
        }
    )
    final = _match(1, 1, 2, round_code="F", games_won_p1=None, games_won_p2=None)
    matches = pl.DataFrame([{**final, "winner_player_sk": 2}])
    (title,) = all_singles_titles(matches, events).iter_rows(named=True)
    assert (title["winner_sk"], title["loser_sk"], title["sets_won"]) == (2, 1, None)
