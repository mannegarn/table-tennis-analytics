"""Tests for the last 30 days: matches, rating changes, upsets and singles titles."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
from app.lib.recent import (
    match_counts,
    period,
    player_records,
    rating_changes,
    singles_titles,
    upsets,
)

START = date(2026, 12, 1)


def _match(seq: int, day: date, p1: int, p2: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "match_sk": seq,
        "event_sk": 1,
        "gender_category": "men",
        "rating_date": day,
        "rating_seq": seq,
        "p1_player_sk": p1,
        "p2_player_sk": p2,
        "p1_pre_rating": 1500.0,
        "p1_pre_rd": 60.0,
        "p1_post_rating": 1500.0,
        "p2_pre_rating": 1500.0,
        "p2_pre_rd": 60.0,
        "p2_post_rating": 1500.0,
        "p1_expected_win_prob": 0.5,
        "p1_actual_score": 1.0,
    }
    return row | extra


def test_period_ends_on_the_last_match_day() -> None:
    ratings = pl.DataFrame([_match(1, date(2026, 12, 20), 1, 2)])
    assert period(ratings) == (date(2026, 11, 21), date(2026, 12, 20))


def test_rating_changes_counts_only_the_period_and_both_sides() -> None:
    ratings = pl.DataFrame(
        [
            # Before the period: this big jump must not count.
            _match(1, date(2026, 11, 30), 1, 2, p1_post_rating=1700.0),
            _match(2, START, 1, 2, p1_pre_rating=1700.0, p1_post_rating=1710.0),
            # Player 1 is on the other side here.
            _match(3, START, 3, 1, p2_pre_rating=1710.0, p2_post_rating=1730.0),
        ]
    )
    changes = rating_changes(ratings, START, min_matches=2)
    assert changes.select("player_sk", "matches", "change").rows() == [(1, 2, 30.0)]


def test_rating_changes_keeps_a_rating_that_fell() -> None:
    ratings = pl.DataFrame(
        [_match(1, START, 1, 2, p1_post_rating=1510.0, p2_post_rating=1490.0)]
    )
    changes = rating_changes(ratings, START, min_matches=1).sort("player_sk")
    assert changes.select("player_sk", "change").rows() == [(1, 10.0), (2, -10.0)]


def test_player_records_keeps_who_fell_and_hides_an_unsure_change() -> None:
    ratings = pl.DataFrame(
        [
            _match(1, START, 1, 2, p1_pre_rd=101.0, p1_post_rating=1600.0),
            _match(2, START, 3, 2, p1_post_rating=1550.0, p2_post_rating=1470.0),
        ]
    )
    found = player_records(ratings, START, min_matches=1)
    assert found.select(
        "player_sk", "wins", "rating_before", "rating_after"
    ).rows() == [
        (1, 1, None, None),
        (2, 0, 1500.0, 1470.0),
        (3, 1, 1500.0, 1550.0),
    ]
    few = player_records(ratings, START, min_matches=2)
    assert few["player_sk"].to_list() == [2]


def test_match_counts_has_both_sides_and_matches_without_a_winner() -> None:
    ratings = pl.DataFrame(
        [
            _match(1, START, 1, 2),
            _match(2, START, 2, 1, p1_actual_score=0.0),
            _match(3, START, 1, 2, p1_actual_score=0.5),
        ]
    )
    counts = match_counts(ratings).sort("player_sk")
    assert counts.select("player_sk", "matches", "wins", "losses").rows() == [
        (1, 3, 2, 0),
        (2, 3, 0, 2),
    ]


def test_upsets_follow_the_winner_on_either_side() -> None:
    ratings = pl.DataFrame(
        [
            # Player 2 wins with a 10% chance, player 3 with 20%, player 7 with 40%.
            _match(1, START, 1, 2, p1_expected_win_prob=0.9, p1_actual_score=0.0),
            _match(2, START, 3, 4, p1_expected_win_prob=0.2),
            # A favourite who wins, an unsure rating, a match with no winner,
            # and an upset before the period.
            _match(3, START, 5, 6, p1_expected_win_prob=0.8),
            _match(4, START, 5, 6, p1_expected_win_prob=0.1, p2_pre_rd=150.0),
            _match(5, START, 5, 6, p1_expected_win_prob=0.1, p1_actual_score=0.5),
            _match(6, date(2026, 11, 30), 5, 6, p1_expected_win_prob=0.1),
            _match(7, START, 7, 8, p1_expected_win_prob=0.4),
        ]
    )
    matches = pl.DataFrame(
        {
            "match_sk": [1, 2],
            "games_won_p1": [1, 3],
            "games_won_p2": [3, 2],
        }
    )
    found = upsets(ratings, matches, START)
    assert found.select(
        "winner_sk", "loser_sk", pl.col("chance").round(2), "sets_won", "sets_lost"
    ).rows() == [(2, 1, 0.1, 3, 1), (3, 4, 0.2, 3, 2)]
    more = upsets(ratings, matches, START, max_chance=0.5)
    assert more["winner_sk"].to_list() == [2, 3, 7]


def test_singles_titles_skips_team_finals_and_unclear_events() -> None:
    end = date(2026, 12, 20)
    events = pl.DataFrame(
        {
            "event_sk": [1, 2, 3, 4],
            "event_name": ["Open", "Team Cup", "Two Finals", "Still Running"],
            "start_date": [START] * 4,
            "end_date": [end, end, end, date(2026, 12, 25)],
            "city": ["Doha", None, None, None],
            "country": ["Qatar", None, None, None],
        }
    )
    matches = pl.DataFrame(
        {
            "event_sk": [1, 1, 2, 3, 3, 4],
            "round_code": ["F", "SF", "F", "F", "F", "F"],
            "is_team_rubber": [False, False, True, False, False, False],
            "gender_category": ["women"] * 6,
            "match_sk": [1, 2, 3, 4, 5, 6],
            "p1_player_sk": [10, 10, 20, 30, 32, 40],
            "p2_player_sk": [11, 12, 21, 31, 33, 41],
            "winner_player_sk": [11, 10, 20, 30, 32, 40],
            "games_won_p1": [3, 4, 3, 4, 4, 4],
            "games_won_p2": [4, 0, 0, 0, 0, 0],
        }
    )
    titles = singles_titles(matches, events, START, end)
    assert titles.select(
        "event_name", "winner_sk", "loser_sk", "sets_won", "sets_lost"
    ).rows() == [("Open", 11, 10, 4, 3)]
