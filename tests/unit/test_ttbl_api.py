"""Unit tests for the TTBL async client and __NEXT_DATA__ HTML parser."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.ttbl_api import TtblClient, extract_next_data
from tt_stats.core.clients.ttbl_routes import DEFAULT_TTBL_USER_AGENT
from tt_stats.core.config import Settings


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


def _html_with_next_data(payload: dict[str, Any]) -> bytes:
    encoded = json.dumps(payload)
    return (
        "<!DOCTYPE html><html><head></head><body>"
        f'<script id="__NEXT_DATA__" type="application/json">{encoded}</script>'
        "</body></html>"
    ).encode()


# --- extract_next_data ------------------------------------------------------


def test_extract_next_data_parses_standard_and_variant_tags() -> None:
    payload = {"buildId": "build-123", "props": {"pageProps": {"seasons": []}}}

    assert extract_next_data(_html_with_next_data(payload).decode()) == payload

    reversed_attrs = (
        "<html><!-- <script id='__NEXT_DATA__'>{}</script> -->"
        f'<SCRIPT\n  type="application/json"\n  nonce="abc"\n  id=\'__NEXT_DATA__\'\n>'
        f"{json.dumps(payload)}</SCRIPT></html>"
    )
    assert extract_next_data(reversed_attrs) == payload


def test_extract_next_data_preserves_entities_inside_json_strings() -> None:
    raw_html = (
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"team": "A &amp; B", "buildId": "b1"}'
        "</script>"
    )
    assert extract_next_data(raw_html) == {"team": "A &amp; B", "buildId": "b1"}


@pytest.mark.parametrize(
    ("html", "message"),
    [
        ("<html><body>No script here</body></html>", "Missing"),
        ("<html><script data-id='__NEXT_DATA__'>{}</script></html>", "Missing"),
        ('<html><script id="__NEXT_DATA__">{"a": 1}', "Unclosed"),
        ('<html><script id="__NEXT_DATA__">   </script></html>', "Empty"),
        ('<html><script id="__NEXT_DATA__">{not json</script></html>', "Invalid"),
        ('<html><script id="__NEXT_DATA__">["list"]</script></html>', "JSON object"),
        ('<html><script id="__NEXT_DATA__">"str"</script></html>', "JSON object"),
        ('<html><script id="__NEXT_DATA__">null</script></html>', "JSON object"),
    ],
)
def test_extract_next_data_rejects_invalid_html_or_json(
    html: str, message: str
) -> None:
    with pytest.raises(ApiPayloadError, match=message):
        extract_next_data(html)


# --- TtblClient configuration & transport -----------------------------------


def test_client_defaults_to_ttbl_concurrency_and_allows_override() -> None:
    default_client = TtblClient(settings=_settings(wtt_max_concurrent_requests=25))
    assert default_client.max_concurrent_requests == 50

    override_client = TtblClient(settings=_settings(), max_concurrent_requests=2)
    assert override_client.max_concurrent_requests == 2


async def test_client_sends_ttbl_default_user_agent_unless_overridden() -> None:
    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers["user-agent"])
        return httpx.Response(200, json={"id": "m-1"})

    async with TtblClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_match("m-1")

    assert seen_ua == [DEFAULT_TTBL_USER_AGENT]


async def test_client_caps_concurrent_requests_to_ttbl_limit() -> None:
    in_flight = 0
    peak = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, json={"id": "m1"})

    async with TtblClient(
        settings=_settings(ttbl_max_concurrent_requests=2),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(*(client.fetch_match(f"m-{i}") for i in range(6)))

    assert peak <= 2


async def test_fetch_schedule_page_follows_redirects_and_preserves_raw_bytes() -> None:
    payload = {"buildId": "hc7kBATE-_DwLE4jGFy68", "props": {"pageProps": {}}}
    raw_html = _html_with_next_data(payload)
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.url.path.endswith("/current/current/all"):
            return httpx.Response(
                307, headers={"Location": "/en/bundesliga/gameschedule/2026-2027/9/all"}
            )
        return httpx.Response(200, content=raw_html)

    async with TtblClient(
        settings=_settings(user_agent="ttbl-test-agent"),
        transport=httpx.MockTransport(handler),
    ) as client:
        current = await client.fetch_schedule_page()
        seasonal = await client.fetch_schedule_page("2025-2026")

    assert seen_urls == [
        "https://www.ttbl.de/en/bundesliga/gameschedule/current/current/all",
        "https://www.ttbl.de/en/bundesliga/gameschedule/2026-2027/9/all",
        "https://www.ttbl.de/en/bundesliga/gameschedule/2025-2026/current/all",
    ]
    assert current.status_code == 200
    assert current.content == raw_html
    assert (
        hashlib.sha256(current.content).hexdigest()
        == hashlib.sha256(raw_html).hexdigest()
    )
    assert current.data == payload
    assert seasonal.data == payload


async def test_fetch_schedule_page_rejects_empty_season() -> None:
    async with TtblClient(settings=_settings()) as client:
        with pytest.raises(ValueError, match="Invalid season path segment"):
            await client.fetch_schedule_page("")
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            await client.fetch_schedule_page(competition="cup")


async def test_fetch_schedule_and_gameday_route_pokal_competition() -> None:
    pokal_html = _html_with_next_data(
        {"buildId": "b-pokal", "props": {"pageProps": {}}}
    )
    pokal_gd = {"pageProps": {"selectedGameday": {"index": 4}, "matches": []}}
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path.startswith("/en/pokal/gameschedule/"):
            return httpx.Response(200, content=pokal_html)
        if (
            request.url.path
            == "/_next/data/b-pokal/en/pokal/gameschedule/2025-2026/4/all.json"
        ):
            return httpx.Response(200, json=pokal_gd)
        return httpx.Response(404)

    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        cur = await client.fetch_schedule_page(competition="pokal")
        season = await client.fetch_schedule_page("2025-2026", competition="pokal")
        gd = await client.fetch_gameday("b-pokal", "2025-2026", 4, competition="pokal")
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            await client.fetch_gameday("b-pokal", "2025-2026", 4, competition="cup")

    assert seen_paths == [
        "/en/pokal/gameschedule/current/current/all",
        "/en/pokal/gameschedule/2025-2026/current/all",
        "/_next/data/b-pokal/en/pokal/gameschedule/2025-2026/4/all.json",
    ]
    assert cur.data["buildId"] == "b-pokal"
    assert season.data["buildId"] == "b-pokal"
    assert gd.data == pokal_gd


# --- buildId bootstrap & caching --------------------------------------------


async def test_fetch_build_id_returns_string_and_rejects_invalid_values() -> None:
    valid_html = _html_with_next_data({"buildId": "hc7kBATE-_DwLE4jGFy68"})

    async with TtblClient(
        settings=_settings(),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, content=valid_html)
        ),
    ) as client:
        assert await client.fetch_build_id() == "hc7kBATE-_DwLE4jGFy68"


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},
        {"buildId": None},
        {"buildId": 123},
        {"buildId": ""},
        {"buildId": "   "},
        {"buildId": "bad/id"},
        {"buildId": "bad id"},
    ],
)
async def test_fetch_build_id_raises_on_missing_or_invalid_build_id(
    bad_payload: dict[str, Any],
) -> None:
    html = _html_with_next_data(bad_payload)
    async with TtblClient(
        settings=_settings(),
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=html)),
    ) as client:
        with pytest.raises(ApiPayloadError, match="buildId"):
            await client.fetch_build_id()


async def test_get_build_id_caches_once_and_does_not_cache_failures() -> None:
    calls = 0
    valid_html = _html_with_next_data({"buildId": "fresh-build-42"})

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, text="<html>maintenance</html>")
        return httpx.Response(200, content=valid_html)

    async with TtblClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.build_id is None
        with pytest.raises(ApiPayloadError, match="Missing"):
            await client.get_build_id()
        assert client.build_id is None

        results = await asyncio.gather(*(client.get_build_id() for _ in range(4)))
        assert results == ["fresh-build-42"] * 4
        assert client.build_id == "fresh-build-42"
        assert calls == 2


# --- gameday & match JSON endpoints + retry / fail-fast ---------------------


async def test_fetch_gameday_and_match_preserve_bytes_and_fail_fast_on_4xx() -> None:
    empty_gameday_raw = json.dumps(
        {"pageProps": {"matches": []}, "__N_SSP": True}
    ).encode()
    match_raw = json.dumps({"id": "m-1", "games": []}).encode()
    seen_400_calls = 0
    seen_404_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_400_calls, seen_404_calls
        assert request.headers["user-agent"] == "ttbl-test"
        if (
            request.url.path
            == "/_next/data/b1/en/bundesliga/gameschedule/2026-2027/23/all.json"
        ):
            return httpx.Response(200, content=empty_gameday_raw)
        if (
            request.url.path
            == "/_next/data/stale/en/bundesliga/gameschedule/2026-2027/1/all.json"
        ):
            seen_404_calls += 1
            return httpx.Response(404, text="Not Found")
        if request.url.path == "/api/internal/match/m-1":
            return httpx.Response(200, content=match_raw)
        if request.url.path == "/api/internal/match/bad-id":
            seen_400_calls += 1
            return httpx.Response(400, json={"error": "Incorrect MatchId"})
        if request.url.path == "/_next/data/b1/en/bundesliga/players/p-1.json":
            return httpx.Response(200, json={"pageProps": {"player": {"id": "p-1"}}})
        return httpx.Response(500)

    async with TtblClient(
        settings=_settings(user_agent="ttbl-test"),
        transport=httpx.MockTransport(handler),
    ) as client:
        gd_resp = await client.fetch_gameday("b1", "2026-2027", 23)
        match_resp = await client.fetch_match("m-1")
        player_resp = await client.fetch_player("b1", "p-1")

        with pytest.raises(ApiRequestError) as gd_err:
            await client.fetch_gameday("stale", "2026-2027", 1)
        with pytest.raises(ApiRequestError) as match_err:
            await client.fetch_match("bad-id")

    assert gd_resp.content == empty_gameday_raw
    assert gd_resp.data == {"pageProps": {"matches": []}, "__N_SSP": True}
    assert match_resp.content == match_raw
    assert match_resp.data == {"id": "m-1", "games": []}
    assert player_resp.data == {"pageProps": {"player": {"id": "p-1"}}}
    assert gd_err.value.status_code == 404
    assert match_err.value.status_code == 400
    assert seen_404_calls == 1
    assert seen_400_calls == 1


async def test_ttbl_client_retries_429_and_503_then_succeeds() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.001"})
        if attempts == 2:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(200, json={"id": "m-ok"})

    async with TtblClient(
        settings=_settings(max_retry_attempts=3),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_match("m-ok")

    assert attempts == 3
    assert response.data == {"id": "m-ok"}
