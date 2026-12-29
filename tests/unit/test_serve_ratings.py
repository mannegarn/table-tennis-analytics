"""How strong a player is when serving and receiving (app/lib/serve_ratings.py)."""

from __future__ import annotations

from typing import Any

import polars as pl
import pytest
from app.lib.other_ranks import usual_board
from app.lib.serve_points import ServeKind
from app.lib.serve_ratings import (
    SPREAD,
    replay_serves,
    serve_advantage,
    serve_ratings,
    serves_with_ratings,
)

from tt_stats.core.config import project_root

ANNA, BEA = 1, 2
NO_ADVANTAGE = {"women": 0.0}


def _serves(
    won: int, lost: int, *, server: int = ANNA, receiver: int = BEA, **ratings: float
) -> dict[str, Any]:
    return {
        "gender_category": "women",
        "server_sk": server,
        "receiver_sk": receiver,
        "serve_won": won,
        "serve_lost": lost,
        "server_rating": 1500.0,
        "server_rd": 40.0,
        "receiver_rating": 1500.0,
        "receiver_rd": 40.0,
        **ratings,
    }


def test_a_good_serve_lifts_the_server_and_lowers_the_receiver() -> None:
    found = replay_serves([_serves(30, 10)], NO_ADVANTAGE)
    assert set(found) == {("women", "serve", ANNA), ("women", "receive", BEA)}
    serving = found["women", "serve", ANNA]
    receiving = found["women", "receive", BEA]
    assert serving.points == pytest.approx(-receiving.points)
    assert 0.0 < serving.points < SPREAD
    assert serving.unsure < SPREAD


def test_the_advantage_of_serving_is_not_a_better_serve() -> None:
    rows = pl.DataFrame([_serves(22, 18), _serves(22, 18, server=BEA, receiver=ANNA)])
    advantage = serve_advantage(rows)
    assert advantage["women"] > 0.0
    # Both win what servers win on average, so nobody is better than the rating says.
    # The ± of the ratings pulls the expected share a little towards a half.
    changes = replay_serves(rows.iter_rows(named=True), advantage)
    assert all(abs(change.points) < 0.1 for change in changes.values())


def test_the_same_points_say_more_against_a_stronger_receiver() -> None:
    weak, strong = (
        replay_serves([_serves(22, 18, receiver_rating=rating)], NO_ADVANTAGE)
        for rating in (1400.0, 1600.0)
    )
    key: tuple[str, ServeKind, int] = ("women", "serve", ANNA)
    assert weak[key].points < strong[key].points


def test_on_the_real_data_the_change_is_the_gap_to_the_list_by_points() -> None:
    data = project_root() / "app" / "data"
    serves, players, ratings, totals = (
        pl.read_parquet(data / f"{name}.parquet")
        for name in (
            "fct_match_serve_points",
            "dim_players",
            "fct_glicko_point_ratings",
            "player_serve_receive_stats",
        )
    )
    # Every serve finds the ratings of its match, and the two files count the same.
    rows = serves_with_ratings(serves, ratings)
    assert rows.height == serves.height
    assert rows["serve_won"].cast(pl.Int64).sum() == totals["Serve Won"].sum()
    assert rows["serve_lost"].cast(pl.Int64).sum() == totals["Receive Won"].sum()

    found = serve_ratings(serves, players, ratings)
    assert set(found["kind"]) == {"serve", "receive"}
    assert max(found["change_rd"].to_list()) <= SPREAD
    for gender in ("men", "women"):
        by_points = {
            sk: round(rating)
            for sk, rating in usual_board(ratings, players, gender=gender)
            .select("player_sk", "rating")
            .iter_rows()
        }
        of_gender = found.filter(pl.col("gender_category") == gender)
        assert not of_gender.is_empty()
        for sk, rating, change in of_gender.select(
            "player_sk", "rating", "change"
        ).iter_rows():
            assert rating - change == by_points[sk]
