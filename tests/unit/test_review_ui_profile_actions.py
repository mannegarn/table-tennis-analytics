"""Unit tests for Step 7 player profile validation and DOB privacy helpers."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tt_stats.corrections.schema import CorrectionValidationError, clean_optional_date
from tt_stats.review_ui.profile_actions import (
    _note_contains_dob,
    format_profile_summary,
    parse_dob_strict,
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
