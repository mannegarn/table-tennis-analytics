"""Unit tests for the archived officialresult.json collector. No network, no DB."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from tt_stats.core.clients.wtt_api import WttClient
from tt_stats.core.collector import (
    EMPTY_SHA256,
    FetchSummary,
    PayloadShapeError,
    collect,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_WTT_ARCHIVED_RESULTS, RunRecord
from tt_stats.matches.collect import archived_results as archived_module
from tt_stats.matches.collect.archived_results import (
    ARCHIVED_RESULTS,
    check_payload,
)

EVENT_ID = 3216
DOC_1 = "TTEWTEAM--------------8FNL00010000--------"
DOC_2 = "TTEWTEAM--------------8FNL00020000--------"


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


def _row(
    *,
    event_id: int = EVENT_ID,
    document_code: str = DOC_1,
    card: Any = "default",
) -> dict[str, Any]:
    match_card: Any
    if card == "default":
        match_card = {
            "eventId": str(event_id),
            "documentCode": document_code,
            "resultStatus": "OFFICIAL",
        }
    else:
        match_card = card
    return {
        "eventId": str(event_id),
        "documentCode": document_code,
        "match_card": match_card,
    }


def test_check_payload_counts_non_null_cards_and_records_facts() -> None:
    payload = [
        _row(document_code=DOC_1),
        _row(document_code=DOC_2, card=None),
    ]
    checked = check_payload(EVENT_ID, payload)

    assert checked.error is None
    assert checked.received_count == 1
    assert checked.facts == {"rows_total": 2, "match_cards_found": 1}


def test_check_payload_accepts_empty_array() -> None:
    checked = check_payload(EVENT_ID, [])

    assert checked.error is None
    assert checked.received_count == 0
    assert checked.facts == {"rows_total": 0, "match_cards_found": 0}


def test_check_payload_rejects_non_list_or_non_dict_rows() -> None:
    with pytest.raises(PayloadShapeError, match="expected a list"):
        check_payload(EVENT_ID, {})

    with pytest.raises(PayloadShapeError, match="row 0 is not an object"):
        check_payload(EVENT_ID, ["bad"])


def test_check_payload_rejects_outer_row_contract_errors() -> None:
    wrong_event = check_payload(EVENT_ID, [_row(event_id=9999)])
    assert wrong_event.error is not None
    assert "eventId" in wrong_event.error

    missing_doc = check_payload(EVENT_ID, [{"eventId": str(EVENT_ID)}])
    assert missing_doc.error is not None
    assert "missing keys" in missing_doc.error


def test_check_payload_rejects_bad_match_cards() -> None:
    non_dict = check_payload(EVENT_ID, [_row(card="not-a-dict")])
    assert non_dict.error is not None
    assert "match_card is not an object" in non_dict.error

    wrong_card_event = check_payload(
        EVENT_ID,
        [_row(card={"eventId": "9999", "documentCode": DOC_1})],
    )
    assert wrong_card_event.error is not None
    assert "match_card eventId" in wrong_card_event.error

    blank_card_doc = check_payload(
        EVENT_ID,
        [_row(card={"eventId": str(EVENT_ID), "documentCode": "  "})],
    )
    assert blank_card_doc.error is not None
    assert "match_card has no non-empty documentCode" in blank_card_doc.error

    mismatched_card_doc = check_payload(
        EVENT_ID,
        [
            _row(
                document_code=DOC_1,
                card={"eventId": str(EVENT_ID), "documentCode": DOC_2},
            )
        ],
    )
    assert mismatched_card_doc.error is not None
    assert "does not match outer documentCode" in mismatched_card_doc.error

    duplicate_card_doc = check_payload(
        EVENT_ID,
        [_row(document_code=DOC_1), _row(document_code=DOC_1)],
    )
    assert duplicate_card_doc.error is not None
    assert "duplicate match_card documentCode" in duplicate_card_doc.error


async def test_collect_lands_populated_and_404_archived_events() -> None:
    landed: list[tuple[FetchSummary[int], Any]] = []
    recorded: list[RunRecord] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        if "/3216/" in request.url.path:
            return httpx.Response(
                200,
                json=[_row(document_code=DOC_1), _row(document_code=DOC_2, card=None)],
            )
        return httpx.Response(404, json={"error": "not found"})

    async with WttClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results = await collect(
            ARCHIVED_RESULTS,
            [3216, 2279],
            client=client,
            land=lambda summary, payload: landed.append((summary, payload)),
            record=recorded.extend,
            chunk_size=10,
        )

    assert len(results) == 2
    assert results[0].error is None
    assert results[0].status_code == 200
    assert results[0].received_count == 1
    assert results[0].facts == {"rows_total": 2, "match_cards_found": 1}

    assert results[1].error is None
    assert results[1].status_code == 404
    assert results[1].received_count == 0
    assert results[1].payload_sha256 == EMPTY_SHA256
    assert results[1].facts == {}

    assert [summary.key for summary, _ in landed] == [3216, 2279]
    assert landed[1][1] == []
    assert [r.endpoint for r in recorded] == [
        ENDPOINT_WTT_ARCHIVED_RESULTS,
        ENDPOINT_WTT_ARCHIVED_RESULTS,
    ]
    assert [r.status for r in recorded] == ["succeeded", "succeeded"]


def test_queue_bypasses_pending_view_when_event_ids_given() -> None:
    conn = MagicMock()
    settings = _settings()

    queued = archived_module._queue(conn, settings, [3216, 3263, 3241])

    assert queued == [(3216, None), (3263, None), (3241, None)]
    conn.execute.assert_not_called()
