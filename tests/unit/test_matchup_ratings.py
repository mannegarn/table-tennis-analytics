"""How strong a player is against one kind of opponent (app/lib/matchup_ratings.py)."""

from __future__ import annotations

from typing import Any

import polars as pl
from app.lib.matchup_ratings import SPREADS, matchup_ratings, replay_changes
from app.lib.other_ranks import usual_board
from app.lib.win_rates_against import OPPONENT_GROUP_SPECS, OpponentGroup

from tt_stats.core.config import project_root

EVEN: dict[str, float] = {
    "rating": 1800.0,
    "rd": 60.0,
    "opponent_rating": 1800.0,
    "opponent_rd": 60.0,
}


def _row(kind: OpponentGroup, *, won: bool, player_sk: int = 1) -> dict[str, Any]:
    return {
        "gender_category": "women",
        "kind": kind,
        "player_sk": player_sk,
        **EVEN,
        "won": won,
    }


def test_few_matches_say_little_and_kinds_are_kept_apart() -> None:
    once = replay_changes([_row("choppers", won=True)])
    often = replay_changes([_row("choppers", won=True)] * 10)
    key: tuple[str, OpponentGroup, int] = ("women", "choppers", 1)
    assert 0.0 < once[key].points < often[key].points
    assert set(once) == {key}
    # Left-handers differ less, so the same results move that change less.
    lefts = replay_changes([_row("left_handers", won=True)] * 10)
    assert lefts["women", "left_handers", 1].points < often[key].points


def test_every_kind_of_the_page_has_a_spread() -> None:
    assert set(SPREADS) == {spec.key for spec in OPPONENT_GROUP_SPECS}


def test_on_the_real_data_the_change_is_the_gap_to_the_ratings_page() -> None:
    data = project_root() / "app" / "data"
    matches, players, ratings = (
        pl.read_parquet(data / f"{name}.parquet")
        for name in (
            "fct_senior_singles_matches",
            "dim_players",
            "fct_glicko_match_ratings",
        )
    )
    found = matchup_ratings(matches, players, ratings)
    assert (
        found.select("gender_category", "kind", "player_sk").is_duplicated().sum() == 0
    )
    for gender in ("men", "women"):
        normal = {
            sk: round(rating)
            for sk, rating in usual_board(ratings, players, gender=gender)
            .select("player_sk", "rating")
            .iter_rows()
        }
        rows = found.filter(pl.col("gender_category") == gender)
        assert set(rows["kind"]) == set(SPREADS)
        for sk, rating, change in rows.select(
            "player_sk", "rating", "change"
        ).iter_rows():
            assert rating - change == normal[sk]
    # The number after the ± can only shrink with matches.
    for kind, spread in SPREADS.items():
        unsure = found.filter(pl.col("kind") == kind)["change_rd"].to_list()
        assert max(unsure) <= spread
