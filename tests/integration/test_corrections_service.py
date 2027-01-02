"""Integration tests for ``tt_stats.corrections`` repository, snapshot, and importer.

Runs against ``tt_stats_test`` (never touching the collected application DB).
"""

from __future__ import annotations

import json
import logging
import traceback
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.corrections import (
    CORRECTION_TABLES,
    SNAPSHOT_FORMAT_VERSION,
    CorrectionConflictError,
    CorrectionError,
    CorrectionNotFoundError,
    CorrectionValidationError,
    SnapshotGuardError,
    count_corrections,
    export_snapshot,
    get_correction,
    guard_corrections,
    list_change_log,
    list_corrections,
    reactivate_correction,
    restore_snapshot,
    revert_correction,
    save_correction,
)
from tt_stats.corrections.import_seeds import import_override_seeds

pytestmark = pytest.mark.integration


def _write_synthetic_seeds(seeds_dir: Path) -> None:
    """Create a complete miniature set of all 8 override CSVs for round-trip tests."""
    seeds_dir.mkdir(parents=True, exist_ok=True)
    (seeds_dir / "player_identity_overrides.csv").write_text(
        "source_system,source_player_id,target_ittf_id,target_source_system,"
        "target_source_player_id,notes\n"
        "ttbl,p-old,,ttbl,p-new,intra merge\n"
        "ttbl_damen,pd-1,119585,,,wtt match\n"
        "tleague,tl-1,NONE,NONE,NONE,dual block\n",
        encoding="utf-8",
    )
    (seeds_dir / "player_profile_overrides.csv").write_text(
        "ittf_id,source_system,source_player_id,player_name,country_code,"
        "dob,hand,grip,style,notes\n"
        "100001,,,Copied Player,GER,1990-01-01,Right,,,\n"
        "210921,,,Yuka KANEYOSHI,JPN,1998-01-02,,,Defender,Manual style override\n"
        ",ttbl,ttbl-p1,Thomas Maynard,ENG,1992-03-04,Right,Shakehand,Attacker,\n"
        "333333,,,Manual Dob Player,FRA,1999-11-12,,,,verified birth date\n",
        encoding="utf-8",
    )
    (seeds_dir / "event_sponsors_manual.csv").write_text(
        "event_id,ball_sponsor,table_sponsor,start_date,event_name,table_sponsor_source\n"
        "2345,DHS,San-Ei,2021-07-23,Tokyo 2020,manual\n"
        "2410,,Butterfly,2021-02-28,Doha 2021,gemini_youtube\n",
        encoding="utf-8",
    )
    (seeds_dir / "ttbl_match_score_overrides.csv").write_text(
        "rubber_id,match_id,rubber_index,overall_scores,results_game_scores,"
        "result_code,notes\n"
        "rub-1,tie-1,1,3-1,OMIT,PLAYED,corrupted set scores\n",
        encoding="utf-8",
    )
    (seeds_dir / "ttbl_damen_match_score_overrides.csv").write_text(
        "rubber_id,meeting_id,rubber_index,overall_scores,results_game_scores,"
        "result_code,notes\n"
        "dam-1,16050630,3,,,WO,Bajor walkover\n",
        encoding="utf-8",
    )
    (seeds_dir / "tleague_match_score_overrides.csv").write_text(
        "rubber_id,tie_id,rubber_number,overall_scores,results_game_scores,"
        "result_code,notes\n"
        '777:2,777,2,,"11-5,11-5,11-5",,score typo\n',
        encoding="utf-8",
    )
    (seeds_dir / "match_score_overrides.csv").write_text(
        "event_id,document_code,overall_scores,results_game_scores,notes\n"
        "2615,TTEWSINGLES-----------CON2000200----------,0-3 WO,,missing WO suffix\n",
        encoding="utf-8",
    )
    (seeds_dir / "match_format_overrides.csv").write_text(
        "override_id,event_id,discipline,is_team_rubber,round_code,document_code,"
        "match_format,best_of,scheduled_games,scoring_rule,notes\n"
        "tokyo_2020_singles,2345,singles,false,,,best_of_7,7,,games_won,Olympic bo7\n",
        encoding="utf-8",
    )


def test_repository_idempotent_save_replace_revert_reactivate_and_privacy(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Repository saves idempotently, edits transactionally, and never leaks DOBs."""
    snap = tmp_path / "snapshot.json"
    caplog.set_level(logging.INFO)
    secret_dob = date(1996, 8, 22)

    # First save inserts and exports snapshot.json with 0o600 permissions.
    r1 = save_correction(
        db_connection,
        "player_profile",
        {
            "ittf_id": "210921",
            "dob": secret_dob,
            "style": "Defender",
            "note": "verified",
        },
        snapshot_path=snap,
    )
    assert r1.action == "inserted"
    assert r1.changed is True
    assert snap.exists()
    assert (snap.stat().st_mode & 0o777) == 0o600

    # Exact DOB must never appear in Python logs or Postgres change_log.
    assert secret_dob.isoformat() not in caplog.text
    logs = list_change_log(db_connection, table_name="player_profile")
    assert len(logs) == 1
    assert logs[0]["after_row"]["dob"] == "[redacted]"

    # Saving identical values is a no-op (no new row, no extra change_log row).
    r2 = save_correction(
        db_connection,
        "player_profile",
        {
            "ittf_id": "210921",
            "dob": secret_dob,
            "style": "Defender",
            "note": "verified",
        },
        snapshot_path=snap,
    )
    assert r2.action == "noop"
    assert r2.changed is False
    assert r2.correction_id == r1.correction_id
    assert len(list_change_log(db_connection, table_name="player_profile")) == 1

    # Mixed-key player_profile must raise CorrectionValidationError (never noop!).
    with pytest.raises(CorrectionValidationError, match="either ittf_id"):
        save_correction(
            db_connection,
            "player_profile",
            {
                "ittf_id": "210921",
                "source_system": "ttbl",
                "source_player_id": "p1",
                "dob": secret_dob,
                "style": "Defender",
                "note": "verified",
            },
            snapshot_path=snap,
        )

    # Non-ITTF player_profile supports insert -> noop -> replace cleanly.
    s1 = save_correction(
        db_connection,
        "player_profile",
        {"source_system": "ttbl", "source_player_id": "p-nonwtt", "hand": "Left"},
        snapshot_path=snap,
    )
    assert s1.action == "inserted"
    s2 = save_correction(
        db_connection,
        "player_profile",
        {"source_system": "ttbl", "source_player_id": "p-nonwtt", "hand": "Left"},
        snapshot_path=snap,
    )
    assert s2.action == "noop"
    s3 = save_correction(
        db_connection,
        "player_profile",
        {"source_system": "ttbl", "source_player_id": "p-nonwtt", "hand": "Right"},
        snapshot_path=snap,
    )
    assert s3.action == "replaced"

    # Editing payload reverts old row and inserts new row in one transaction.
    r3 = save_correction(
        db_connection,
        "player_profile",
        {
            "ittf_id": "210921",
            "dob": secret_dob,
            "hand": "Left",
            "style": "Defender",
            "note": "added hand",
        },
        snapshot_path=snap,
    )
    assert r3.action == "replaced"
    assert r3.previous_correction_id == r1.correction_id
    assert r3.correction_id != r1.correction_id
    old_row = get_correction(db_connection, "player_profile", r1.correction_id)
    assert old_row is not None
    assert old_row["status"] == "reverted"

    # Reactivating old row while r3 is active raises CorrectionConflictError.
    with pytest.raises(CorrectionConflictError):
        reactivate_correction(
            db_connection,
            "player_profile",
            r1.correction_id,
            snapshot_path=snap,
        )

    # Revert r3 (idempotent on repeat), then reactivate r1 (idempotent on repeat).
    rev1 = revert_correction(
        db_connection, "player_profile", r3.correction_id, snapshot_path=snap
    )
    assert rev1.action == "reverted"
    assert rev1.changed is True
    rev2 = revert_correction(
        db_connection, "player_profile", r3.correction_id, snapshot_path=snap
    )
    assert rev2.action == "noop"
    assert rev2.changed is False

    re1 = reactivate_correction(
        db_connection, "player_profile", r1.correction_id, snapshot_path=snap
    )
    assert re1.action == "reactivated"
    assert re1.changed is True
    re2 = reactivate_correction(
        db_connection, "player_profile", r1.correction_id, snapshot_path=snap
    )
    assert re2.action == "noop"
    assert re2.changed is False

    # Missing correction_id raises CorrectionNotFoundError.
    with pytest.raises(CorrectionNotFoundError):
        revert_correction(db_connection, "player_profile", 999_999, snapshot_path=snap)

    # Invalid CheckViolation WITH a raw DOB must NEVER leak DOB into __cause__,
    # formatted traceback, or logs.
    bad_dob = date(1993, 4, 15)
    with pytest.raises(CorrectionValidationError) as exc_info:
        save_correction(
            db_connection,
            "player_profile",
            {"ittf_id": "210922", "dob": bad_dob, "hand": "InvalidHand"},
            snapshot_path=snap,
        )
    assert exc_info.value.__cause__ is None
    tb_text = "".join(
        traceback.format_exception(
            type(exc_info.value), exc_info.value, exc_info.value.__traceback__
        )
    )
    assert bad_dob.isoformat() not in tb_text
    assert bad_dob.isoformat() not in str(exc_info.value)
    assert bad_dob.isoformat() not in caplog.text
    assert secret_dob.isoformat() not in caplog.text

    # Missing required NOT NULL fields and out-of-range smallint raise validation error.
    with pytest.raises(CorrectionValidationError, match="Missing required"):
        save_correction(
            db_connection,
            "event_sponsor",
            {"table_sponsor": "DHS"},
            snapshot_path=snap,
        )
    with pytest.raises(CorrectionValidationError, match="NumericValueOutOfRange"):
        save_correction(
            db_connection,
            "league_match_score",
            {
                "source_system": "ttbl",
                "match_key": "r-overflow",
                "tie_id": "t-1",
                "rubber_ordinal": 99_999,
                "result_code": "WO",
                "note": "overflow test",
            },
            snapshot_path=snap,
        )


def test_repository_outer_transaction_audit_reset_and_format_conflicts(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Verify promote GUC reset, auto_export outer-tx guard, and format conflicts."""
    snap = tmp_path / "snapshot.json"

    # auto_export=True inside an outer transaction is rejected cleanly.
    with (
        pytest.raises(CorrectionError, match="already-open outer transaction"),
        db_connection.transaction(),
    ):
        save_correction(
            db_connection,
            "event_sponsor",
            {"event_id": 7001, "table_sponsor": "DHS"},
            auto_export=True,
            snapshot_path=snap,
        )

    # Inside an outer transaction, audit_action="promote" must NOT bleed into
    # the next save_correction call with audit_action=None.
    with db_connection.transaction():
        save_correction(
            db_connection,
            "player_profile",
            {"ittf_id": "888001", "hand": "Left", "note": "promoted"},
            auto_export=False,
            audit_action="promote",
        )
        save_correction(
            db_connection,
            "player_profile",
            {"ittf_id": "888002", "hand": "Right", "note": "normal insert"},
            auto_export=False,
        )
    p_logs = list_change_log(db_connection, table_name="player_profile")
    actions_by_key = {log["row_key"]: log["action"] for log in p_logs}
    assert actions_by_key["ittf|888001"] == "promote"
    assert actions_by_key["ittf|888002"] == "insert"

    # wtt_match_format scope & document_code conflicts raise CorrectionConflictError.
    save_correction(
        db_connection,
        "wtt_match_format",
        {
            "override_id": "fmt_a",
            "event_id": 4001,
            "discipline": "singles",
            "is_team_rubber": False,
            "match_format": "best_of_7",
            "best_of": 7,
            "scoring_rule": "games_won",
            "note": "primary",
        },
        snapshot_path=snap,
    )
    with pytest.raises(CorrectionConflictError):
        save_correction(
            db_connection,
            "wtt_match_format",
            {
                "override_id": "fmt_b",
                "event_id": 4001,
                "discipline": "singles",
                "is_team_rubber": False,
                "match_format": "best_of_5",
                "best_of": 5,
                "scoring_rule": "games_won",
                "note": "shadowing scope",
            },
            snapshot_path=snap,
        )


def test_import_export_reset_guard_and_restore_full_round_trip(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Import, mutate, export, wipe, guard block, and restore give exact parity."""
    seeds_dir = tmp_path / "seeds"
    snap = tmp_path / "snapshot.json"
    _write_synthetic_seeds(seeds_dir)

    upstream_profiles = {
        ("ittf", "100001"): ("1990-01-01", "Right", "", ""),
        ("ittf", "210921"): ("1998-01-02", "Right", "Shakehand", "Attacker"),
        ("ttbl", "ttbl-p1"): ("1992-03-04", "", "", ""),
    }

    # 1. Dry-run reports exact counts without writing anything to Postgres.
    dry = import_override_seeds(
        db_connection,
        seeds_dir=seeds_dir,
        snapshot_path=snap,
        apply=False,
        upstream_profiles=upstream_profiles,
    )
    assert dry.dry_run is True
    assert dry.total_candidates == 13
    assert dry.total_inserted == 13
    assert not snap.exists()
    assert sum(v["total"] for v in count_corrections(db_connection).values()) == 0

    # 2. Apply writes all 13 rows and creates snapshot.json.
    applied = import_override_seeds(
        db_connection,
        seeds_dir=seeds_dir,
        snapshot_path=snap,
        apply=True,
        upstream_profiles=upstream_profiles,
    )
    assert applied.dry_run is False
    assert applied.total_inserted == 13
    assert applied.wrote_snapshot is True
    assert snap.exists()

    # Verify profile warehouse-copy filtering stripped copied DOBs and kept manual DOB.
    profiles = list_corrections(db_connection, "player_profile")
    by_ittf = {r["ittf_id"]: r for r in profiles if r["ittf_id"]}
    assert by_ittf["210921"]["dob"] is None
    assert by_ittf["210921"]["style"] == "Defender"
    assert by_ittf["333333"]["dob"] == date(1999, 11, 12)

    # 3. Re-running apply is 100% idempotent.
    second = import_override_seeds(
        db_connection,
        seeds_dir=seeds_dir,
        snapshot_path=snap,
        apply=True,
        upstream_profiles=upstream_profiles,
    )
    assert second.total_inserted == 0
    assert second.total_replaced == 0
    assert second.total_already_present == 13

    # 4. Add a dismissal and a revert so active + reverted rows both round-trip.
    d_res = save_correction(
        db_connection,
        "dismissal",
        {
            "check_name": "players_possible_duplicates",
            "source_system": "ttbl",
            "item_key": "id-a|id-b",
            "note": "confirmed distinct",
        },
        snapshot_path=snap,
    )
    revert_correction(
        db_connection, "dismissal", d_res.correction_id, snapshot_path=snap
    )

    # Capture pre-reset state across all 7 tables + change_log.
    before_tables = {t: list_corrections(db_connection, t) for t in CORRECTION_TABLES}
    before_logs = list_change_log(db_connection, limit=500)

    # 5. Simulate `make db-reset` on corrections.* tables.
    db_connection.execute(
        """
        TRUNCATE
            corrections.player_identity,
            corrections.player_profile,
            corrections.event_sponsor,
            corrections.league_match_score,
            corrections.wtt_match_score,
            corrections.wtt_match_format,
            corrections.wtt_match_player,
            corrections.wtt_deduced_match,
            corrections.wtt_player_alias,
            corrections.dismissal,
            corrections.change_log
        RESTART IDENTITY;
        """
    )

    # 6. Guard MUST refuse dbt run while DB is empty and snapshot has rows.
    with pytest.raises(SnapshotGuardError, match="corrections tables are empty"):
        guard_corrections(db_connection, snapshot_path=snap)

    # 7. Restore brings back exact rows, timestamps, IDs, and change_log.
    restored = restore_snapshot(db_connection, snapshot_path=snap, force=False)
    assert restored.total_restored_rows == 14
    assert restored.change_log_count == len(before_logs)

    for tbl in CORRECTION_TABLES:
        assert list_corrections(db_connection, tbl) == before_tables[tbl]

    # list_change_log supports filtering by table_name="snapshot".
    snap_logs = list_change_log(db_connection, table_name="snapshot")
    assert len(snap_logs) == 1
    assert snap_logs[0]["action"] == "restore"

    after_logs = list_change_log(db_connection, limit=500)
    assert len(after_logs) == len(before_logs) + 1
    assert after_logs[1:] == before_logs

    # Guard immediately after restore passes cleanly without a noisy WARNING.
    caplog.clear()
    caplog.set_level(logging.WARNING)
    post_restore_guard = guard_corrections(db_connection, snapshot_path=snap)
    assert post_restore_guard.status == "ok"
    assert post_restore_guard.synced_snapshot is True
    assert not caplog.records

    # 8. Non-empty restore without --force is refused; --force succeeds.
    with pytest.raises(SnapshotGuardError, match="not empty"):
        restore_snapshot(db_connection, snapshot_path=snap, force=False)
    forced = restore_snapshot(db_connection, snapshot_path=snap, force=True)
    assert forced.total_restored_rows == 14

    # 9. Sequences were reset past MAX(id): inserting new rows never collides.
    max_row = db_connection.execute(
        "SELECT max(correction_id) AS max_id FROM corrections.event_sponsor;"
    ).fetchone()
    assert max_row is not None
    post_save = save_correction(
        db_connection,
        "event_sponsor",
        {"event_id": 9999, "table_sponsor": "Stiga"},
        snapshot_path=snap,
    )
    assert post_save.correction_id == max_row["max_id"] + 1


def test_change_log_is_newest_first_when_the_clock_steps_back(
    db_connection: Connection[Any],
) -> None:
    """The WSL clock steps back now and then. The order must not follow it."""
    for row_key, changed_at in (
        ("first", "2026-01-01 12:00:01+00"),
        ("second", "2026-01-01 12:00:00+00"),
    ):
        db_connection.execute(
            """
            INSERT INTO corrections.change_log (
                table_name, action, row_key, changed_at
            )
            VALUES ('dismissal', 'insert', %s, %s);
            """,
            (row_key, changed_at),
        )

    for table_name in (None, "dismissal"):
        logs = list_change_log(db_connection, table_name=table_name, limit=2)
        assert [log["row_key"] for log in logs] == ["second", "first"]


def test_import_atomicity_and_duplicate_csv_keys(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Import rejects duplicate keys and rolls back completely on mid-import error."""
    seeds_dir = tmp_path / "seeds"
    snap = tmp_path / "snapshot.json"
    _write_synthetic_seeds(seeds_dir)

    # Inject a duplicate key in event_sponsors_manual.csv.
    (seeds_dir / "event_sponsors_manual.csv").write_text(
        "event_id,ball_sponsor,table_sponsor,start_date,event_name,table_sponsor_source\n"
        "2345,DHS,San-Ei,2021-07-23,Tokyo 2020,manual\n"
        "2345,Butterfly,DHS,2021-07-23,Tokyo 2020,manual\n",
        encoding="utf-8",
    )
    with pytest.raises(CorrectionValidationError, match="Duplicate key"):
        import_override_seeds(
            db_connection,
            seeds_dir=seeds_dir,
            snapshot_path=snap,
            apply=False,
            filter_warehouse_profile_copies=False,
        )

    # Restore valid sponsors, then break CSV #7 (match_score_overrides) with invalid
    # OMIT so DB CHECK fails late in --apply; rows from CSV #1..#6 MUST roll back.
    _write_synthetic_seeds(seeds_dir)
    (seeds_dir / "match_score_overrides.csv").write_text(
        "event_id,document_code,overall_scores,results_game_scores,notes\n"
        "2615,DOC-BAD,,OMIT,OMIT is invalid for WTT\n",
        encoding="utf-8",
    )
    with pytest.raises(CorrectionValidationError):
        import_override_seeds(
            db_connection,
            seeds_dir=seeds_dir,
            snapshot_path=snap,
            apply=True,
            filter_warehouse_profile_copies=False,
        )
    assert sum(v["total"] for v in count_corrections(db_connection).values()) == 0
    assert not snap.exists()


def test_guard_blocks_partial_truncate_reset_divergence_and_protects_restore_dob(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Guard blocks partial TRUNCATE, reset+edits divergence, and empty-log shrink."""
    snap = tmp_path / "snapshot.json"

    # Missing snapshot + empty DB -> OK (CI / fresh setup).
    res_empty = guard_corrections(db_connection, snapshot_path=snap)
    assert res_empty.status == "ok"
    assert not snap.exists()

    # Empty snapshot restores cleanly.
    empty_snap = tmp_path / "empty.json"
    export_snapshot(db_connection, snapshot_path=empty_snap, force_write=True)
    empty_restore = restore_snapshot(
        db_connection, snapshot_path=empty_snap, force=True
    )
    assert empty_restore.total_restored_rows == 0

    # Clean DB and populate 2 tables.
    db_connection.execute("TRUNCATE corrections.change_log RESTART IDENTITY;")
    save_correction(
        db_connection,
        "event_sponsor",
        {"event_id": 5001, "table_sponsor": "DHS"},
        snapshot_path=snap,
    )
    save_correction(
        db_connection,
        "dismissal",
        {
            "check_name": "players_possible_duplicates",
            "source_system": "ttbl",
            "item_key": "a|b",
            "note": "distinct",
        },
        snapshot_path=snap,
    )
    snap_bytes_before = snap.read_bytes()

    # Attack 1: single-table TRUNCATE (db_max_log_id == snap_max_log_id, rows missing).
    db_connection.execute("TRUNCATE corrections.event_sponsor RESTART IDENTITY;")
    with pytest.raises(SnapshotGuardError, match="unlogged TRUNCATE"):
        guard_corrections(db_connection, snapshot_path=snap)
    assert snap.read_bytes() == snap_bytes_before

    # Attack 2: full wipe + insert/edit until db_max_log_id > snap_max_log_id
    # (diverged lineage at snapshot tip log_id).
    db_connection.execute(
        "TRUNCATE corrections.dismissal, corrections.change_log RESTART IDENTITY;"
    )
    for eid in (6001, 6002, 6003, 6004):
        save_correction(
            db_connection,
            "event_sponsor",
            {"event_id": eid, "table_sponsor": "Nittaku"},
            auto_export=False,
        )
    with pytest.raises(SnapshotGuardError, match="diverged"):
        guard_corrections(db_connection, snapshot_path=snap)
    assert snap.read_bytes() == snap_bytes_before

    # Attack 3: snapshot with data rows and empty change_log (max_log_id = 0)
    # vs DB missing rows -> shrinkage guard blocks.
    no_log_snap = tmp_path / "no_log.json"
    snap_data = json.loads(snap_bytes_before.decode("utf-8"))
    snap_data["change_log"] = []
    no_log_snap.write_text(json.dumps(snap_data), encoding="utf-8")
    with pytest.raises(SnapshotGuardError, match="shrank"):
        guard_corrections(db_connection, snapshot_path=no_log_snap)

    # Direct psql edit on intact lineage -> guard syncs when sync_stale=True,
    # skips when sync_stale=False.
    restore_snapshot(db_connection, snapshot_path=snap, force=True)
    db_connection.execute(
        "INSERT INTO corrections.event_sponsor (event_id, table_sponsor) "
        "VALUES (5009, 'Butterfly');"
    )
    res_nosync = guard_corrections(db_connection, snapshot_path=snap, sync_stale=False)
    assert res_nosync.synced_snapshot is False
    res_sync = guard_corrections(db_connection, snapshot_path=snap, sync_stale=True)
    assert res_sync.synced_snapshot is True
    assert res_sync.db_data_rows == 3

    # Corrupt player_profile row in snapshot with a real DOB must NOT leak DOB on error.
    sample_dob = "1991-06-25"
    bad_snap = tmp_path / "bad_dob.json"
    bad_payload: dict[str, Any] = {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "tables": {t: [] for t in CORRECTION_TABLES},
        "change_log": [],
    }
    bad_payload["tables"]["player_profile"].append(
        {
            "correction_id": 1,
            "ittf_id": "210921",
            "source_system": None,
            "source_player_id": None,
            "dob": sample_dob,
            "hand": "InvalidHand",
            "grip": None,
            "style": None,
            "status": "active",
            "note": None,
            "created_at": "2026-12-19T00:00:00+00:00",
            "updated_at": "2026-12-19T00:00:00+00:00",
        }
    )
    bad_snap.write_text(json.dumps(bad_payload), encoding="utf-8")
    with pytest.raises(SnapshotGuardError) as restore_exc:
        restore_snapshot(db_connection, snapshot_path=bad_snap, force=True)
    assert restore_exc.value.__cause__ is None
    assert sample_dob not in str(restore_exc.value)


def test_wtt_match_player_and_deduced_match_lifecycle(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Migration 039 tables support save, validation, revert, reactivate, and backup."""
    snap = tmp_path / "m039_snapshot.json"

    mp_res = save_correction(
        db_connection,
        "wtt_match_player",
        {
            "event_id": 2345,
            "document_code": "TTEMSINGLES-----------R256000500----------",
            "player_side": 1,
            "wrong_player_id": 116936,
            "correct_player_id": 119463,
            "note": "Wrong namesake ITTF ID on Tokyo 2020 R256",
        },
        snapshot_path=snap,
    )
    assert mp_res.action == "inserted"
    assert mp_res.row_key == "2345|TTEMSINGLES-----------R256000500----------|p1"

    dm_res = save_correction(
        db_connection,
        "wtt_deduced_match",
        {
            "event_id": 2473,
            "document_code": "TTEWSINGLES-----------R32-000100----------",
            "gender_category": "women",
            "raw_round_token": "R32-",
            "match_date": "2021-09-05",
            "match_format": "best_of_7",
            "best_of": 7,
            "p1_player_id": 111656,
            "p2_player_id": 137427,
            "winner_side": 1,
            "note": "Bracket-deduced 2021 African Championships WS R32",
        },
        snapshot_path=snap,
    )
    assert dm_res.action == "inserted"
    assert dm_res.row_key == "2473|TTEWSINGLES-----------R32-000100----------"

    # Reject invalid CHECK constraints (same player IDs, invalid winner_side/format).
    with pytest.raises(CorrectionValidationError):
        save_correction(
            db_connection,
            "wtt_match_player",
            {
                "event_id": 2345,
                "document_code": "TTEMSINGLES-----------R256000500----------",
                "player_side": 2,
                "wrong_player_id": 105508,
                "correct_player_id": 105508,
                "note": "Self-override must fail",
            },
            snapshot_path=snap,
        )

    with pytest.raises(CorrectionValidationError):
        save_correction(
            db_connection,
            "wtt_deduced_match",
            {
                "event_id": 2473,
                "document_code": "TTEWSINGLES-----------R32-000200----------",
                "gender_category": "women",
                "raw_round_token": "R32-",
                "match_date": "2021-09-05",
                "match_format": "best_of_7",
                "best_of": 5,
                "p1_player_id": 111656,
                "p2_player_id": 137427,
                "winner_side": 1,
                "note": "Mismatched best_of must fail",
            },
            snapshot_path=snap,
        )

    # Revert, reactivate, and full snapshot restore round-trip for both tables.
    for tbl, cid in (
        ("wtt_match_player", mp_res.correction_id),
        ("wtt_deduced_match", dm_res.correction_id),
    ):
        rev = revert_correction(db_connection, tbl, cid, snapshot_path=snap)
        assert rev.action == "reverted"
        react = reactivate_correction(db_connection, tbl, cid, snapshot_path=snap)
        assert react.action == "reactivated"

    restored = restore_snapshot(db_connection, snapshot_path=snap, force=True)
    assert restored.table_counts["wtt_match_player"] == 1
    assert restored.table_counts["wtt_deduced_match"] == 1


def test_wtt_player_alias_lifecycle_and_validation(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    snap = tmp_path / "snapshot_alias.json"
    res = save_correction(
        db_connection,
        "wtt_player_alias",
        {
            "alias_ittf_id": 205789,
            "canonical_ittf_id": 134910,
            "note": "Duplicate MDV ITTF IDs for Mohamed Shaffan Ismail",
        },
        snapshot_path=snap,
    )
    assert res.action == "inserted"
    assert res.row_key == "205789"

    with pytest.raises(CorrectionValidationError):
        save_correction(
            db_connection,
            "wtt_player_alias",
            {
                "alias_ittf_id": 134910,
                "canonical_ittf_id": 134910,
                "note": "Self alias must fail",
            },
            snapshot_path=snap,
        )

    rev = revert_correction(
        db_connection, "wtt_player_alias", res.correction_id, snapshot_path=snap
    )
    assert rev.action == "reverted"
    react = reactivate_correction(
        db_connection, "wtt_player_alias", res.correction_id, snapshot_path=snap
    )
    assert react.action == "reactivated"

    restored = restore_snapshot(db_connection, snapshot_path=snap, force=True)
    assert restored.table_counts["wtt_player_alias"] == 1


def test_player_profile_country_code_and_pre062_snapshot_guard(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Repository normalizes country_code and guard accepts pre-062 snapshots."""
    snap = tmp_path / "snapshot_cc.json"
    saved = save_correction(
        db_connection,
        "player_profile",
        {
            "ittf_id": "210921",
            "hand": "Left",
            "country_code": " jam ",
            "note": "Jamaica federation entry",
        },
        snapshot_path=snap,
    )
    row = get_correction(db_connection, "player_profile", saved.correction_id)
    assert row is not None
    assert row["country_code"] == "JAM"

    # Simulate a pre-062 snapshot missing country_code when DB country_code is NULL.
    db_connection.execute(
        "UPDATE corrections.player_profile "
        "SET country_code = NULL WHERE correction_id = %s;",
        (saved.correction_id,),
    )
    export_snapshot(db_connection, snapshot_path=snap)
    data = json.loads(snap.read_text(encoding="utf-8"))
    data["tables"]["player_profile"][0].pop("country_code", None)
    snap.write_text(json.dumps(data), encoding="utf-8")

    guard_res = guard_corrections(db_connection, snapshot_path=snap)
    assert guard_res.status == "ok"

    restored = restore_snapshot(db_connection, snapshot_path=snap, force=True)
    assert restored.table_counts["player_profile"] == 1
    restored_row = get_correction(db_connection, "player_profile", saved.correction_id)
    assert restored_row is not None
    assert restored_row["country_code"] is None
