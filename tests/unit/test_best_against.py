"""The lists of the web page "Best against" (app/lib/best_against.py)."""

from __future__ import annotations

import importlib
import sys
from datetime import date
from types import ModuleType
from typing import Any

import polars as pl
import pytest
from app.lib import best_against
from app.lib.best_against import LISTED_GROUPS, match_kinds, qualified_players
from app.lib.matchup_ratings import PERFORMANCE_KINDS
from app.lib.other_ranks import usual_board
from app.lib.serve_points import SERVE_KINDS, serve_points
from app.lib.serve_receive import enrich_serve_receive_stats
from app.lib.win_rates_against import (
    build_win_rates_against_table,
    filter_win_rates_against_rows,
)

from tt_stats.core.config import project_root

RIGHT, LEFT, CHINESE, RETIRED = 1, 2, 3, 4
# Not on the Streamlit page (test_matchup_ratings.py).
RATING_FIELDS = {"rating", "rd"}


def _export_module() -> ModuleType:
    app_dir = project_root() / "app"
    if str(app_dir) not in sys.path:
        sys.path.insert(0, str(app_dir))
    return importlib.import_module("export_web_data")


def _players() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "player_sk": [RIGHT, LEFT, CHINESE, RETIRED],
            "player_name": ["Rita RIGHT", "Lea LEFT", "CHEN Wei", "Olga OLD"],
            "organization_code": ["GER", "FRA", "CHN", "SWE"],
            "hand": ["Right", "Left", "Left", "Right"],
            "grip": ["Shakehand"] * 4,
            "style": ["Attacker"] * 4,
        }
    )


def _tables(
    results: list[tuple[int, int, date]],
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Matches, games and ratings of women's matches, as (winner, loser, day)."""
    matches: list[dict[str, Any]] = [
        {
            "match_sk": number,
            "gender_category": "women",
            "p1_player_sk": winner,
            "p2_player_sk": loser,
            "winner_side": 1,
            "games_won_p1": 3,
            "games_won_p2": 2,
            "round_code": "F",
            "is_team_rubber": False,
            "is_rating_eligible": True,
            "has_result": True,
            "is_default_result": False,
            "result_type": "played",
            "best_of": 5,
        }
        for number, (winner, loser, _) in enumerate(results)
    ]
    games = pl.DataFrame(
        {
            "match_sk": [match["match_sk"] for match in matches],
            "p1_points": [12] * len(matches),
            "p2_points": [10] * len(matches),
            "winner_side": [1] * len(matches),
            "is_valid_game_score": [True] * len(matches),
        }
    )
    ratings = pl.DataFrame(
        {
            "match_sk": [match["match_sk"] for match in matches],
            "gender_category": ["women"] * len(matches),
            "rating_date": [day for _, _, day in results],
            "p1_player_sk": [winner for winner, _, _ in results],
            "p2_player_sk": [loser for _, loser, _ in results],
            "p1_expected_win_prob": [0.75] * len(matches),
        }
    )
    return pl.DataFrame(matches), games, ratings


def _listed(rows: pl.DataFrame, kind: str) -> list[int]:
    return rows.filter(pl.col("kind") == kind)["player_sk"].to_list()


def test_lists_need_enough_matches_and_one_in_the_last_year(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(best_against.MINIMUMS, "left_handers", 2)
    now, before = date(2026, 6, 1), date(2024, 6, 1)
    matches, games, ratings = _tables(
        [
            (RIGHT, LEFT, now),
            (RIGHT, LEFT, now),
            (LEFT, RIGHT, now),
            (LEFT, CHINESE, now),
            (RETIRED, LEFT, before),
            (RETIRED, LEFT, before),
        ]
    )
    rows = qualified_players(matches, games, _players(), ratings)
    # LEFT played one left-hander, and RETIRED has not played for two years.
    assert _listed(rows, "left_handers") == [RIGHT]
    row = rows.filter(pl.col("kind") == "left_handers").row(0, named=True)
    assert (row["vs_matches"], row["vs_wins"], row["vs_win_pct"]) == (3, 2, 66.7)


def test_a_player_of_the_same_group_is_marked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(best_against.MINIMUMS, "chinese", 1)
    day = date(2026, 6, 1)
    players = _players().with_columns(
        pl.when(pl.col("player_sk") == RIGHT)
        .then(pl.lit("CHN"))
        .otherwise("organization_code")
        .alias("organization_code")
    )
    matches, games, ratings = _tables([(RIGHT, CHINESE, day), (LEFT, CHINESE, day)])
    rows = qualified_players(matches, games, players, ratings)
    marks = rows.filter(pl.col("kind") == "chinese").select(
        "player_sk", "is_same_group"
    )
    assert dict(marks.iter_rows()) == {RIGHT: True, CHINESE: True, LEFT: False}


def test_each_match_says_which_lists_it_counts_for() -> None:
    day = date(2026, 6, 1)
    matches, games, _ = _tables([(RIGHT, LEFT, day), (RIGHT, CHINESE, day)])
    # The second one went to three sets of five, with two of them at deuce.
    matches = matches.with_columns(
        games_won_p2=pl.when(pl.col("match_sk") == 1).then(0).otherwise(2),
        round_code=pl.when(pl.col("match_sk") == 1).then(pl.lit("SF")).otherwise(None),
    )
    games = pl.concat([games, games.filter(pl.col("match_sk") == 1)]).with_columns(
        winner_side=pl.Series([1, 1, 2])
    )
    found = {
        (row["match_sk"], row["player_sk"]): (
            row["kinds"],
            row["deuce_won"],
            row["deuce_played"],
        )
        for row in match_kinds(matches, games, _players()).iter_rows(named=True)
    }
    assert found == {
        (0, RIGHT): (["left_handers", "deciders"], 1, 1),
        (0, LEFT): (["deciders"], 0, 1),
        (1, RIGHT): (["left_handers", "chinese"], 1, 2),
        (1, CHINESE): (None, 1, 2),
    }


def test_finals_are_compared_with_the_expected_win_rate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(best_against.MINIMUMS, "finals", 2)
    day = date(2026, 6, 1)
    matches, games, ratings = _tables([(RIGHT, LEFT, day), (LEFT, RIGHT, day)])
    rows = qualified_players(matches, games, _players(), ratings)
    right = rows.filter(
        (pl.col("kind") == "finals") & (pl.col("player_sk") == RIGHT)
    ).row(0, named=True)
    # The winner had a chance of 75% each time, so RIGHT had 75% and 25%.
    assert (right["vs_win_pct"], right["baseline_win_pct"]) == (50.0, 50.0)


@pytest.fixture(scope="module")
def snapshot() -> dict[str, pl.DataFrame]:
    data = project_root() / "app" / "data"
    names = {
        "ratings": "fct_glicko_match_ratings",
        "players": "dim_players",
        "matches": "fct_senior_singles_matches",
        "games": "fct_senior_singles_games",
    }
    return {
        key: pl.read_parquet(data / f"{name}.parquet") for key, name in names.items()
    }


@pytest.fixture(scope="module")
def serves() -> pl.DataFrame:
    data = project_root() / "app" / "data"
    return pl.read_parquet(data / "player_serve_receive_stats.parquet")


@pytest.fixture(scope="module")
def best(snapshot: dict[str, pl.DataFrame], serves: pl.DataFrame) -> dict[str, Any]:
    """The contents of best.json."""
    module = _export_module()
    data = project_root() / "app" / "data"
    payload: dict[str, Any] = module.build_best(
        **snapshot,
        serves=serve_points(serves),
        match_serves=pl.read_parquet(data / "fct_match_serve_points.parquet"),
        category_ratings=None,  # The page must also work before that file is made.
        unit_ratings={
            "sets": pl.read_parquet(data / "fct_glicko_set_ratings.parquet"),
            "points": pl.read_parquet(data / "fct_glicko_point_ratings.parquet"),
        },
        listed=[],
    )
    return payload


def test_the_lists_by_sets_and_points_have_the_places_of_the_player_page(
    snapshot: dict[str, pl.DataFrame], best: dict[str, Any]
) -> None:
    data = project_root() / "app" / "data"
    for unit, name in (("sets", "set"), ("points", "point")):
        ratings = pl.read_parquet(data / f"fct_glicko_{name}_ratings.parquet")
        for gender in ("men", "women"):
            board = usual_board(ratings, snapshot["players"], gender=gender)
            rows = best["units"][unit][gender]
            listed = [int(row["player"]) for row in rows]
            assert listed == board["player_sk"].head(100).to_list()
            assert all(0 < row["won"] <= row["played"] for row in rows)


def test_the_web_lists_show_the_same_numbers_as_streamlit(
    snapshot: dict[str, pl.DataFrame], best: dict[str, Any]
) -> None:
    """Same win rates, and in the same order, as the table on the Streamlit page."""
    for group in LISTED_GROUPS:
        listed = best["lists"][group]
        for gender in ("men", "women"):
            table = filter_win_rates_against_rows(
                build_win_rates_against_table(
                    snapshot["matches"],
                    snapshot["players"],
                    gender=gender,
                    opponent_group=group,
                ),
                min_matches=listed["minimum"],
            )
            rows = [
                {name: row[name] for name in row if name not in RATING_FIELDS}
                for row in listed[gender]
            ]
            shown = table.filter(
                pl.col("player_sk").is_in([int(row["player"]) for row in rows])
            )
            assert rows == [
                {
                    "player": str(row["player_sk"]),
                    "played": row["vs_matches"],
                    "won": row["vs_wins"],
                    "rate": row["vs_win_pct"],
                    "other_played": row["baseline_matches"],
                    "other_rate": row["baseline_win_pct"],
                    **({"own_group": True} if row["is_same_group"] else {}),
                }
                for row in shown.iter_rows(named=True)
            ]


def test_everyone_on_these_lists_has_a_rating(best: dict[str, Any]) -> None:
    # Also without the file with the ratings per category, as here.
    fields: dict[str, set[str]] = dict.fromkeys(PERFORMANCE_KINDS, RATING_FIELDS)
    # Serving and receiving: the points-rating plus a change.
    fields |= {kind: {"rating", "change", "change_rd"} for kind in SERVE_KINDS}
    for kind, expected in fields.items():
        for gender in ("men", "women"):
            rows = best["lists"][kind][gender]
            assert rows
            assert all(row.keys() >= expected for row in rows)


def test_serve_lists_require_point_rating_activity_not_only_match_activity() -> None:
    """A player active only via Tier B matches stays off serve and receive lists."""
    module = _export_module()
    now, old = date(2026, 12, 21), date(2025, 11, 9)
    players = _players().with_columns(
        country_code=pl.Series(["GER", "FRA", "CHN", "SWE"]),
        country_name=pl.Series(["Germany", "France", "China", "Sweden"]),
        continent=pl.Series(["Europe", "Europe", "Asia", "Europe"]),
        age=pl.Series([25, 24, 23, 30], dtype=pl.Int64),
        gender=pl.Series(["F", "F", "F", "F"]),
        head_shot=pl.Series([None, None, None, None], dtype=pl.String),
    )
    matches, games, base_ratings = _tables(
        [
            (RIGHT, LEFT, old),
            (RIGHT, LEFT, old),
            (RIGHT, LEFT, old),
            (RIGHT, LEFT, old),
            (RIGHT, LEFT, old),
            (RIGHT, LEFT, now),
            (LEFT, CHINESE, now),
            (LEFT, CHINESE, now),
            (LEFT, CHINESE, now),
            (LEFT, CHINESE, now),
            (LEFT, CHINESE, now),
        ]
    )
    match_ratings = base_ratings.with_columns(
        event_sk=pl.lit(1, dtype=pl.Int64),
        rating_seq=pl.arange(1, base_ratings.height + 1, dtype=pl.Int64),
        p1_pre_rating=pl.lit(1500.0),
        p1_pre_rd=pl.lit(50.0),
        p1_pre_vol=pl.lit(0.06),
        p1_post_rating=pl.lit(1505.0),
        p1_post_rd=pl.lit(48.0),
        p1_post_vol=pl.lit(0.06),
        p2_pre_rating=pl.lit(1500.0),
        p2_pre_rd=pl.lit(50.0),
        p2_pre_vol=pl.lit(0.06),
        p2_post_rating=pl.lit(1495.0),
        p2_post_rd=pl.lit(48.0),
        p2_post_vol=pl.lit(0.06),
        p1_actual_score=pl.lit(1.0),
        games_won_p1=pl.lit(3, dtype=pl.Int64),
        games_won_p2=pl.lit(2, dtype=pl.Int64),
        points_won_p1=pl.lit(55, dtype=pl.Int64),
        points_won_p2=pl.lit(50, dtype=pl.Int64),
    )
    # RIGHT played a Tier B match on `now` (match_sk=5) so has no recent point rating.
    point_ratings = match_ratings.filter(pl.col("match_sk") != 5)
    serves = pl.DataFrame(
        {
            "gender_category": ["women", "women"],
            "player_sk": [RIGHT, LEFT],
            "matches": [35, 35],
            "serve_won": [600, 620],
            "serve_played": [1100, 1100],
            "receive_won": [500, 520],
            "receive_played": [1100, 1100],
        }
    )
    match_serves = pl.DataFrame(
        {
            "match_sk": [0, 0, 6, 6],
            "server_sk": [RIGHT, LEFT, LEFT, CHINESE],
            "serve_won": [25, 22, 26, 20],
            "serve_lost": [20, 23, 19, 25],
        }
    )
    payload = module.build_best(
        ratings=match_ratings,
        players=players,
        matches=matches,
        games=games,
        serves=serves,
        match_serves=match_serves,
        category_ratings=None,
        unit_ratings={"sets": match_ratings, "points": point_ratings},
        listed=[],
    )
    for kind in SERVE_KINDS:
        women_rows = payload["lists"][kind]["women"]
        listed_ids = [row["player"] for row in women_rows]
        assert str(LEFT) in listed_ids
        assert str(RIGHT) not in listed_ids
        assert all(
            row.keys() >= {"rating", "change", "change_rd"} for row in women_rows
        )


def test_penholders_are_no_list_and_no_kind_of_match(
    snapshot: dict[str, pl.DataFrame], best: dict[str, Any]
) -> None:
    assert "penholders" not in best["lists"]
    tables = {key: snapshot[key] for key in ("matches", "games", "players")}
    kinds = match_kinds(**tables)["kinds"].explode().drop_nulls().unique()
    assert "penholders" not in kinds.to_list()


def test_the_lists_of_points_show_the_same_numbers_as_streamlit(
    serves: pl.DataFrame, best: dict[str, Any]
) -> None:
    """Same points as the page Service Win Rate, which rounds to two decimals."""
    table = {
        str(row["player_sk"]): row
        for row in enrich_serve_receive_stats(serves).iter_rows(named=True)
    }
    for kind, name in (("serve", "Serve"), ("receive", "Receive")):
        for gender in ("men", "women"):
            rows = best["lists"][kind][gender]
            assert [row["rate"] for row in rows] == sorted(
                (row["rate"] for row in rows), reverse=True
            )
            for row in rows:
                same = table[row["player"]]
                assert same["Gender"] == gender.capitalize()
                assert row["played"] == same[f"{name} Points"]
                assert row["won"] == same[f"{name} Won"]
                assert row["rate"] == pytest.approx(same[f"{name} Win %"], abs=0.06)


def test_the_matches_of_a_player_add_up_to_their_place_on_the_list(
    snapshot: dict[str, pl.DataFrame], best: dict[str, Any]
) -> None:
    """The pop-up shows the matches of the histories under the numbers of the list."""
    tables = {key: snapshot[key] for key in ("matches", "games", "players")}
    rows = match_kinds(**tables).join(
        snapshot["matches"].select("match_sk", "p1_player_sk", "winner_side"),
        on="match_sk",
    )
    side = (
        pl.when(pl.col("player_sk") == pl.col("p1_player_sk"))
        .then(pl.lit(1))
        .otherwise(pl.lit(2))
    )
    counts = (
        rows.explode("kinds")
        .group_by("player_sk", "kinds")
        .agg(pl.len(), (pl.col("winner_side") == side).sum().alias("won"))
    )
    found = {(sk, kind): (n, won) for sk, kind, n, won in counts.iter_rows()}
    deuce = rows.group_by("player_sk").agg(
        pl.col("deuce_played").sum(), pl.col("deuce_won").sum()
    )
    found |= {(sk, "deuce"): (n, won) for sk, n, won in deuce.iter_rows()}
    for kind in best_against.MINIMUMS:  # The lists of points have no matches.
        listed = best["lists"][kind]
        for row in [*listed["men"], *listed["women"]]:
            key = (int(row["player"]), kind)
            assert found[key] == (row["played"], row["won"]), key


def test_no_list_is_nearly_empty_in_the_snapshot(best: dict[str, Any]) -> None:
    """If this fails after a data refresh, look at the minimums again.

    Not ten: that is all there are for the men's finals, so one player who stops
    would fail this and keep the site from being published.
    """
    for kind, listed in best["lists"].items():
        for gender in ("men", "women"):
            assert len(listed[gender]) >= 5, kind
