"""Unit tests for the TTBL Damen async client and HTML/Remix parsers."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.ttbl_damen_api import (
    DiscoveredChampionship,
    DiscoveredGroup,
    TtblDamenClient,
    extract_remix_loader_data,
    parse_dttb_championships,
    parse_dttb_damen_groups,
)
from tt_stats.core.clients.ttbl_damen_routes import (
    DEFAULT_TTBL_DAMEN_USER_AGENT,
    REMIX_MATCH_ROUTE_ID,
    REMIX_SCHEDULE_ROUTE_ID,
    get_ttbl_damen_schedule_route,
)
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


def _html_with_remix_context(payload: dict[str, Any], trailing_js: str = ";") -> bytes:
    encoded = json.dumps(payload)
    return (
        "<!DOCTYPE html><html><head></head><body>"
        f"<script>window.__remixContext = {encoded}{trailing_js}</script>"
        "</body></html>"
    ).encode()


# --- extract_remix_loader_data ----------------------------------------------


def test_extract_remix_loader_data_parses_valid_and_trailing_js() -> None:
    expected: dict[str, Any] = {"data": {"meetings": [{"2025-09-21": []}]}}
    payload = json.dumps({"state": {"loaderData": {REMIX_SCHEDULE_ROUTE_ID: expected}}})
    html = (
        "<!DOCTYPE html><html><head></head><body>"
        "<script>var banner = true;</script>"
        f"<script>window.__remixContext = {payload}; console.log('ready');</script>"
        "</body></html>"
    )

    assert extract_remix_loader_data(html, REMIX_SCHEDULE_ROUTE_ID) == expected


def test_extract_remix_loader_data_preserves_html_entities_in_json() -> None:
    expected = {"team": "TTC &amp; Co"}
    html = (
        "<script>window.__remixContext = "
        '{"state": {"loaderData": {"route-a": {"team": "TTC &amp; Co"}}}};'
        "</script>"
    )
    assert extract_remix_loader_data(html, "route-a") == expected


@pytest.mark.parametrize(
    ("html", "route_id", "message"),
    [
        ("<html><body>No remix</body></html>", "route-a", "Missing window"),
        ("<script>window.__remixContext = {not json};</script>", "route-a", "Invalid"),
        ("<script>window.__remixContext = [1, 2];</script>", "route-a", "JSON object"),
        ("<script>window.__remixContext = {};</script>", "route-a", "Missing state"),
        (
            '<script>window.__remixContext = {"state": {}};</script>',
            "route-a",
            "Missing state.loaderData",
        ),
        (
            '<script>window.__remixContext = {"state": {"loaderData": {}}};</script>',
            "route-missing",
            "Missing route loaderData",
        ),
        (
            "<script>window.__remixContext = "
            '{"state": {"loaderData": {"route-a": "str"}}};</script>',
            "route-a",
            "Missing route loaderData",
        ),
    ],
)
def test_extract_remix_loader_data_rejects_invalid_payloads(
    html: str, route_id: str, message: str
) -> None:
    with pytest.raises(ApiPayloadError, match=message):
        extract_remix_loader_data(html, route_id)


# --- parse_dttb_championships -----------------------------------------------


def test_parse_dttb_championships_handles_home_and_archive_urls() -> None:
    home_prefix = "/cgi-bin/WebObjects/ClickNTTV.woa/wa"
    home_html = f"""
    <html><body>
      <a href="{home_prefix}/leaguePage?championship=DTTB+26/27">1. BL</a>
      <a href="{home_prefix}/leaguePage?championship=DTTB+Pokal+26/27">Pokal</a>
      <a href="{home_prefix}/leaguePage?championship=DTTB+26/27">Duplicate</a>
      <a href="{home_prefix}/leaguePage?championship=DTTB+Senioren+26/27">Ignored</a>
      <a href="{home_prefix}/otherPage?championship=DTTB+25/26">Not leaguePage</a>
    </body></html>
    """
    home_results = parse_dttb_championships(home_html, is_current_season=True)
    assert home_results == [
        DiscoveredChampionship(
            season="2026-2027",
            season_start_year=2026,
            competition_type="ligen",
            championship_code="DTTB 26/27",
            is_current_season=True,
        ),
        DiscoveredChampionship(
            season="2026-2027",
            season_start_year=2026,
            competition_type="pokalspiele",
            championship_code="DTTB Pokal 26/27",
            is_current_season=True,
        ),
    ]

    archive_prefix = "/cgi-bin/WebObjects/nuLigaTTDE.woa/wa"
    archive_html = f"""
    <html><body>
      <a href="https://dttb.click-tt.de{archive_prefix}/leaguePage?championship=DTTB+25%2F26">
        25/26
      </a>
      <a href="{archive_prefix}/leaguePage?championship=DTTB+Pokal+24%2F25">
        Pokal 24/25
      </a>
      <a href="{archive_prefix}/leaguePage?championship=DTTB+98%2F99">
        98/99
      </a>
      <a href="{archive_prefix}/leaguePage?championship=DTTB+99%2F00">
        99/00
      </a>
      <a href="{archive_prefix}/leaguePage?championship=DTTB+25/25">Bad span</a>
    </body></html>
    """
    archive_results = parse_dttb_championships(archive_html, is_current_season=False)
    assert archive_results == [
        DiscoveredChampionship(
            season="2025-2026",
            season_start_year=2025,
            competition_type="ligen",
            championship_code="DTTB 25/26",
            is_current_season=False,
        ),
        DiscoveredChampionship(
            season="2024-2025",
            season_start_year=2024,
            competition_type="pokalspiele",
            championship_code="DTTB Pokal 24/25",
            is_current_season=False,
        ),
        DiscoveredChampionship(
            season="1998-1999",
            season_start_year=1998,
            competition_type="ligen",
            championship_code="DTTB 98/99",
            is_current_season=False,
        ),
        DiscoveredChampionship(
            season="1999-2000",
            season_start_year=1999,
            competition_type="ligen",
            championship_code="DTTB 99/00",
            is_current_season=False,
        ),
    ]


# --- parse_dttb_damen_groups ------------------------------------------------


def test_parse_dttb_damen_groups_scopes_to_damen_h2_and_filters_divisions() -> None:
    base = "/click-tt/DTTB/25-26/ligen"
    league_html = f"""
    <html><body>
      <h2>Erwachsene</h2>
      <a href="https://www.mytischtennis.de{base}/ttbl/gruppe/490001/tabelle/gesamt">
        TTBL Men
      </a>
      <h2><span>Damen</span></h2>
      <a href="https://www.mytischtennis.de{base}/1-bundesliga-damen/gruppe/492634/tabelle/gesamt">
        <strong>1. Bundesliga</strong> Damen
      </a>
      <a href="{base}/1-bundesliga-damen/gruppe/492634/spielplan/gesamt">
        1. Bundesliga Damen
      </a>
      <a href="{base}/1-bundesliga-damen-play-off/gruppe/492999/spielplan/gesamt">
        1. Bundesliga Damen Play-Off
      </a>
      <a href="{base}/2-bundesliga-damen/gruppe/492700/tabelle/gesamt">
        2. Bundesliga Damen
      </a>
      <a href="{base}/relegation/gruppe/492701/tabelle/gesamt">
        1. Bundesliga Damen Relegation
      </a>
      <a href="{base}/2-bl-rel/gruppe/492702/tabelle/gesamt">
        2. Bundesliga Rel. Damen
      </a>
      <a href="{base}/3-bl-nord/gruppe/492703/tabelle/gesamt">
        3. Bundesliga Nord Damen
      </a>
      <a href="{base}/regionalliga-west/gruppe/492704/tabelle/gesamt">
        Regionalliga West Damen
      </a>
      <a href="{base}/oberliga-sued/gruppe/492705/tabelle/gesamt">
        Oberliga Sued Damen
      </a>
      <h2>Untergeordnete Spielklassen</h2>
      <a href="{base}/regionalliga/gruppe/492800/tabelle/gesamt">
        1. Bundesliga ignored after next h2
      </a>
    </body></html>
    """
    league_groups = parse_dttb_damen_groups(
        league_html, season="2025-2026", competition_type="ligen"
    )
    assert league_groups == [
        DiscoveredGroup(
            season="2025-2026",
            season_slug="25-26",
            competition_type="ligen",
            group_id="492634",
            group_slug="1-bundesliga-damen",
            group_name="1. Bundesliga Damen",
            group_type="RegularSeason",
        ),
        DiscoveredGroup(
            season="2025-2026",
            season_slug="25-26",
            competition_type="ligen",
            group_id="492999",
            group_slug="1-bundesliga-damen-play-off",
            group_name="1. Bundesliga Damen Play-Off",
            group_type="PlayOff",
        ),
    ]

    pokal_base = "/click-tt/DTTB/25-26/pokalspiele"
    pokal_html = f"""
    <html><body>
      <h2>Damen</h2>
      <a href="{pokal_base}/final-four/gruppe/501122/spielplan/gesamt">
        DTTB-Pokal Damen Final Four
      </a>
      <a href="{pokal_base}/quali-a/gruppe/501100/tabelle/gesamt">
        Qualifikationsturnier FF Gr A
      </a>
      <a href="{base}/wrong-comp/gruppe/501999/tabelle/gesamt">
        1. Bundesliga Damen
      </a>
      <h2>Herren</h2>
      <a href="{pokal_base}/herren-ff/gruppe/502000/spielplan/gesamt">
        Final Four Herren
      </a>
    </body></html>
    """
    pokal_groups = parse_dttb_damen_groups(
        pokal_html, season="2025-2026", competition_type="pokalspiele"
    )
    assert pokal_groups == [
        DiscoveredGroup(
            season="2025-2026",
            season_slug="25-26",
            competition_type="pokalspiele",
            group_id="501122",
            group_slug="final-four",
            group_name="DTTB-Pokal Damen Final Four",
            group_type="PokalFinalFour",
        ),
        DiscoveredGroup(
            season="2025-2026",
            season_slug="25-26",
            competition_type="pokalspiele",
            group_id="501100",
            group_slug="quali-a",
            group_name="Qualifikationsturnier FF Gr A",
            group_type="PokalQuali",
        ),
    ]


def test_parse_dttb_damen_groups_decodes_non_ascii_slug_for_route_round_trip() -> None:
    path = (
        "/click-tt/DTTB/25-26/ligen/1-bundesliga-s%C3%BCd/gruppe/492635/tabelle/gesamt"
    )
    html = f"""
    <html><body>
      <h2>Damen</h2>
      <a href="{path}">1. Bundesliga Damen</a>
    </body></html>
    """
    groups = parse_dttb_damen_groups(html, season="2025-2026", competition_type="ligen")
    assert len(groups) == 1
    assert groups[0].group_slug == "1-bundesliga-süd"

    route = get_ttbl_damen_schedule_route(
        groups[0].season_slug,
        groups[0].competition_type,
        groups[0].group_slug,
        groups[0].group_id,
    )
    assert (
        route["url"] == "https://www.mytischtennis.de/click-tt/DTTB/25-26/ligen"
        "/1-bundesliga-s%C3%BCd/gruppe/492635/spielplan/gesamt"
    )


# --- TtblDamenClient --------------------------------------------------------


def test_client_defaults_to_concurrency_3_and_allows_override() -> None:
    default_client = TtblDamenClient(
        settings=_settings(
            wtt_max_concurrent_requests=50,
            ttbl_max_concurrent_requests=50,
        )
    )
    assert default_client.max_concurrent_requests == 3

    override_client = TtblDamenClient(settings=_settings(), max_concurrent_requests=2)
    assert override_client.max_concurrent_requests == 2


async def test_client_caps_concurrent_requests_to_limit() -> None:
    in_flight = 0
    peak = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, json={"meetingReport": {}})

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(
            *(
                client.fetch_match_report("25-26", "ligen", "grp", "492634", f"{i}")
                for i in range(9)
            )
        )

    assert peak <= 3


async def test_client_sends_chrome_ua_and_allows_global_override() -> None:
    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers["user-agent"])
        if "mytischtennis.de" in request.url.host:
            return httpx.Response(200, json={"data": {"meetings": []}})
        return httpx.Response(200, text="<html></html>")

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_group_schedule("25-26", "ligen", "grp", "492634")

    assert seen_ua == [DEFAULT_TTBL_DAMEN_USER_AGENT]

    seen_ua.clear()
    async with TtblDamenClient(
        settings=_settings(user_agent="custom-agent"),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_group_schedule("25-26", "ligen", "grp", "492634")
        await client.fetch_click_tt_home()
        await client.fetch_click_tt_archive()
        await client.fetch_click_tt_league_page("DTTB 25/26")

    assert seen_ua[0] == "custom-agent"
    assert all(ua.startswith("python-httpx/") for ua in seen_ua[1:])


async def test_client_fetches_remix_json_preserving_raw_bytes() -> None:
    schedule_raw = json.dumps({"data": {"meetings": []}}).encode()
    match_raw = json.dumps({"meetingReport": {"meeting_id": "101"}}).encode()
    seen_queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_queries.append(request.url.params.get("_data", ""))
        if "spielplan" in request.url.path:
            return httpx.Response(200, content=schedule_raw)
        return httpx.Response(200, content=match_raw)

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        sched = await client.fetch_group_schedule("25-26", "ligen", "grp", "492634")
        match = await client.fetch_match_report(
            "25-26", "ligen", "grp", "492634", "101"
        )

    assert seen_queries == [REMIX_SCHEDULE_ROUTE_ID, REMIX_MATCH_ROUTE_ID]
    assert sched.content == schedule_raw
    assert (
        hashlib.sha256(sched.content).hexdigest()
        == hashlib.sha256(schedule_raw).hexdigest()
    )
    assert sched.data == {"data": {"meetings": []}}
    assert match.content == match_raw
    assert match.data == {"meetingReport": {"meeting_id": "101"}}


@pytest.mark.parametrize("trigger", ["404", "non_json"])
async def test_client_falls_back_to_html_remix_context_on_404_or_non_json(
    trigger: str,
) -> None:
    expected = {"meetingReport": {"meeting_id": "202"}}
    fallback_html = _html_with_remix_context(
        {"state": {"loaderData": {REMIX_MATCH_ROUTE_ID: expected}}}
    )
    seen_calls: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        _data = request.url.params.get("_data")
        seen_calls.append((request.headers["accept"], _data))
        if _data is not None:
            if trigger == "404":
                return httpx.Response(404, text="Not Found")
            return httpx.Response(200, text="<html>not json</html>")
        return httpx.Response(200, content=fallback_html)

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_match_report(
            "25-26", "ligen", "grp", "492634", "202"
        )

    assert len(seen_calls) == 2
    assert seen_calls[0][1] == REMIX_MATCH_ROUTE_ID
    assert seen_calls[1][1] is None
    assert "text/html" in seen_calls[1][0]
    assert response.status_code == 200
    assert response.content == fallback_html
    assert response.data == expected


async def test_client_schedule_falls_back_to_html_remix_context_on_404() -> None:
    expected: dict[str, Any] = {"data": {"meetings": [{"2025-09-21": []}]}}
    fallback_html = _html_with_remix_context(
        {"state": {"loaderData": {REMIX_SCHEDULE_ROUTE_ID: expected}}}
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("_data") is not None:
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, content=fallback_html)

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_group_schedule(
            "25-26", "ligen", "1-bundesliga-damen", "492634"
        )

    assert response.content == fallback_html
    assert response.data == expected


async def test_client_does_not_fall_back_on_403_and_retries_429_503() -> None:
    calls_403 = 0

    def handler_403(_request: httpx.Request) -> httpx.Response:
        nonlocal calls_403
        calls_403 += 1
        return httpx.Response(403, text="Forbidden")

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_403),
    ) as client:
        with pytest.raises(ApiRequestError) as err_403:
            await client.fetch_group_schedule("25-26", "ligen", "grp", "492634")

    assert err_403.value.status_code == 403
    assert calls_403 == 1

    attempts = 0

    def handler_retry(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.001"})
        if attempts == 2:
            return httpx.Response(503, text="Busy")
        return httpx.Response(200, json={"data": {"meetings": []}})

    async with TtblDamenClient(
        settings=_settings(max_retry_attempts=3),
        transport=httpx.MockTransport(handler_retry),
    ) as client:
        response = await client.fetch_group_schedule("25-26", "ligen", "grp", "492634")

    assert attempts == 3
    assert response.data == {"data": {"meetings": []}}


async def test_client_fetches_clicktt_pages_with_default_ua() -> None:
    seen_requests: list[tuple[str, dict[str, str], str]] = []
    group_html = (
        b"<html><body><div id='content'><h1>Test Group</h1></div></body></html>"
    )
    report_html = (
        b"<html><body><div id='content-row1'><h1>Test Report</h1></div></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (
                request.url.path,
                dict(request.url.params),
                request.headers["user-agent"],
            )
        )
        if request.url.path.endswith("/groupPage"):
            return httpx.Response(200, content=group_html)
        return httpx.Response(200, content=report_html)

    # Even when global settings.user_agent is customized, click-TT calls must use
    # default python-httpx UA to avoid Akamai 403 on spoofed Chrome UAs.
    async with TtblDamenClient(
        settings=_settings(user_agent="custom-chrome-agent"),
        transport=httpx.MockTransport(handler),
    ) as client:
        gp_resp = await client.fetch_clicktt_group_page("DTTB 26/27", "518223")
        mr_resp = await client.fetch_clicktt_meeting_report(
            "DTTB 26/27", "518223", "16050605"
        )

    assert len(seen_requests) == 2
    assert seen_requests[0][0].endswith("/groupPage")
    assert seen_requests[0][1] == {
        "displayTyp": "gesamt",
        "championship": "DTTB 26/27",
        "group": "518223",
    }
    assert seen_requests[0][2].startswith("python-httpx/")
    assert gp_resp.status_code == 200
    assert gp_resp.content == group_html
    assert gp_resp.data == group_html.decode("utf-8")

    assert seen_requests[1][0].endswith("/groupMeetingReport")
    assert seen_requests[1][1] == {
        "meeting": "16050605",
        "championship": "DTTB 26/27",
        "group": "518223",
    }
    assert seen_requests[1][2].startswith("python-httpx/")
    assert mr_resp.status_code == 200
    assert mr_resp.content == report_html
    assert mr_resp.data == report_html.decode("utf-8")


async def test_client_clicktt_respects_concurrency_cap_and_error_handling() -> None:
    in_flight = 0
    peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        if request.url.params.get("meeting") == "404":
            return httpx.Response(404, text="Not Found")
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, text="<html>ok</html>")

    async with TtblDamenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(
            *(
                client.fetch_clicktt_meeting_report("DTTB 26/27", "518223", str(i))
                for i in range(9)
            )
        )
        with pytest.raises(ApiRequestError) as err:
            await client.fetch_clicktt_meeting_report("DTTB 26/27", "518223", "404")

    assert peak <= 3
    assert err.value.status_code == 404
