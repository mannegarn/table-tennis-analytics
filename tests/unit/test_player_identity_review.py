"""Unit tests for local player-identity review CSV generation and apply logic."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from tt_stats.players.identity_review import (
    OVERRIDE_FIELDNAMES,
    REVIEW_FIELDNAMES,
    LiveIdentityContext,
    _apply_plan_to_text,
    _build_cross_league_review_row,
    _build_intra_league_review_row,
    _build_wtt_review_row,
    _fetch_league_player_enrichment,
    _fetch_live_identity_context,
    _format_birth_date_or_year,
    _id_sort_key,
    _intra_rank_key,
    _merge_notes,
    apply_identity_review_csv,
    apply_main,
    load_identity_warning_queries,
    merge_review_rows,
    plan_identity_override_updates,
    read_overrides_csv,
    read_review_csv,
    render_review_csv,
    review_main,
    sync_identity_review_csv,
)


def _review_row(**overrides: Any) -> dict[str, str]:
    base = dict.fromkeys(REVIEW_FIELDNAMES, "")
    base.update(
        {
            "review_type": "wtt_match",
            "source_system": "ttbl",
            "source_id": "100",
            "source_name": "Max Mustermann",
            "source_country": "GER",
            "target_system": "wtt",
            "target_id": "9001",
            "target_name": "MUSTERMANN Max",
            "target_country": "GER",
            "gender": "M",
            "match_reason": "name_tokens",
            "suggested_action": "link_to_wtt",
        }
    )
    base.update({k: str(v) for k, v in overrides.items()})
    return base


def _override_row(**overrides: Any) -> dict[str, str]:
    base = dict.fromkeys(OVERRIDE_FIELDNAMES, "")
    base.update(
        {
            "source_system": "ttbl",
            "source_player_id": "1",
            "notes": "existing note",
        }
    )
    base.update({k: str(v) for k, v in overrides.items()})
    return base


def _write_overrides(
    path: Path,
    rows: list[str],
    *,
    newline: str = "\n",
    bom: bool = False,
) -> None:
    header = ",".join(OVERRIDE_FIELDNAMES)
    content = newline.join([header, *rows]) + newline
    data = content.encode("utf-8-sig" if bom else "utf-8")
    path.write_bytes(data)


def _write_manifest(dbt_dir: Path, nodes: dict[str, Any]) -> Path:
    manifest_path = dbt_dir / "target" / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({"nodes": nodes}), encoding="utf-8")
    return manifest_path


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return self._rows


class _FakeTx:
    def __enter__(self) -> _FakeTx:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class _FakeConn:
    """Minimal read-only DB double for sync/apply unit tests."""

    def __init__(
        self,
        *,
        identity_exists: bool = True,
        identity_rows: list[dict[str, Any]] | None = None,
        unmatched_rows: list[dict[str, Any]] | None = None,
        wtt_dim_rows: list[dict[str, Any]] | None = None,
        raw_wtt_rows: list[dict[str, Any]] | None = None,
        query_rows_by_marker: dict[str, list[dict[str, Any]]] | None = None,
        enrichment_cols: list[str] | None = None,
        enrichment_rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.identity_exists = identity_exists
        self.identity_rows = identity_rows or []
        self.unmatched_rows = unmatched_rows or []
        self.wtt_dim_rows = wtt_dim_rows or []
        self.raw_wtt_rows = raw_wtt_rows or []
        self.query_rows_by_marker = query_rows_by_marker or {}
        self.enrichment_cols = enrichment_cols or []
        self.enrichment_rows = enrichment_rows or []
        self.executed: list[str] = []

    def transaction(self) -> _FakeTx:
        return _FakeTx()

    def execute(self, query: Any, _params: Any = None) -> _FakeResult:
        text = str(query)
        self.executed.append(text)
        if "to_regclass('intermediate.int_player_identity')" in text:
            return _FakeResult([{"ok": self.identity_exists}])
        if "to_regclass('marts_wtt.dim_players')" in text:
            return _FakeResult([{"ok": True}])
        if "to_regclass('ingest_wtt.player_details_raw')" in text:
            return _FakeResult([{"ok": True}])
        if "not is_wtt_matched" in text:
            return _FakeResult(self.unmatched_rows)
        if "from intermediate.int_player_identity" in text:
            return _FakeResult(self.identity_rows)
        if "from marts_wtt.dim_players" in text:
            return _FakeResult(self.wtt_dim_rows)
        if "from ingest_wtt.player_details_raw" in text:
            return _FakeResult(self.raw_wtt_rows)
        if "from information_schema.columns" in text:
            return _FakeResult([{"column_name": c} for c in self.enrichment_cols])
        if "intermediate_" in text and "where" in text:
            return _FakeResult(self.enrichment_rows)
        for marker, rows in self.query_rows_by_marker.items():
            if marker in text:
                return _FakeResult(rows)
        return _FakeResult([])


def test_load_identity_warning_queries_discovers_active_and_ignores_stale(
    tmp_path: Path,
) -> None:
    dbt_dir = tmp_path / "dbt"
    compiled_dir = dbt_dir / "target" / "compiled" / "tt_stats" / "tests"
    compiled_dir.mkdir(parents=True)

    # Stale deleted test file on disk should never be loaded.
    (
        compiled_dir / "warn_int_ttbl_player_identity_unmatched_candidates.sql"
    ).write_text("select 1 as stale", encoding="utf-8")
    wtt_sql = compiled_dir / "warn_int_player_identity_unmatched_candidates.sql"
    wtt_sql.write_text("select 'ttbl' as source_system -- wtt", encoding="utf-8")
    cross_sql = compiled_dir / "warn_int_player_identity_cross_league_candidates.sql"
    cross_sql.write_text("select 'tleague' as lower_source_system", encoding="utf-8")

    manifest = _write_manifest(
        dbt_dir,
        {
            "model.tt_stats.int_ettu_players": {"name": "int_ettu_players"},
            "test.tt_stats.warn_wtt": {
                "resource_type": "test",
                "name": "warn_int_player_identity_unmatched_candidates",
                "config": {"enabled": True},
                "compiled_path": (
                    "target/compiled/tt_stats/tests/"
                    "warn_int_player_identity_unmatched_candidates.sql"
                ),
            },
            "test.tt_stats.warn_cross": {
                "resource_type": "test",
                "name": "warn_int_player_identity_cross_league_candidates",
                "config": {"enabled": True},
                "compiled_path": (
                    "target/compiled/tt_stats/tests/"
                    "warn_int_player_identity_cross_league_candidates.sql"
                ),
            },
            "test.tt_stats.dup_ettu": {
                "resource_type": "test",
                "name": "players_possible_duplicates_int_ettu_players",
                "attached_node": "model.tt_stats.int_ettu_players",
                "test_metadata": {"name": "players_possible_duplicates"},
                "config": {"enabled": True},
                "compiled_code": "select 'p1' as player_1_id",
            },
            "test.tt_stats.dup_disabled": {
                "resource_type": "test",
                "name": "players_possible_duplicates_int_disabled_players",
                "attached_node": "model.tt_stats.int_disabled_players",
                "test_metadata": {"name": "players_possible_duplicates"},
                "config": {"enabled": False},
                "compiled_code": "select 'p9' as player_1_id",
            },
        },
    )

    specs = load_identity_warning_queries(manifest_path=manifest, dbt_dir=dbt_dir)
    assert [(s.review_type, s.league) for s in specs] == [
        ("wtt_match", None),
        ("cross_league_match", None),
        ("intra_league_dup", "ettu"),
    ]


def test_load_identity_warning_queries_errors_on_missing_manifest_or_sql(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "dbt" / "target" / "manifest.json"
    with pytest.raises(RuntimeError, match="Missing"):
        load_identity_warning_queries(manifest_path=missing)

    dbt_dir = tmp_path / "dbt"
    manifest = _write_manifest(
        dbt_dir,
        {
            "test.tt_stats.warn_wtt": {
                "resource_type": "test",
                "name": "warn_int_player_identity_unmatched_candidates",
                "config": {"enabled": True},
                "compiled_path": "target/compiled/does_not_exist.sql",
            }
        },
    )
    with pytest.raises(RuntimeError, match="Compiled SQL missing"):
        load_identity_warning_queries(manifest_path=manifest, dbt_dir=dbt_dir)


def test_review_csv_roundtrip_unicode_and_bad_formats(tmp_path: Path) -> None:
    row = _review_row(
        source_name="Tobias Sältzer",
        target_name="杉田 陽菜",
        notes="umlaut öäüß and kanji",
    )
    csv_path = tmp_path / "review.csv"
    data = render_review_csv([row])
    assert data.startswith(b"\xef\xbb\xbf")
    csv_path.write_bytes(data)

    loaded = read_review_csv(csv_path)
    assert len(loaded) == 1
    assert loaded[0]["source_name"] == "Tobias Sältzer"
    assert loaded[0]["target_name"] == "杉田 陽菜"
    assert loaded[0]["notes"] == "umlaut öäüß and kanji"

    semi_path = tmp_path / "semi.csv"
    semi_path.write_text(";".join(REVIEW_FIELDNAMES) + "\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="semicolon-delimited"):
        read_review_csv(semi_path)

    bad_comma_path = tmp_path / "bad.csv"
    bad_comma_path.write_text(
        ",".join(REVIEW_FIELDNAMES)
        + "\n"
        + ",".join(["x"] * (len(REVIEW_FIELDNAMES) + 1)),
        encoding="utf-8-sig",
    )
    with pytest.raises(ValueError, match="extra unquoted comma"):
        read_review_csv(bad_comma_path)


def test_overrides_csv_rejects_bom(tmp_path: Path) -> None:
    path = tmp_path / "overrides.csv"
    _write_overrides(path, [], bom=True)
    with pytest.raises(ValueError, match="BOM"):
        read_overrides_csv(path)


def test_sync_and_apply_reject_lock_files(tmp_path: Path) -> None:
    review_path = tmp_path / "player_identity_review.csv"
    overrides_path = tmp_path / "player_identity_overrides.csv"
    _write_overrides(overrides_path, [])

    lo_lock = tmp_path / f".~lock.{review_path.name}#"
    lo_lock.write_text("lock", encoding="utf-8")
    with pytest.raises(RuntimeError, match="locked"):
        sync_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
        )
    lo_lock.unlink()

    review_path.write_bytes(render_review_csv([_review_row(decision="yes")]))
    xl_lock = tmp_path / f"~${overrides_path.name}"
    xl_lock.write_text("lock", encoding="utf-8")
    with pytest.raises(RuntimeError, match="locked"):
        apply_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
            conn=_FakeConn(),  # type: ignore[arg-type]
        )


def test_merge_review_rows_preserves_and_warns() -> None:
    existing = [
        _review_row(
            review_type="wtt_match",
            source_system="ttbl",
            source_id="1",
            target_id="99",
            decision="yes",
            notes="verified",
        ),
        _review_row(
            review_type="intra_league_dup",
            source_system="ttbl",
            source_id="drop-a",
            target_system="ttbl",
            target_id="keep-b",
            suggested_action="merge_source_into_target",
            decision="yes",
            notes="same person",
        ),
        _review_row(
            review_type="cross_league_match",
            source_system="tleague",
            source_id="30019",
            target_system="ttbl_damen",
            target_id="NU2200902",
            suggested_action="link_lower_to_higher",
            decision="yes",
            notes="checked bio",
        ),
        _review_row(
            review_type="wtt_match",
            source_system="ttbl",
            source_id="resolved",
            target_id="555",
            decision="no",
            notes="old note",
        ),
    ]
    fresh = [
        _review_row(
            review_type="wtt_match",
            source_system="ttbl",
            source_id="1",
            target_id="99",
        ),
        # Flipped keep direction on same intra-league pair.
        _review_row(
            review_type="intra_league_dup",
            source_system="ttbl",
            source_id="keep-b",
            target_system="ttbl",
            target_id="drop-a",
            suggested_action="merge_source_into_target",
        ),
        # Same cross-league pair, suggested_action changed.
        _review_row(
            review_type="cross_league_match",
            source_system="tleague",
            source_id="30019",
            target_system="ttbl_damen",
            target_id="NU2200902",
            suggested_action="set_target_ittf_id_on_lower",
        ),
    ]

    merged, preserved, warnings = merge_review_rows(fresh, existing)
    assert preserved == 3
    assert merged[0]["decision"] == "yes"
    assert merged[0]["notes"] == "verified"
    assert merged[1]["decision"] == ""
    assert merged[1]["notes"] == "same person"
    assert merged[2]["decision"] == ""
    assert merged[2]["notes"] == "checked bio"
    assert any("keep direction flipped" in w for w in warnings)
    assert any("Suggested action changed" in w for w in warnings)
    assert any("Removed resolved review row" in w for w in warnings)


def test_plan_wtt_siblings_and_blocks() -> None:
    # yes + no sibling -> skip redundant no, add wtt_link.
    plan = plan_identity_override_updates(
        [
            _review_row(source_id="10", target_id="1001", decision="yes"),
            _review_row(source_id="10", target_id="1002", decision="no"),
        ],
        [],
    )
    assert not plan.errors
    assert plan.skipped_redundant_no == 1
    assert len(plan.appends) == 1
    assert plan.appends[0]["target_ittf_id"] == "1001"

    # no + blank sibling -> error.
    plan_blank = plan_identity_override_updates(
        [
            _review_row(source_id="10", target_id="1001", decision="no"),
            _review_row(source_id="10", target_id="1002", decision=""),
        ],
        [],
    )
    assert any("still blank" in e for e in plan_blank.errors)

    # All siblings no -> single NONE block.
    plan_block = plan_identity_override_updates(
        [
            _review_row(source_id="10", target_id="1001", decision="no"),
            _review_row(source_id="10", target_id="1002", decision="no"),
        ],
        [],
    )
    assert not plan_block.errors
    assert len(plan_block.appends) == 1
    assert plan_block.appends[0]["target_ittf_id"] == "NONE"

    # Two different WTT candidates marked yes -> error.
    plan_dup_yes = plan_identity_override_updates(
        [
            _review_row(source_id="10", target_id="1001", decision="yes"),
            _review_row(source_id="10", target_id="1002", decision="yes"),
        ],
        [],
    )
    assert any("Conflicting decisions" in e for e in plan_dup_yes.errors)


def test_plan_cross_league_actions_and_refusals() -> None:
    ctx = LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3},
        known_ittf_by_key={},
        known_wtt_blocked_keys=set(),
        existing_canonical_ids={},
    )
    # link_lower_to_higher yes works.
    p_yes = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU2200902",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert not p_yes.errors
    assert p_yes.appends[0]["target_source_system"] == "ttbl_damen"
    assert p_yes.appends[0]["target_source_player_id"] == "NU2200902"

    # link_lower_to_higher no warns and adds NONE/NONE.
    p_no = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU2200902",
                suggested_action="link_lower_to_higher",
                decision="no",
            )
        ],
        [],
        context=ctx,
    )
    assert not p_no.errors
    assert any("global NONE/NONE block" in w for w in p_no.warnings)
    assert p_no.appends[0]["target_source_system"] == "NONE"
    assert p_no.appends[0]["target_source_player_id"] == "NONE"

    # no + blank cross-league sibling -> error.
    p_cross_blank = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU1",
                suggested_action="link_lower_to_higher",
                decision="no",
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl",
                target_id="T1",
                suggested_action="link_lower_to_higher",
                decision="",
            ),
        ],
        [],
        context=ctx,
    )
    assert any("still blank" in e for e in p_cross_blank.errors)

    # yes + no sibling skips redundant no.
    p_cross_yes_no = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU1",
                suggested_action="link_lower_to_higher",
                decision="yes",
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl",
                target_id="T1",
                suggested_action="link_lower_to_higher",
                decision="no",
            ),
        ],
        [],
        context=ctx,
    )
    assert not p_cross_yes_no.errors
    assert p_cross_yes_no.skipped_redundant_no == 1

    # set_target_ittf_id_on_lower / on_higher: yes allowed, no refused.
    for action in ("set_target_ittf_id_on_lower", "set_target_ittf_id_on_higher"):
        ok = plan_identity_override_updates(
            [
                _review_row(
                    review_type="cross_league_match",
                    source_system="tleague",
                    source_id="30100",
                    target_system="wtt",
                    target_id="7777",
                    suggested_action=action,
                    decision="yes",
                )
            ],
            [],
            context=ctx,
        )
        assert not ok.errors
        assert ok.appends[0]["target_ittf_id"] == "7777"
        bad = plan_identity_override_updates(
            [
                _review_row(
                    review_type="cross_league_match",
                    source_system="tleague",
                    source_id="30100",
                    target_system="wtt",
                    target_id="7777",
                    suggested_action=action,
                    decision="no",
                )
            ],
            [],
            context=ctx,
        )
        assert any("Cannot apply 'no'" in e for e in bad.errors)

    # repoint_lower_cluster_members_to_higher always refused.
    p_repoint = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30100",
                target_system="ttbl_damen",
                target_id="NU1",
                suggested_action="repoint_lower_cluster_members_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert any("multi-member cluster" in e for e in p_repoint.errors)


def test_plan_dual_block_combine_upgrade_and_byte_preservation(
    tmp_path: Path,
) -> None:
    # Combined wtt_match no + cross_league_match no -> single dual block.
    plan_combined = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="tleague",
                source_id="30019",
                target_system="wtt",
                target_id="1234",
                decision="no",
                notes="not wtt",
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU2200902",
                suggested_action="link_lower_to_higher",
                decision="no",
                notes="not ttbl_damen",
            ),
        ],
        [],
    )
    assert not plan_combined.errors
    assert len(plan_combined.appends) == 1
    assert plan_combined.appends[0]["target_ittf_id"] == "NONE"
    assert plan_combined.appends[0]["target_source_system"] == "NONE"
    assert plan_combined.appends[0]["target_source_player_id"] == "NONE"
    assert "not wtt" in plan_combined.appends[0]["notes"]
    assert "not ttbl_damen" in plan_combined.appends[0]["notes"]

    # Existing single wtt_block upgraded in-place while preserving CRLF & untouched row.
    overrides_path = tmp_path / "overrides.csv"
    untouched = 'ttbl,1,999,,,"note, with comma"'
    existing_block = "tleague,30019,NONE,,,not wtt"
    _write_overrides(overrides_path, [untouched, existing_block], newline="\r\n")
    existing_rows, raw_lines, newline = read_overrides_csv(overrides_path)
    assert newline == "\r\n"

    plan_upgrade = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU2200902",
                suggested_action="link_lower_to_higher",
                decision="no",
                notes="not ttbl_damen",
            )
        ],
        existing_rows,
    )
    assert not plan_upgrade.errors
    assert len(plan_upgrade.upgrades) == 1
    assert not plan_upgrade.appends

    updated = _apply_plan_to_text(raw_lines, newline, plan_upgrade)
    assert not updated.startswith(b"\xef\xbb\xbf")
    lines = updated.decode("utf-8").splitlines(keepends=True)
    assert lines[1] == untouched + "\r\n"
    assert lines[2].startswith("tleague,30019,NONE,NONE,NONE,")
    assert lines[2].endswith("\r\n")
    assert "not wtt" in lines[2]
    assert "not ttbl_damen" in lines[2]


def test_plan_idempotent_skip_and_conflict() -> None:
    existing = [
        _override_row(source_system="ttbl", source_player_id="10", target_ittf_id="500")
    ]
    same = plan_identity_override_updates(
        [
            _review_row(
                source_system="ttbl", source_id="10", target_id="500", decision="yes"
            )
        ],
        existing,
    )
    assert not same.errors
    assert same.skipped_existing == 1
    assert not same.appends

    conflict = plan_identity_override_updates(
        [
            _review_row(
                source_system="ttbl", source_id="10", target_id="501", decision="yes"
            )
        ],
        existing,
    )
    assert any("already overridden" in e for e in conflict.errors)

    dup_existing = [
        _override_row(
            source_system="ttbl", source_player_id="10", target_ittf_id="500"
        ),
        _override_row(
            source_system="ttbl", source_player_id="10", target_ittf_id="501"
        ),
    ]
    p_dup = plan_identity_override_updates([], dup_existing)
    assert any("Duplicate existing override key" in e for e in p_dup.errors)


def test_plan_global_invariants_collisions_chains_and_wtt_blocks() -> None:
    ctx = LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3},
        known_ittf_by_key={("ttbl", "1"): "500", ("ttbl_damen", "NU2"): "700"},
        known_wtt_blocked_keys={("tleague", "30001"), ("ttbl_damen", "NU_BLK")},
        existing_canonical_ids={},
        known_linked_anchor_by_key={("tleague", "30099"): ("ttbl_damen", "NU_AUTO")},
    )
    # Same-league ITTF collision against live DB.
    p_ittf = plan_identity_override_updates(
        [
            _review_row(
                source_system="ttbl", source_id="2", target_id="500", decision="yes"
            )
        ],
        [],
        context=ctx,
    )
    assert any("Same-league ITTF collision" in e for e in p_ittf.errors)

    # Same-league anchor collision against live auto-link.
    p_anchor = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30100",
                target_system="ttbl_damen",
                target_id="NU_AUTO",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert any("Same-league anchor collision" in e for e in p_anchor.errors)

    # Wrong anchor priority direction.
    p_dir = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="ttbl_damen",
                source_id="NU9",
                target_system="tleague",
                target_id="30100",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert any("Invalid anchor direction" in e for e in p_dir.errors)

    # Intra-league self-loop, chain, merging away override target, and 'no' refusal.
    p_intra_bad = plan_identity_override_updates(
        [
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl",
                source_id="x",
                target_system="ttbl",
                target_id="x",
                decision="yes",
            ),
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl",
                source_id="a",
                target_system="ttbl",
                target_id="b",
                decision="yes",
            ),
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl",
                source_id="b",
                target_system="ttbl",
                target_id="c",
                decision="yes",
            ),
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl",
                source_id="keep1",
                target_system="ttbl",
                target_id="keep2",
                decision="yes",
            ),
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl",
                source_id="d1",
                target_system="ttbl",
                target_id="d2",
                decision="no",
            ),
        ],
        [
            _override_row(
                source_system="ttbl",
                source_player_id="old1",
                target_source_system="ttbl",
                target_source_player_id="keep1",
            )
        ],
        context=ctx,
    )
    assert any("Self-loop" in e for e in p_intra_bad.errors)
    assert any("chain rejected" in e for e in p_intra_bad.errors)
    assert any("already a target" in e for e in p_intra_bad.errors)
    assert any("Cannot apply 'no' to intra_league_dup" in e for e in p_intra_bad.errors)

    # Merging away cross-link target rejected.
    p_merge_cross_tgt = plan_identity_override_updates(
        [
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl_damen",
                source_id="NU_T",
                target_system="ttbl_damen",
                target_id="NU_NEW",
                decision="yes",
            )
        ],
        [
            _override_row(
                source_system="tleague",
                source_player_id="30050",
                target_source_system="ttbl_damen",
                target_source_player_id="NU_T",
            )
        ],
        context=ctx,
    )
    assert any("targeted by cross-league link" in e for e in p_merge_cross_tgt.errors)

    # Cross-league chain rejected.
    p_cross_chain = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30050",
                target_system="ttbl_damen",
                target_id="NU_MID",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [
            _override_row(
                source_system="ttbl_damen",
                source_player_id="NU_MID",
                target_source_system="ttbl",
                target_source_player_id="T_TOP",
            )
        ],
        context=ctx,
    )
    assert any("Chained cross-league redirect" in e for e in p_cross_chain.errors)

    # WTT-blocked linking to WTT-matched anchor -> error.
    p_blk_ittf = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30001",
                target_system="ttbl_damen",
                target_id="NU2",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert any("Cannot link WTT-blocked" in e for e in p_blk_ittf.errors)

    # WTT-blocked linking to non-WTT anchor -> warning only.
    p_blk_warn = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30001",
                target_system="ttbl_damen",
                target_id="NU_OPEN",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert not p_blk_warn.errors
    assert any("will also block" in w for w in p_blk_warn.warnings)

    # Linking non-blocked source to WTT-blocked anchor -> warning only.
    p_tgt_blk = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30002",
                target_system="ttbl_damen",
                target_id="NU_BLK",
                suggested_action="link_lower_to_higher",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert not p_tgt_blk.errors
    assert any("NU_BLK" in w and "will also block" in w for w in p_tgt_blk.warnings)

    # WTT-blocked cluster cannot get wtt_link.
    p_wtt_on_blk = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="ttbl_damen",
                source_id="NU_BLK",
                target_system="wtt",
                target_id="8888",
                decision="yes",
            )
        ],
        [],
        context=ctx,
    )
    assert any("Cannot link WTT-blocked" in e for e in p_wtt_on_blk.errors)

    # Excel .0 ID corruption, blank ID, NONE target, and unknown decision rejected.
    p_bad_inputs = plan_identity_override_updates(
        [
            _review_row(source_id="30019.0", decision="yes"),
            _review_row(source_id="", decision="yes"),
            _review_row(source_id="15", target_id="NONE", decision="yes"),
            _review_row(source_id="16", decision="maybe"),
        ],
        [],
        context=ctx,
    )
    assert any(".0 or scientific notation" in e for e in p_bad_inputs.errors)
    assert any("missing source/target" in e for e in p_bad_inputs.errors)
    assert any("target_id='NONE'" in e for e in p_bad_inputs.errors)
    assert any("invalid decision" in e for e in p_bad_inputs.errors)


def test_apply_dry_run_permission_error_and_dob_privacy(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample_dob_1 = "1994-07-19"
    sample_dob_2 = "1994-07-20"
    review_path = tmp_path / "review.csv"
    overrides_path = tmp_path / "overrides.csv"
    _write_overrides(overrides_path, [])
    original = overrides_path.read_bytes()

    review_path.write_bytes(
        render_review_csv(
            [
                _review_row(
                    source_id="10",
                    source_dob=sample_dob_1,
                    target_id="9001",
                    target_dob=sample_dob_2,
                    decision="yes",
                ),
                _review_row(
                    source_id="11",
                    source_dob=sample_dob_1,
                    target_id="9002",
                    target_dob=sample_dob_2,
                    decision="bad_val",
                ),
            ]
        )
    )

    caplog.set_level(logging.INFO)
    with pytest.raises(RuntimeError, match="validation error"):
        apply_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
            conn=_FakeConn(),  # type: ignore[arg-type]
        )
    assert overrides_path.read_bytes() == original
    assert sample_dob_1 not in caplog.text
    assert sample_dob_2 not in caplog.text

    # Fix bad row and test dry-run.
    review_path.write_bytes(
        render_review_csv(
            [
                _review_row(
                    source_id="10",
                    source_dob=sample_dob_1,
                    target_id="9001",
                    target_dob=sample_dob_2,
                    decision="yes",
                )
            ]
        )
    )
    res = apply_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        dry_run=True,
        conn=_FakeConn(),  # type: ignore[arg-type]
    )
    assert res.added_rows == 1
    assert not res.wrote_file
    assert overrides_path.read_bytes() == original

    # Ensure PermissionError during atomic replace surfaces a clear message.
    with (
        patch.object(Path, "replace", side_effect=PermissionError("locked")),
        pytest.raises(RuntimeError, match="close it in Excel"),
    ):
        apply_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
            conn=_FakeConn(),  # type: ignore[arg-type]
        )

    out_err = capsys.readouterr()
    for text in (caplog.text, out_err.out, out_err.err):
        assert sample_dob_1 not in text
        assert sample_dob_2 not in text


def test_intra_rank_key_priority_order() -> None:
    src = {("ttbl", "is_src")}
    tgt = {("ttbl", "is_tgt")}
    r_tgt = _intra_rank_key("ttbl", "is_tgt", False, {}, src, tgt)
    r_src = _intra_rank_key("ttbl", "is_src", False, {}, src, tgt)
    r_dob = _intra_rank_key("ttbl", "d", True, {}, src, tgt)
    r_attr = _intra_rank_key(
        "ttbl", "a", False, {"hand": "Right", "grip": "Shakehand"}, src, tgt
    )
    r_ids = _intra_rank_key("ttbl", "i", False, {"league_id_count": 3}, src, tgt)
    r_empty = _intra_rank_key("ttbl", "z", False, {}, src, tgt)
    assert (
        r_tgt[:-1] > r_src[:-1] > r_dob[:-1] > r_attr[:-1] > r_ids[:-1] > r_empty[:-1]
    )


def test_review_csv_rejects_short_rows(tmp_path: Path) -> None:
    short_path = tmp_path / "short.csv"
    short_path.write_text(
        ",".join(REVIEW_FIELDNAMES) + "\nwtt_match,yes,ttbl\n",
        encoding="utf-8-sig",
    )
    with pytest.raises(ValueError, match="missing column"):
        read_review_csv(short_path)


def test_load_queries_rejects_empty_or_path_traversal(tmp_path: Path) -> None:
    dbt_dir = tmp_path / "dbt"
    manifest_empty = _write_manifest(dbt_dir, {"model.tt_stats.x": {"name": "x"}})
    with pytest.raises(RuntimeError, match="missing"):
        load_identity_warning_queries(manifest_path=manifest_empty, dbt_dir=dbt_dir)

    outside = tmp_path / "secret.sql"
    outside.write_text("select 1", encoding="utf-8")
    manifest_trav = _write_manifest(
        dbt_dir,
        {
            "test.tt_stats.warn_wtt": {
                "resource_type": "test",
                "name": "warn_int_player_identity_unmatched_candidates",
                "config": {"enabled": True},
                "compiled_path": "../secret.sql",
            },
            "test.tt_stats.warn_cross": {
                "resource_type": "test",
                "name": "warn_int_player_identity_cross_league_candidates",
                "config": {"enabled": True},
                "compiled_code": "select 1",
            },
        },
    )
    with pytest.raises(RuntimeError, match="Compiled SQL missing"):
        load_identity_warning_queries(manifest_path=manifest_trav, dbt_dir=dbt_dir)


def test_merge_review_rows_duplicates_and_new_cross_candidate() -> None:
    existing = [
        _review_row(
            review_type="wtt_match",
            source_id="1",
            target_id="99",
            decision="yes",
            notes="keep this",
        ),
        # Duplicate row with blank decision should not wipe earlier yes.
        _review_row(
            review_type="wtt_match",
            source_id="1",
            target_id="99",
            decision="",
            notes="",
        ),
        _review_row(
            review_type="cross_league_match",
            source_system="tleague",
            source_id="30019",
            target_system="ttbl_damen",
            target_id="NU1",
            suggested_action="link_lower_to_higher",
            notes="verified NU1",
        ),
    ]
    fresh = [
        _review_row(review_type="wtt_match", source_id="1", target_id="99"),
        _review_row(
            review_type="cross_league_match",
            source_system="tleague",
            source_id="30019",
            target_system="ttbl_damen",
            target_id="NU1",
            suggested_action="link_lower_to_higher",
        ),
        # Brand-new candidate for 30019 must NOT inherit "verified NU1".
        _review_row(
            review_type="cross_league_match",
            source_system="tleague",
            source_id="30019",
            target_system="ttbl",
            target_id="T9",
            suggested_action="link_lower_to_higher",
        ),
    ]
    merged, preserved, warnings = merge_review_rows(fresh, existing)
    assert preserved == 2
    assert merged[0]["decision"] == "yes"
    assert merged[0]["notes"] == "keep this"
    assert merged[1]["notes"] == "verified NU1"
    assert merged[2]["notes"] == ""
    assert any("Duplicate existing review row" in w for w in warnings)
    assert not any("Target changed" in w for w in warnings)


def test_plan_transitive_ittf_collisions_and_cluster_conflicts() -> None:
    # Repro A: same-batch wtt_link + cross_link collides with existing tleague ittf_id.
    ctx_a = LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3},
        known_ittf_by_key={("tleague", "30020"): "700"},
        known_wtt_blocked_keys=set(),
        existing_canonical_ids={},
    )
    p_a = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="ttbl_damen",
                source_id="NU2",
                target_system="wtt",
                target_id="700",
                decision="yes",
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU2",
                suggested_action="link_lower_to_higher",
                decision="yes",
            ),
        ],
        [],
        context=ctx_a,
    )
    assert any("Transitive same-league ITTF collision" in e for e in p_a.errors)

    # Repro B: existing cross_link + batch wtt_link collides with tleague:30020.
    p_b = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="ttbl_damen",
                source_id="NU2",
                target_system="wtt",
                target_id="700",
                decision="yes",
            )
        ],
        [
            _override_row(
                source_system="tleague",
                source_player_id="30019",
                target_source_system="ttbl_damen",
                target_source_player_id="NU2",
            )
        ],
        context=ctx_a,
    )
    assert any("Transitive same-league ITTF collision" in e for e in p_b.errors)

    # Same-batch wtt_link vs wtt_link collision and intra_merge vs cross_link target.
    p_same_batch = plan_identity_override_updates(
        [
            _review_row(
                source_system="ttbl", source_id="1", target_id="800", decision="yes"
            ),
            _review_row(
                source_system="ttbl", source_id="2", target_id="800", decision="yes"
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU_T",
                suggested_action="link_lower_to_higher",
                decision="yes",
            ),
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl_damen",
                source_id="NU_T",
                target_system="ttbl_damen",
                target_id="NU_NEW",
                decision="yes",
            ),
        ],
        [],
        context=ctx_a,
    )
    assert any("Same-league ITTF collision" in e for e in p_same_batch.errors)
    assert any("targeted by cross-league link" in e for e in p_same_batch.errors)

    # Existing cross_link child owns conflicting ittf_id when anchor gets wtt_link.
    ctx_conflict = LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3},
        known_ittf_by_key={("tleague", "30019"): "500"},
        known_wtt_blocked_keys=set(),
        existing_canonical_ids={},
    )
    p_child_conflict = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="ttbl_damen",
                source_id="NU2",
                target_system="wtt",
                target_id="700",
                decision="yes",
            )
        ],
        [
            _override_row(
                source_system="tleague",
                source_player_id="30019",
                target_source_system="ttbl_damen",
                target_source_player_id="NU2",
            )
        ],
        context=ctx_conflict,
    )
    assert any("already has ittf=500" in e for e in p_child_conflict.errors)


def test_plan_agreeing_duplicates_mixed_actions_dual_block_and_sci_ids() -> None:
    # Identical agreeing wtt_link actions collapse cleanly with merged notes.
    p_agree = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="tleague",
                source_id="30019",
                target_system="wtt",
                target_id="7777",
                decision="yes",
                notes="ok",
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="wtt",
                target_id="7777",
                suggested_action="set_target_ittf_id_on_lower",
                decision="yes",
                notes="book",
            ),
        ],
        [],
    )
    assert not p_agree.errors
    assert len(p_agree.appends) == 1
    assert p_agree.appends[0]["notes"] == "ok; book"

    # Mixed suggested_action siblings must NOT swallow link_lower_to_higher 'no'.
    p_mixed = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU1",
                suggested_action="link_lower_to_higher",
                decision="no",
            ),
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="wtt",
                target_id="7777",
                suggested_action="set_target_ittf_id_on_lower",
                decision="yes",
            ),
        ],
        [],
    )
    assert any("Conflicting decisions" in e for e in p_mixed.errors)

    # Existing dual_block skips incoming single wtt_block / cross_block.
    existing_dual = [
        _override_row(
            source_system="tleague",
            source_player_id="30019",
            target_ittf_id="NONE",
            target_source_system="NONE",
            target_source_player_id="NONE",
        )
    ]
    p_dual_skip = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="tleague",
                source_id="30019",
                target_system="wtt",
                target_id="999",
                decision="no",
            )
        ],
        existing_dual,
    )
    assert not p_dual_skip.errors
    assert not p_dual_skip.upgrades
    assert p_dual_skip.skipped_existing == 1

    # Unknown canonical ID and scientific-notation ID corruption rejected.
    ctx_ids = LiveIdentityContext(
        source_priorities={"ttbl": 1},
        known_ittf_by_key={},
        known_wtt_blocked_keys=set(),
        existing_canonical_ids={"ttbl": {"real-1"}},
    )
    p_bad = plan_identity_override_updates(
        [
            _review_row(
                source_system="ttbl",
                source_id="ghost-9",
                target_id="9001",
                decision="yes",
            ),
            _review_row(
                source_system="ttbl",
                source_id="1.23E+05",
                target_id="9002",
                decision="yes",
            ),
        ],
        [],
        context=ctx_ids,
    )
    assert any("Unknown canonical player ID" in e for e in p_bad.errors)
    assert any("scientific notation" in e for e in p_bad.errors)

    # _merge_notes compares whole semicolon-delimited items, not substrings.
    assert _merge_notes("book", "ok") == "book; ok"
    assert _merge_notes("book; ok", "ok") == "book; ok"


def test_apply_plan_multiline_notes_missing_newline_and_new_file(
    tmp_path: Path,
) -> None:
    overrides_path = tmp_path / "overrides.csv"
    multiline = 'tleague,30019,NONE,,,"line1\nline2"'
    untouched = 'ttbl,1,999,,,"quote ""here"""'
    # Intentionally omit trailing newline.
    overrides_path.write_text(
        ",".join(OVERRIDE_FIELDNAMES) + "\n" + multiline + "\n" + untouched,
        encoding="utf-8",
    )
    existing_rows, raw_records, newline = read_overrides_csv(overrides_path)
    assert len(raw_records) == 3

    plan = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                source_system="tleague",
                source_id="30019",
                target_system="ttbl_damen",
                target_id="NU1",
                suggested_action="link_lower_to_higher",
                decision="no",
                notes="not nu1",
            )
        ],
        existing_rows,
    )
    assert len(plan.upgrades) == 1
    updated = _apply_plan_to_text(raw_records, newline, plan)
    out_path = tmp_path / "out.csv"
    out_path.write_bytes(updated)
    reloaded, _, _ = read_overrides_csv(out_path)
    assert len(reloaded) == 2
    assert reloaded[0]["target_source_system"] == "NONE"
    assert "line1\nline2" in reloaded[0]["notes"]
    assert "not nu1" in reloaded[0]["notes"]
    assert reloaded[1]["notes"] == 'quote "here"'

    # Creating overrides.csv when absent writes header + new row.
    fresh_bytes = _apply_plan_to_text(
        [],
        "\n",
        plan_identity_override_updates([_review_row(decision="yes")], []),
    )
    lines = fresh_bytes.decode("utf-8").splitlines()
    assert lines[0] == ",".join(OVERRIDE_FIELDNAMES)
    assert len(lines) == 2


def test_sync_happy_path_readonly_guards_and_unbuilt_identity(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import os

    dbt_dir = tmp_path / "dbt"
    manifest = _write_manifest(
        dbt_dir,
        {
            "model.tt_stats.int_ttbl_players": {"name": "int_ttbl_players"},
            "test.tt_stats.warn_wtt": {
                "resource_type": "test",
                "name": "warn_int_player_identity_unmatched_candidates",
                "config": {"enabled": True},
                "compiled_code": "select 'wtt_marker' as m",
            },
            "test.tt_stats.warn_cross": {
                "resource_type": "test",
                "name": "warn_int_player_identity_cross_league_candidates",
                "config": {"enabled": True},
                "compiled_code": "select 'cross_marker' as m",
            },
            "test.tt_stats.dup_ttbl": {
                "resource_type": "test",
                "name": "players_possible_duplicates_int_ttbl_players",
                "attached_node": "model.tt_stats.int_ttbl_players",
                "test_metadata": {"name": "players_possible_duplicates"},
                "config": {"enabled": True},
                "compiled_code": "select 'dup_marker' as m",
            },
        },
    )
    run_results = dbt_dir / "target" / "run_results.json"
    run_results.write_text("{}", encoding="utf-8")
    overrides_path = tmp_path / "player_identity_overrides.csv"
    _write_overrides(overrides_path, [])
    old_mtime = run_results.stat().st_mtime - 60
    os.utime(run_results, (old_mtime, old_mtime))

    sample_dob = "1999-03-14"
    conn = _FakeConn(
        query_rows_by_marker={
            "wtt_marker": [
                {
                    "source_system": "ttbl",
                    "canonical_source_player_id": "t1",
                    "source_full_name": "Alex Example",
                    "source_country_code_ioc": "GER",
                    "source_dob": sample_dob,
                    "candidate_ittf_id": "12345",
                    "candidate_wtt_name": "EXAMPLE Alex",
                    "candidate_wtt_country": "FRG",
                    "candidate_wtt_org": "GER",
                    "candidate_wtt_dob": sample_dob,
                    "gender": "M",
                    "match_reason": "name_tokens",
                    "same_country": True,
                }
            ],
            "cross_marker": [
                {
                    "higher_source_system": "ttbl_damen",
                    "higher_player_id": "NU1",
                    "higher_full_name": "Haruna Sugita",
                    "higher_country_ioc": "JPN",
                    "lower_source_system": "tleague",
                    "lower_player_id": "30019",
                    "lower_full_name": "Haruna Sugita",
                    "lower_country_ioc": "JPN",
                    "lower_dob": sample_dob,
                    "lower_cluster_size": 1,
                    "gender": "F",
                    "match_reason": "folded_name",
                    "suggested_action": "link_lower_to_higher",
                }
            ],
            "dup_marker": [
                {
                    "player_1_id": "p1",
                    "player_1_name": "Test Dup",
                    "player_1_country": "DEU",
                    "player_2_id": "p2",
                    "player_2_name": "Test Dup",
                    "player_2_country": "DEU",
                    "gender": "M",
                }
            ],
        },
        enrichment_cols=["canonical_ttbl_player_id", "dob", "league_id_count"],
        enrichment_rows=[
            {"canonical_ttbl_player_id": "p1", "dob": None, "league_id_count": True},
            {"canonical_ttbl_player_id": "p2", "dob": sample_dob, "league_id_count": 2},
        ],
    )
    review_path = tmp_path / "player_identity_review.csv"
    caplog.set_level(logging.INFO)
    res = sync_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        manifest_path=manifest,
        run_results_path=run_results,
        conn=conn,  # type: ignore[arg-type]
    )
    assert res.total_rows == 3
    assert res.wtt_rows == 1
    assert res.cross_league_rows == 1
    assert res.intra_league_rows == 1
    assert sample_dob not in caplog.text
    assert any("newer than run_results.json" in rec.message for rec in caplog.records)

    rows = read_review_csv(review_path)
    assert rows[0]["same_country"] == "true"
    assert rows[2]["source_id"] == "p1"
    assert rows[2]["target_id"] == "p2"
    assert "league_id_count=True" not in rows[2]["source_details"]

    # Confirm metadata helpers execute inside read-only tx + statement_timeout.
    meta_conn = _FakeConn(identity_exists=False)
    ctx = _fetch_live_identity_context(meta_conn)  # type: ignore[arg-type]
    assert not ctx.identity_table_exists
    assert meta_conn.executed[0] == "SET TRANSACTION READ ONLY;"
    assert "statement_timeout" in meta_conn.executed[1]
    assert "to_regclass" in meta_conn.executed[2]

    enrich_conn = _FakeConn(enrichment_cols=["canonical_ttbl_player_id"])
    _fetch_league_player_enrichment(enrich_conn, "ttbl", ["p1"])  # type: ignore[arg-type]
    assert enrich_conn.executed[0] == "SET TRANSACTION READ ONLY;"
    assert "statement_timeout" in enrich_conn.executed[1]

    # Non-dry-run apply refuses when int_player_identity is unbuilt.
    review_path.write_bytes(render_review_csv([_review_row(decision="yes")]))
    with pytest.raises(RuntimeError, match="does not exist yet"):
        apply_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
            conn=meta_conn,  # type: ignore[arg-type]
        )

    # Dry-run apply emits warning for overrides lock and review lock.
    (tmp_path / f"~${review_path.name}").write_text("lock", encoding="utf-8")
    (tmp_path / f".~lock.{overrides_path.name}#").write_text("lock", encoding="utf-8")
    apply_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        dry_run=True,
        conn=_FakeConn(),  # type: ignore[arg-type]
    )
    assert any("appears open" in rec.message for rec in caplog.records)
    assert any("currently locked" in rec.message for rec in caplog.records)

    assert apply_main(["--input", str(tmp_path / "missing.csv")]) == 1
    with patch(
        "tt_stats.players.identity_review.get_connection",
        side_effect=RuntimeError("db down"),
    ):
        assert (
            review_main(
                ["--output", str(review_path), "--overrides", str(overrides_path)]
            )
            == 1
        )


def test_manual_ittf_id_validation_and_siblings() -> None:
    ctx = LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3},
        known_ittf_by_key={},
        known_wtt_blocked_keys={("ttbl", "blk1")},
        existing_canonical_ids={"ttbl": {"t1", "blk1"}, "ttbl_damen": {"d1"}},
        known_gender_by_key={
            ("ttbl", "t1"): "M",
            ("ttbl", "blk1"): "M",
            ("ttbl_damen", "d1"): "F",
        },
        known_wtt_genders={"200100": "M", "200200": "F"},
        known_raw_wtt_genders={"300100": "M"},
    )
    # Valid manual_ittf_id on manual_lookup + matching raw-only ID.
    ok_plan = plan_identity_override_updates(
        [
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl",
                source_id="t1",
                target_id="",
                manual_ittf_id="200100",
            ),
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl_damen",
                source_id="d1",
                target_id="",
                manual_ittf_id="200200",
            ),
        ],
        [],
        context=ctx,
    )
    assert not ok_plan.errors
    assert not ok_plan.missing_ittf_ids
    assert len(ok_plan.appends) == 2

    # Raw-only ID passes and is tracked; missing ID is flagged.
    raw_missing = plan_identity_override_updates(
        [
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl",
                source_id="t1",
                target_id="",
                manual_ittf_id="300100",
            ),
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl_damen",
                source_id="d1",
                target_id="",
                manual_ittf_id="999888",
            ),
        ],
        [],
        context=ctx,
    )
    assert not raw_missing.errors
    assert raw_missing.raw_only_ittf_ids == ("300100",)
    assert raw_missing.missing_ittf_ids == ("999888",)

    # Sibling wtt_match 'no' is skipped when another row supplies manual_ittf_id.
    sib_plan = plan_identity_override_updates(
        [
            _review_row(
                review_type="wtt_match",
                source_system="ttbl",
                source_id="t1",
                target_id="111",
                decision="no",
            ),
            _review_row(
                review_type="wtt_match",
                source_system="ttbl",
                source_id="t1",
                target_id="222",
                decision="",
                manual_ittf_id="200100",
            ),
        ],
        [],
        context=ctx,
    )
    assert not sib_plan.errors
    assert sib_plan.skipped_redundant_no == 1
    assert len(sib_plan.appends) == 1
    assert sib_plan.appends[0]["target_ittf_id"] == "200100"

    # Bad manual_ittf_id values, gender mismatch, intra_league_dup, decision='no'.
    bad_plan = plan_identity_override_updates(
        [
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl",
                source_id="t1",
                manual_ittf_id="12.0",
            ),
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl",
                source_id="t1",
                manual_ittf_id="200200",
            ),
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl",
                source_id="t1",
                decision="no",
                manual_ittf_id="200100",
            ),
            _review_row(
                review_type="intra_league_dup",
                source_system="ttbl",
                source_id="t1",
                target_system="ttbl",
                target_id="t2",
                manual_ittf_id="200100",
            ),
            _review_row(
                review_type="manual_lookup",
                source_system="ttbl",
                source_id="t1",
                decision="yes",
            ),
            _review_row(
                review_type="wtt_match",
                source_system="ttbl",
                source_id="blk1",
                target_id="200100",
                manual_ittf_id="200100",
            ),
        ],
        [],
        context=ctx,
    )
    assert any("invalid manual_ittf_id" in e for e in bad_plan.errors)
    assert any("Gender mismatch" in e for e in bad_plan.errors)
    assert any("both decision='no'" in e for e in bad_plan.errors)
    assert any("intra_league_dup" in e for e in bad_plan.errors)
    assert any("does not use decision='yes'" in e for e in bad_plan.errors)
    assert any("Cannot link WTT-blocked" in e for e in bad_plan.errors)


def test_sync_include_unmatched_and_apply_fetch_missing(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    dbt_dir = tmp_path / "dbt"
    manifest = _write_manifest(
        dbt_dir,
        {
            "test.tt_stats.warn_wtt": {
                "resource_type": "test",
                "name": "warn_int_player_identity_unmatched_candidates",
                "config": {"enabled": True},
                "compiled_code": "select 'wtt_empty' as m where false",
            },
            "test.tt_stats.warn_cross": {
                "resource_type": "test",
                "name": "warn_int_player_identity_cross_league_candidates",
                "config": {"enabled": True},
                "compiled_code": "select 'cross_empty' as m where false",
            },
        },
    )
    run_results = dbt_dir / "target" / "run_results.json"
    run_results.write_text("{}", encoding="utf-8")
    overrides_path = tmp_path / "player_identity_overrides.csv"
    _write_overrides(overrides_path, [])
    review_path = tmp_path / "player_identity_review.csv"

    conn = _FakeConn(
        identity_rows=[
            {
                "source_system": "ttbl",
                "source_priority": 1,
                "canonical_source_player_id": "t1",
                "ittf_id": None,
                "gender": "M",
                "is_wtt_blocked": False,
                "is_cross_league_linked": False,
                "anchor_source_system": "ttbl",
                "anchor_source_player_id": "t1",
            },
            {
                "source_system": "ttbl_damen",
                "source_priority": 2,
                "canonical_source_player_id": "d_done",
                "ittf_id": "555555",
                "gender": "F",
                "is_wtt_blocked": False,
                "is_cross_league_linked": False,
                "anchor_source_system": "ttbl_damen",
                "anchor_source_player_id": "d_done",
            },
        ],
        unmatched_rows=[
            {
                "source_system": "ttbl",
                "canonical_source_player_id": "t1",
                "source_full_name": "Manual Lookup Player",
                "source_name_ja": None,
                "source_country_code_ioc": "GER",
                "source_dob": None,
                "gender": "M",
            }
        ],
    )
    sync_res = sync_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        manifest_path=manifest,
        run_results_path=run_results,
        include_unmatched=True,
        conn=conn,  # type: ignore[arg-type]
    )
    assert sync_res.manual_lookup_rows == 1

    # Add a typed manual_ittf_id on t1 plus an already-matched d_done row.
    rows = read_review_csv(review_path)
    rows[0]["manual_ittf_id"] = "777666"
    done_row = _review_row(
        review_type="manual_lookup",
        source_system="ttbl_damen",
        source_id="d_done",
        target_id="",
        manual_ittf_id="555555",
    )
    review_path.write_bytes(render_review_csv([*rows, done_row]))

    # Refresh WITHOUT include_unmatched keeps unapplied t1 and drops matched d_done.
    refresh_res = sync_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        manifest_path=manifest,
        run_results_path=run_results,
        include_unmatched=False,
        conn=conn,  # type: ignore[arg-type]
    )
    assert refresh_res.manual_lookup_rows == 1
    kept = read_review_csv(review_path)
    assert kept[0]["source_id"] == "t1"
    assert kept[0]["manual_ittf_id"] == "777666"

    # Without --fetch-missing, apply refuses and prints PLAYER_IDS command.
    with pytest.raises(RuntimeError, match='PLAYER_IDS="777666"'):
        apply_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
            conn=conn,  # type: ignore[arg-type]
        )

    # Dry-run with --fetch-missing never calls fetcher.
    called: list[list[str]] = []

    def _record_fetch(ids: list[str]) -> int:
        called.append(ids)
        return 0

    caplog.set_level(logging.INFO)
    apply_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        dry_run=True,
        fetch_missing=True,
        conn=conn,  # type: ignore[arg-type]
        fetch_players_fn=_record_fetch,
    )
    assert not called
    assert any("would fetch" in rec.message for rec in caplog.records)

    # Empty WTT response after fetch refuses to write unknown_target_ittf_id.
    with pytest.raises(RuntimeError, match="WTT returned no profile"):
        apply_identity_review_csv(
            review_csv_path=review_path,
            overrides_csv_path=overrides_path,
            fetch_missing=True,
            conn=conn,  # type: ignore[arg-type]
            fetch_players_fn=_record_fetch,
        )
    assert called == [["777666"]]
    assert read_overrides_csv(overrides_path)[0] == []

    # Successful fetch adds raw profile with matching gender -> writes override.
    def _fake_fetch(ids: list[str]) -> int:
        called.append(ids)
        conn.raw_wtt_rows.append({"ittf_id": "777666", "gender": "M"})
        return 0

    res = apply_identity_review_csv(
        review_csv_path=review_path,
        overrides_csv_path=overrides_path,
        fetch_missing=True,
        conn=conn,  # type: ignore[arg-type]
        fetch_players_fn=_fake_fetch,
    )
    assert res.added_rows == 1
    assert res.fetched_ittf_ids == ("777666",)
    assert any("make dbt-build" in rec.message for rec in caplog.records)
    written, _, _ = read_overrides_csv(overrides_path)
    assert written[0]["target_ittf_id"] == "777666"

    # Other validation error blocks fetcher from running at all.
    bad_review = tmp_path / "bad_review.csv"
    bad_review.write_bytes(
        render_review_csv(
            [
                _review_row(
                    review_type="manual_lookup",
                    source_system="ttbl",
                    source_id="t1",
                    manual_ittf_id="888999",
                ),
                _review_row(
                    review_type="manual_lookup",
                    source_system="ttbl",
                    source_id="t1",
                    manual_ittf_id="bad",
                ),
            ]
        )
    )
    called.clear()
    with pytest.raises(RuntimeError, match="validation error"):
        apply_identity_review_csv(
            review_csv_path=bad_review,
            overrides_csv_path=overrides_path,
            fetch_missing=True,
            conn=conn,  # type: ignore[arg-type]
            fetch_players_fn=_record_fetch,
        )
    assert not called


def test_format_birth_date_or_year_and_id_sort_key() -> None:
    assert _format_birth_date_or_year("1995-10-09", 1995) == "1995-10-09"
    assert _format_birth_date_or_year(None, 1995) == "1995"
    assert _format_birth_date_or_year("", "2001") == "2001"
    assert _format_birth_date_or_year(None, True) == ""
    assert _format_birth_date_or_year(None, 1850) == ""
    assert _format_birth_date_or_year(None, "not-a-year") == ""

    assert _id_sort_key("4294") < _id_sort_key("10005")
    assert _id_sort_key("10005") < _id_sort_key("abc")


def test_birth_year_fallback_and_numeric_tiebreak_in_review_rows() -> None:
    wtt_row = _build_wtt_review_row(
        {
            "source_system": "pl_superliga",
            "canonical_source_player_id": "4420",
            "source_full_name": "Manush Utpalbhai SHAH",
            "source_country_code_ioc": "IND",
            "source_dob": None,
            "source_birth_year": 2001,
            "candidate_ittf_id": "133881",
            "candidate_wtt_name": "SHAH Manush",
            "candidate_wtt_country": "IND",
            "candidate_wtt_dob": "2001-03-24",
            "gender": "M",
            "match_reason": "name_subset",
            "same_country": True,
        }
    )
    assert wtt_row["source_dob"] == "2001"
    assert wtt_row["target_dob"] == "2001-03-24"

    cross_row = _build_cross_league_review_row(
        {
            "higher_source_system": "ttbl",
            "higher_player_id": "ttbl-1",
            "higher_full_name": "Jakub Dyjas",
            "higher_dob": "1995-10-09",
            "higher_birth_year": None,
            "higher_country_ioc": "POL",
            "higher_ittf_id": "",
            "lower_source_system": "pl_superliga",
            "lower_player_id": "4294",
            "lower_full_name": "Jakub DYJAS",
            "lower_dob": None,
            "lower_birth_year": 1995,
            "lower_country_ioc": "POL",
            "lower_ittf_id": "",
            "lower_cluster_size": 1,
            "gender": "M",
            "match_reason": "name_tokens",
            "suggested_action": "link_lower_to_higher",
        }
    )
    assert cross_row["source_dob"] == "1995"
    assert cross_row["target_dob"] == "1995-10-09"

    intra_row = _build_intra_league_review_row(
        "pl_superliga",
        {
            "player_1_id": "10005",
            "player_1_name": "Manush SHAH",
            "player_1_country": "IND",
            "player_2_id": "4294",
            "player_2_name": "Manush Utpalbhai SHAH",
            "player_2_country": "IND",
            "gender": "M",
            "fuzzy_match_reason": "name_subset",
        },
        profiles={
            "10005": {"birth_year": 2001, "country_code": "IND", "source_id_count": 1},
            "4294": {"birth_year": 2001, "country_code": "IND", "source_id_count": 1},
        },
        override_sources=set(),
        override_targets=set(),
    )
    # Equal ranks break numerically: smaller ID 4294 stays on keep (target) side.
    assert intra_row["target_id"] == "4294"
    assert intra_row["source_id"] == "10005"
    assert intra_row["source_dob"] == "2001"
    assert intra_row["target_dob"] == "2001"
    assert "birth_year=2001" in intra_row["source_details"]
