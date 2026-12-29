"""Who is strongest by category, by sets and by points (app/lib/strongest.py)."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from app.lib.glicko import glicko2_win_probability
from app.lib.strongest import rated_categories, strongest_by_unit

TODAY = date(2026, 12, 1)
ANNA, BEA, CARA = 1, 2, 3


def _players() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "player_sk": [ANNA, BEA, CARA],
            "player_name": ["Anna", "Bea", "Cara"],
            "organization_code": ["GER", "JPN", "SWE"],
            "country_code": ["GER", "JPN", "SWE"],
            "style": [None] * 3,
            "grip": [None] * 3,
            "hand": [None] * 3,
            "age": [20, 21, 22],
            "head_shot": [None] * 3,
            "gender": ["F"] * 3,
        },
        schema_overrides=dict.fromkeys(
            ("style", "grip", "hand", "head_shot"), pl.String
        ),
    )


def _ratings(pairs: list[tuple[int, int]], **extra: list[int]) -> pl.DataFrame:
    """One match per pair, each won by the first. Anna ends highest, then Bea."""
    level = {ANNA: 1800.0, BEA: 1700.0, CARA: 1600.0}
    n = len(pairs)
    sides = {
        f"p{i}_{when}_{what}": [
            level[p[i - 1]] if what == "rating" else value for p in pairs
        ]
        for i in (1, 2)
        for when in ("pre", "post")
        for what, value in (("rating", 0.0), ("rd", 60.0), ("vol", 0.06))
    }
    return pl.DataFrame(
        {
            "match_sk": list(range(n)),
            "event_sk": [1] * n,
            "gender_category": ["women"] * n,
            "rating_date": [TODAY] * n,
            "rating_seq": list(range(1, n + 1)),
            "p1_player_sk": [p[0] for p in pairs],
            "p2_player_sk": [p[1] for p in pairs],
            **sides,
            "p1_expected_win_prob": [0.5] * n,
            "p1_actual_score": [1.0] * n,
            **extra,
        }
    )


# Everyone meets both others five times: enough for the list of the Ratings page.
PAIRS = [(ANNA, BEA), (BEA, CARA), (ANNA, CARA)] * 5


def _category(
    rows: list[tuple[str, int, float, float, date]],
) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "category": kind,
                "gender_category": "women",
                "player_sk": sk,
                "rating": rating,
                "rd": rd,
                "vol": 0.06,
                "last_match_date": last,
            }
            for kind, sk, rating, rd, last in rows
        ]
    )


def _listed(rows: list[tuple[str, int]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "gender_category": ["women"] * len(rows),
            "kind": [kind for kind, _ in rows],
            "player_sk": [sk for _, sk in rows],
        }
    )


def test_a_server_meets_the_average_receiver_of_the_top_100() -> None:
    category = _category(
        [
            ("serve", ANNA, 1650.0, 60.0, TODAY),
            ("receive", BEA, 1560.0, 60.0, TODAY),
            ("receive", CARA, 1540.0, 80.0, TODAY),
        ]
    )
    listed = _listed([("serve", ANNA), ("receive", BEA), ("receive", CARA)])
    found = rated_categories(listed, category, _ratings(PAIRS), _players())
    row = found.filter(pl.col("kind") == "serve").row(0, named=True)
    expected = 100.0 * glicko2_win_probability(1650.0, 60.0, 1550.0, 70.0)
    assert row["against_top"] == pytest.approx(expected, abs=0.05)
    # Better servers than receivers, so receiving wins fewer than half of the points.
    receiving = found.filter(pl.col("kind") == "receive")["against_top"].to_list()
    assert all(rate < 50.0 for rate in receiving)


def test_only_players_with_a_win_rate_are_rated_and_time_makes_it_less_sure() -> None:
    category = _category(
        [
            ("finals", ANNA, 1900.0, 100.0, date(2024, 12, 1)),
            ("finals", BEA, 1850.0, 100.0, TODAY),
            ("finals", CARA, 2000.0, 300.0, TODAY),  # Too few finals for the list.
        ]
    )
    found = rated_categories(
        _listed([("finals", ANNA), ("finals", BEA)]),
        category,
        _ratings(PAIRS),
        _players(),
    )
    rd = dict(found.select("player_sk", "rd").iter_rows())
    assert set(rd) == {ANNA, BEA}
    assert rd[BEA] == pytest.approx(100.0)
    assert rd[ANNA] > 100.0
    assert found["against_top"].is_null().all()


def test_by_sets_the_best_rating_is_first_with_the_sets_of_every_match() -> None:
    n = len(PAIRS)
    ratings = _ratings(PAIRS, games_won_p1=[3] * n, games_won_p2=[1] * n)
    found = strongest_by_unit(ratings, _players(), unit="sets", gender="women")
    assert found["player_sk"].to_list() == [ANNA, BEA, CARA]
    assert found.select("won", "played").rows() == [(30, 40), (20, 40), (10, 40)]
