"""Unit tests for USA Omnipong landers, empty-overwrite guards, and collectors."""

from __future__ import annotations

import asyncio
import hashlib
from contextlib import nullcontext
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.usa_api import UsaClient, decode_usa_html
from tt_stats.core.collector import FetchSummary
from tt_stats.usa.discover import discover_targets
from tt_stats.usa.draws import check_payload as check_draw_payload
from tt_stats.usa.land import (
    ENDPOINT_USA_DISCOVER,
    ENDPOINT_USA_DRAW,
    ENDPOINT_USA_ROSTER,
    ENDPOINT_USA_SUMMARY,
    DrawKey,
    TournamentKey,
    TournamentTarget,
    has_scored_value,
    land_discovery_targets,
    land_draws_chunk,
    land_rosters_chunk,
    land_summaries_chunk,
)
from tt_stats.usa.parse import parse_draw_page, parse_roster_page, parse_summary_page
from tt_stats.usa.rosters import check_payload as check_roster_payload
from tt_stats.usa.summaries import check_payload as check_summary_payload

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "usa"
DUMMY_SHA = hashlib.sha256(b"usa-fixture").hexdigest()
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


class _FakeCursor:
    def __init__(
        self,
        *,
        returning_results: list[tuple[int] | None] | None = None,
        fetchall_rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.executed: list[tuple[str, Any]] = []
        self._returning = (
            list(returning_results) if returning_results is not None else []
        )
        self._ret_idx = 0
        self._fetchall_rows = list(fetchall_rows or [])

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> _FakeCursor:
        self.executed.append((sql, params))
        return self

    def executemany(
        self, sql: str, params: Any, *, returning: bool = False
    ) -> _FakeCursor:
        self.executed.append((sql, list(params)))
        if returning and not self._returning:
            self._returning = [(1,) for _ in params]
        return self

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._fetchall_rows)

    def fetchone(self) -> tuple[int] | None:
        if self._ret_idx < len(self._returning):
            return self._returning[self._ret_idx]
        return None

    def nextset(self) -> bool:
        self._ret_idx += 1
        return self._ret_idx < len(self._returning)


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    def transaction(self) -> Any:
        return nullcontext()

    def cursor(self) -> _FakeCursor:
        return self._cursor


def _fast_settings() -> SimpleNamespace:
    return SimpleNamespace(
        request_timeout_seconds=5.0,
        max_retry_attempts=1,
        retry_wait_min_seconds=0.0,
        retry_wait_max_seconds=0.0,
        request_jitter_seconds=0.0,
        verify_ssl=True,
        user_agent=None,
        wtt_max_concurrent_requests=2,
    )


def test_endpoint_constants_and_has_scored_value() -> None:
    assert ENDPOINT_USA_DISCOVER == "usa_discover"
    assert ENDPOINT_USA_SUMMARY == "usa_summary"
    assert ENDPOINT_USA_ROSTER == "usa_roster"
    assert ENDPOINT_USA_DRAW == "usa_draw"

    for unscored in (None, "", "   ", "0", 0, False, True):
        assert has_scored_value(unscored) is False
    for scored in (1, 3, "1", "3-1"):
        assert has_scored_value(scored) is True


def test_discover_targets_via_mock_transport() -> None:
    index_bytes = (FIXTURES_DIR / "index.html").read_bytes()
    listing_bytes = (FIXTURES_DIR / "listing_2025.html").read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, content=index_bytes, headers={"content-type": "text/html"}
            )
        return httpx.Response(
            200, content=listing_bytes, headers={"content-type": "text/html"}
        )

    async def _run() -> tuple[list[TournamentTarget], int]:
        async with UsaClient(
            settings=_fast_settings(),  # type: ignore[arg-type]
            transport=httpx.MockTransport(handler),
            min_request_interval_seconds=0.0,
        ) as client:
            return await discover_targets(client, years=[2025])

    targets, current_year = asyncio.run(_run())
    assert current_year == 2025
    assert [t.tournament_id for t in targets] == [4625, 3912]
    assert targets[0].state == "CA"
    assert targets[1].state == "NV"


def test_check_payloads_reject_completed_empty_but_allow_upcoming_empty() -> None:
    summary_html = decode_usa_html((FIXTURES_DIR / "summary_4625.html").read_bytes())
    summary_payload = parse_summary_page(summary_html, tournament_id=4625)
    ok_sum = check_summary_payload(
        TournamentKey(4625, date(2025, 7, 4)), summary_payload
    )
    assert ok_sum.received_count == 2
    assert ok_sum.error is None

    empty_summary = {
        "tournament_id": 4625,
        "title": "",
        "total_events_found": 0,
        "senior_singles_events": [],
    }
    bad_hist = check_summary_payload(
        TournamentKey(4625, date(2025, 7, 4)), empty_summary
    )
    assert bad_hist.error is not None
    ok_future = check_summary_payload(
        TournamentKey(4625, date(2099, 7, 4)), empty_summary
    )
    assert ok_future.error is None

    roster_html = decode_usa_html((FIXTURES_DIR / "roster_3912.html").read_bytes())
    roster_payload = parse_roster_page(roster_html, tournament_id=3912)
    ok_ros = check_roster_payload(
        TournamentKey(3912, date(2025, 12, 21)), roster_payload
    )
    assert ok_ros.received_count == 9
    assert ok_ros.error is None

    empty_roster = {"tournament_id": 3912, "title": "", "players": []}
    bad_roster = check_roster_payload(
        TournamentKey(3912, date(2025, 12, 21)), empty_roster
    )
    assert bad_roster.error is not None

    draw_html = decode_usa_html((FIXTURES_DIR / "draw_4625_rr.html").read_bytes())
    draw_payload = parse_draw_page(
        draw_html, tournament_id=4625, ev=1, st=1, category="MS"
    )
    ok_draw = check_draw_payload(
        DrawKey(4625, 1, 1, "MS", effective_end_date=date(2025, 7, 4)), draw_payload
    )
    assert ok_draw.received_count == 12
    assert ok_draw.error is None

    empty_draw = {
        "tournament_id": 4625,
        "ev": 1,
        "st": 1,
        "category": "MS",
        "stage_type": "empty",
        "stages": [],
        "matches": [],
    }
    assert (
        check_draw_payload(
            DrawKey(4625, 1, 1, "MS", effective_end_date=date(2025, 7, 4)),
            empty_draw,
        ).error
        is not None
    )
    assert (
        check_draw_payload(
            DrawKey(4625, 1, 1, "MS", effective_end_date=date(2099, 7, 4)),
            empty_draw,
        ).error
        is None
    )


def test_land_discovery_targets_and_empty_noop() -> None:
    cursor = _FakeCursor(fetchall_rows=[{"event_year": 2025}])
    conn = _FakeConnection(cursor)
    assert land_discovery_targets(conn, []) == 0  # type: ignore[arg-type]

    target = TournamentTarget(
        tournament_id=4625,
        event_family="us_nationals",
        event_year=2025,
        tournament_name="2025 US NATIONAL TABLE TENNIS CHAMPIONSHIPS",
        city="Ontario",
        state="CA",
        start_date=date(2025, 6, 28),
        end_date=date(2025, 7, 4),
        ball_info="Nittaku 3* Premium 40+",
        has_results_link=True,
        is_current_edition=True,
        raw_listing={"tournament_id": 4625},
    )
    landed = land_discovery_targets(
        conn,  # type: ignore[arg-type]
        [target],
        current_event_year=2025,
    )
    assert landed == 1
    assert any(
        "INSERT INTO ingest_usa.tournament_targets" in sql for sql, _ in cursor.executed
    )


def test_land_summaries_and_rosters_empty_overwrite_guard() -> None:
    key = TournamentKey(4625)
    summary_html = decode_usa_html((FIXTURES_DIR / "summary_4625.html").read_bytes())
    summary_payload = parse_summary_page(summary_html, tournament_id=4625)
    fetch_ok = FetchSummary(
        key=key,
        status_code=200,
        received_count=2,
        payload_sha256=DUMMY_SHA,
        fetched_at=NOW,
        error=None,
    )
    cursor_ok = _FakeCursor(returning_results=[(1,)])
    blocked = land_summaries_chunk(
        _FakeConnection(cursor_ok),  # type: ignore[arg-type]
        [(fetch_ok, summary_payload)],
    )
    assert blocked == []
    assert any(
        "INSERT INTO ingest_usa.draw_targets" in sql for sql, _ in cursor_ok.executed
    )

    # Blocked empty overwrite must return key and skip draw_targets upsert.
    empty_sum = {
        "tournament_id": 4625,
        "title": "",
        "total_events_found": 0,
        "senior_singles_events": [],
    }
    fetch_empty = FetchSummary(
        key=key,
        status_code=200,
        received_count=0,
        payload_sha256=DUMMY_SHA,
        fetched_at=NOW,
        error=None,
    )
    cursor_blk = _FakeCursor(returning_results=[None])
    blocked_empty = land_summaries_chunk(
        _FakeConnection(cursor_blk),  # type: ignore[arg-type]
        [(fetch_empty, empty_sum)],
    )
    assert blocked_empty == [key]
    assert not any(
        "INSERT INTO ingest_usa.draw_targets" in sql for sql, _ in cursor_blk.executed
    )

    # Roster empty overwrite guard.
    cursor_r_blk = _FakeCursor(returning_results=[None])
    blocked_r = land_rosters_chunk(
        _FakeConnection(cursor_r_blk),  # type: ignore[arg-type]
        [(fetch_empty, {"tournament_id": 4625, "title": "", "players": []})],
    )
    assert blocked_r == [key]


def test_land_draws_chunk_dual_guard_and_stage2_discovery() -> None:
    rr_html = decode_usa_html((FIXTURES_DIR / "draw_4625_rr.html").read_bytes())
    rr_payload = parse_draw_page(rr_html, tournament_id=4625, ev=1, st=1, category="MS")
    key = DrawKey(4625, 1, 1, "MS", event_label="Men's Singles Hsing Family")
    fetch_ok = FetchSummary(
        key=key,
        status_code=200,
        received_count=len(rr_payload["matches"]),
        payload_sha256=DUMMY_SHA,
        fetched_at=NOW,
        error=None,
    )

    cursor_ok = _FakeCursor(returning_results=[(1,)])
    blocked = land_draws_chunk(
        _FakeConnection(cursor_ok),  # type: ignore[arg-type]
        [(fetch_ok, rr_payload)],
    )
    assert blocked == []

    # Verify dual overwrite guard in SQL and Stage 2 st=1001 discovery.
    draws_sql, draws_params = cursor_ok.executed[0]
    assert "finished_matches_count = 0" in draws_sql
    assert "EXCLUDED.finished_matches_count > 0" in draws_sql
    assert "received_count = 0" in draws_sql
    assert draws_params[0][8] == 11  # finished_matches_count

    stage_sql, stage_params = cursor_ok.executed[1]
    assert "INSERT INTO ingest_usa.draw_targets" in stage_sql
    discovered_sts = [row[2] for row in stage_params]
    assert discovered_sts == [1, 1001]

    # Verify blocked unscored stub returns blocked key and does not touch draw_targets.
    cursor_blk = _FakeCursor(returning_results=[None])
    blocked_stub = land_draws_chunk(
        _FakeConnection(cursor_blk),  # type: ignore[arg-type]
        [(fetch_ok, rr_payload)],
    )
    assert blocked_stub == [key]
    assert len(cursor_blk.executed) == 1

    # Verify count mismatch fails fast before DB write.
    bad_summary = FetchSummary(
        key=key,
        status_code=200,
        received_count=999,
        payload_sha256=DUMMY_SHA,
        fetched_at=NOW,
        error=None,
    )
    with pytest.raises(ValueError, match="does not match matches length"):
        land_draws_chunk(
            _FakeConnection(_FakeCursor()),  # type: ignore[arg-type]
            [(bad_summary, rr_payload)],
        )
