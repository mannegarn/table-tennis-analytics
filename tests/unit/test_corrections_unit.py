"""Unit tests for ``tt_stats.corrections`` validation, profile filter, and snapshots."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from tt_stats.corrections.import_seeds import (
    _prepare_profile_candidates,
    _read_seed_csv,
)
from tt_stats.corrections.schema import (
    CORRECTION_TABLES,
    SNAPSHOT_FORMAT_VERSION,
    CorrectionValidationError,
    SnapshotGuardError,
    build_safe_row_key,
    clean_optional_bool,
    clean_optional_date,
    clean_optional_int,
    get_table_spec,
    validate_audit_action,
    validate_status,
)
from tt_stats.corrections.snapshot import (
    _deserialize_row,
    _read_snapshot_file,
    _verify_lineage_against_snapshot,
)


def test_clean_optional_date_validates_iso_and_hides_raw_value() -> None:
    assert clean_optional_date(None, field_name="dob") is None
    assert clean_optional_date("   ", field_name="dob") is None
    assert clean_optional_date("1995-03-14", field_name="dob") == date(1995, 3, 14)

    # Excel DD/MM/YYYY format must be rejected without echoing the raw date.
    with pytest.raises(CorrectionValidationError) as exc_info:
        clean_optional_date("13/11/2021", field_name="dob")
    assert "13/11/2021" not in str(exc_info.value)

    # Future DOB and pre-1900 DOB are rejected.
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    with pytest.raises(CorrectionValidationError) as future_exc:
        clean_optional_date(tomorrow, field_name="dob")
    assert tomorrow not in str(future_exc.value)

    with pytest.raises(CorrectionValidationError):
        clean_optional_date("1899-12-31", field_name="dob")


def test_scalar_parsers_and_safe_row_keys() -> None:
    assert clean_optional_int("42", field_name="event_id") == 42
    assert clean_optional_int("", field_name="event_id") is None
    with pytest.raises(CorrectionValidationError):
        clean_optional_int(True, field_name="event_id")
    with pytest.raises(CorrectionValidationError):
        clean_optional_int("12.0", field_name="event_id")

    assert clean_optional_bool("true", field_name="is_team_rubber") is True
    assert clean_optional_bool("FALSE", field_name="is_team_rubber") is False
    assert clean_optional_bool("", field_name="is_team_rubber") is None
    with pytest.raises(CorrectionValidationError):
        clean_optional_bool("yes", field_name="is_team_rubber")

    assert validate_status("ACTIVE") == "active"
    with pytest.raises(CorrectionValidationError):
        validate_status("deleted")

    assert validate_audit_action("promote") == "promote"
    assert validate_audit_action(None) is None
    with pytest.raises(CorrectionValidationError):
        validate_audit_action("restore")

    key = build_safe_row_key(
        "player_profile",
        {"ittf_id": "210921", "dob": date(1994, 7, 19)},
    )
    assert key == "ittf|210921"
    assert "1994" not in key


def test_prepare_profile_candidates_filters_warehouse_copies() -> None:
    upstream = {
        ("ittf", "210921"): ("1998-01-02", "Right", "Shakehand", "Attacker"),
        ("ittf", "100001"): ("1990-05-06", "Left", "", ""),
        ("ttbl", "p-manual"): ("1992-03-04", "", "", ""),
    }
    csv_rows = [
        # Empty placeholder -> skipped_empty
        {
            "ittf_id": "999999",
            "source_system": "",
            "source_player_id": "",
            "dob": "",
            "hand": "",
            "grip": "",
            "style": "",
            "notes": "",
        },
        # Pure warehouse copy (DOB + hand copied) -> skipped_warehouse_copy
        {
            "ittf_id": "100001",
            "source_system": "",
            "source_player_id": "",
            "dob": "1990-05-06",
            "hand": "Left",
            "grip": "",
            "style": "",
            "notes": "",
        },
        # Copied DOB + genuine manual style override -> strips copied DOB, keeps style
        {
            "ittf_id": "210921",
            "source_system": "",
            "source_player_id": "",
            "dob": "1998-01-02",
            "hand": "",
            "grip": "",
            "style": "Defender",
            "notes": "Manual style override",
        },
        # Domestic player with copied DOB + manual hand/grip/style
        {
            "ittf_id": "",
            "source_system": "ttbl",
            "source_player_id": "p-manual",
            "dob": "1992-03-04",
            "hand": "Right",
            "grip": "Shakehand",
            "style": "Attacker",
            "notes": "",
        },
        # Genuine manual DOB not present upstream -> kept
        {
            "ittf_id": "333333",
            "source_system": "",
            "source_player_id": "",
            "dob": "2001-09-10",
            "hand": "",
            "grip": "",
            "style": "",
            "notes": "manual dob",
        },
    ]

    candidates, skipped_empty, skipped_copy = _prepare_profile_candidates(
        csv_rows, upstream
    )
    assert skipped_empty == 1
    assert skipped_copy == 1
    assert len(candidates) == 3
    assert candidates[0] == {
        "ittf_id": "210921",
        "source_system": None,
        "source_player_id": None,
        "dob": None,
        "hand": None,
        "grip": None,
        "style": "Defender",
        "note": "Manual style override",
    }
    assert candidates[1]["dob"] is None
    assert candidates[1]["hand"] == "Right"
    assert candidates[2]["ittf_id"] == "333333"
    assert candidates[2]["dob"] == "2001-09-10"

    # Mixed key (ittf_id + source_system) must raise instead of silently dropping.
    with pytest.raises(CorrectionValidationError, match="both ittf_id"):
        _prepare_profile_candidates(
            [
                {
                    "ittf_id": "210921",
                    "source_system": "ttbl",
                    "source_player_id": "p1",
                    "dob": "",
                    "hand": "Left",
                    "grip": "",
                    "style": "",
                    "notes": "",
                }
            ],
            upstream,
        )


def test_read_snapshot_file_rejects_corrupt_and_unredacted_dob(tmp_path: Path) -> None:
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(SnapshotGuardError):
        _read_snapshot_file(bad_json)

    wrong_ver = tmp_path / "wrong_ver.json"
    wrong_ver.write_text(
        json.dumps({"format_version": 99, "tables": {}, "change_log": []}),
        encoding="utf-8",
    )
    with pytest.raises(SnapshotGuardError, match="format_version"):
        _read_snapshot_file(wrong_ver)

    unredacted = tmp_path / "unredacted.json"
    unredacted.write_text(
        json.dumps(
            {
                "format_version": SNAPSHOT_FORMAT_VERSION,
                "tables": {t: [] for t in CORRECTION_TABLES},
                "change_log": [
                    {
                        "log_id": 1,
                        "table_name": "player_profile",
                        "action": "insert",
                        "row_key": "ittf|123",
                        "after_row": {"dob": "1994-07-19"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorrectionValidationError, match="unredacted DOB"):
        _read_snapshot_file(unredacted)


def test_read_seed_csv_rejects_bom_and_wrong_header(tmp_path: Path) -> None:
    bom_csv = tmp_path / "bom.csv"
    bom_csv.write_bytes(b"\xef\xbb\xbfa,b\n1,2\n")
    with pytest.raises(CorrectionValidationError, match="BOM"):
        _read_seed_csv(bom_csv, ("a", "b"))

    bad_hdr = tmp_path / "hdr.csv"
    bad_hdr.write_text("x,y\n1,2\n", encoding="utf-8")
    with pytest.raises(CorrectionValidationError, match="Unexpected header"):
        _read_seed_csv(bad_hdr, ("a", "b"))


def test_player_profile_country_code_schema_and_pre062_snapshot_compat(
    tmp_path: Path,
) -> None:
    """Older snapshot rows missing country_code deserialize and verify cleanly."""
    spec = get_table_spec("player_profile")
    assert "country_code" in spec.columns
    assert "country_code" in spec.payload_columns

    legacy_row = {
        "correction_id": 1,
        "ittf_id": "210921",
        "source_system": None,
        "source_player_id": None,
        "dob": None,
        "hand": "Left",
        "grip": None,
        "style": "Attacker",
        "status": "active",
        "note": "legacy export",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    deserialized = _deserialize_row(spec, legacy_row)
    assert deserialized["country_code"] is None

    db_tables: dict[str, list[dict[str, Any]]] = {t: [] for t in CORRECTION_TABLES}
    db_tables["player_profile"] = [{**legacy_row, "country_code": None}]
    db_logs: list[dict[str, Any]] = [
        {
            "log_id": 1,
            "table_name": "player_profile",
            "action": "insert",
            "row_key": "ittf|210921",
        }
    ]
    snap: dict[str, Any] = {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "tables": {
            t: ([dict(legacy_row)] if t == "player_profile" else [])
            for t in CORRECTION_TABLES
        },
        "change_log": db_logs,
    }
    assert (
        _verify_lineage_against_snapshot(
            db_tables, db_logs, snap, tmp_path / "snapshot.json"
        )
        is False
    )
