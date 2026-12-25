"""Unit tests for China upstream route builders and ``ChinaClient``."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from tt_stats.core.clients.china_api import ChinaClient
from tt_stats.core.clients.china_routes import (
    DEFAULT_CHINA_USER_AGENT,
    TTMEDIA_BASE_URL,
    ZHWIKI_API_URL,
    get_china_ttmedia_event_route,
    get_china_ttmedia_player_route,
    get_china_zhwiki_parse_route,
)
from tt_stats.core.clients.http import ApiRequestError
from tt_stats.core.config import Settings


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        postgres_password="test_password",  # noqa: S106
        max_retry_attempts=1,
        request_jitter_seconds=0.0,
    )


def test_zhwiki_parse_route_validates_and_builds_params() -> None:
    title = "中华人民共和国第十五届运动会乒乓球比赛 (成年组)"
    route = get_china_zhwiki_parse_route(title)
    assert route["url"] == ZHWIKI_API_URL
    assert route["params"]["action"] == "parse"
    assert route["params"]["prop"] == "wikitext|revid"
    assert route["headers"]["user-agent"] == DEFAULT_CHINA_USER_AGENT

    with pytest.raises(ValueError, match=r"zh\.wikipedia page title"):
        get_china_zhwiki_parse_route("  leading space")


def test_ttmedia_routes_validate_slugs() -> None:
    ev = get_china_ttmedia_event_route("2025-chinese-super-league")
    assert ev["url"] == f"{TTMEDIA_BASE_URL}/tournaments/2025-chinese-super-league/"

    pl = get_china_ttmedia_player_route("wang-chuqin")
    assert pl["url"] == f"{TTMEDIA_BASE_URL}/players/wang-chuqin/"

    for bad in ("", "Wang-Chuqin", "../wp-admin", "a/b", "slug with space"):
        with pytest.raises(ValueError, match="Invalid event_slug"):
            get_china_ttmedia_event_route(bad)
        with pytest.raises(ValueError, match="Invalid player_slug"):
            get_china_ttmedia_player_route(bad)


def test_china_client_fetches_zhwiki_and_ttmedia_via_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "zh.wikipedia.org":
            body = {"parse": {"title": "Test", "revid": 1, "wikitext": {"*": "hi"}}}
            return httpx.Response(
                200,
                text=json.dumps(body),
                headers={"content-type": "application/json"},
            )
        if request.url.host == "tabletennis.media":
            return httpx.Response(200, text="<html>ok</html>")
        return httpx.Response(404)

    async def _run() -> None:
        async with ChinaClient(
            settings=_test_settings(),
            transport=httpx.MockTransport(handler),
        ) as client:
            r1 = await client.fetch_zhwiki_page("Test")
            assert r1.status_code == 200
            assert r1.data["parse"]["revid"] == 1

            r2 = await client.fetch_ttmedia_event("2025-chinese-super-league")
            assert r2.status_code == 200
            assert "ok" in r2.data

            r3 = await client.fetch_ttmedia_player("wang-chuqin")
            assert r3.status_code == 200

    asyncio.run(_run())


def test_china_client_blocks_disallowed_redirect_host_and_wp_admin() -> None:
    def redirect_evil(request: httpx.Request) -> httpx.Response:
        if request.url.host == "tabletennis.media":
            return httpx.Response(
                302, headers={"location": "https://evil.example.com/x"}
            )
        return httpx.Response(200, text="nope")

    def redirect_wp_admin(request: httpx.Request) -> httpx.Response:
        if "/tournaments/" in request.url.path:
            return httpx.Response(
                302,
                headers={"location": "https://tabletennis.media/wp-admin/"},
            )
        return httpx.Response(200, text="nope")

    async def _run() -> None:
        async with ChinaClient(
            settings=_test_settings(),
            transport=httpx.MockTransport(redirect_evil),
        ) as client:
            with pytest.raises(ApiRequestError, match="disallowed China upstream URL"):
                await client.fetch_ttmedia_event("2025-chinese-super-league")

        async with ChinaClient(
            settings=_test_settings(),
            transport=httpx.MockTransport(redirect_wp_admin),
        ) as client:
            with pytest.raises(ApiRequestError, match="wp-admin"):
                await client.fetch_ttmedia_event("2025-chinese-super-league")

    asyncio.run(_run())
