"""Unit tests for UK English Nationals discovery, validators, and land helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tt_stats.core.collector import PayloadShapeError
from tt_stats.uk.nationals_discover import (
    parse_nationals_event_id_arg,
    parse_nationals_year_arg,
    select_nationals_targets,
)
from tt_stats.uk.nationals_events import check_payload as check_event_payload
from tt_stats.uk.nationals_land import (
    KNOWN_UK_NATIONALS_EVENTS,
    NationalsEventKey,
    NationalsMatchCardKey,
    count_match_card_received,
    count_official_results,
    extract_match_card_result_status,
)
from tt_stats.uk.nationals_matches import check_payload as check_match_card_payload
from tt_stats.uk.nationals_results import check_payload as check_results_payload

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "uk_nationals"


def _load_fixture(name: str) -> Any:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


# --- curated discovery & CLI parsing ----------------------------------------


def test_known_uk_nationals_events_catalog_has_five_real_editions() -> None:
    assert [(t.event_id, t.event_year) for t in KNOWN_UK_NATIONALS_EVENTS] == [
        (6002, 2022),
        (6005, 2023),
        (6006, 2024),
        (6012, 2025),
        (6014, 2026),
    ]
    # SIM IDs must never be in the catalog.
    ids = {t.event_id for t in KNOWN_UK_NATIONALS_EVENTS}
    assert ids.isdisjoint({6001, 6003, 6004, 6007, 6008, 6009, 6010, 6011, 6013})


def test_select_nationals_targets_filters_and_rejects_unknown() -> None:
    assert len(select_nationals_targets()) == 5
    by_id = select_nationals_targets(event_ids=[6014, 6002, 6014])
    assert [t.event_id for t in by_id] == [6002, 6014]

    by_year = select_nationals_targets(years=[2025, 2026])
    assert [t.event_id for t in by_year] == [6012, 6014]

    with pytest.raises(ValueError, match="Unknown UK Nationals event_id"):
        select_nationals_targets(event_ids=[6013])

    with pytest.raises(ValueError, match="Unknown UK Nationals year"):
        select_nationals_targets(years=[2021])

    with pytest.raises(ValueError, match="matched the combined"):
        select_nationals_targets(event_ids=[6002], years=[2026])


def test_cli_arg_parsers_validate_ids_and_years() -> None:
    assert parse_nationals_event_id_arg(" 6014 ") == 6014
    assert parse_nationals_year_arg("2026") == 2026
    with pytest.raises(Exception, match="event_id"):
        parse_nationals_event_id_arg("0")
    with pytest.raises(Exception, match="invalid year"):
        parse_nationals_year_arg("2020")


# --- check_payload with real fixtures ---------------------------------------


def test_check_event_payload_with_real_fixture() -> None:
    fixture = _load_fixture("get_event_name_6002.json")
    key = NationalsEventKey(event_id=6002, event_year=2022)
    checked = check_event_payload(key, fixture)
    assert checked.error is None
    assert checked.received_count == 1

    empty = check_event_payload(key, [])
    assert empty.error is not None
    assert "empty" in empty.error

    wrong_event = check_event_payload(NationalsEventKey(6005, 2023), fixture)
    assert wrong_event.error is not None

    with pytest.raises(PayloadShapeError):
        check_event_payload(key, {"eventId": 6002})


def test_check_official_results_payload_tracks_dups_on_real_6005_fixture() -> None:
    fixture = _load_fixture("get_official_result_6005_sample.json")
    key = NationalsEventKey(event_id=6005, event_year=2023)
    checked = check_results_payload(key, fixture)
    assert checked.error is None
    total_rows, unique_docs = count_official_results(fixture)
    assert checked.received_count == total_rows == 11
    assert unique_docs == 6
    assert checked.facts == {"unique_docs": 6}

    # Cross-event mismatch must fail validation.
    bad = check_results_payload(NationalsEventKey(6002, 2022), fixture)
    assert bad.error is not None

    with pytest.raises(PayloadShapeError):
        check_results_payload(key, {})


@pytest.mark.parametrize(
    ("fixture_name", "event_id", "event_year", "doc_code", "expected_status"),
    [
        (
            "match_card_6002_ms_final.json",
            6002,
            2022,
            "TTEMSINGLES-----------FNL-000100----------",
            "OFFICIAL",
        ),
        (
            "match_card_6002_md_final.json",
            6002,
            2022,
            "TTEMDOUBLES-----------FNL-000100----------",
            "OFFICIAL",
        ),
        (
            "match_card_6014_ms_final.json",
            6014,
            2026,
            "TTEMSINGLES-----------FNL-000100----------",
            "OFFICIAL",
        ),
        (
            "match_card_6014_ws_wo.json",
            6014,
            2026,
            "TTEWSINGLES-----------GP01000100----------",
            "OFFICIAL",
        ),
    ],
)
def test_check_match_card_payload_with_real_fixtures(
    fixture_name: str,
    event_id: int,
    event_year: int,
    doc_code: str,
    expected_status: str,
) -> None:
    fixture = _load_fixture(fixture_name)
    key = NationalsMatchCardKey(
        event_id=event_id,
        document_code=doc_code,
        event_year=event_year,
    )
    checked = check_match_card_payload(key, fixture)
    assert checked.error is None
    assert checked.received_count == 1
    assert count_match_card_received(fixture) == 1
    assert extract_match_card_result_status(fixture) == expected_status
    assert checked.facts["result_status"] == expected_status
    assert checked.facts["competitors"] == 2


def test_check_match_card_payload_rejects_bad_shape_and_mismatches() -> None:
    key = NationalsMatchCardKey(
        event_id=6002,
        document_code="TTEMSINGLES-----------FNL-000100----------",
        event_year=2022,
    )
    with pytest.raises(PayloadShapeError):
        check_match_card_payload(key, [])

    empty = check_match_card_payload(key, {})
    assert empty.error is not None
    assert empty.received_count == 0

    mismatched = check_match_card_payload(
        key,
        {
            "eventId": "6014",
            "documentCode": key.document_code,
            "competitiors": [],
        },
    )
    assert mismatched.error is not None
    assert "eventId" in mismatched.error
