"""Unit tests for the matches of "Guess the winner" (app/lib/guess.py)."""

from __future__ import annotations

from datetime import date

import polars as pl
from app.lib.guess import guess_matches

EVENTS = pl.DataFrame({"event_sk": [1, 2], "event_type": ["WTT Finals", "WTT Feeder"]})


def _tables(
    rows: list[tuple[int, str, int, int, int, float, float]],
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Rows of (event, round, p1, p2, winner, chance of p1, highest RD)."""
    matches = pl.DataFrame(
        {
            "match_sk": range(1, len(rows) + 1),
            "event_sk": [r[0] for r in rows],
            "gender_category": "men",
            "round_code": [r[1] for r in rows],
            "is_team_rubber": False,
            "p1_player_sk": [r[2] for r in rows],
            "p2_player_sk": [r[3] for r in rows],
            "winner_player_sk": [r[4] for r in rows],
            "games_won_p1": [4 if r[4] == r[2] else 1 for r in rows],
            "games_won_p2": [4 if r[4] == r[3] else 1 for r in rows],
        }
    )
    ratings = matches.select("match_sk", "p1_player_sk").with_columns(
        rating_date=pl.lit(date(2026, 1, 10)),
        rating_seq=pl.col("match_sk"),
        p1_actual_score=pl.Series([1.0 if r[4] == r[2] else 0.0 for r in rows]),
        p1_expected_win_prob=pl.Series([r[5] for r in rows]),
        p1_pre_rd=pl.Series([r[6] for r in rows]),
        p2_pre_rd=pl.lit(60.0),
    )
    return matches, ratings


def test_player_a_has_the_lower_id_and_their_own_chance() -> None:
    matches, ratings = _tables(
        [(1, "F", 1, 2, 1, 0.6, 60.0), (1, "SF", 4, 3, 4, 0.3, 60.0)]
    )
    found = guess_matches(matches, ratings, EVENTS)
    assert found.select(
        "a_sk", "b_sk", pl.col("chance_a").round(2), "winner", "sets_won", "sets_lost"
    ).rows() == [(1, 2, 0.6, "a", 4, 1), (3, 4, 0.7, "b", 4, 1)]


def test_the_chance_holds_when_the_ratings_list_the_players_the_other_way() -> None:
    matches, ratings = _tables([(1, "F", 1, 2, 1, 0.6, 60.0)])
    turned = ratings.with_columns(
        p1_player_sk=pl.lit(2),
        p1_actual_score=pl.lit(0.0),
        p1_expected_win_prob=pl.lit(0.4),
    )
    assert guess_matches(matches, turned, EVENTS)["chance_a"].round(2).to_list() == [
        0.6
    ]


def test_leaves_out_small_events_early_rounds_clear_favourites_and_rough_ratings() -> (
    None
):
    matches, ratings = _tables(
        [
            (2, "F", 1, 2, 1, 0.6, 60.0),
            (1, "QF", 1, 2, 1, 0.6, 60.0),
            (1, "F", 1, 2, 1, 0.9, 60.0),
            (1, "F", 1, 2, 1, 0.503, 60.0),
            (1, "F", 1, 2, 1, 0.6, 140.0),
        ]
    )
    assert guess_matches(matches, ratings, EVENTS).is_empty()
