"""Unit tests for the pipeline health report generator."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from tt_stats import health_report
from tt_stats.health_report import (
    BlankManualSponsorRow,
    DbtResultItem,
    DbtRunSummary,
    FailedFetch,
    HealthReportData,
    IdentityReviewSummary,
    LiveMatch,
    MissingSponsorEvent,
    PendingIdentityReviewRow,
    SeedPendingSummary,
    _clean_readonly_select,
    _fmt_retry_after,
    _fmt_ts,
    _md_cell,
    _parse_args,
    _sample_dbt_test_rows,
    export_dbt_warnings_csv,
    load_dbt_run_results,
    read_identity_review_summary,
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
    assert _md_cell(r"already\|escaped|pipe") == r"already\|escaped\|pipe"
    assert _md_cell(r"backslash\\|pipe") == r"backslash\\\|pipe"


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

    non_utf8 = tmp_path / "non_utf8.json"
    non_utf8.write_bytes(b"\xff\xfe")
    assert load_dbt_run_results(non_utf8).state == "invalid"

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
        historical_failure_counts={
            "WTT": 0,
            "TTBL": 0,
            "TTBL Damen": 0,
            "T.League": 0,
            "ETTU": 0,
            "PL Superliga": 0,
            "MLTT": 0,
            "JTTA": 0,
            "UK": 0,
            "China": 0,
            "Sweden": 0,
            "ITTF Results": 0,
            "UTT": 0,
            "Ukraine": 0,
            "Russia": 0,
            "Korea": 0,
            "Spain": 0,
            "Multi-Sport": 0,
            "Germany DM": 0,
            "USA": 0,
        },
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
    assert (
        "Active failed fetches "
        "(WTT / TTBL / TTBL Damen / T.League / ETTU / PL Superliga / "
        "MLTT / JTTA / UK / China / Sweden / ITTF Results / UTT / "
        "Ukraine / Russia / Korea / Spain / Multi-Sport / Germany DM / "
        "USA)" in rendered
    )
    assert (
        "WTT 0, TTBL 0, TTBL Damen 0, T.League 0, ETTU 0, "
        "PL Superliga 0, MLTT 0, JTTA 0, UK 0, China 0, Sweden 0, "
        "ITTF Results 0, UTT 0, Ukraine 0, Russia 0, Korea 0, Spain 0, "
        "Multi-Sport 0, Germany DM 0, USA 0." in rendered
    )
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
        FailedFetch(
            source="T.League",
            endpoint="tleague_match",
            entity_key="1280",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 7, 30, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 30, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="PL Superliga",
            endpoint="pl_superliga_match",
            entity_key="7331",
            http_status=502,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 7, 0, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 45, tzinfo=UTC),
            error="HTTP 502",
        ),
        FailedFetch(
            source="MLTT",
            endpoint="mltt_match_result",
            entity_key="tie-uuid-1",
            http_status=504,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 45, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 50, tzinfo=UTC),
            error="HTTP 504",
        ),
        FailedFetch(
            source="JTTA",
            endpoint="jtta_matches",
            entity_key="2025:MS",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 30, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 55, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="UK",
            endpoint="uk_match_card",
            entity_key="892922",
            http_status=429,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 15, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 12, 0, tzinfo=UTC),
            error="HTTP 429",
        ),
        FailedFetch(
            source="China",
            endpoint="china_ttmedia_event",
            entity_key="2025_cttsl_men",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 15, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 58, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Sweden",
            endpoint="sweden_ttstat_match",
            entity_key="7607",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 10, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="ITTF Results",
            endpoint="results_ittf_day_matches",
            entity_key="TTE2994:2024-10-13",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 5, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="UTT",
            endpoint="utt_match_center",
            entity_key="7-dempo-goa-challengers-vs-u-mumba-tt-58d932",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 6, 0, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Ukraine",
            endpoint="ukraine_tournament",
            entity_key="men-cup-2026",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 55, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Russia",
            endpoint="russia_plnt_results",
            entity_key="34:1:1",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 50, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Korea",
            endpoint="korea_ksoc_match",
            entity_key="202514178:09A11:T:091001",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 45, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Spain",
            endpoint="spain_jornada",
            entity_key="2024-2025:1:0::M:1",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 40, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Multi-Sport",
            endpoint="multisport_wiki_page",
            entity_key="ag2022_ms",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 35, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="Germany DM",
            endpoint="germany_dm_draw",
            entity_key="2026:ko_type_1_0_0.html",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 30, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
        ),
        FailedFetch(
            source="USA",
            endpoint="usa_draw",
            entity_key="4625:1:1001",
            http_status=503,
            failure_count_7d=1,
            last_failed_at=datetime(2026, 12, 5, 5, 25, tzinfo=UTC),
            retry_after=datetime(2026, 12, 5, 11, 59, tzinfo=UTC),
            error="HTTP 503",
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
            unique_id="test.tt_stats.not_null_id.0123456789",
            summary="NULL values found in `dim_events.id`.",
            compiled_path="dbt/target/compiled/tt_stats/not_null_id.sql",
            sample_columns=("id", "event_name"),
            sample_rows=(("10", "Open | A"),),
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
        historical_failure_counts={
            "WTT": 208,
            "TTBL": 2,
            "T.League": 4,
            "ETTU": 1,
            "PL Superliga": 3,
            "MLTT": 2,
            "JTTA": 1,
            "UK": 4,
            "China": 1,
            "Sweden": 2,
            "ITTF Results": 3,
            "UTT": 1,
            "Ukraine": 2,
            "Russia": 1,
            "Korea": 2,
            "Spain": 1,
            "Multi-Sport": 2,
            "Germany DM": 1,
            "USA": 3,
        },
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
    assert "**Summary by issue:**" in rendered
    assert (
        "18 (1 / 1 / 0 / 1 / 0 / 1 / 1 / 1 / 1 / 1 / 1 / 1 / 1 / 1 / 1 / 1 / "
        "1 / 1 / 1 / 1)" in rendered
    )
    assert "1 x WTT `wtt_getofficialresult`" in rendered
    assert "1 x T.League `tleague_match`" in rendered
    assert "1 x PL Superliga `pl_superliga_match`" in rendered
    assert "1 x MLTT `mltt_match_result`" in rendered
    assert "1 x JTTA `jtta_matches`" in rendered
    assert "1 x UK `uk_match_card`" in rendered
    assert "1 x China `china_ttmedia_event`" in rendered
    assert "1 x Sweden `sweden_ttstat_match`" in rendered
    assert "1 x ITTF Results `results_ittf_day_matches`" in rendered
    assert "1 x UTT `utt_match_center`" in rendered
    assert "1 x Ukraine `ukraine_tournament`" in rendered
    assert "1 x Russia `russia_plnt_results`" in rendered
    assert "1 x Korea `korea_ksoc_match`" in rendered
    assert "1 x Spain `spain_jornada`" in rendered
    assert "1 x Multi-Sport `multisport_wiki_page`" in rendered
    assert "1 x Germany DM `germany_dm_draw`" in rendered
    assert "1 x USA `usa_draw`" in rendered
    assert (
        "WTT 208, TTBL 2, TTBL Damen 0, T.League 4, ETTU 1, "
        "PL Superliga 3, MLTT 2, JTTA 1, UK 4, China 1, Sweden 2, "
        "ITTF Results 3, UTT 1, Ukraine 2, Russia 1, Korea 2, Spain 1, "
        "Multi-Sport 2, Germany DM 1, USA 3." in rendered
    )
    assert "### Details: `not_null_id` (fail, 2 rows)" in rendered
    assert "`test.tt_stats.not_null_id.0123456789`" in rendered
    assert "`dbt/target/compiled/tt_stats/not_null_id.sql`" in rendered
    assert "_Showing 1 of 2 matching rows._" in rendered
    assert "1 stuck (not queued)" in rendered
    assert "_Showing 1 of 18 active failures._" in rendered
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
    with pytest.raises(SystemExit):
        _parse_args(["--max-sample-rows", "-1"])
    parsed = _parse_args(["--max-sample-rows", "0"])
    assert parsed.max_sample_rows == 0


def test_load_dbt_run_results_enriches_with_manifest_and_strips_hash(
    tmp_path: Path,
) -> None:
    rel_uid = (
        "test.tt_stats.relationships_stg_match_entries_raw_round_token__"
        "raw_round_token__ref_round_codes_.379e627462"
    )
    not_null_uid = "test.tt_stats.not_null_dim_events_event_sk.abcdef1234"
    unique_uid = "test.tt_stats.unique_dim_events_event_sk.1234567890"
    accepted_uid = "test.tt_stats.accepted_values_dim_matches_status__A__B.0011223344"
    singular_uid = "test.tt_stats.warn_stg_ttbl_sets_non_standard_scores"

    manifest = {
        "nodes": {
            "seed.tt_stats.round_codes": {
                "resource_type": "seed",
                "name": "round_codes",
            },
            rel_uid: {
                "compiled_path": "target/compiled/tt_stats/rel_round.sql",
                "test_metadata": {
                    "name": "relationships",
                    "kwargs": {
                        "column_name": "raw_round_token",
                        "to": "ref('round_codes')",
                        "field": "raw_round_token",
                        "model": "{{ get_where_subquery(ref('stg_match_entries')) }}",
                    },
                },
            },
            not_null_uid: {
                "test_metadata": {
                    "name": "not_null",
                    "kwargs": {
                        "column_name": "event_sk",
                        "model": "ref('dim_events')",
                    },
                },
            },
            unique_uid: {
                "test_metadata": {
                    "name": "unique",
                    "kwargs": {
                        "column_name": "event_sk",
                        "model": "ref('dim_events')",
                    },
                },
            },
            accepted_uid: {
                "test_metadata": {
                    "name": "accepted_values",
                    "kwargs": {
                        "column_name": "status",
                        "model": "ref('dim_matches')",
                        "values": ["A", "B"],
                    },
                },
            },
            singular_uid: {},
        }
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    run_results = {
        "results": [
            {
                "unique_id": rel_uid,
                "status": "fail",
                "failures": 2,
                "message": "Got 2 results",
                "compiled_code": "select 1",
            },
            {
                "unique_id": not_null_uid,
                "status": "fail",
                "failures": 1,
                "message": "Got 1 result",
            },
            {
                "unique_id": unique_uid,
                "status": "fail",
                "failures": 1,
                "message": "Got 1 result",
            },
            {
                "unique_id": accepted_uid,
                "status": "fail",
                "failures": 1,
                "message": "Got 1 result",
            },
            {
                "unique_id": singular_uid,
                "status": "warn",
                "failures": 8,
                "message": "Got 8 results",
                "compiled_code": (
                    "-- Surface upstream umpire set-score typos.\nselect 1;"
                ),
            },
        ]
    }
    rr_path = tmp_path / "run_results.json"
    rr_path.write_text(json.dumps(run_results), encoding="utf-8")

    summary = load_dbt_run_results(rr_path, manifest_path=manifest_path)
    by_uid = {item.unique_id: item for item in summary.items}

    assert by_uid[rel_uid].node == (
        "relationships_stg_match_entries_raw_round_token__"
        "raw_round_token__ref_round_codes_"
    )
    assert by_uid[rel_uid].compiled_path == "dbt/target/compiled/tt_stats/rel_round.sql"
    assert (
        by_uid[rel_uid].summary
        == "Values in `stg_match_entries.raw_round_token` are missing from "
        "`round_codes.raw_round_token` (check `dbt/seeds/round_codes.csv`)."
    )
    assert by_uid[not_null_uid].summary == "NULL values found in `dim_events.event_sk`."
    assert (
        by_uid[unique_uid].summary == "Duplicate values found in `dim_events.event_sk`."
    )
    assert (
        by_uid[accepted_uid].summary
        == "Unexpected values in `dim_matches.status` (allowed: A, B)."
    )
    assert by_uid[singular_uid].summary == "Surface upstream umpire set-score typos."

    # Corrupt manifest falls back gracefully to SQL comments / messages.
    manifest_path.write_bytes(b"\xff\xfe")
    fallback = load_dbt_run_results(rr_path, manifest_path=manifest_path)
    fallback_by_uid = {item.unique_id: item for item in fallback.items}
    assert fallback_by_uid[rel_uid].summary == "Got 2 results"
    assert (
        fallback_by_uid[singular_uid].summary
        == "Surface upstream umpire set-score typos."
    )


def test_clean_readonly_select_and_sample_dbt_test_rows() -> None:
    assert _clean_readonly_select("DELETE FROM t;") is None
    assert _clean_readonly_select("DROP TABLE t;") is None
    assert _clean_readonly_select("-- only comment") is None
    assert _clean_readonly_select("-- header\nselect\n  1 as col\n;") is not None

    like_sql = (
        "-- check singles\n"
        "WITH x AS (SELECT 1) SELECT * FROM x WHERE s LIKE '%Singles';"
    )
    cleaned = _clean_readonly_select(like_sql)
    assert cleaned is not None
    assert not cleaned.endswith(";")

    conn = MagicMock()
    tx_cm = MagicMock()
    conn.transaction.return_value = tx_cm
    sample_cur = MagicMock()
    sample_cur.fetchall.return_value = [
        {
            "event_id": 3378,
            "dob": "1999-04-15",
            "ttbl_dob": "1998-03-10",
            "player_1_dob": "1997-02-05",
            "birth_date": "2000-01-01",
            "note": "a|b",
        }
    ]
    conn.execute.side_effect = [MagicMock(), MagicMock(), sample_cur]

    cols, rows, err = _sample_dbt_test_rows(conn, like_sql, sample_limit=5)
    assert err is None
    assert cols == (
        "event_id",
        "dob",
        "ttbl_dob",
        "player_1_dob",
        "birth_date",
        "note",
    )
    assert rows == (
        ("3378", "[redacted]", "[redacted]", "[redacted]", "[redacted]", r"a\|b"),
    )
    assert conn.execute.call_args_list[0].args == ("SET TRANSACTION READ ONLY;",)
    assert conn.execute.call_args_list[1].args == (
        "SET LOCAL statement_timeout = '3000ms';",
    )
    # Must pass only 1 arg (no params tuple) so LIKE '%' does not fail.
    assert len(conn.execute.call_args_list[2].args) == 1

    # DB errors are returned cleanly as sample_error.
    conn_err = MagicMock()
    conn_err.transaction.return_value = MagicMock()
    conn_err.execute.side_effect = RuntimeError("timeout")
    cols_e, rows_e, err_e = _sample_dbt_test_rows(conn_err, "SELECT 1", sample_limit=5)
    assert (cols_e, rows_e) == ((), ())
    assert err_e == "timeout"


def test_fetch_active_failures_suppresses_recovered_wtt_matchcentre_only_for_wtt() -> (
    None
):
    executed_sql: list[str] = []

    def make_conn(exists_relations: set[str]) -> MagicMock:
        conn = MagicMock()

        def fake_execute(query: Any, params: Any = None) -> MagicMock:
            cur = MagicMock()
            if isinstance(query, str) and "to_regclass" in query:
                cur.fetchone.return_value = {"exists": params[0] in exists_relations}
                return cur
            sql_text = (
                query.as_string(None) if hasattr(query, "as_string") else str(query)
            )
            executed_sql.append(sql_text)
            if "COUNT(*)" in sql_text:
                cur.fetchone.return_value = {"cnt": 1}
            else:
                cur.fetchall.return_value = []
            return cur

        conn.execute.side_effect = fake_execute
        return conn

    wtt_conn = make_conn(
        {
            "ingest_wtt.ingest_runs",
            "ingest_wtt.ingest_run_cooldowns",
            "ingest_wtt.match_details_raw",
        }
    )
    health_report._fetch_active_failures(wtt_conn, "WTT", "ingest_wtt")
    assert "ingest_wtt.match_details_raw" in executed_sql[-1]
    assert "wtt_matchcentre" in executed_sql[-1]

    ttbl_conn = make_conn(
        {"ingest_ttbl.ingest_runs", "ingest_ttbl.ingest_run_cooldowns"}
    )
    health_report._fetch_active_failures(ttbl_conn, "TTBL", "ingest_ttbl")
    assert "match_details_raw" not in executed_sql[-1]


def test_read_and_render_identity_review_summary_hides_dob_and_notes(
    tmp_path: Path,
) -> None:
    missing = read_identity_review_summary(tmp_path / "missing.csv")
    assert not missing.csv_exists
    assert not missing.lock_present

    bad = tmp_path / "bad.csv"
    bad.write_text("col_a,col_b\n1,2\n", encoding="utf-8-sig")
    bad_summary = read_identity_review_summary(bad)
    assert bad_summary.csv_exists
    assert bad_summary.error is not None

    csv_path = tmp_path / "player_identity_review.csv"
    (tmp_path / f"~${csv_path.name}").write_text("lock", encoding="utf-8")
    sample_dob = "1997-08-22"
    csv_path.write_text(
        "\n".join(
            [
                "review_type,decision,manual_ittf_id,source_system,source_id,"
                "source_name,source_dob,target_system,target_id,target_dob,notes",
                f"wtt_match,yes,,ttbl,t1,Alex Example,{sample_dob},"
                f"wtt,101,{sample_dob},private_note_123",
                f"cross_league_match,,,tleague,30019,Haruna,{sample_dob},ttbl_damen,NU1,,",
                f"intra_league_dup,,,ttbl,p1,Dup A,{sample_dob},ttbl,p2,{sample_dob},",
                f"manual_lookup,,204000,ttbl_damen,NU9,Jane Doe,{sample_dob},wtt,,,",
            ]
        )
        + "\n",
        encoding="utf-8-sig",
    )
    summary = read_identity_review_summary(csv_path)
    assert summary.csv_exists
    assert summary.lock_present
    assert summary.error is None
    assert (
        summary.wtt_rows,
        summary.cross_league_rows,
        summary.intra_league_rows,
        summary.manual_lookup_rows,
    ) == (1, 1, 1, 1)
    assert len(summary.pending_entries) == 2

    data = HealthReportData(
        generated_at=datetime(2026, 12, 19, 3, 0, tzinfo=UTC),
        db_name="tt_stats",
        active_failures=(),
        historical_failure_counts={},
        live_matches=(),
        dbt_summary=DbtRunSummary(state="ok", passed=10, succeeded=5),
        marts_available=True,
        missing_sponsor_events=(),
        seed_summary=SeedPendingSummary(
            sponsors_csv_exists=True,
            sponsors_total=1,
            sponsors_event_ids=frozenset({1}),
            sponsors_blank_rows=(),
            sponsors_lock_present=False,
            profiles_csv_exists=True,
            profiles_total=1,
            profiles_missing_any=0,
        ),
        identity_review=IdentityReviewSummary(
            csv_exists=summary.csv_exists,
            lock_present=summary.lock_present,
            wtt_rows=summary.wtt_rows,
            cross_league_rows=summary.cross_league_rows,
            intra_league_rows=summary.intra_league_rows,
            manual_lookup_rows=summary.manual_lookup_rows,
            pending_entries=(
                *summary.pending_entries,
                PendingIdentityReviewRow(
                    review_type="manual_lookup",
                    decision="",
                    manual_ittf_id="204001",
                    source_system="tleague",
                    source_id="30999",
                    source_name="Extra Player",
                    target_system="wtt",
                    target_id="",
                ),
            ),
        ),
    )
    md = render_health_report(data, max_rows=2)
    assert "Flagged player identity pairs (WTT / cross-league / dup)" in md
    assert "3 (1 / 1 / 1)" in md
    assert "Unapplied edits in identity review CSV" in md
    assert "### Player Identity Review CSV" in md
    assert "spreadsheet lock file is present" in md
    assert "1 `manual_lookup` rows" in md
    assert "_Showing 2 of 3 pending rows._" in md
    assert sample_dob not in md
    assert "private_note_123" not in md


def test_export_dbt_warnings_csv_skips_identity_and_redacts_dob(tmp_path: Path) -> None:
    dbt_summary = DbtRunSummary(
        state="ok",
        items=(
            DbtResultItem(
                status="warn",
                node="assert_wtt_dim_matches_live_count",
                failures=1,
                message="Got 1 result",
                summary="LIVE matches",
                compiled_code="SELECT 1 AS match_sk, '1990-01-01' AS dob",
            ),
            DbtResultItem(
                status="warn",
                node="warn_int_player_identity_unmatched_candidates",
                failures=1,
                message="Got 1 result",
                summary="Identity",
                compiled_code="SELECT 1 AS should_skip",
            ),
            DbtResultItem(
                status="warn",
                node="warn_int_ttbl_players_possible_duplicates",
                failures=1,
                message="Got 1 result",
                summary="Dup",
                compiled_code="SELECT 1 AS should_skip",
            ),
            DbtResultItem(
                status="warn",
                node="warn_stg_ttbl_sets_non_standard_scores",
                failures=1,
                message="Got 1 result",
                summary="Bad score",
                compiled_code="SELECT 'r1' AS rubber_id, 13 AS home_points",
            ),
        ),
    )
    conn = MagicMock()
    conn.transaction.return_value = MagicMock()
    executed: list[str] = []

    def fake_execute(query: Any) -> MagicMock:
        text = str(query)
        executed.append(text)
        cur = MagicMock()
        if "match_sk" in text:
            cur.fetchall.return_value = [{"match_sk": "123", "dob": "1990-01-01"}]
        elif "rubber_id" in text:
            cur.fetchall.return_value = [{"rubber_id": "r1", "home_points": 13}]
        else:
            cur.fetchall.return_value = []
        return cur

    conn.execute.side_effect = fake_execute
    out_csv = tmp_path / "dbt_warnings.csv"
    count = export_dbt_warnings_csv(conn, dbt_summary, out_csv)
    assert count == 2
    assert not any("should_skip" in q for q in executed)
    text = out_csv.read_text(encoding="utf-8-sig")
    assert "assert_wtt_dim_matches_live_count" in text
    assert "warn_stg_ttbl_sets_non_standard_scores" in text
    assert "1990-01-01" not in text
    assert "[redacted]" in text

    # Lock file skips cleanly without overwriting.
    (tmp_path / f".~lock.{out_csv.name}#").write_text("lock", encoding="utf-8")
    assert export_dbt_warnings_csv(conn, dbt_summary, out_csv) == 0


def test_fetch_active_failures_suppresses_skipped_russia_team_wo_game_pages() -> None:
    conn = MagicMock()
    executed: list[str] = []

    def fake_execute(query: Any, params: Any = None) -> MagicMock:
        text = query.as_string(None) if hasattr(query, "as_string") else str(query)
        executed.append(text)
        cur = MagicMock()
        if "to_regclass" in text:
            cur.fetchone.return_value = {"exists": True}
        elif "COUNT(*)" in text:
            cur.fetchone.return_value = {"cnt": 12}
        else:
            cur.fetchall.return_value = []
        return cur

    conn.execute.side_effect = fake_execute
    active, hist = health_report._fetch_active_failures(conn, "Russia", "ingest_russia")
    assert active == []
    assert hist == 12
    assert any(
        "russia_fntr_game_page" in q and "fntr_schedules_raw" in q for q in executed
    )
