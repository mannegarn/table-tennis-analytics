"""Unit tests for Step 7 player profile validation and DOB privacy helpers."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from tt_stats.corrections.schema import CorrectionValidationError, clean_optional_date
from tt_stats.review_ui import profile_actions
from tt_stats.review_ui.profile_actions import (
    COUNTRY_CODE_RE,
    ProfileBatchRow,
    _note_contains_dob,
    _row_matches_saved_fix,
    _validate_player_profile_payload,
    edit_player_profile_correction,
    format_profile_summary,
    parse_dob_strict,
    save_player_profile_action,
    save_player_profiles_batch,
)


def test_parse_dob_strict_validation_and_zero_echo() -> None:
    """Valid ISO dates parse cleanly; invalid dates never echo raw input."""
    today = date(2026, 12, 19)

    ok_val, ok_err = parse_dob_strict("1998-05-17", today=today)
    assert ok_val == date(1998, 5, 17)
    assert ok_err is None

    blank_val, blank_err = parse_dob_strict("   ", today=today)
    assert blank_val is None
    assert blank_err is None

    none_val, none_err = parse_dob_strict(None, today=today)
    assert none_val is None
    assert none_err is None

    today_val, today_err = parse_dob_strict("2026-12-19", today=today)
    assert today_val == today
    assert today_err is None

    unicode_digits_dob = "\u0661\u0669\u0669\u0668-\u0660\u0665-\u0661\u0667"
    bad_cases = (
        ("17/05/1998", "ISO YYYY-MM-DD"),
        (unicode_digits_dob, "ISO YYYY-MM-DD"),
        ("1998-02-30", "valid calendar date"),
        ("1899-12-31", "1900-01-01"),
        ((today + timedelta(days=1)).isoformat(), "future"),
        ("1998-05-17\nDROP", "ISO YYYY-MM-DD"),
    )
    for raw_bad, expected_substr in bad_cases:
        val, err = parse_dob_strict(raw_bad, today=today)
        assert val is None
        assert err is not None
        assert expected_substr in err
        assert raw_bad not in err

    # schema.clean_optional_date also rejects non-ASCII digits and drops __cause__.
    for raw_bad in (unicode_digits_dob, "1998-02-30"):
        with pytest.raises(CorrectionValidationError) as exc_info:
            clean_optional_date(raw_bad, field_name="dob")
        assert raw_bad not in str(exc_info.value)
        assert exc_info.value.__cause__ is None


def test_note_contains_dob_guard() -> None:
    """Detect repeated DOB formats in notes while allowing unrelated dates."""
    dob_val = date(1998, 5, 17)
    for bad_note in (
        "Official bio 1998-05-17",
        "Confirmed 17.05.1998",
        "Born 17/05/1998",
        "DOB 05/17/1998",
        "ID 19980517",
        "5/17/1998",
    ):
        assert _note_contains_dob(bad_note, dob_val) is True

    assert _note_contains_dob("Checked WTT bio on 2026-12-19", dob_val) is False


def test_format_profile_summary_redacts_exact_dob() -> None:
    """Profile summaries show 'dob=set' and never expose the raw birth date."""
    raw_dob = "1996-11-23"
    summary = format_profile_summary(
        hand="Left",
        grip="Penhold",
        style="Attacker",
        dob=raw_dob,
    )
    assert summary == "hand=Left, grip=Penhold, style=Attacker, dob=set"
    assert raw_dob not in summary

    date_summary = format_profile_summary(dob=date(1996, 11, 23))
    assert date_summary == "dob=set"
    assert "1996" not in date_summary

    no_dob = format_profile_summary(hand="Right", dob=None)
    assert no_dob == "hand=Right"

    with_country = format_profile_summary(hand="Left", country_code="jam", dob=None)
    assert with_country == "hand=Left, country_code=JAM"
    assert format_profile_summary(country_code="kor") == "country_code=KOR"


def test_country_code_validation_batch_and_additive_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate 3-letter IOC codes, country-only saves, additive edits, and batches."""
    assert COUNTRY_CODE_RE.fullmatch("JAM") is not None
    assert COUNTRY_CODE_RE.fullmatch("jam") is None
    assert COUNTRY_CODE_RE.fullmatch("JA") is None

    conn = MagicMock()
    monkeypatch.setattr(
        profile_actions,
        "_resolve_player_sk_and_keys",
        lambda *_a, **_kw: (
            1001,
            ("ittf", "210921"),
            frozenset({("ittf", "210921")}),
            None,
        ),
    )
    active_rows: list[dict[str, object]] = []
    monkeypatch.setattr(
        profile_actions, "list_corrections", lambda *_a, **_kw: list(active_rows)
    )

    # Valid lowercase IOC code normalizes to uppercase and allows country-only override.
    payload, errs = _validate_player_profile_payload(
        conn, ittf_id_raw="210921", country_code_raw=" jam "
    )
    assert errs == ()
    assert payload is not None
    assert payload["country_code"] == "JAM"
    assert payload["hand"] is None

    # Invalid codes return the clear IOC error.
    for bad_cc in ("JA", "JAMA", "123", "J1M"):
        bad_payload, bad_errs = _validate_player_profile_payload(
            conn, ittf_id_raw="210921", country_code_raw=bad_cc
        )
        assert bad_payload is None
        assert len(bad_errs) == 1
        assert "Invalid country_code" in bad_errs[0]
        assert "expected 3-letter uppercase IOC code" in bad_errs[0]

    # Empty override requires at least one of the 5 profile fields.
    empty_payload, empty_errs = _validate_player_profile_payload(
        conn, ittf_id_raw="210921"
    )
    assert empty_payload is None
    assert "hand, grip, style, country_code, or dob" in empty_errs[0]

    # Save + additive edit carry country_code cleanly.
    saved_payloads: list[dict[str, Any]] = []

    def _fake_save(
        _conn: object, _tbl: str, p: dict[str, Any], **_kw: object
    ) -> object:
        saved_payloads.append(dict(p))
        active_rows[:] = [{"correction_id": 7, "status": "active", **p}]
        return SimpleNamespace(correction_id=7, changed=True, action="inserted")

    monkeypatch.setattr(profile_actions, "save_correction", _fake_save)
    save_res = save_player_profile_action(conn, ittf_id="210921", country_code="eng")
    assert save_res.ok
    assert "country_code=ENG" in save_res.message
    assert saved_payloads[-1]["country_code"] == "ENG"

    monkeypatch.setattr(
        profile_actions,
        "get_correction",
        lambda _c, _t, cid: dict(active_rows[0]) if cid == 7 else None,
    )
    edit_res = edit_player_profile_correction(
        conn, correction_id=7, hand="Left", country_code="kor"
    )
    assert edit_res.ok
    assert "hand=Left, country_code=KOR" in edit_res.message
    assert saved_payloads[-1]["country_code"] == "KOR"

    # Batch matching treats normalized country_code as unchanged and saves updates.
    existing = dict(active_rows[0])
    assert _row_matches_saved_fix(
        existing, ProfileBatchRow(correction_id=7, hand="Left", country_code="kor")
    )
    assert not _row_matches_saved_fix(
        existing, ProfileBatchRow(correction_id=7, hand="Left", country_code="jpn")
    )
    monkeypatch.setattr(profile_actions, "export_snapshot", lambda *_a, **_kw: None)
    batch_res, changed = save_player_profiles_batch(
        conn,
        [
            ProfileBatchRow(
                label="Test Player",
                correction_id=7,
                hand="Left",
                country_code="jpn",
            )
        ],
    )
    assert batch_res.ok
    assert changed == ()
    assert saved_payloads[-1]["country_code"] == "JPN"

    bad_batch_res, bad_changed = save_player_profiles_batch(
        conn,
        [
            ProfileBatchRow(
                label="Test Player",
                correction_id=7,
                hand="Left",
                country_code="12",
            )
        ],
    )
    assert not bad_batch_res.ok
    assert bad_changed == (0,)
    assert "Invalid country_code" in bad_batch_res.message
