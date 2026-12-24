"""Scores rows get "home v away" players from each league's staging rubbers table."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.review_ui.data import (
    DiscoveredLeagueScoreConfig,
    DiscoveredWarningTest,
    ReviewMetadata,
    _fetch_rubber_context,
    fetch_pending_dashboard,
)

pytestmark = pytest.mark.integration

_SCHEMA = "review_ui_ctx_test"


def _cfg(
    model: str, *, exclude_cross_gender: bool = False
) -> DiscoveredLeagueScoreConfig:
    return DiscoveredLeagueScoreConfig(
        league="ctx",
        staging_rubbers_model=model,
        staging_schema=_SCHEMA,
        tie_id_column="tie_id",
        rubber_ordinal_column="rubber_index",
        unassigned_player_policy="allow",
        check_finished=False,
        exclude_cross_gender=exclude_cross_gender,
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
    # Like MLTT: includes is_cross_gender flag on singles rubbers.
    db_connection.execute(
        """
        CREATE TABLE review_ui_ctx_test.mltt_like (
            rubber_id text, discipline text, is_cross_gender boolean,
            home_player_1_name text, away_player_1_name text
        );
        INSERT INTO review_ui_ctx_test.mltt_like VALUES
            ('m1', 'singles', FALSE, 'Dan D', 'Eli E'),
            ('m2', 'singles', TRUE, 'Dan D', 'Fay F');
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
    assert named["r1"] == ("singles", "Ann A v Bea B", False)
    # Blank names are dropped, so a doubles side never shows "Bea B / ".
    assert named["r2"] == ("doubles", "Ann A / Cat C v Bea B", False)
    # No names at all: no players text, not "? v ?".
    assert named["r3"] == ("singles", "", False)

    ja = _fetch_rubber_context(db_connection, _cfg("ja_only"), ["j1"])
    assert ja["j1"] == ("", "ホーム v ?", False)

    mltt = _fetch_rubber_context(
        db_connection,
        _cfg("mltt_like", exclude_cross_gender=True),
        ["m1", "m2"],
    )
    assert mltt["m1"] == ("singles", "Dan D v Eli E", False)
    assert mltt["m2"] == ("singles", "Dan D v Fay F", True)

    assert _fetch_rubber_context(db_connection, _cfg("missing"), ["r1"]) == {}
    assert _fetch_rubber_context(db_connection, None, ["r1"]) == {}


@pytest.mark.usefixtures("_rubbers")
def test_fetch_pending_dashboard_blocks_override_on_cross_gender_mltt(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """exclude_cross_gender disables can_override only on cross-gender rubbers."""
    mltt_cfg = DiscoveredLeagueScoreConfig(
        league="mltt",
        staging_rubbers_model="mltt_like",
        staging_schema=_SCHEMA,
        tie_id_column="tie_id",
        rubber_ordinal_column="rubber_number",
        unassigned_player_policy="disallow_all",
        check_finished=True,
        exclude_cross_gender=True,
    )
    warn_test = DiscoveredWarningTest(
        node_name="warn_stg_mltt_doubles_score_anomalies",
        tab="scores",
        check_name="stg_mltt_doubles_score_anomalies",
        source_system="mltt",
        key_columns=("rubber_id",),
        description="MLTT cross-gender & doubles anomalies",
        sql_text=(
            "SELECT rubber_id, is_cross_gender "
            "FROM review_ui_ctx_test.mltt_like ORDER BY rubber_id"
        ),
    )
    meta = ReviewMetadata(
        manifest_available=True,
        warning_tests=(warn_test,),
        league_score_configs=(mltt_cfg,),
        discovered_sources=("mltt",),
    )

    dash = fetch_pending_dashboard(
        db_connection,
        metadata=meta,
        manifest_path=tmp_path / "missing_manifest.json",
        run_results_path=tmp_path / "missing_run_results.json",
        include_health=False,
    )
    assert len(dash.score_groups) == 1
    by_id = {
        m["match_key"]: m["can_override_score"] for m in dash.score_groups[0].row_meta
    }
    assert by_id == {"m1": True, "m2": False}
