"""Unit tests for ingestion run status and fault-tolerant run recording."""

from __future__ import annotations

import logging
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from psycopg import sql

from tt_stats.core.ingest_runs import (
    ENDPOINT_WTT_EVENTCALENDAR,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    RunRecord,
    record_run,
    record_runs,
    safe_record_run,
    safe_record_runs,
    status_for,
)

if TYPE_CHECKING:
    import pytest


def _sample_run() -> RunRecord:
    return RunRecord(
        endpoint=ENDPOINT_WTT_EVENTCALENDAR,
        entity_key="2023",
        status=STATUS_SUCCEEDED,
        started_at=datetime.now(tz=UTC),
        http_status=200,
        received_count=10,
    )


def test_status_for_maps_error_to_status() -> None:
    assert status_for(None) == STATUS_SUCCEEDED
    assert status_for("boom") == STATUS_FAILED


def test_safe_record_run_noop_when_callback_is_none() -> None:
    safe_record_run(None, _sample_run())


def test_safe_record_run_swallows_and_logs_callback_failures(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.core.ingest_runs")

    def broken(_run: RunRecord) -> None:
        raise RuntimeError("disk full")

    safe_record_run(broken, _sample_run())

    records = [r for r in caplog.records if r.getMessage() == "ingest_run_not_recorded"]
    assert len(records) == 1
    assert records[0].__dict__["entity_key"] == "2023"
    assert "disk full" in records[0].__dict__["error"]


class _FakeCursor:
    def __init__(self, executed: list[tuple[Any, list[tuple[Any, ...]]]]) -> None:
        self._executed = executed

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def executemany(self, query: Any, params_seq: list[tuple[Any, ...]]) -> None:
        self._executed.append((query, list(params_seq)))


class _FakeConnection:
    def __init__(self) -> None:
        self.executed: list[tuple[Any, list[tuple[Any, ...]]]] = []

    def transaction(self) -> Any:
        return nullcontext()

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.executed)


def test_record_runs_targets_requested_schema_safely() -> None:
    conn = _FakeConnection()
    run = _sample_run()

    record_runs(conn, [])  # type: ignore[arg-type]
    assert conn.executed == []

    record_run(conn, run)  # type: ignore[arg-type]
    record_runs(conn, [run], schema="ingest_ttbl")  # type: ignore[arg-type]

    assert len(conn.executed) == 2
    default_query, default_params = conn.executed[0]
    ttbl_query, ttbl_params = conn.executed[1]
    assert isinstance(default_query, sql.Composed)
    assert isinstance(ttbl_query, sql.Composed)
    assert 'INSERT INTO "ingest_wtt".ingest_runs' in default_query.as_string(None)
    assert 'INSERT INTO "ingest_ttbl".ingest_runs' in ttbl_query.as_string(None)
    assert len(default_params) == 1
    assert len(ttbl_params) == 1
    assert ttbl_params[0][:3] == (ENDPOINT_WTT_EVENTCALENDAR, "2023", STATUS_SUCCEEDED)


def test_record_runs_never_finishes_before_it_started() -> None:
    """A clock that jumps back must not break ``ingest_runs_window_check``."""
    conn = _FakeConnection()
    now = datetime.now(tz=UTC)
    normal = replace(_sample_run(), started_at=now - timedelta(minutes=1))
    clock_jumped_back = replace(_sample_run(), started_at=now + timedelta(hours=1))

    record_runs(conn, [normal, clock_jumped_back])  # type: ignore[arg-type]

    _query, params = conn.executed[0]
    normal_started, normal_finished = params[0][3:5]
    jumped_started, jumped_finished = params[1][3:5]
    assert normal_started == normal.started_at
    assert normal_started < normal_finished < clock_jumped_back.started_at
    assert jumped_started == jumped_finished == clock_jumped_back.started_at


def test_safe_record_runs_noop_and_swallows_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.core.ingest_runs")
    safe_record_runs(None, [_sample_run()])
    safe_record_runs(lambda _runs: None, [])

    def broken(_runs: Any) -> None:
        raise RuntimeError("db unavailable")

    safe_record_runs(broken, [_sample_run()])
    records = [
        r for r in caplog.records if r.getMessage() == "ingest_runs_not_recorded"
    ]
    assert len(records) == 1
    assert records[0].__dict__["count"] == 1
    assert "db unavailable" in records[0].__dict__["error"]
