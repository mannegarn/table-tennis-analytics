"""Unit tests for the pipeline health report generator."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from tt_stats import health_report
from tt_stats.health_report import (
    BlankManualSponsorRow,
    DbtResultItem,
    DbtRunSummary,
    FailedFetch,
    HealthReportData,
    LiveMatch,
    MissingSponsorEvent,
    SeedPendingSummary,
    _fmt_retry_after,
    _fmt_ts,
    _md_cell,
    _parse_args,
    load_dbt_run_results,
    read_seed_pending_summary,
    render_health_report,
    write_health_report,
)

_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")


def test_md_cell_normalizes_whitespace_escapes_pipes_and_truncates() -> None:
    assert _md_cell(None) == "-"
    assert _md_cell("   \n\t  ") == "-"
    assert _md_cell("HTTP 500\r\n\tline 2 | detail") == r"HTTP 500 line 2 \| detail"

    # Truncation happens before escaping, so a trailing pipe never leaves an orphan \.
    truncated = _md_cell("abcd|efgh", max_len=8)
    assert truncated == r"abcd\|..."
    assert not truncated.endswith("\\")

    assert _md_cell("abcdef", max_len=3) == "abc"
    assert _md_cell("a|b", max_len=2) == r"a\|"


def test_fmt_ts_and_retry_after() -> None:
    now = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    assert _fmt_ts(None) == "-"
    assert _fmt_ts(datetime(2026, 12, 5, 10, 5, tzinfo=UTC)) == "2026-12-05 10:05 UTC"
    assert _fmt_retry_after(None, now) == "ready (older than 7d)"
    assert (
        _fmt_retry_after(datetime(2026, 12, 5, 9, 0, tzinfo=UTC), now)
        == "2026-12-05 09:00 UTC (ready)"
    )
    assert (
        _fmt_retry_after(datetime(2026, 12, 5, 11, 30, tzinfo=UTC), now)
        == "2026-12-05 11:30 UTC"
    )


def test_load_dbt_run_results_handles_missing_invalid_and_valid(tmp_path: Path) -> None:
    missing = load_dbt_run_results(tmp_path / "missing.json")
    assert missing.state == "missing"

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    assert load_dbt_run_results(bad_json).state == "invalid"

    list_json = tmp_path / "list.json"
    list_json.write_text("[]", encoding="utf-8")
    assert load_dbt_run_results(list_json).state == "invalid"

    valid_json = tmp_path / "run_results.json"
    valid_json.write_text(
        json.dumps(
            {
                "metadata": {"generated_at": "2026-12-05T09:00:00Z"},
                "results": [
                    {"unique_id": "test.tt_stats.ok_1", "status": "pass"},
                    {"unique_id": "model.tt_stats.dim_events", "status": "success"},
                    {
                        "unique_id": "test.tt_stats.warn_b",
                        "status": "warn",
                        "failures": 3,
                        "message": "Got 3 results",
                    },
                    {
                        "unique_id": "model.tt_stats.broken_model",
                        "status": "error",
                        "message": "syntax error",
                    },
                    {
                        "unique_id": "test.tt_stats.fail_a",
                        "status": "fail",
                        "failures": 2,
                        "message": "Got 2 results",
                    },
                    {"unique_id": "test.tt_stats.skipped_1", "status": "skipped"},
                ],
            }
        ),
        encoding="utf-8",
    )
    summary = load_dbt_run_results(valid_json)
    assert summary.state == "ok"
    assert summary.generated_at == "2026-12-05T09:00:00Z"
    assert (summary.passed, summary.succeeded, summary.warned) == (1, 1, 1)
    assert (summary.failed, summary.errored, summary.skipped) == (1, 1, 1)
    assert [item.status for item in summary.items] == ["error", "fail", "warn"]
    assert [item.node for item in summary.items] == [
        "broken_model",
        "fail_a",
        "warn_b",
    ]


def test_read_seed_pending_summary(tmp_path: Path) -> None:
    missing = read_seed_pending_summary(
        tmp_path / "missing_sponsors.csv",
        tmp_path / "missing_profiles.csv",
    )
    assert not missing.sponsors_csv_exists
    assert not missing.profiles_csv_exists
    assert not missing.sponsors_lock_present

    sponsors_csv = tmp_path / "event_sponsors_manual.csv"
    sponsors_csv.write_text(
        "\n".join(
            [
                "event_id,ball_sponsor,table_sponsor,start_date,event_name,table_sponsor_source",
                "101,DHS,DHS,2026-01-01,Open A,manual",
                "102,,,2026-02-01,Open B,",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (tmp_path / ".~lock.event_sponsors_manual.csv#").write_text("", encoding="utf-8")

    profiles_csv = tmp_path / "player_profile_overrides.csv"
    profiles_csv.write_text(
        "\n".join(
            [
                "ittf_id,source_system,source_player_id,player_name,country_code,dob,hand,grip,style,notes",
                "1001,wtt,1001,Player One,GER,1999-04-15,R,Shakehand,Attacker,",
                "1002,wtt,1002,Player Two,JPN,2001-08-20,L,,Attacker,",
                "1003,wtt,1003,Player Three,FRA,1998-01-02,,,,",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    summary = read_seed_pending_summary(sponsors_csv, profiles_csv)
    assert summary.sponsors_csv_exists
    assert summary.sponsors_lock_present
    assert summary.sponsors_total == 2
    assert summary.sponsors_event_ids == frozenset({101, 102})
    assert summary.sponsors_blank_rows == (
        BlankManualSponsorRow(
            event_id="102",
            start_date="2026-02-01",
            event_name="Open B",
        ),
    )
    assert summary.profiles_csv_exists
    assert summary.profiles_total == 3
    assert summary.profiles_missing_any == 2


def _assert_valid_markdown_tables(markdown: str) -> None:
    lines = markdown.splitlines()
    idx = 0
    while idx < len(lines):
        if lines[idx].startswith("| "):
            header_pipes = len(_UNESCAPED_PIPE_RE.findall(lines[idx]))
            assert header_pipes >= 2
            idx += 1
            while idx < len(lines) and lines[idx].startswith("| "):
                row_pipes = len(_UNESCAPED_PIPE_RE.findall(lines[idx]))
                assert row_pipes == header_pipes, f"Row mismatch: {lines[idx]}"
                idx += 1
        else:
            idx += 1


def test_render_health_report_clean_state() -> None:
    data = HealthReportData(
        generated_at=datetime(2026, 12, 5, 10, 0, tzinfo=UTC),
        db_name="tt_stats",
        active_failures=(),
        historical_failure_counts={"WTT": 0, "TTBL": 0},
        live_matches=(),
        dbt_summary=DbtRunSummary(state="ok", generated_at="2026-12-05T09:50:00Z"),
        marts_available=True,
        missing_sponsor_events=(),
        seed_summary=SeedPendingSummary(
            sponsors_csv_exists=True,
            sponsors_total=10,
            sponsors_event_ids=frozenset({1, 2}),
            sponsors_blank_rows=(),
            sponsors_lock_present=False,
            profiles_csv_exists=True,
            profiles_total=5,
            profiles_missing_any=1,
        ),
    )
    rendered = render_health_report(data)
    assert "\u2014" not in rendered
    assert "No active failed fetches" in rendered
    assert "All dbt tests passed with zero warnings." in rendered
    assert "0 blank `table_sponsor` rows (out of 10 total)." in rendered
    assert "1 of 5 rows still missing `hand`, `grip`, or `style`." in rendered
    _assert_valid_markdown_tables(rendered)


def test_render_health_report_populated_truncates_and_hides_dob() -> None:
    now = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    failures = (
        FailedFetch(
            source="WTT",
            endpoint="wtt_getofficialresult",
            entity_key="3269",
            http_status=500,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 9, 0, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 0, tzinfo=UTC),
            error="HTTP 500\nInternal | Error\nSee docs",
        ),
        FailedFetch(
            source="TTBL",
            endpoint="ttbl_match",
            entity_key="m-99",
            http_status=None,
            failure_count_7d=2,
            last_failed_at=datetime(2026, 12, 5, 8, 0, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 9, 30, tzinfo=UTC),
            error="Timeout",
        ),
    )
    live = (
        LiveMatch(
            event_id=3378,
            event_name="Mixed Team World Cup",
            end_date=date(2026, 12, 6),
            document_code="TTEXTEAM-01",
            fetched_at=datetime(2026, 12, 5, 9, 5, tzinfo=UTC),
            in_pending_queue=True,
        ),
        LiveMatch(
            event_id=3377,
            event_name="World Youth Championships",
            end_date=date(2026, 11, 28),
            document_code="TTEWDOUBLES-01",
            fetched_at=datetime(2026, 11, 30, 20, 29, tzinfo=UTC),
            in_pending_queue=False,
        ),
    )
    dbt_items = (
        DbtResultItem(
            status="fail",
            node="not_null_id",
            failures=2,
            message="Got 2 results | bad",
        ),
        DbtResultItem(
            status="warn",
            node="warn_live_count",
            failures=15,
            message="Got 15 results",
        ),
    )
    missing_sponsors = (
        MissingSponsorEvent(
            event_id=3378,
            start_date=date(2026, 11, 29),
            event_name="ITTF Mixed Team World Cup Chengdu 2026",
            senior_singles_matches=180,
            in_manual_csv=False,
        ),
        MissingSponsorEvent(
            event_id=9999,
            start_date=date(2026, 10, 1),
            event_name="Test Event",
            senior_singles_matches=10,
            in_manual_csv=True,
        ),
    )
    data = HealthReportData(
        generated_at=now,
        db_name="tt_stats",
        active_failures=failures,
        historical_failure_counts={"WTT": 208, "TTBL": 2},
        live_matches=live,
        dbt_summary=DbtRunSummary(
            state="ok",
            generated_at="2026-12-05T09:00:00Z",
            passed=700,
            succeeded=50,
            warned=1,
            failed=1,
            items=dbt_items,
        ),
        marts_available=True,
        missing_sponsor_events=missing_sponsors,
        seed_summary=SeedPendingSummary(
            sponsors_csv_exists=True,
            sponsors_total=2,
            sponsors_event_ids=frozenset({9999}),
            sponsors_blank_rows=(
                BlankManualSponsorRow("9999", "2026-10-01", "Test Event"),
                BlankManualSponsorRow("8888", "2026-09-01", "Other Event"),
            ),
            sponsors_lock_present=True,
            profiles_csv_exists=True,
            profiles_total=3,
            profiles_missing_any=2,
        ),
    )

    rendered = render_health_report(data, max_rows=1)
    assert "\u2014" not in rendered
    assert r"HTTP 500 Internal \| Error See docs" in rendered
    assert "1 stuck (not queued)" in rendered
    assert "_Showing 1 of 2 active failures._" in rendered
    assert "_Showing 1 of 2 LIVE matches._" in rendered
    assert "_Showing 1 of 2 dbt warnings/failures._" in rendered
    assert "_Showing 1 of 2 events missing table sponsors._" in rendered
    assert "_Showing 1 of 2 blank rows._" in rendered
    assert ".~lock.event_sponsors_manual.csv#" in rendered
    assert "1999-04-15" not in rendered
    _assert_valid_markdown_tables(rendered)


def test_write_health_report_atomic_in_nested_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @contextmanager
    def _fake_conn() -> Any:
        yield object()

    monkeypatch.setattr(health_report, "get_connection", _fake_conn)
    monkeypatch.setattr(
        health_report,
        "build_health_report_markdown",
        lambda *_args, **_kwargs: "# Pipeline Health Report\n",
    )

    out_path = tmp_path / "nested" / "logs" / "health-report.md"
    written = write_health_report(out_path)
    assert written == out_path
    assert out_path.read_text(encoding="utf-8") == "# Pipeline Health Report\n"
    leftovers = list(out_path.parent.glob("*.tmp"))
    assert leftovers == []


def test_parse_args_rejects_non_positive_max_rows() -> None:
    with pytest.raises(SystemExit):
        _parse_args(["--max-rows", "0"])
