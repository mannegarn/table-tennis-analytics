"""Unit tests for syncing senior match-detail events into event_sponsors_manual.csv."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tt_stats.event_sponsors import manual_sync
from tt_stats.event_sponsors.manual_sync import (
    _SENIOR_DETAIL_AND_MART_QUERY,
    _SENIOR_DETAIL_QUERY,
    _SENIOR_INCLUDE_REGEX,
    _YOUTH_EXCLUDE_REGEX,
    EventMetadata,
    fetch_event_metadata,
    merge_manual_sponsor_rows,
    read_manual_sponsors_csv,
    render_manual_sponsors_csv,
    sync_manual_sponsors_csv,
)


def test_merge_preserves_manual_edits_and_backfills_start_date() -> None:
    existing = [
        {
            "event_id": "2411",
            "ball_sponsor": "DHS",
            "table_sponsor": "Double Fish",
            "event_name": "WTT Star Contender Doha 2021 (Mar 2021)",
        },
        {
            "event_id": "2860",
            "ball_sponsor": "Ownwin",
            "table_sponsor": "DHS",
            "event_name": "ITTF Mixed Team World Cup 2023",
            "table_sponsor_source": "gemini_youtube",
        },
    ]
    warehouse = [
        EventMetadata(
            event_id=2411,
            start_date=date(2021, 3, 8),
            event_name="WTT Star Contender Doha 2021",
            is_senior_mw_detail=True,
        ),
        EventMetadata(
            event_id=2860,
            start_date=date(2023, 12, 4),
            event_name="ITTF Mixed Team World Cup 2023",
            is_senior_mw_detail=False,
        ),
        EventMetadata(
            event_id=3256,
            start_date=date(2026, 11, 16),
            event_name="WTT Star Contender Muscat 2026",
            is_senior_mw_detail=True,
        ),
        EventMetadata(
            event_id=9999,
            start_date=date(2026, 5, 1),
            event_name="WTT Youth Contender Sample 2026",
            is_senior_mw_detail=False,
        ),
    ]

    rows, added, backfilled = merge_manual_sponsor_rows(existing, warehouse)

    assert added == 1
    assert backfilled == 2
    assert [r["event_id"] for r in rows] == ["2411", "2860", "3256"]

    # Manual event_name and sponsors on 2411 are preserved; start_date is backfilled.
    assert rows[0] == {
        "event_id": "2411",
        "ball_sponsor": "DHS",
        "table_sponsor": "Double Fish",
        "start_date": "2021-03-08",
        "event_name": "WTT Star Contender Doha 2021 (Mar 2021)",
        "table_sponsor_source": "",
    }
    # Existing non-senior-MW event (Mixed Team) and source tag are preserved.
    assert rows[1] == {
        "event_id": "2860",
        "ball_sponsor": "Ownwin",
        "table_sponsor": "DHS",
        "start_date": "2023-12-04",
        "event_name": "ITTF Mixed Team World Cup 2023",
        "table_sponsor_source": "gemini_youtube",
    }
    # New senior M/W detail event is appended with blank sponsors.
    assert rows[2] == {
        "event_id": "3256",
        "ball_sponsor": "",
        "table_sponsor": "",
        "start_date": "2026-11-16",
        "event_name": "WTT Star Contender Muscat 2026",
        "table_sponsor_source": "",
    }


def test_merge_is_idempotent_and_preserves_manual_start_date(tmp_path: Path) -> None:
    csv_path = tmp_path / "event_sponsors_manual.csv"
    warehouse = [
        EventMetadata(
            event_id=3256,
            start_date=date(2026, 11, 16),
            event_name="WTT Star Contender Muscat 2026",
            is_senior_mw_detail=True,
        )
    ]

    first_rows, added_1, backfilled_1 = merge_manual_sponsor_rows([], warehouse)
    assert (added_1, backfilled_1) == (1, 0)
    first_text = render_manual_sponsors_csv(first_rows)
    csv_path.write_text(first_text, encoding="utf-8")

    # Simulate the user filling in sponsors and tweaking the start date manually.
    edited_rows = read_manual_sponsors_csv(csv_path)
    edited_rows[0]["ball_sponsor"] = "DHS"
    edited_rows[0]["table_sponsor"] = "Double Fish"
    edited_rows[0]["start_date"] = "2026-11-15"
    edited_text = render_manual_sponsors_csv(edited_rows)
    csv_path.write_text(edited_text, encoding="utf-8")

    reloaded = read_manual_sponsors_csv(csv_path)
    second_rows, added_2, backfilled_2 = merge_manual_sponsor_rows(reloaded, warehouse)
    assert (added_2, backfilled_2) == (0, 0)
    assert render_manual_sponsors_csv(second_rows) == edited_text


def test_sync_manual_sponsors_csv_skips_writes_and_cli_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    csv_path = tmp_path / "event_sponsors_manual.csv"

    # Skips cleanly when dbt tables are missing
    missing_conn = MagicMock()
    missing_conn.execute.return_value.fetchone.return_value = {
        "has_dim_events": False,
        "has_details": False,
        "has_senior_matches": False,
    }
    skipped = sync_manual_sponsors_csv(csv_path=csv_path, conn=missing_conn)
    assert skipped.wrote_file is False
    assert skipped.skipped_reason is not None
    assert not csv_path.exists()

    # Writes on first run, then no-ops on identical second run
    ready_conn = MagicMock()
    exists_cursor = MagicMock()
    exists_cursor.fetchone.return_value = {
        "has_dim_events": True,
        "has_details": True,
        "has_senior_matches": True,
    }
    rows_cursor = MagicMock()
    rows_cursor.fetchall.return_value = [
        {
            "event_id": 3256,
            "start_date": date(2026, 11, 16),
            "event_name": "WTT Star Contender Muscat 2026",
            "is_senior_mw_detail": True,
        }
    ]
    ready_conn.execute.side_effect = [
        exists_cursor,
        rows_cursor,
        exists_cursor,
        rows_cursor,
    ]

    first = sync_manual_sponsors_csv(csv_path=csv_path, conn=ready_conn)
    assert first.wrote_file is True
    assert first.added_rows == 1
    assert csv_path.exists()

    second = sync_manual_sponsors_csv(csv_path=csv_path, conn=ready_conn)
    assert second.wrote_file is False
    assert second.added_rows == 0

    monkeypatch.setattr(manual_sync, "configure_logging", lambda: None)
    monkeypatch.setattr(manual_sync, "sync_manual_sponsors_csv", lambda _p: first)
    assert manual_sync.main(["--csv", str(csv_path)]) == 0
    assert "+1 added" in capsys.readouterr().out


def test_senior_regexes_match_mixed_team_and_exclude_youth_and_mixed_doubles() -> None:
    assert _SENIOR_INCLUDE_REGEX in _SENIOR_DETAIL_QUERY
    assert _SENIOR_INCLUDE_REGEX in _SENIOR_DETAIL_AND_MART_QUERY
    assert _YOUTH_EXCLUDE_REGEX in _SENIOR_DETAIL_QUERY
    assert _YOUTH_EXCLUDE_REGEX in _SENIOR_DETAIL_AND_MART_QUERY

    include_re = re.compile(_SENIOR_INCLUDE_REGEX)
    exclude_re = re.compile(_YOUTH_EXCLUDE_REGEX)

    def is_included(code: str) -> bool:
        return bool(include_re.search(code) and not exclude_re.search(code))

    included_codes = (
        "TTEMSINGLES-----------R64-000100----------",
        "TTEWSINGLES-----------FNL-000100----------",
        "TTEMDOUBLES-----------QFNL000100----------",
        "TTEWTEAM--------------FNL-000100----------",
        "TTEXTEAM--------------GP0200110000--------",
    )
    for code in included_codes:
        assert is_included(code), f"Expected senior code to be included: {code}"

    excluded_codes = (
        "TTEMSINGLES--------U19GP07000200----------",
        "TTEWDOUBLES--------U158FNL000400----------",
        "TTEXTEAM-----------U19GP01000100----------",
        "TTEXDOUBLES-----------QFNL000400----------",
    )
    for code in excluded_codes:
        assert not is_included(code), f"Expected code to be excluded: {code}"


def test_fetch_event_metadata_chooses_query_from_mart_availability() -> None:
    def run_with_mart(*, has_senior_matches: bool) -> str:
        conn = MagicMock()
        avail_cur = MagicMock()
        avail_cur.fetchone.return_value = {
            "has_dim_events": True,
            "has_details": True,
            "has_senior_matches": has_senior_matches,
        }
        rows_cur = MagicMock()
        rows_cur.fetchall.return_value = []
        conn.execute.side_effect = [avail_cur, rows_cur]

        result = fetch_event_metadata(conn, [3378])
        assert result == []
        return str(conn.execute.call_args_list[1].args[0])

    with_mart_sql = run_with_mart(has_senior_matches=True)
    assert with_mart_sql == _SENIOR_DETAIL_AND_MART_QUERY
    assert "marts_wtt.fct_senior_singles_matches" in with_mart_sql
    assert "XTEAM" in with_mart_sql

    without_mart_sql = run_with_mart(has_senior_matches=False)
    assert without_mart_sql == _SENIOR_DETAIL_QUERY
    assert "marts_wtt.fct_senior_singles_matches" not in without_mart_sql
    assert "XTEAM" in without_mart_sql


def test_merge_appends_mixed_team_world_cup_in_sorted_order() -> None:
    existing = [
        {
            "event_id": "3376",
            "ball_sponsor": "",
            "table_sponsor": "Stag",
            "start_date": "2026-10-28",
            "event_name": "WTT Feeder Chennai 2026",
            "table_sponsor_source": "gemini_youtube",
        },
        {
            "event_id": "3379",
            "ball_sponsor": "",
            "table_sponsor": "DHS",
            "start_date": "2026-03-30",
            "event_name": "ITTF Men's & Women's World Cup Macao 2026",
            "table_sponsor_source": "manual",
        },
    ]
    chengdu_name = "ITTF Mixed Team World Cup Chengdu 2026 PRESENTED BY CHINA TELECOM"
    warehouse = [
        EventMetadata(
            event_id=3378,
            start_date=date(2026, 11, 29),
            event_name=chengdu_name,
            is_senior_mw_detail=True,
        ),
    ]

    rows, added, backfilled = merge_manual_sponsor_rows(existing, warehouse)
    assert (added, backfilled) == (1, 0)
    assert [r["event_id"] for r in rows] == ["3376", "3378", "3379"]
    assert rows[1] == {
        "event_id": "3378",
        "ball_sponsor": "",
        "table_sponsor": "",
        "start_date": "2026-11-29",
        "event_name": chengdu_name,
        "table_sponsor_source": "",
    }
    assert rows[0]["table_sponsor"] == "Stag"
    assert rows[2]["table_sponsor"] == "DHS"
