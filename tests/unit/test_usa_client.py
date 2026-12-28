"""Unit tests for USA Omnipong route builders, allowlist, CP1252 decoder, and client."""

from __future__ import annotations

import asyncio
import codecs
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.usa_api import (
    UsaClient,
    _guard_outgoing_usa_request,
    category_gender,
    decode_usa_html,
)
from tt_stats.core.clients.usa_routes import (
    DEFAULT_USA_MAX_CONCURRENT_REQUESTS,
    DEFAULT_USA_MIN_REQUEST_INTERVAL_SECONDS,
    DEFAULT_USA_USER_AGENT,
    KNOWN_USA_TOURNAMENTS,
    get_usa_draw_route,
    get_usa_listing_index_route,
    get_usa_player_log_route,
    get_usa_roster_route,
    get_usa_summary_route,
    get_usa_year_listing_route,
    validate_usa_category,
    validate_usa_event_family,
    validate_usa_tournament_id,
    validate_usa_year,
    validate_user_agent,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "usa"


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


def test_known_tournaments_cover_all_12_editions_2021_to_2026() -> None:
    assert len(KNOWN_USA_TOURNAMENTS) == 12
    nationals_years = sorted(
        year
        for family, year in KNOWN_USA_TOURNAMENTS.values()
        if family == "us_nationals"
    )
    open_years = sorted(
        year for family, year in KNOWN_USA_TOURNAMENTS.values() if family == "us_open"
    )
    assert nationals_years == [2021, 2022, 2023, 2024, 2025, 2026]
    assert open_years == [2021, 2022, 2023, 2024, 2025, 2026]


def test_route_validators_and_builders() -> None:
    assert validate_usa_year(2025) == 2025
    assert validate_usa_year("2026") == 2026
    assert validate_usa_tournament_id("4625") == 4625
    assert validate_usa_category("MS") == "MS"
    assert category_gender("WS") == "F"
    assert validate_usa_event_family("us_open") == "us_open"
    assert validate_user_agent(DEFAULT_USA_USER_AGENT) == DEFAULT_USA_USER_AGENT

    for bad_year in (True, False, 2005, "2000", "abc", 2101):
        with pytest.raises(ValueError, match="year"):
            validate_usa_year(bad_year)

    for bad_id in (True, 0, -5, "0", "abc", "12²"):
        with pytest.raises(ValueError, match="tournament_id"):
            validate_usa_tournament_id(bad_id)

    with pytest.raises(ValueError, match="Invalid user_agent"):
        validate_user_agent("Bad\r\nAgent")
    with pytest.raises(ValueError, match="Invalid user_agent"):
        validate_user_agent("NonAscii\u00e9")

    idx_route = get_usa_listing_index_route()
    assert idx_route["method"] == "GET"
    assert idx_route["params"] == {"e": "0"}

    yr_route = get_usa_year_listing_route(2025)
    assert yr_route["method"] == "POST"
    assert yr_route["params"] == {"t": "9", "e": "0"}
    assert yr_route["data"] == {"Year": "2025", "Keyword": ""}

    sum_route = get_usa_summary_route(4625)
    assert sum_route["params"] == {"t": "103", "r": "4625"}

    ros_route = get_usa_roster_route(3912)
    assert ros_route["params"] == {"t": "100", "r": "3912"}

    draw_route = get_usa_draw_route(4625, 1, 1001)
    assert draw_route["params"] == {
        "t": "112",
        "r": "4625",
        "ev": "1",
        "st": "1001",
        "dv": "0",
    }

    log_route = get_usa_player_log_route(3912, 188536)
    assert log_route["params"] == {"t": "109", "r": "3912", "p": "188536"}


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://www.omnipong.com/T-tourney.asp?e=0",
        "https://www.omnipong.com:8443/T-tourney.asp?e=0",
        "https://www.omnipong.com/other.asp",
        "https://stadiumcompete.com/api/events",
        "https://usatt.simplycompete.com/tournaments",
        "https://mktt-online.de/",
        "https://portale.fitet.org/",
    ],
)
def test_outgoing_request_guard_blocks_non_allowlisted_urls(blocked_url: str) -> None:
    req = httpx.Request("GET", blocked_url)
    with pytest.raises(ApiRequestError):
        asyncio.run(_guard_outgoing_usa_request(req))


def test_outgoing_request_guard_allows_omnipong_https_443() -> None:
    req = httpx.Request("GET", "https://www.omnipong.com/T-tourney.asp?t=103&r=4625")
    asyncio.run(_guard_outgoing_usa_request(req))


def test_decode_usa_html_handles_latin1_behind_lying_utf8_meta() -> None:
    raw_summary = (FIXTURES_DIR / "summary_4625.html").read_bytes()
    # Confirm raw fixture contains 0xed which fails strict UTF-8 decoding.
    assert b"\xed" in raw_summary
    with pytest.raises(UnicodeDecodeError):
        raw_summary.decode("utf-8")

    decoded = decode_usa_html(raw_summary, content_type="text/html", status_code=200)
    assert "Fernando Lor\u00eda" in decoded

    raw_roster = (FIXTURES_DIR / "roster_3912.html").read_bytes()
    decoded_roster = decode_usa_html(
        raw_roster, content_type="text/html; charset=utf-8"
    )
    assert "Acu\u00f1a Villalta" in decoded_roster
    assert "Andr\u00e9" in decoded_roster

    utf8_bom = codecs.BOM_UTF8 + "<html><body>Caf\u00e9</body></html>".encode("utf-8")
    assert "Caf\u00e9" in decode_usa_html(utf8_bom, content_type="text/html")

    with pytest.raises(ApiPayloadError):
        decode_usa_html(b"   ", content_type="text/html", status_code=200)
    with pytest.raises(ApiPayloadError):
        decode_usa_html(
            b'{"ok": true}', content_type="application/json", status_code=200
        )


def test_usa_client_defaults_and_mock_requests() -> None:
    summary_bytes = (FIXTURES_DIR / "summary_4625.html").read_bytes()
    listing_bytes = (FIXTURES_DIR / "listing_2025.html").read_bytes()
    seen: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (request.method, str(request.url), request.headers.get("user-agent"))
        )
        if request.method == "POST":
            return httpx.Response(
                200,
                content=listing_bytes,
                headers={"content-type": "text/html"},
            )
        return httpx.Response(
            200,
            content=summary_bytes,
            headers={"content-type": "text/html"},
        )

    async def _run() -> None:
        settings = _fast_settings()
        async with UsaClient(
            settings=settings,  # type: ignore[arg-type]
            transport=httpx.MockTransport(handler),
            min_request_interval_seconds=0.0,
        ) as client:
            assert client.max_concurrent_requests == DEFAULT_USA_MAX_CONCURRENT_REQUESTS
            r1 = await client.fetch_summary(4625)
            assert r1.status_code == 200
            assert "Fernando Lor\u00eda" in r1.data
            r2 = await client.fetch_year_listing(2025)
            assert r2.status_code == 200
            assert "Ontario, CA" in r2.data

        # Verify default pacing when not overridden.
        async with UsaClient(
            settings=settings,  # type: ignore[arg-type]
            transport=httpx.MockTransport(handler),
        ) as default_client:
            assert (
                default_client.min_request_interval_seconds
                == DEFAULT_USA_MIN_REQUEST_INTERVAL_SECONDS
            )

    asyncio.run(_run())
    assert len(seen) == 2
    assert seen[0][0] == "GET"
    assert seen[0][2] == DEFAULT_USA_USER_AGENT
    assert seen[1][0] == "POST"
