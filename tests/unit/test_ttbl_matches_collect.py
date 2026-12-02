"""Unit tests for the TTBL finished matches collector."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.collector import PayloadShapeError, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_MATCH, RunRecord
from tt_stats.ttbl.land import MatchKey
from tt_stats.ttbl.matches import MATCHES, check_payload
from tt_stats.ttbl.matches import main as matches_main


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


def _sample_match_payload(match_id: str) -> dict[str, Any]:
    return {
        "id": match_id,
        "matchState": "Finished",
        "games": [
            {"index": 1, "gameState": "Finished"},
            {"index": 2, "gameState": "Finished"},
            {"index": 3, "gameState": "Finished"},
            {"index": 4, "gameState": "Finished"},
            {"index": 5, "gameState": "Inactive"},
        ],
    }


def test_check_payload_validates_match_id_and_rubbers() -> None:
    key = MatchKey("match-1", "2025-2026", 1, "Finished")

    ok = check_payload(key, _sample_match_payload("match-1"))
    assert (ok.received_count, ok.error) == (5, None)

    with pytest.raises(PayloadShapeError, match="expected match JSON object"):
        check_payload(key, ["not-a-dict"])

    with pytest.raises(PayloadShapeError, match="rubber rows"):
        check_payload(key, {"id": "match-1", "games": None})

    id_mismatch = check_payload(key, _sample_match_payload("other-id"))
    assert id_mismatch.error is not None
    assert "match id mismatch" in id_mismatch.error

    bad_rubber = check_payload(
        key,
        {"id": "match-1", "games": [{"index": 0, "gameState": ""}]},
    )
    assert bad_rubber.error is not None
    assert "invalid 'index'" in bad_rubber.error
    assert "gameState" in bad_rubber.error


async def test_matches_collect_lands_valid_and_fails_fast_on_400() -> None:
    seen_calls: list[str] = []
    recorded: list[RunRecord] = []
    landed: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_calls.append(request.url.path)
        if request.url.path.endswith("/good-match"):
            return httpx.Response(
                200,
                content=json.dumps(_sample_match_payload("good-match")).encode(),
            )
        return httpx.Response(400, json={"error": "Incorrect MatchId"})

    keys = [
        MatchKey("good-match", "2025-2026", 1, "Finished"),
        MatchKey("bad-match", "2025-2026", 1, "Finished"),
    ]
    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results = await collect(
            MATCHES,
            keys,
            client=client,
            land_chunk=lambda items: landed.extend(s.key.match_id for s, _ in items),
            record=recorded.extend,
        )

    assert seen_calls == [
        "/api/internal/match/good-match",
        "/api/internal/match/bad-match",
    ]
    assert [r.error is None for r in results] == [True, False]
    assert landed == ["good-match"]
    assert [(r.endpoint, r.entity_key, r.status, r.http_status) for r in recorded] == [
        (ENDPOINT_TTBL_MATCH, "good-match", "succeeded", 200),
        (ENDPOINT_TTBL_MATCH, "bad-match", "failed", 400),
    ]
    assert recorded[0].received_count == 5


def test_matches_main_rejects_non_positive_limit_before_db_or_settings() -> None:
    with pytest.raises(SystemExit) as caught:
        matches_main(["--limit", "0"])
    assert caught.value.code == 2
