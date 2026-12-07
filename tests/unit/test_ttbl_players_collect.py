"""Unit tests for the TTBL player profile collector."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.collector import PayloadShapeError, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_PLAYER, RunRecord
from tt_stats.ttbl.land import PlayerKey
from tt_stats.ttbl.players import PLAYERS, check_payload
from tt_stats.ttbl.players import main as players_main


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


def _html(next_data: dict[str, Any]) -> bytes:
    encoded = json.dumps(next_data)
    return (
        '<html><script id="__NEXT_DATA__" type="application/json">'
        f"{encoded}</script></html>"
    ).encode()


def _sample_player_payload(
    league_player_id: str, permanent_id: str = "perm-1"
) -> dict[str, Any]:
    return {
        "pageProps": {
            "player": {
                "id": league_player_id,
                "seasonPlayer": {
                    "playerId": permanent_id,
                    "firstName": "Anton",
                    "lastName": "Källberg",
                },
            }
        }
    }


def test_check_payload_validates_player_and_rejects_redirect() -> None:
    key = PlayerKey("lp-1", "2025-2026")

    ok = check_payload(key, _sample_player_payload("lp-1"))
    assert (ok.received_count, ok.error) == (1, None)

    pokal_payload = _sample_player_payload("lp-pokal-1", "perm-shared")
    pokal_payload["pageProps"]["player"]["league"] = "Pokal"
    pokal_ok = check_payload(PlayerKey("lp-pokal-1", "2025-2026"), pokal_payload)
    assert (pokal_ok.received_count, pokal_ok.error) == (1, None)

    with pytest.raises(PayloadShapeError, match="expected player JSON object"):
        check_payload(key, ["not-a-dict"])

    with pytest.raises(PayloadShapeError, match="redirected"):
        check_payload(key, {"pageProps": {"__N_REDIRECT": "/en/bundesliga/players"}})

    with pytest.raises(PayloadShapeError, match=r"pageProps\.player"):
        check_payload(key, {"pageProps": {"player": None}})

    blank_id = check_payload(key, _sample_player_payload(" "))
    assert blank_id.error is not None
    assert "player.id" in blank_id.error

    missing_perm = check_payload(key, _sample_player_payload("lp-1", permanent_id=" "))
    assert missing_perm.error is not None
    assert "seasonPlayer.playerId" in missing_perm.error


async def test_players_collect_bootstraps_build_id_once_and_records_runs() -> None:
    html_calls = 0
    recorded: list[RunRecord] = []
    landed: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal html_calls
        if request.url.path == "/en/bundesliga/gameschedule/current/current/all":
            html_calls += 1
            return httpx.Response(200, content=_html({"buildId": "b-99"}))
        if request.url.path == "/_next/data/b-99/en/bundesliga/players/lp-1.json":
            return httpx.Response(200, json=_sample_player_payload("lp-1", "perm-1"))
        if request.url.path == "/_next/data/b-99/en/bundesliga/players/lp-2.json":
            return httpx.Response(200, json=_sample_player_payload("lp-2", "perm-2"))
        return httpx.Response(404)

    keys = [PlayerKey("lp-1", "2025-2026"), PlayerKey("lp-2", "2025-2026")]
    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results = await collect(
            PLAYERS,
            keys,
            client=client,
            land_chunk=lambda items: landed.extend(
                s.key.league_player_id for s, _ in items
            ),
            record=recorded.extend,
        )

    assert html_calls == 1
    assert all(r.error is None for r in results)
    assert landed == ["lp-1", "lp-2"]
    assert [(r.endpoint, r.entity_key, r.status) for r in recorded] == [
        (ENDPOINT_TTBL_PLAYER, "lp-1", "succeeded"),
        (ENDPOINT_TTBL_PLAYER, "lp-2", "succeeded"),
    ]


async def test_players_collect_follows_player_to_player_redirect() -> None:
    recorded: list[RunRecord] = []
    landed: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/en/bundesliga/gameschedule/current/current/all":
            return httpx.Response(200, content=_html({"buildId": "b-99"}))
        if request.url.path == "/_next/data/b-99/en/bundesliga/players/lp-old.json":
            return httpx.Response(
                200,
                json={"pageProps": {"__N_REDIRECT": "/en/bundesliga/players/lp-canon"}},
            )
        if request.url.path == "/_next/data/b-99/en/bundesliga/players/lp-canon.json":
            return httpx.Response(
                200, json=_sample_player_payload("lp-canon", "perm-canon")
            )
        if request.url.path == "/_next/data/b-99/en/bundesliga/players/lp-missing.json":
            return httpx.Response(
                200, json={"pageProps": {"__N_REDIRECT": "/en/bundesliga/players"}}
            )
        return httpx.Response(404)

    keys = [PlayerKey("lp-old", "2025-2026"), PlayerKey("lp-missing", "2025-2026")]
    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results = await collect(
            PLAYERS,
            keys,
            client=client,
            land_chunk=lambda items: landed.extend(
                (s.key.league_player_id, payload["pageProps"]["player"]["id"])
                for s, payload in items
            ),
            record=recorded.extend,
        )

    assert len(results) == 2
    assert results[0].error is None
    assert results[1].error is not None
    assert "redirected" in results[1].error
    assert landed == [("lp-old", "lp-canon")]
    assert [(r.endpoint, r.entity_key, r.status) for r in recorded] == [
        (ENDPOINT_TTBL_PLAYER, "lp-old", "succeeded"),
        (ENDPOINT_TTBL_PLAYER, "lp-missing", "failed"),
    ]


def test_players_main_rejects_non_positive_limit_before_db_or_settings() -> None:
    with pytest.raises(SystemExit) as caught:
        players_main(["--limit", "0"])
    assert caught.value.code == 2


async def test_players_main_land_chunk_forwards_blocked_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tt_stats.ttbl.players as players_mod

    captured: dict[str, Any] = {}
    blocked_key = PlayerKey("lp-1", "2025-2026")

    class _FakeClient:
        build_id = "bid-1"

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(players_mod, "TtblClient", _FakeClient)
    monkeypatch.setattr(
        players_mod,
        "land_players_chunk",
        lambda _conn, _items, *, build_id: [blocked_key] if build_id == "bid-1" else [],
    )

    def fake_collector_main(*_args: Any, **kwargs: Any) -> int:
        captured["client_factory"] = kwargs["client_factory"]
        captured["land_chunk"] = kwargs["land_chunk"]
        return 0

    monkeypatch.setattr(players_mod, "collector_main", fake_collector_main)
    assert players_main([]) == 0
    async with captured["client_factory"]():
        assert captured["land_chunk"](object(), []) == [blocked_key]
