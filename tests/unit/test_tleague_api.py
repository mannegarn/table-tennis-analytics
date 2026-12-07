"""Unit tests for the Japan T.League async HTTP client and season parser."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiRequestError
from tt_stats.core.clients.tleague_api import (
    DiscoveredSeason,
    TleagueClient,
    parse_tleague_seasons,
)
from tt_stats.core.clients.tleague_routes import DEFAULT_TLEAGUE_USER_AGENT
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_TLEAGUE_MATCH,
    ENDPOINT_TLEAGUE_PLAYER,
    ENDPOINT_TLEAGUE_SCHEDULE,
)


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


# --- config & endpoint constants --------------------------------------------


def test_tleague_settings_and_endpoint_defaults() -> None:
    settings = _settings()
    assert settings.tleague_max_concurrent_requests == 3
    assert settings.tleague_start_season == 2021
    assert settings.tleague_user_agent == DEFAULT_TLEAGUE_USER_AGENT
    assert ENDPOINT_TLEAGUE_SCHEDULE == "tleague_schedule"
    assert ENDPOINT_TLEAGUE_MATCH == "tleague_match"
    assert ENDPOINT_TLEAGUE_PLAYER == "tleague_player"


def test_tleague_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("TLEAGUE_MAX_CONCURRENT_REQUESTS", "5")
    monkeypatch.setenv("TLEAGUE_START_SEASON", "2018")
    monkeypatch.setenv("TLEAGUE_USER_AGENT", "custom-tleague-ua")

    settings = Settings(_env_file=None)
    assert settings.tleague_max_concurrent_requests == 5
    assert settings.tleague_start_season == 2018
    assert settings.tleague_user_agent == "custom-tleague-ua"


# --- parse_tleague_seasons --------------------------------------------------


def test_parse_tleague_seasons_extracts_valid_options_and_ignores_others() -> None:
    html = """
    <!DOCTYPE html>
    <html lang="ja"><body>
      <select name="team_filter" onchange="location.href='./?team='+this.value">
        <option value="2026" selected>2026-2027</option>
      </select>
      <select
        class="form-control form-control-sm"
        onchange="location.href='./?season='+this.value"
      >
        <option selected="" value="2026">2026-2027</option>
        <option value="2025">2025-2026</option>
        <option value="2025">2025-2026</option>
        <option value="2021">2021-2022</option>
        <option value="2018">2018-2019</option>
        <option value="2017">2017-2018</option>
        <option value="2024">2024-2026</option>
        <option value="2023">2022-2023</option>
        <option value="abc">abc</option>
        <option value="\uff12\uff10\uff12\uff12">2022-2023</option>
        <option value="2022">\uff12\uff10\uff12\uff12-\uff12\uff10\uff12\uff13</option>
        <option>2020-2021</option>
      </select>
    </body></html>
    """
    seasons = parse_tleague_seasons(html)
    assert seasons == [
        DiscoveredSeason(
            season="2026-2027", season_start_year=2026, is_current_season=True
        ),
        DiscoveredSeason(
            season="2025-2026", season_start_year=2025, is_current_season=False
        ),
        DiscoveredSeason(
            season="2021-2022", season_start_year=2021, is_current_season=False
        ),
        DiscoveredSeason(
            season="2018-2019", season_start_year=2018, is_current_season=False
        ),
    ]


def test_parse_tleague_seasons_handles_html5_edge_cases() -> None:
    # Unclosed <option> tags, unclosed <select> followed by non-season <select>,
    # uppercase tags/attrs, whitespace in value, and duplicate dropdown where
    # only the second copy carries `selected`.
    html = """
    <SELECT ONCHANGE="location.href='./?SEASON='+this.value">
      <OPTION VALUE=" 2026 "> 2026-2027
      <OPTION VALUE="2025">2025-2026
    <SELECT ONCHANGE="location.href='./?team='+this.value">
      <OPTION VALUE="2024" SELECTED>2024-2025</OPTION>
    </SELECT>
    <select onchange="location.href='./?season='+this.value">
      <option value="2026" selected>2026-2027</option>
      <option value="2025">2025-2026</option>
    </select>
    """
    assert parse_tleague_seasons(html) == [
        DiscoveredSeason(
            season="2026-2027", season_start_year=2026, is_current_season=True
        ),
        DiscoveredSeason(
            season="2025-2026", season_start_year=2025, is_current_season=False
        ),
    ]


def test_parse_tleague_seasons_handles_no_selected_and_empty_html() -> None:
    no_selected = """
    <select onchange="location.href='./?season='+this.value">
      <option value="2025">2025-2026</option>
    </select>
    """
    assert parse_tleague_seasons(no_selected) == [
        DiscoveredSeason(
            season="2025-2026", season_start_year=2025, is_current_season=False
        )
    ]
    assert parse_tleague_seasons("<html><body>No dropdown</body></html>") == []


# --- TleagueClient ----------------------------------------------------------


async def test_client_fetches_schedule_match_and_player_pages() -> None:
    seen_requests: list[tuple[str, dict[str, str], str]] = []
    body_text = "<html><title>Ｔリーグ 2026-2027</title></html>"
    body_bytes = body_text.encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (
                str(request.url.copy_with(query=None)),
                dict(request.url.params),
                request.headers.get("user-agent", ""),
            )
        )
        return httpx.Response(
            200,
            content=body_bytes,
            headers={"content-type": "text/html; charset=utf-8"},
        )

    settings = _settings(user_agent="override-agent")
    async with TleagueClient(
        settings=settings,
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.max_concurrent_requests == 3
        assert client.persist_cookies is False

        r_default = await client.fetch_schedule()
        r_season = await client.fetch_schedule(2025)
        r_match = await client.fetch_match_detail(1280)
        r_players = await client.fetch_players_index()
        r_player = await client.fetch_player_detail("10002", 2026)

        for response in (r_default, r_season, r_match, r_players, r_player):
            assert response.status_code == 200
            assert response.data == body_text
            assert response.content == body_bytes

    assert seen_requests == [
        ("https://tleague.jp/schedule/", {}, "override-agent"),
        ("https://tleague.jp/schedule/", {"season": "2025"}, "override-agent"),
        ("https://tleague.jp/schedule/detail.php", {"id": "1280"}, "override-agent"),
        ("https://tleague.jp/player/", {}, "override-agent"),
        (
            "https://tleague.jp/player/detail.php",
            {"player": "10002", "year": "2026"},
            "override-agent",
        ),
    ]


@pytest.mark.parametrize(
    ("overrides", "expected_ua"),
    [
        ({}, DEFAULT_TLEAGUE_USER_AGENT),
        ({"tleague_user_agent": "custom-tleague-ua"}, "custom-tleague-ua"),
        (
            {"tleague_user_agent": "custom-tleague-ua", "user_agent": "global-ua"},
            "global-ua",
        ),
    ],
)
async def test_client_user_agent_precedence(
    overrides: dict[str, Any], expected_ua: str
) -> None:
    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("user-agent", ""))
        return httpx.Response(200, text="<html>ok</html>")

    async with TleagueClient(
        settings=_settings(**overrides),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_players_index()

    assert seen_ua == [expected_ua]


async def test_client_retries_503_and_429_and_fails_fast_on_403_404() -> None:
    attempts = {"503": 0, "429": 0, "404": 0, "403": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        tie_id = request.url.params.get("id")
        if tie_id == "503":
            attempts["503"] += 1
            if attempts["503"] == 1:
                return httpx.Response(503, text="busy")
            return httpx.Response(200, text="<html>ok-503</html>")
        if tie_id == "429":
            attempts["429"] += 1
            if attempts["429"] == 1:
                return httpx.Response(
                    429, text="slow down", headers={"Retry-After": "0"}
                )
            return httpx.Response(200, text="<html>ok-429</html>")
        if tie_id == "403":
            attempts["403"] += 1
            return httpx.Response(403, text="forbidden")
        attempts["404"] += 1
        return httpx.Response(404, text="not found")

    async with TleagueClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=2,
    ) as client:
        assert client.max_concurrent_requests == 2

        ok_503 = await client.fetch_match_detail(503)
        assert ok_503.status_code == 200
        assert ok_503.data == "<html>ok-503</html>"

        ok_429 = await client.fetch_match_detail(429)
        assert ok_429.status_code == 200
        assert ok_429.data == "<html>ok-429</html>"

        with pytest.raises(ApiRequestError) as exc_404:
            await client.fetch_match_detail(404)
        assert exc_404.value.status_code == 404

        with pytest.raises(ApiRequestError) as exc_403:
            await client.fetch_match_detail(403)
        assert exc_403.value.status_code == 403

    assert attempts == {"503": 2, "429": 2, "404": 1, "403": 1}


async def test_client_follows_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/schedule/detail.php":
            return httpx.Response(
                302, headers={"Location": "https://tleague.jp/schedule/"}
            )
        return httpx.Response(200, text="<html>redirected</html>")

    async with TleagueClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_match_detail(99999)
        assert response.status_code == 200
        assert response.data == "<html>redirected</html>"


async def test_client_enforces_concurrency_limit_and_rejects_non_positive() -> None:
    in_flight = 0
    peak_in_flight = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak_in_flight
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, text="<html>ok</html>")

    async with TleagueClient(
        settings=_settings(tleague_max_concurrent_requests=2),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(*(client.fetch_match_detail(i) for i in range(1, 7)))

    assert peak_in_flight <= 2

    with pytest.raises(ValueError, match="max_concurrent_requests"):
        TleagueClient(settings=_settings(), max_concurrent_requests=0)

    with pytest.raises(ValueError, match="max_concurrent_requests"):
        TleagueClient(settings=_settings(tleague_max_concurrent_requests=0))


async def test_client_does_not_persist_tleague_session_cookies() -> None:
    seen_cookies: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cookies.append((request.url.path, request.headers.get("cookie")))
        if request.url.path == "/schedule/detail.php":
            return httpx.Response(
                302,
                headers={
                    "Location": "https://tleague.jp/schedule/",
                    "Set-Cookie": "TLEAGUESESSID=redir-cookie; Path=/",
                },
            )
        return httpx.Response(
            200,
            text="<html>ok</html>",
            headers={"Set-Cookie": "TLEAGUESESSID=shared-cookie; Path=/"},
        )

    async with TleagueClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.persist_cookies is False
        await client.fetch_match_detail(1280)
        await asyncio.gather(
            client.fetch_schedule(2025),
            client.fetch_schedule(2026),
        )

    assert all(cookie is None for _, cookie in seen_cookies)
    assert len(seen_cookies) == 4
