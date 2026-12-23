"""Build errors section: failed dbt steps, their fix type and failing rows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tt_stats.core.config import Settings
from tt_stats.core.db import get_connection
from tt_stats.health_report import DbtResultItem, DbtRunSummary
from tt_stats.review_ui.data import (
    BuildErrorFix,
    _parse_build_fix,
    load_build_errors,
)

pytestmark = pytest.mark.integration


def _manifest(tmp_path: Path, nodes: dict[str, dict[str, object]]) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"nodes": nodes}), encoding="utf-8")
    return path


def _fail(uid: str, compiled: str | None) -> DbtResultItem:
    return DbtResultItem(
        status="fail",
        node=uid.split(".")[2],
        failures=1,
        message="Got 1 result, configured to fail if != 0",
        unique_id=uid,
        summary="Example check.",
        compiled_code=compiled,
    )


def test_fix_tag_is_validated() -> None:
    assert _parse_build_fix({}) is None
    assert _parse_build_fix({"review_ui_fix": {"kind": "magic"}}) is None
    fix = _parse_build_fix(
        {
            "review_ui_fix": {
                "kind": "Correction",
                "table": "player_identity",
                "hint": "  Undo   the bad link. ",
            }
        }
    )
    assert fix == BuildErrorFix(
        kind="correction", hint="Undo the bad link.", table="player_identity"
    )
    # Unknown tables and anything that is not a plain make command are dropped.
    odd = _parse_build_fix(
        {
            "review_ui_fix": {
                "kind": "download",
                "table": "pg_catalog",
                "command": "make collect-ttbl; rm -rf /",
            }
        }
    )
    assert odd == BuildErrorFix(kind="download")
    ok_cmd = _parse_build_fix(
        {"review_ui_fix": {"kind": "download", "command": "make collect-ttbl FORCE=1"}}
    )
    assert ok_cmd is not None
    assert ok_cmd.command == "make collect-ttbl FORCE=1"


def test_load_build_errors_rows_fix_types_and_dob(
    test_settings: Settings, tmp_path: Path
) -> None:
    manifest = _manifest(
        tmp_path,
        {
            "test.tt_stats.assert_tagged.abc": {
                "resource_type": "test",
                "original_file_path": "tests/assert_tagged.sql",
                "config": {
                    "meta": {
                        "review_ui_fix": {
                            "kind": "correction",
                            "table": "player_identity",
                        }
                    }
                },
            },
        },
    )
    summary = DbtRunSummary(
        state="ok",
        items=(
            # Still failing: rows come back, DOB hidden, pipes kept as is.
            _fail(
                "test.tt_stats.assert_tagged.abc",
                "-- a comment\nselect 'a|b' as pair_id, "
                "date '2000-01-02' as dob, 'x' as name",
            ),
            # Fixed since the build: no rows now.
            _fail("test.tt_stats.assert_fixed.def", "select 1 as x where false"),
            # The re-check itself fails.
            _fail("test.tt_stats.assert_broken.ghi", "select * from no_such_tbl_xyz"),
            # Warnings are not build errors.
            DbtResultItem(status="warn", node="warn_x", failures=3, message=""),
            # A model that could not build.
            DbtResultItem(
                status="error",
                node="int_bad",
                failures=None,
                message='Database Error\n  column "foo" does not exist',
                unique_id="model.tt_stats.int_bad",
            ),
        ),
    )
    with get_connection(settings=test_settings) as conn:
        errors = load_build_errors(conn, summary, manifest)

    by_node = {e.node: e for e in errors}
    assert set(by_node) == {
        "assert_tagged",
        "assert_fixed",
        "assert_broken",
        "int_bad",
    }

    tagged = by_node["assert_tagged"]
    assert tagged.fix.kind == "correction"
    assert tagged.fix.table == "player_identity"
    assert tagged.file_path == "dbt/tests/assert_tagged.sql"
    assert tagged.columns == ("pair_id", "dob", "name")
    assert tagged.rows == (("a|b", "hidden", "x"),)
    assert not tagged.fixed_since_build

    fixed = by_node["assert_fixed"]
    assert fixed.fix.kind == "unknown"
    assert fixed.checked_now
    assert fixed.fixed_since_build

    broken = by_node["assert_broken"]
    assert broken.check_error is not None
    assert not broken.fixed_since_build

    bad_model = by_node["int_bad"]
    assert bad_model.fix.kind == "code"
    assert bad_model.resource_type == "model"
    assert not bad_model.checked_now
    assert bad_model.message == 'Database Error column "foo" does not exist'


def test_load_build_errors_empty_when_build_passed(
    test_settings: Settings, tmp_path: Path
) -> None:
    manifest = _manifest(tmp_path, {})
    with get_connection(settings=test_settings) as conn:
        assert load_build_errors(conn, DbtRunSummary(state="ok"), manifest) == ()
        assert load_build_errors(conn, DbtRunSummary(state="missing"), manifest) == ()
