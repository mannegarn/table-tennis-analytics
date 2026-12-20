"""Scores rows get "home v away" players from each league's staging rubbers table."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.review_ui.data import DiscoveredLeagueScoreConfig, _fetch_rubber_context

pytestmark = pytest.mark.integration

_SCHEMA = "review_ui_ctx_test"


def _cfg(model: str) -> DiscoveredLeagueScoreConfig:
    return DiscoveredLeagueScoreConfig(
        league="ctx",
        staging_rubbers_model=model,
        staging_schema=_SCHEMA,
        tie_id_column="tie_id",
        rubber_ordinal_column="rubber_index",
        unassigned_player_policy="allow",
        check_finished=False,
    )


@pytest.fixture
def _rubbers(db_connection: Connection[Any]) -> Iterator[None]:
    db_connection.execute(f"DROP SCHEMA IF EXISTS {_SCHEMA} CASCADE;")
    db_connection.execute(f"CREATE SCHEMA {_SCHEMA};")
    # Like TTBL: English names, doubles have a second player.
    db_connection.execute(
        """
        CREATE TABLE review_ui_ctx_test.named (
            rubber_id text, discipline text,
            home_player_1_name text, home_player_2_name text,
            away_player_1_name text, away_player_2_name text
        );
        INSERT INTO review_ui_ctx_test.named VALUES
            ('r1', 'Singles', 'Ann A', NULL, 'Bea B', NULL),
            ('r2', 'doubles', 'Ann A', 'Cat C', 'Bea B', ' '),
            ('r3', 'singles', NULL, NULL, NULL, NULL);
        """
    )
    # Like T.League: only Japanese names, and no discipline column.
    db_connection.execute(
        """
        CREATE TABLE review_ui_ctx_test.ja_only (
            rubber_id text, home_player_1_name_ja text, away_player_1_name_ja text
        );
        INSERT INTO review_ui_ctx_test.ja_only VALUES ('j1', 'ホーム', NULL);
        """
    )
    try:
        yield
    finally:
        db_connection.execute(f"DROP SCHEMA IF EXISTS {_SCHEMA} CASCADE;")


@pytest.mark.usefixtures("_rubbers")
def test_rubber_context_reads_names_each_league_has(
    db_connection: Connection[Any],
) -> None:
    named = _fetch_rubber_context(db_connection, _cfg("named"), ["r1", "r2", "r3"])
    assert named["r1"] == ("singles", "Ann A v Bea B")
    # Blank names are dropped, so a doubles side never shows "Bea B / ".
    assert named["r2"] == ("doubles", "Ann A / Cat C v Bea B")
    # No names at all: no players text, not "? v ?".
    assert named["r3"] == ("singles", "")

    ja = _fetch_rubber_context(db_connection, _cfg("ja_only"), ["j1"])
    assert ja["j1"] == ("", "ホーム v ?")

    assert _fetch_rubber_context(db_connection, _cfg("missing"), ["r1"]) == {}
    assert _fetch_rubber_context(db_connection, None, ["r1"]) == {}
