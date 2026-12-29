"""Plain labels in the Review UI: column names, History changes, table cards."""

from __future__ import annotations

from pathlib import Path

import pytest

from tt_stats.review_ui import data as review_data
from tt_stats.review_ui.data import (
    _compute_log_diffs,
    _side_names_sql,
    describe_identity_fields,
    field_label,
    format_source_label,
)
from tt_stats.review_ui.identity_actions import ITTF_ID_RE


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("90051", True),  # the one 5-digit ID in the warehouse
        ("100001", True),
        ("228311", True),
        ("999999", True),  # room for new players
        ("9005", False),
        ("1000010", False),
        ("99999999", False),
        ("012345", False),
        ("12a456", False),
        ("12 456", False),
        ("123456\n", False),
        ("-12345", False),
        ("12345.0", False),
        ("\uff11\uff12\uff13\uff14\uff15\uff16", False),  # full-width digits
        ("NONE", False),  # NONE is handled before this check
    ],
)
def test_ittf_id_rule_accepts_only_5_or_6_digits(value: str, *, ok: bool) -> None:
    assert bool(ITTF_ID_RE.fullmatch(value)) is ok


_STATIC = Path(review_data.__file__).parent / "static"


def test_field_label_turns_column_names_into_words() -> None:
    assert field_label("target_ittf_id") == "Target ITTF ID"
    assert field_label("rubber_index") == "Rubber index"
    assert field_label("home_points") == "Home points"
    assert field_label("dob") == "DOB"
    assert field_label("wtt_match_format") == "WTT match format"
    assert field_label("note") == "Note"
    assert field_label("_") == "_"


def test_format_source_label_covers_known_sources_and_fallback() -> None:
    assert format_source_label("pl_superliga") == "PL Superliga"
    assert format_source_label("mltt") == "MLTT"
    assert format_source_label("jtta") == "JTTA"
    assert format_source_label("uk") == "UK"
    assert format_source_label("china") == "China"
    assert format_source_label("sweden") == "Sweden"
    assert format_source_label("results_ittf") == "ITTF Results"
    assert format_source_label("utt") == "UTT"
    assert format_source_label("ukraine") == "Ukraine"
    assert format_source_label("russia") == "Russia"
    assert format_source_label("korea") == "Korea"
    assert format_source_label("spain") == "Spain"
    assert format_source_label("multisport") == "Multi-Sport & Euro Majors"
    assert format_source_label("germany_dm") == "Germany DM"
    assert format_source_label("usa") == "USA"
    assert format_source_label("ettu") == "ETTU"
    assert format_source_label("tleague") == "T.League"
    assert format_source_label("ttbl_damen") == "TTBL Damen"
    assert format_source_label("future_league") == "FUTURE LEAGUE"


def test_describe_identity_fields_renders_missing_when_same_country_is_absent() -> None:
    base = {
        "review_type": "wtt_match",
        "match_reason": "dob",
        "source_name": "An Chzhekhen",
        "target_name": "AN Jaehyun",
        "source_dob": "1999-12-25",
        "target_dob": "1999-12-25",
        "source_country": "",
        "target_country": "KOR",
        "sibling_count": "1",
    }
    empty_country = describe_identity_fields({**base, "same_country": ""})
    none_country = describe_identity_fields({**base, "same_country": None})  # type: ignore[dict-item]
    false_missing_country = describe_identity_fields({**base, "same_country": "false"})
    expected = {
        "name": ("bad", "Differs"),
        "dob": ("good", "Matches"),
        "country": ("muted", "Missing"),
        "gender": None,
        "conflict": None,
    }
    assert empty_country == expected
    assert none_country == expected
    assert false_missing_country == expected


def test_history_hides_status_on_a_new_row_and_names_it_on_undo() -> None:
    new_row = _compute_log_diffs(None, {"status": "active", "note": "x"})
    assert [d.field for d in new_row] == ["note"]

    undo = _compute_log_diffs({"status": "active"}, {"status": "reverted"})
    assert [(d.field, d.before, d.after) for d in undo] == [
        ("status", "Active", "Undone")
    ]


def test_history_still_redacts_birth_dates() -> None:
    diffs = _compute_log_diffs({"dob": "1998-05-17"}, {"dob": "1999-01-02"})
    assert all("1998" not in d.before and "1999" not in d.after for d in diffs)


def test_side_names_use_the_columns_each_league_has() -> None:
    ttbl = _side_names_sql("home", {"home_player_1_name", "home_player_2_name"})
    tleague = _side_names_sql("away", {"away_player_1_name_ja"})
    none = _side_names_sql("home", {"rubber_id"})
    assert "home_player_2_name" in repr(ttbl)
    assert "away_player_1_name_ja" in repr(tleague)
    assert "NULL::text" in repr(none)


def test_phone_cards_only_apply_to_labelled_tables() -> None:
    css = (_STATIC / "style.css").read_text(encoding="utf-8")
    js = (_STATIC / "app.js").read_text(encoding="utf-8")
    # Cards depend on app.js labels; without JS the table keeps scrolling.
    assert ".data-table.has-labels tr" in css
    assert 'classList.add("has-labels")' in js
    assert "innerHTML" not in js.replace("zero innerHTML usage", "")
