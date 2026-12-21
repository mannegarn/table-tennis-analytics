"""Unit tests for the WTT player directory collector. No network, no database."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.wtt_api import WttClient
from tt_stats.core.collector import FetchSummary, PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_WTT_PLAYER_DIRECTORY, RunRecord
from tt_stats.players.directory_collect import (
    _record_full_sync_outcome,
    check_payload,
    collect_directory_pages,
)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "postgres_password": "test",
        "max_retry_attempts": 1,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
    }
    values.update(overrides)
    return Settings(**values)


def _page_payload(ids: Sequence[int]) -> dict[str, Any]:
    return {
        "Version": "0.1.0",
        "Source": "ITTF/WTT",
        "StatusCode": 200,
        "Result": [
            {
                "IttfId": str(pid),
                "PlayerName": f"Player {pid}",
                "CountryCode": "GER",
                "Gender": "M",
            }
            for pid in ids
        ],
    }


def test_check_payload_accepts_valid_and_empty_pages() -> None:
    for payload, count in (
        (_page_payload([100001, 100002]), 2),
        ({"Result": []}, 0),
        ({"Result": None}, 0),
    ):
        checked = check_payload(1, payload)
        assert (checked.received_count, checked.error) == (count, None)


def test_check_payload_rejects_bad_ittf_id_and_wrong_shapes() -> None:
    bad = check_payload(2, {"Result": [{"IttfId": "abc", "PlayerName": "Bad"}]})
    assert bad.received_count == 0
    assert bad.error is not None
    assert "invalid IttfId" in bad.error

    unicode_digit = check_payload(2, {"Result": [{"IttfId": "²", "PlayerName": "Bad"}]})
    assert unicode_digit.received_count == 0
    assert unicode_digit.error is not None
    assert "invalid IttfId" in unicode_digit.error

    with pytest.raises(PayloadShapeError):
        check_payload(1, ["not-a-dict"])
    with pytest.raises(PayloadShapeError):
        check_payload(1, {"Result": "bad"})
    with pytest.raises(PayloadShapeError):
        check_payload(1, {"Result": ["not-a-dict"]})


async def test_collect_directory_pages_stops_when_wave_hits_short_page() -> None:
    pages_data = {
        1: [100001, 100002],
        2: [100003, 100004],
        3: [100005],
        4: [],
    }
    requested: list[int] = []
    landed_chunks: list[list[tuple[int, int]]] = []
    recorded_runs: list[RunRecord] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["limit"] == "2"
        page = int(request.url.params["page"])
        requested.append(page)
        return httpx.Response(200, json=_page_payload(pages_data.get(page, [])))

    def land_chunk(items: Sequence[tuple[FetchSummary[int], Any]]) -> list[int]:
        landed_chunks.append([(s.key, s.received_count) for s, _ in items])
        return []

    async with WttClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results, reached_end = await collect_directory_pages(
            client=client,
            chunk_size=2,
            page_size=2,
            reason="new",
            land_chunk=land_chunk,
            record=recorded_runs.extend,
        )

    assert reached_end is True
    assert sorted(requested) == [1, 2, 3, 4]
    assert [(r.key, r.received_count, r.error) for r in results] == [
        (1, 2, None),
        (2, 2, None),
        (3, 1, None),
        (4, 0, None),
    ]
    assert landed_chunks == [[(1, 2), (2, 2)], [(3, 1), (4, 0)]]
    assert [r.endpoint for r in recorded_runs] == [ENDPOINT_WTT_PLAYER_DIRECTORY] * 4
    assert [r.entity_key for r in recorded_runs] == [
        "page:1",
        "page:2",
        "page:3",
        "page:4",
    ]


async def test_collect_directory_pages_stops_when_entire_wave_fails() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "server error"})

    async with WttClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results, reached_end = await collect_directory_pages(
            client=client,
            chunk_size=2,
            page_size=2,
            reason="weekly",
        )

    assert reached_end is False
    assert len(results) == 2
    assert all(r.error is not None for r in results)


async def test_collect_directory_pages_manual_pages_mode() -> None:
    requested: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        requested.append(page)
        return httpx.Response(200, json=_page_payload([100000 + page]))

    async with WttClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results, reached_end = await collect_directory_pages(
            client=client,
            chunk_size=2,
            page_size=2,
            pages=[5, 10],
        )

    assert reached_end is False
    assert sorted(requested) == [5, 10]
    assert [r.key for r in results] == [5, 10]


def test_record_full_sync_outcome_returns_false_on_incomplete_or_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[RunRecord] = []
    monkeypatch.setattr(
        "tt_stats.players.directory_collect.safe_record_run",
        lambda _fn, rec: recorded.append(rec),
    )
    now = datetime.now(tz=UTC)
    ok_page = FetchSummary(
        key=1,
        status_code=200,
        received_count=5,
        payload_sha256="a" * 64,
        fetched_at=now,
        error=None,
    )
    empty_page = FetchSummary(
        key=1,
        status_code=200,
        received_count=0,
        payload_sha256="a" * 64,
        fetched_at=now,
        error=None,
    )
    err_page = FetchSummary(
        key=2,
        status_code=500,
        received_count=0,
        payload_sha256=None,
        fetched_at=now,
        error="boom",
    )

    dummy_conn: Any = object()
    assert (
        _record_full_sync_outcome(
            dummy_conn, started_at=now, results=[ok_page], reached_end=True
        )
        is True
    )
    assert (
        _record_full_sync_outcome(
            dummy_conn, started_at=now, results=[empty_page], reached_end=True
        )
        is False
    )
    assert (
        _record_full_sync_outcome(
            dummy_conn, started_at=now, results=[ok_page], reached_end=False
        )
        is False
    )
    assert (
        _record_full_sync_outcome(
            dummy_conn, started_at=now, results=[ok_page, err_page], reached_end=True
        )
        is False
    )
    assert [r.status for r in recorded] == ["succeeded", "failed", "failed", "failed"]
