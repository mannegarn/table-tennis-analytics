"""How well a player did in one kind of match (app/lib/matchup_ratings.py)."""

from __future__ import annotations

import polars as pl
import pytest
from app.lib.best_against import qualified_players
from app.lib.matchup_ratings import (
    PERFORMANCE_KINDS,
    Opponent,
    matchup_ratings,
    performance,
)

from tt_stats.core.config import project_root

EVEN = Opponent(1800.0, 60.0)


def test_half_the_matches_won_is_the_level_of_the_opponents() -> None:
    rating, _ = performance([EVEN] * 10, 5)
    assert rating == pytest.approx(1800.0, abs=0.01)


def test_the_same_wins_against_stronger_opponents_give_a_higher_rating() -> None:
    weak, _ = performance([Opponent(1600.0, 60.0)] * 10, 7)
    strong, _ = performance([Opponent(2000.0, 60.0)] * 10, 7)
    assert strong == pytest.approx(weak + 400.0, abs=0.01)


def test_a_player_who_always_won_has_a_rating_and_more_wins_raise_it() -> None:
    few, unsure = performance([EVEN] * 8, 8)
    many, surer = performance([EVEN] * 28, 28)
    assert 1800.0 < few < many < 3000.0
    assert surer < unsure
    lost, _ = performance([EVEN] * 8, 0)
    assert lost == pytest.approx(3600.0 - few, abs=0.01)


def test_more_matches_make_the_uncertainty_smaller() -> None:
    _, few = performance([EVEN] * 10, 5)
    _, many = performance([EVEN] * 40, 20)
    assert many < few


def test_on_the_real_data_every_listed_player_has_a_rating() -> None:
    data = project_root() / "app" / "data"
    matches, games, players, ratings = (
        pl.read_parquet(data / f"{name}.parquet")
        for name in (
            "fct_senior_singles_matches",
            "fct_senior_singles_games",
            "dim_players",
            "fct_glicko_match_ratings",
        )
    )
    qualified = qualified_players(matches, games, players, ratings)
    found = matchup_ratings(qualified, matches, games, players, ratings)
    keys = ["gender_category", "kind", "player_sk"]
    listed = qualified.filter(pl.col("kind").is_in(PERFORMANCE_KINDS))
    assert set(found["kind"]) == {"left_handers", "choppers", "chinese", "finals"}
    assert found.height == listed.height == listed.join(found, on=keys).height
    assert found["rating"].is_between(1000.0, 3200.0).all()
    assert (found["rd"] > 0).all()
