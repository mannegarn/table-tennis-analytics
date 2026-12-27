"""Unit tests for Multisport MediaWiki route builders and ``MultisportClient``."""

from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest
from pydantic import ValidationError

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.multisport_api import (
    MultisportClient,
    TitleResolutions,
    _guard_outgoing_multisport_request,
)
from tt_stats.core.clients.multisport_routes import (
    DEFAULT_MULTISPORT_USER_AGENT,
    MEDIAWIKI_MAX_TITLES_PER_QUERY,
    get_multisport_api_url,
    get_multisport_parse_route,
    get_multisport_query_titles_route,
)
from tt_stats.core.config import Settings


def _test_settings(
    *,
    max_retry_attempts: int = 1,
    retry_wait_min_seconds: float = 0.01,
    retry_wait_max_seconds: float = 0.05,
    min_interval: float = 0.5,
) -> Settings:
    return Settings(
        _env_file=None,
        postgres_password="test_password",  # noqa: S106
        max_retry_attempts=max_retry_attempts,
        retry_wait_min_seconds=retry_wait_min_seconds,
        retry_wait_max_seconds=retry_wait_max_seconds,
        request_jitter_seconds=0.0,
        multisport_min_request_interval_seconds=min_interval,
    )


def test_settings_validate_multisport_bounds() -> None:
    s = _test_settings()
    assert s.multisport_max_concurrent_requests == 1
    assert s.multisport_min_request_interval_seconds == 0.5

    default_s = Settings(_env_file=None, postgres_password="test_password")  # noqa: S106
    assert default_s.multisport_max_concurrent_requests == 1
    assert default_s.multisport_min_request_interval_seconds == 0.7

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            postgres_password="test_password",  # noqa: S106
            multisport_max_concurrent_requests=3,
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            postgres_password="test_password",  # noqa: S106
            multisport_min_request_interval_seconds=0.4,
        )


def test_routes_enforce_strict_lang_allowlist_and_headers() -> None:
    assert get_multisport_api_url("en") == "https://en.wikipedia.org/w/api.php"
    assert get_multisport_api_url("de") == "https://de.wikipedia.org/w/api.php"

    for bad_lang in ("", "fr", "zh", "EN", "DE", "ttm.co.at"):
        with pytest.raises(ValueError, match="Unsupported multisport Wikipedia lang"):
            get_multisport_api_url(bad_lang)

    route = get_multisport_parse_route(
        "en", "Table tennis at the 2024 Summer Olympics \u2013 Men's singles"
    )
    assert route["url"] == "https://en.wikipedia.org/w/api.php"
    assert route["params"] == {
        "action": "parse",
        "page": "Table tennis at the 2024 Summer Olympics \u2013 Men's singles",
        "prop": "wikitext|revid",
        "redirects": "1",
        "format": "json",
    }
    assert route["headers"]["user-agent"] == DEFAULT_MULTISPORT_USER_AGENT
    assert route["headers"]["accept"] == "application/json"

    for bad_title in ("", "  padded", "has|pipe", "ctrl\nchar"):
        with pytest.raises(ValueError, match="Invalid MediaWiki page title"):
            get_multisport_parse_route("en", bad_title)

    with pytest.raises(ValueError, match="titles batch"):
        get_multisport_query_titles_route("en", [])
    with pytest.raises(ValueError, match="titles batch"):
        get_multisport_query_titles_route(
            "en", [f"Title {i}" for i in range(MEDIAWIKI_MAX_TITLES_PER_QUERY + 1)]
        )


def test_outgoing_guard_blocks_disallowed_hosts_ports_and_paths() -> None:
    async def _run() -> None:
        # Allowed requests pass cleanly.
        await _guard_outgoing_multisport_request(
            httpx.Request("GET", "https://en.wikipedia.org/w/api.php?action=parse")
        )
        await _guard_outgoing_multisport_request(
            httpx.Request("GET", "https://de.wikipedia.org:443/w/api.php?action=query")
        )

        # Disallowed hosts (explicitly including ttm.co.at), HTTP, port, path.
        blocked_urls = [
            "https://ttm.co.at/w/api.php",
            "https://fr.wikipedia.org/w/api.php",
            "http://en.wikipedia.org/w/api.php",
            "https://en.wikipedia.org:8443/w/api.php",
            "https://en.wikipedia.org/wiki/Main_Page",
        ]
        for url in blocked_urls:
            with pytest.raises(ApiRequestError, match="Blocked"):
                await _guard_outgoing_multisport_request(httpx.Request("GET", url))

    asyncio.run(_run())


def test_fetch_page_wikitext_validates_content_type_and_mediawiki_payload() -> None:
    def make_client(handler: httpx.MockTransport) -> MultisportClient:
        return MultisportClient(
            settings=_test_settings(),
            transport=handler,
            min_request_interval_seconds=0.0,
        )

    async def _run() -> None:
        # Happy path (en and de).
        def ok_handler(request: httpx.Request) -> httpx.Response:
            assert request.headers["user-agent"] == DEFAULT_MULTISPORT_USER_AGENT
            assert request.headers["accept"] == "application/json"
            assert request.url.params["redirects"] == "1"
            body = {
                "parse": {
                    "title": "Table tennis at the 2024 Summer Olympics",
                    "pageid": 74123456,
                    "revid": 124000001,
                    "wikitext": {"*": "== Results ==\n{{8TeamBracket}}"},
                }
            }
            return httpx.Response(
                200,
                text=json.dumps(body),
                headers={"content-type": "application/json; charset=utf-8"},
            )

        async with make_client(httpx.MockTransport(ok_handler)) as client:
            resp = await client.fetch_page_wikitext("en", "Test Page")
            assert resp.lang == "en"
            assert resp.page_id == 74123456
            assert resp.revid == 124000001
            assert resp.canonical_title == "Table tennis at the 2024 Summer Olympics"
            assert "{{8TeamBracket}}" in resp.wikitext
            assert resp.http_status == 200
            assert len(resp.payload_sha256) == 64

            resp_de = await client.fetch_page_wikitext("de", "Tischtennis")
            assert resp_de.lang == "de"

        # HTML error page disguised as 200 is rejected by Content-Type guard.
        html_transport = httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                text="<html><body>Rate limited</body></html>",
                headers={"content-type": "text/html; charset=utf-8"},
            )
        )
        async with make_client(html_transport) as client:
            with pytest.raises(
                ApiPayloadError, match="Unexpected MediaWiki Content-Type"
            ):
                await client.fetch_page_wikitext("en", "Test Page")

        # Missing Content-Type is rejected.
        no_ct_transport = httpx.MockTransport(
            lambda _req: httpx.Response(200, content=b'{"parse": {}}')
        )
        async with make_client(no_ct_transport) as client:
            with pytest.raises(ApiPayloadError, match="Missing Content-Type"):
                await client.fetch_page_wikitext("en", "Test Page")

        # MediaWiki {"error": ...} JSON is rejected.
        mw_err_transport = httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                text=json.dumps(
                    {
                        "error": {
                            "code": "missingtitle",
                            "info": "The page you specified doesn't exist.",
                        }
                    }
                ),
                headers={"content-type": "application/json; charset=utf-8"},
            )
        )
        async with make_client(mw_err_transport) as client:
            with pytest.raises(ApiPayloadError, match="missingtitle"):
                await client.fetch_page_wikitext("en", "No Such Page")

        # Missing required parse fields are rejected.
        bad_payloads = [
            {"parse": {"title": "T", "revid": 1, "wikitext": {"*": "x"}}},
            {"parse": {"title": "T", "pageid": 1, "wikitext": {"*": "x"}}},
            {"parse": {"pageid": 1, "revid": 1, "wikitext": {"*": "x"}}},
            {"parse": {"title": "T", "pageid": 1, "revid": 1, "wikitext": {"*": "  "}}},
        ]
        for bad in bad_payloads:
            bad_transport = httpx.MockTransport(
                lambda _req, body=bad: httpx.Response(
                    200,
                    text=json.dumps(body),
                    headers={"content-type": "application/json"},
                )
            )
            async with make_client(bad_transport) as client:
                with pytest.raises(ApiPayloadError):
                    await client.fetch_page_wikitext("en", "Broken Page")

    asyncio.run(_run())


def test_retry_and_request_pacing_inside_send_path() -> None:
    timestamps: list[float] = []
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        timestamps.append(time.monotonic())
        if attempts == 1:
            return httpx.Response(
                429,
                text="<html>429 Too Many Requests</html>",
                headers={
                    "content-type": "text/html",
                    "Retry-After": "0.12",
                },
            )
        body = {
            "parse": {
                "title": "Olympics 2024",
                "pageid": 100,
                "revid": 200,
                "wikitext": {"*": "ok"},
            }
        }
        return httpx.Response(
            200,
            text=json.dumps(body),
            headers={"content-type": "application/json"},
        )

    async def _run() -> None:
        settings = _test_settings(
            max_retry_attempts=2,
            retry_wait_min_seconds=0.01,
            retry_wait_max_seconds=0.02,
        )
        async with MultisportClient(
            settings=settings,
            transport=httpx.MockTransport(handler),
            min_request_interval_seconds=0.08,
        ) as client:
            resp1 = await client.fetch_page_wikitext("en", "Page 1")
            assert resp1.page_id == 100
            resp2 = await client.fetch_page_wikitext("en", "Page 2")
            assert resp2.page_id == 100

    asyncio.run(_run())

    assert len(timestamps) == 3
    # Attempt 2 waited at least Retry-After (0.12s) after the 429 on attempt 1.
    assert timestamps[1] - timestamps[0] >= 0.10
    # Second fetch waited at least min_request_interval_seconds (0.08s).
    assert timestamps[2] - timestamps[1] >= 0.06


def test_resolve_titles_batches_normalizes_redirects_and_flags_disambiguation() -> None:
    seen_batches: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["action"] == "query"
        assert request.url.params["redirects"] == "1"
        assert request.url.params["prop"] == "pageprops"
        assert request.url.params["ppprop"] == "disambiguation"
        batch = request.url.params["titles"].split("|")
        seen_batches.append(batch)

        if "ma_long" in batch:
            query_payload: dict[str, object] = {
                "normalized": [
                    {"from": "ma_long", "to": "Ma long"},
                    {"from": "li_qian", "to": "Li qian"},
                ],
                "redirects": [
                    {"from": "Ma long", "to": "Ma Long"},
                    {"from": "Lin Yun-Ju", "to": "Lin Yun-ju"},
                    {"from": "Li qian", "to": "Li Qian"},
                ],
                "pages": {
                    "1": {"pageid": 1, "ns": 0, "title": "Ma Long"},
                    "2": {"pageid": 2, "ns": 0, "title": "Lin Yun-ju"},
                    "3": {
                        "pageid": 3,
                        "ns": 0,
                        "title": "Li Qian",
                        "pageprops": {"disambiguation": ""},
                    },
                    "-1": {"ns": 0, "title": "Missing Player", "missing": ""},
                },
            }
        else:
            query_payload = {
                "pages": {
                    str(1000 + idx): {"pageid": 1000 + idx, "ns": 0, "title": t}
                    for idx, t in enumerate(batch)
                }
            }
        return httpx.Response(
            200,
            text=json.dumps({"batchcomplete": "", "query": query_payload}),
            headers={"content-type": "application/json; charset=utf-8"},
        )

    async def _run() -> None:
        async with MultisportClient(
            settings=_test_settings(),
            transport=httpx.MockTransport(handler),
            min_request_interval_seconds=0.0,
        ) as client:
            # Empty title list makes zero HTTP requests.
            empty = await client.resolve_titles("en", [])
            assert empty == TitleResolutions(
                redirect_map={}, disambiguation_titles=set()
            )
            assert seen_batches == []

            # Invalid lang still fails fast even when titles is empty.
            with pytest.raises(
                ValueError, match="Unsupported multisport Wikipedia lang"
            ):
                await client.resolve_titles("es", [])

            # 105 unique titles (plus duplicates) -> 3 batches: 50, 50, 5.
            titles = [
                "ma_long",
                "ma_long",  # duplicate removed
                "Lin Yun-Ju",
                "li_qian",
                "Missing Player",
                *[f"Player {i}" for i in range(101)],
            ]
            res = await client.resolve_titles("en", titles)
            assert [len(b) for b in seen_batches] == [50, 50, 5]

            # Both original and normalized forms resolve to the final canonical title.
            assert res.redirect_map["ma_long"] == "Ma Long"
            assert res.redirect_map["Ma long"] == "Ma Long"
            assert res.redirect_map["Lin Yun-Ju"] == "Lin Yun-ju"
            assert res.redirect_map["li_qian"] == "Li Qian"
            assert res.redirect_map["Li qian"] == "Li Qian"
            assert "Missing Player" not in res.redirect_map

            assert res.disambiguation_titles == {"Li Qian"}

            # Deterministic JSONB round-trip.
            roundtrip = TitleResolutions.from_dict(res.to_dict())
            assert roundtrip == res

    asyncio.run(_run())
