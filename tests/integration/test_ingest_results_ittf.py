"""Integration tests for ``ingest_results_ittf`` landing, views, and collector."""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from psycopg import Connection

from tt_stats.core.clients.results_ittf_api import ResultsIttfClient
from tt_stats.core.collector import FetchSummary, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_RESULTS_ITTF_DAY_MATCHES,
    RunRecord,
    record_runs,
)
from tt_stats.results_ittf.land import (
    ChampPayloadRecord,
    DayMatchesKey,
    EventTarget,
    land_day_matches_chunk,
    land_day_matches_raw,
    land_discovery_targets,
)
from tt_stats.results_ittf.matches import DAY_MATCHES, pending_days

pytestmark = pytest.mark.integration


def _sha256(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _test_settings() -> Settings:
    return Settings(
        postgres_password="test",  # noqa: S106
        log_to_file=False,
        max_retry_attempts=1,
        request_timeout_seconds=10.0,
    )


def _sample_event(
    *,
    champ_code: str = "TTE3471",
    start_date: date = date(2026, 2, 4),
    end_date: date = date(2026, 2, 5),
) -> tuple[EventTarget, ChampPayloadRecord]:
    dates = (start_date.isoformat(), end_date.isoformat())
    payload = {
        "champ": champ_code,
        "champDesc": "ITTF-ATTU Asian Cup Haikou 2026",
        "dates": [{"raw": d} for d in dates],
        "events": [
            {"Key": "M.SINGLES-----------", "Desc": "Men's Singles"},
            {"Key": "W.SINGLES-----------", "Desc": "Women's Singles"},
        ],
    }
    target = EventTarget(
        champ_code=champ_code,
        event_year=start_date.year,
        event_name="ITTF-ATTU Asian Cup Haikou 2026",
        competition_family="continental_cup",
        start_date=start_date,
        end_date=end_date,
        champ_dates=dates,
        event_keys=("M.SINGLES-----------", "W.SINGLES-----------"),
        wtt_event_id=3471,
        location="Haikou",
        logo_country_code="CHN",
    )
    champ_rec = ChampPayloadRecord(
        champ_code=champ_code,
        payload=payload,
        http_status=200,
        received_count=len(dates),
        payload_sha256=_sha256(payload),
        fetched_at=datetime.now(UTC),
    )
    return target, champ_rec


def test_discovery_landing_and_day_matches_pending_lifecycle(
    db_connection: Connection[Any],
) -> None:
    target, champ_rec = _sample_event()
    landed_ev, landed_ch = land_discovery_targets(db_connection, [target], [champ_rec])
    assert (landed_ev, landed_ch) == (1, 1)

    # Both event days are pending as 'new'.
    queue = pending_days(db_connection)
    assert queue == [
        (DayMatchesKey("TTE3471", date(2026, 2, 5)), "new"),
        (DayMatchesKey("TTE3471", date(2026, 2, 4)), "new"),
    ]

    # Land day 1 with 2 matches fetched after the 3-day grace window -> settled.
    day1_key = DayMatchesKey("TTE3471", date(2026, 2, 4))
    day1_payload = [
        {"Key": "M.SINGLES-----------.GP01.000100--", "Status": 1},
        {"Key": "W.SINGLES-----------.GP01.000100--", "Status": 1},
    ]
    summary_ok = FetchSummary(
        key=day1_key,
        status_code=200,
        received_count=2,
        payload_sha256=_sha256(day1_payload),
        fetched_at=datetime(2026, 2, 10, 12, 0, tzinfo=UTC),
        error=None,
    )
    blocked = land_day_matches_raw(db_connection, summary_ok, day1_payload)
    assert blocked == []

    # Empty payload must NEVER overwrite existing non-empty day matches.
    summary_empty = FetchSummary(
        key=day1_key,
        status_code=200,
        received_count=0,
        payload_sha256=_sha256([]),
        fetched_at=datetime(2026, 2, 11, 12, 0, tzinfo=UTC),
        error=None,
    )
    blocked_empty = land_day_matches_raw(db_connection, summary_empty, [])
    assert blocked_empty == [day1_key]

    stored = db_connection.execute(
        """
        SELECT received_count
        FROM ingest_results_ittf.day_matches_raw
        WHERE champ_code = 'TTE3471' AND match_date = '2026-02-04';
        """
    ).fetchone()
    assert stored == {"received_count": 2}

    # Day 1 is now settled; only Day 2 remains pending.
    assert pending_days(db_connection) == [
        (DayMatchesKey("TTE3471", date(2026, 2, 5)), "new"),
    ]

    # A recent failure puts Day 2 on cooldown.
    record_runs(
        db_connection,
        [
            RunRecord(
                endpoint=ENDPOINT_RESULTS_ITTF_DAY_MATCHES,
                entity_key="TTE3471:2026-02-05",
                status="failed",
                started_at=datetime.now(UTC) - timedelta(seconds=5),
                http_status=503,
                received_count=None,
                payload_sha256=None,
                error="HTTP 503",
            )
        ],
        schema="ingest_results_ittf",
    )
    assert pending_days(db_connection) == []


def test_day_matches_collector_loop_end_to_end(
    db_connection: Connection[Any],
) -> None:
    target, champ_rec = _sample_event(
        champ_code="TTE2994",
        start_date=date(2024, 10, 7),
        end_date=date(2024, 10, 8),
    )
    land_discovery_targets(db_connection, [target], [champ_rec])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/TTE2994/match/d2024-10-07.json"):
            return httpx.Response(
                200,
                json=[{"Key": "M.SINGLES-----------.R64-.000100--", "Status": 1}],
            )
        if request.url.path.endswith("/TTE2994/match/d2024-10-08.json"):
            return httpx.Response(
                200,
                json=[
                    {
                        "Key": "M.TEAM--------------.QFNL.00010000",
                        "Status": 1,
                        "IsTeam": True,
                        "SubMatches": [{"Home": {}, "Away": {}}],
                    }
                ],
            )
        return httpx.Response(404, text="Not Found")

    keys = [key for key, _ in pending_days(db_connection)]
    assert len(keys) == 2

    async def _run() -> list[FetchSummary[DayMatchesKey]]:
        async with ResultsIttfClient(
            settings=_test_settings(),
            transport=httpx.MockTransport(handler),
        ) as client:
            return await collect(
                DAY_MATCHES,
                keys,
                client=client,
                land_chunk=lambda items: land_day_matches_chunk(db_connection, items),
                record=lambda runs: record_runs(
                    db_connection, runs, schema="ingest_results_ittf"
                ),
                chunk_size=10,
            )

    summaries = asyncio.run(_run())
    assert len(summaries) == 2
    assert all(s.error is None and s.received_count == 1 for s in summaries)
    assert pending_days(db_connection) == []

    runs_count = db_connection.execute(
        """
        SELECT count(*) AS n
        FROM ingest_results_ittf.ingest_runs
        WHERE endpoint = %s AND status = 'succeeded';
        """,
        (ENDPOINT_RESULTS_ITTF_DAY_MATCHES,),
    ).fetchone()
    assert runs_count == {"n": 2}
