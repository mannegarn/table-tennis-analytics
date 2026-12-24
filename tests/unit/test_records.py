"""Unit tests for the records of the web demo (app/lib/records.py)."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
import pytest
from app.lib.records import (
    highest_ratings,
    number_ones,
    streak_matches,
    unlikely_titles,
    winning_streaks,
)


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
        "p1_post_rd": 60.0,
        "p2_pre_rating": 1500.0,
        "p2_pre_rd": 60.0,
        "p2_post_rating": 1500.0,
        "p2_post_rd": 60.0,
        "p1_expected_win_prob": 0.5,
        "p1_actual_score": 1.0,
    }
    return row | extra


def test_number_ones_joins_months_in_a_row() -> None:
    january = date(2026, 1, 10)
    rows = [
        _match(i, january, 1, 2, p1_post_rating=1600.0, p2_post_rating=1550.0)
        for i in range(1, 6)
    ]
    # Player 2 passes player 1 in February. Player 3 is higher, but has 1 match.
    rows.append(_match(6, date(2026, 2, 5), 2, 3, p1_post_rating=1700.0))
    rows.append(_match(7, date(2026, 3, 5), 3, 4, p1_post_rating=2000.0))
    spells = number_ones(pl.DataFrame(rows), since=date(2026, 1, 31))
    assert spells.select("player_sk", "first_month", "last_month", "months").rows() == [
        (1, date(2026, 1, 31), date(2026, 1, 31), 1),
        # The last month is not over, so it ends on the day of the last match.
        (2, date(2026, 2, 28), date(2026, 3, 5), 2),
    ]


def test_number_ones_leaves_out_players_who_stopped() -> None:
    rows = [
        _match(i, date(2025, 1, 10), 1, 2, p1_post_rating=1900.0) for i in range(1, 6)
    ]
    rows += [
        _match(i, date(2026, 2, 5), 3, 4, p1_post_rating=1600.0) for i in range(6, 11)
    ]
    spells = number_ones(pl.DataFrame(rows), since=date(2025, 12, 31))
    assert spells["player_sk"].to_list() == [1, 3]


def test_highest_ratings_skips_a_rough_rating() -> None:
    day = date(2026, 1, 10)
    ratings = pl.DataFrame(
        [
            _match(1, day, 1, 2, p1_post_rating=2100.0, p1_post_rd=140.0),
            _match(2, day, 3, 1, p2_post_rating=2000.0),
        ]
    )
    assert highest_ratings(ratings).rows() == [("men", 1, 2000.0, day)]


def test_winning_streaks_counts_both_sides_and_names_who_ended_it() -> None:
    day = date(2026, 1, 10)
    ratings = pl.DataFrame(
        [
            _match(1, day, 1, 2),
            _match(2, day, 2, 1, p1_actual_score=0.0),
            _match(3, day, 3, 1),  # Player 3 ends the 2 wins of player 1.
            _match(4, day, 1, 4),
            _match(5, day, 1, 4, p1_actual_score=0.5),  # A draw ends one too.
            _match(6, day, 1, 4),
        ]
    )
    streaks = winning_streaks(ratings)
    assert streaks.select("player_sk", "wins", "ended_by_sk").rows() == [
        (1, 2, 3),
        (3, 1, None),
    ]


def test_streak_matches_gives_every_win_and_the_match_that_ended_it() -> None:
    day = date(2026, 1, 10)
    ratings = pl.DataFrame(
        [
            _match(1, day, 1, 4, p1_actual_score=0.0),  # Before the streak.
            _match(2, day, 1, 2, p1_expected_win_prob=0.6),
            _match(3, day, 5, 6),  # Two others in between.
            _match(4, day, 2, 1, p1_actual_score=0.0, p1_expected_win_prob=0.7),
            _match(5, day, 3, 1),
            _match(6, day, 1, 4),  # After it.
        ]
    )
    matches = pl.DataFrame(
        {
            "match_sk": [1, 2, 3, 4, 5, 6],
            "games_won_p1": [0, 3, 3, 1, 3, 3],
            "games_won_p2": [3, 2, 0, 3, 0, 1],
        }
    )
    streaks = winning_streaks(ratings)
    played = streak_matches(ratings, matches, streaks)
    assert played.filter(pl.col("player_sk") == 1).select(
        "opponent_sk", "score", pl.col("chance").round(3), "own_sets", "other_sets"
    ).rows() == [
        (2, 1.0, 0.6, 3, 2),
        (2, 1.0, 0.3, 3, 1),
        (3, 0.0, 0.5, 0, 3),
    ]
    # As many wins as the streak says, for everyone.
    wins = played.filter(pl.col("score") == 1).group_by("player_sk").len("wins")
    assert dict(wins.rows()) == dict(streaks.select("player_sk", "wins").rows())


@pytest.fixture
def title() -> dict[str, Any]:
    """Player 1 wins a Grand Smash: a semi-final as player 1, the final as player 2."""
    day = date(2026, 1, 10)
    return {
        "matches": pl.DataFrame(
            {
                "match_sk": [1, 2],
                "event_sk": [1, 1],
                "gender_category": ["men", "men"],
                "round_stage": ["knockout", "knockout"],
                "round_code": ["SF", "F"],
                "round_order": [6, 7],
                "is_team_rubber": [False, False],
                "p1_player_sk": [1, 3],
                "p2_player_sk": [2, 1],
                "winner_player_sk": [1, 1],
                "loser_player_sk": [2, 3],
                "games_won_p1": [4, 2],
                "games_won_p2": [1, 4],
            }
        ),
        "ratings": pl.DataFrame(
            [
                _match(1, day, 1, 2, p1_expected_win_prob=0.4),
                _match(2, day, 3, 1, p1_expected_win_prob=0.8, p1_actual_score=0.0),
            ]
        ),
        "players": pl.DataFrame(
            {
                "player_sk": [1, 2, 3],
                "player_name": ["A", "B", "C"],
                "organization_code": ["CHN"] * 3,
                "country_code": ["CHN"] * 3,
            }
        ),
        "events": pl.DataFrame(
            {
                "event_sk": [1],
                "event_name": ["Singapore Smash"],
                "event_type": ["WTT Grand Smash"],
                "event_year": [2026],
                "start_date": [day],
            }
        ),
    }


def test_unlikely_titles_gives_every_win_from_the_winners_side(
    title: dict[str, Any],
) -> None:
    wins = unlikely_titles(**title)
    assert wins.select(
        "winner_player_sk",
        "loser_player_sk",
        "round_code",
        pl.col("chance").round(3),
        "sets_won",
        "sets_lost",
    ).rows() == [(1, 2, "SF", 0.4, 4, 1), (1, 3, "F", 0.2, 4, 2)]
    # The chances of the matches times each other.
    assert wins["title_chance"].to_list() == pytest.approx([0.08, 0.08])


def test_unlikely_titles_needs_sure_ratings_and_a_big_event(
    title: dict[str, Any],
) -> None:
    unsure = title["ratings"].with_columns(p2_pre_rd=pl.Series([60.0, 150.0]))
    assert unlikely_titles(**(title | {"ratings": unsure})).is_empty()
    unrated = title["ratings"].head(1)
    assert unlikely_titles(**(title | {"ratings": unrated})).is_empty()
    small = title["events"].with_columns(event_type=pl.lit("WTT Feeder"))
    assert unlikely_titles(**(title | {"events": small})).is_empty()
