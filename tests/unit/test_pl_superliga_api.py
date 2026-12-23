"""Unit tests for Polish Superliga/Ekstraklasa routes, classifier, and HTTP client."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiRequestError
from tt_stats.core.clients.pl_superliga_api import (
    PL_SUPERLIGA_DIVISIONS,
    PlSuperligaClient,
    classify_pl_superliga_division,
    division_gender,
)
from tt_stats.core.clients.pl_superliga_routes import (
    DEFAULT_PL_SUPERLIGA_USER_AGENT,
    PL_SUPERLIGA_INDEX_URL,
    PL_SUPERLIGA_LEAGUE_URL,
    PL_SUPERLIGA_MATCH_URL,
    PL_SUPERLIGA_PLAYER_URL,
    PL_SUPERLIGA_TEAM_URL,
    get_pl_superliga_index_route,
    get_pl_superliga_league_route,
    get_pl_superliga_match_route,
    get_pl_superliga_player_route,
    get_pl_superliga_season_route,
    get_pl_superliga_team_route,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_PL_SUPERLIGA_MATCH,
    ENDPOINT_PL_SUPERLIGA_PLAYER,
    ENDPOINT_PL_SUPERLIGA_SCHEDULE,
    ENDPOINT_PL_SUPERLIGA_TEAM,
)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


# --- config & endpoint constants --------------------------------------------


def test_pl_superliga_settings_and_endpoint_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "PL_SUPERLIGA_MAX_CONCURRENT_REQUESTS",
        "PL_SUPERLIGA_START_SEASON",
        "PL_SUPERLIGA_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = _settings()
    assert settings.pl_superliga_max_concurrent_requests == 3
    assert settings.pl_superliga_start_season == 2021
    assert settings.pl_superliga_user_agent == DEFAULT_PL_SUPERLIGA_USER_AGENT
    assert ENDPOINT_PL_SUPERLIGA_SCHEDULE == "pl_superliga_schedule"
    assert ENDPOINT_PL_SUPERLIGA_MATCH == "pl_superliga_match"
    assert ENDPOINT_PL_SUPERLIGA_TEAM == "pl_superliga_team"
    assert ENDPOINT_PL_SUPERLIGA_PLAYER == "pl_superliga_player"


def test_pl_superliga_settings_load_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("PL_SUPERLIGA_MAX_CONCURRENT_REQUESTS", "4")
    monkeypatch.setenv("PL_SUPERLIGA_START_SEASON", "2023")
    monkeypatch.setenv("PL_SUPERLIGA_USER_AGENT", "custom-pzts-ua")

    settings = Settings(_env_file=None)
    assert settings.pl_superliga_max_concurrent_requests == 4
    assert settings.pl_superliga_start_season == 2023
    assert settings.pl_superliga_user_agent == "custom-pzts-ua"


# --- routes validation ------------------------------------------------------


def test_pl_superliga_routes_build_canonical_urls_and_headers() -> None:
    idx = get_pl_superliga_index_route()
    assert idx["method"] == "GET"
    assert idx["url"] == PL_SUPERLIGA_INDEX_URL
    assert idx["headers"]["user-agent"] == DEFAULT_PL_SUPERLIGA_USER_AGENT
    assert idx["headers"]["referer"] == PL_SUPERLIGA_INDEX_URL

    season = get_pl_superliga_season_route(17)
    assert season["url"] == "https://www.pzts.pl/rozgrywki-ligowe/sezon/17/"

    season_str = get_pl_superliga_season_route("017")
    assert season_str["url"] == "https://www.pzts.pl/rozgrywki-ligowe/sezon/17/"

    league = get_pl_superliga_league_route(73)
    assert league["url"] == PL_SUPERLIGA_LEAGUE_URL
    assert league["params"] == {"id": "73"}

    match = get_pl_superliga_match_route("7887")
    assert match["url"] == PL_SUPERLIGA_MATCH_URL
    assert match["params"] == {"id": "7887"}

    team = get_pl_superliga_team_route(843)
    assert team["url"] == PL_SUPERLIGA_TEAM_URL
    assert team["params"] == {"id": "843"}

    player = get_pl_superliga_player_route(7082)
    assert player["url"] == PL_SUPERLIGA_PLAYER_URL
    assert player["params"] == {"id": "7082"}


@pytest.mark.parametrize(
    "bad_id",
    [0, -1, True, False, 1.5, "", "   ", "0", "-5", "12abc", " 73 ", "73 ", "١٢", None],
)
def test_pl_superliga_routes_reject_invalid_ids(bad_id: Any) -> None:
    for builder in (
        get_pl_superliga_season_route,
        get_pl_superliga_league_route,
        get_pl_superliga_match_route,
        get_pl_superliga_team_route,
        get_pl_superliga_player_route,
    ):
        with pytest.raises(ValueError, match="Invalid"):
            builder(bad_id)


@pytest.mark.parametrize(
    "bad_ua",
    [
        "",
        "   ",
        " leading-space",
        "trailing-space ",
        "bad\r\nheader",
        "bad\nheader",
        "bad\x00header",
        "bad\x7fheader",
        "zażółć",
        123,
        None,
    ],
)
def test_pl_superliga_routes_and_client_reject_bad_user_agent(bad_ua: Any) -> None:
    with pytest.raises(ValueError, match="Invalid user_agent"):
        get_pl_superliga_index_route(user_agent=bad_ua)

    if isinstance(bad_ua, str) and bad_ua:
        with pytest.raises(ValueError, match="Invalid user_agent"):
            PlSuperligaClient(settings=_settings(user_agent=bad_ua))
        with pytest.raises(ValueError, match="Invalid user_agent"):
            PlSuperligaClient(
                settings=_settings(user_agent=None, pl_superliga_user_agent=bad_ua)
            )


# --- classify_pl_superliga_division & division_gender -----------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Lotto Superliga mężczyzn", "men_superliga"),
        ("LOTTO Superliga mężczyzn", "men_superliga"),
        ("LOTTO SUPERLIGA MĘŻCZYZN", "men_superliga"),
        ("Superliga mężczyzn", "men_superliga"),
        ("Superliga mezczyzn", "men_superliga"),
        ("  LOTTO   Superliga   mężczyzn  ", "men_superliga"),
        ("Ekstraklasa kobiet", "women_ekstraklasa"),
        ("EKSTRAKLASA KOBIET", "women_ekstraklasa"),
        ("Enea Ekstraklasa kobiet", "women_ekstraklasa"),
        # Valid Polish words starting with "zak-" must not be false-rejected
        # by the youth "żak" guard after diacritic folding.
        ("Lotto Superliga mężczyzn (zakończona)", "men_superliga"),
        ("Zakłady Superliga mężczyzn", "men_superliga"),
    ],
)
def test_classify_pl_superliga_division_accepts_top_flight(
    name: str,
    expected: str,
) -> None:
    division = classify_pl_superliga_division(name)
    assert division == expected
    assert division in PL_SUPERLIGA_DIVISIONS


@pytest.mark.parametrize(
    "name",
    [
        # Lower divisions observed on pzts.pl
        "1. liga mężczyzn (grupa północna)",
        "1. liga mężczyzn (grupa południowa)",
        "1. liga kobiet (grupa północna)",
        "1. liga kobiet (grupa południowa)",
        "1. liga mężczyzn (gr. płn.)",
        "1. liga mężczyzn (gr. płd.)",
        "1. liga kobiet (gr. płn.)",
        "1. liga kobiet (gr. płd.)",
        "2. liga mężczyzn",
        "I liga mężczyzn",
        "II liga kobiet",
        # Baraże / playoffs / cups (including Polish inflections)
        "Baraże",
        "Barażowy turniej Superliga mężczyzn",
        "Barażowe mecze Ekstraklasa kobiet",
        "Play-off i baraże",
        "Play\u2013off i baraże",
        "Puchar Polski mężczyzn",
        "Pucharowe rozgrywki Superliga mężczyzn",
        # Group / regional qualifiers accidentally paired with top-flight words
        "Superliga mężczyzn (gr. płn.)",
        "Superliga mężczyzn (gr. A)",
        "Superliga mężczyzn grupy północnej",
        "Ekstraklasa kobiet (grupa południowa)",
        "Ekstraklasa kobiet grupy południowej",
        # Youth / veterans / para / test
        "Superliga mężczyzn U-21",
        "Superliga mężczyzn U\u201319",
        "Superliga mężczyzn młodzieżowa",
        "Ekstraklasa kobiet juniorzy",
        "Ekstraklasa kobiet kadetki",
        "Superliga mężczyzn żaków",
        "Ekstraklasa kobiet żaczki",
        "Superliga mężczyzn weterani",
        "Superliga mężczyzn para",
        "Superliga mężczyzn paratenis",
        "Ekstraklasa kobiet paraolimpijska",
        "LOTTO Superliga mężczyzn TEST",
        "LOTTO Superliga mężczyzn TEST_1",
        "LOTTO Superliga mężczyzn TEST2",
        "LOTTO Superliga mężczyzn testowa",
        # Missing gender or mixed-gender combined labels
        "LOTTO Superliga",
        "Ekstraklasa",
        "Superliga mężczyzn i Ekstraklasa kobiet",
        "Superliga mężczyzn i kobiet",
        "Ekstraklasa kobiet i mężczyzn",
        "Superliga kobiet",
        "Ekstraklasa mężczyzn",
        "",
        "   ",
        None,
    ],
)
def test_classify_pl_superliga_division_rejects_out_of_scope(name: Any) -> None:
    assert classify_pl_superliga_division(name) is None


def test_division_gender_maps_and_rejects_unknown() -> None:
    assert division_gender("men_superliga") == "M"
    assert division_gender("women_ekstraklasa") == "F"
    with pytest.raises(ValueError, match="Unsupported pl_superliga division"):
        division_gender("other")  # type: ignore[arg-type]


# --- PlSuperligaClient ------------------------------------------------------


async def test_client_fetches_all_six_endpoints_and_preserves_utf8() -> None:
    seen: list[tuple[str, dict[str, str], str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.url.path,
                dict(request.url.params),
                request.headers.get("user-agent", ""),
                request.headers.get("referer", ""),
            )
        )
        return httpx.Response(
            200,
            content="<html><h1>Lotto Superliga mężczyzn</h1></html>".encode(),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    async with PlSuperligaClient(
        settings=_settings(user_agent="override-ua"),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.max_concurrent_requests == 3
        assert client.persist_cookies is False

        responses = [
            await client.fetch_index(),
            await client.fetch_season(17),
            await client.fetch_league(73),
            await client.fetch_match(7887),
            await client.fetch_team(843),
            await client.fetch_player(7082),
        ]
        for resp in responses:
            assert resp.status_code == 200
            assert "mężczyzn" in resp.data

    assert seen == [
        ("/rozgrywki-ligowe/", {}, "override-ua", PL_SUPERLIGA_INDEX_URL),
        ("/rozgrywki-ligowe/sezon/17/", {}, "override-ua", PL_SUPERLIGA_INDEX_URL),
        (
            "/rozgrywki-ligowe/liga/",
            {"id": "73"},
            "override-ua",
            PL_SUPERLIGA_INDEX_URL,
        ),
        (
            "/rozgrywki-ligowe/mecz/",
            {"id": "7887"},
            "override-ua",
            PL_SUPERLIGA_INDEX_URL,
        ),
        (
            "/rozgrywki-ligowe/druzyna/",
            {"id": "843"},
            "override-ua",
            PL_SUPERLIGA_INDEX_URL,
        ),
        (
            "/rozgrywki-ligowe/zawodnik/",
            {"id": "7082"},
            "override-ua",
            PL_SUPERLIGA_INDEX_URL,
        ),
    ]


@pytest.mark.parametrize(
    ("overrides", "expected_ua"),
    [
        ({}, DEFAULT_PL_SUPERLIGA_USER_AGENT),
        ({"pl_superliga_user_agent": "custom-pl-ua"}, "custom-pl-ua"),
        (
            {"pl_superliga_user_agent": "custom-pl-ua", "user_agent": "global-ua"},
            "global-ua",
        ),
    ],
)
async def test_client_user_agent_precedence(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, Any],
    expected_ua: str,
) -> None:
    for var in ("PL_SUPERLIGA_USER_AGENT", "USER_AGENT"):
        monkeypatch.delenv(var, raising=False)

    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("user-agent", ""))
        return httpx.Response(200, text="<html>ok</html>")

    async with PlSuperligaClient(
        settings=_settings(**overrides),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_index()

    assert seen_ua == [expected_ua]


async def test_client_retries_503_429_follows_redirects_and_fails_fast_on_404() -> None:
    attempts = {"503": 0, "429": 0, "404": 0, "redirect": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rozgrywki-ligowe/sezon/17/":
            attempts["redirect"] += 1
            return httpx.Response(
                301,
                headers={
                    "Location": "https://www.pzts.pl/rozgrywki-ligowe/sezon/?id=17"
                },
            )
        if (
            request.url.path == "/rozgrywki-ligowe/sezon/"
            and request.url.params.get("id") == "17"
        ):
            return httpx.Response(200, text="<html>season 17</html>")

        mid = request.url.params.get("id")
        if mid == "503":
            attempts["503"] += 1
            if attempts["503"] == 1:
                return httpx.Response(503, text="busy")
            return httpx.Response(200, text="<html>ok-503</html>")
        if mid == "429":
            attempts["429"] += 1
            if attempts["429"] == 1:
                return httpx.Response(
                    429,
                    text="slow down",
                    headers={"Retry-After": "0"},
                )
            return httpx.Response(200, text="<html>ok-429</html>")
        attempts["404"] += 1
        return httpx.Response(404, text="not found")

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=2,
    ) as client:
        assert client.max_concurrent_requests == 2

        ok_redir = await client.fetch_season(17)
        assert "season 17" in ok_redir.data

        ok_503 = await client.fetch_match(503)
        assert "ok-503" in ok_503.data

        ok_429 = await client.fetch_match(429)
        assert "ok-429" in ok_429.data

        with pytest.raises(ApiRequestError) as exc_404:
            await client.fetch_match(404)
        assert exc_404.value.status_code == 404

    assert attempts == {"503": 2, "429": 2, "404": 1, "redirect": 1}


async def test_client_enforces_concurrency_limit_and_rejects_cookies() -> None:
    in_flight = 0
    peak_in_flight = 0
    seen_cookies: list[str | None] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak_in_flight
        seen_cookies.append(request.headers.get("cookie"))
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(
            200,
            text="<html>ok</html>",
            headers={"Set-Cookie": "PHPSESSID=xyz; Path=/"},
        )

    async with PlSuperligaClient(
        settings=_settings(pl_superliga_max_concurrent_requests=2),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(*(client.fetch_match(i) for i in range(1, 7)))

    assert peak_in_flight <= 2
    assert all(cookie is None for cookie in seen_cookies)

    with pytest.raises(ValueError, match="max_concurrent_requests"):
        PlSuperligaClient(settings=_settings(), max_concurrent_requests=0)

    with pytest.raises(ValueError, match="max_concurrent_requests"):
        PlSuperligaClient(settings=_settings(pl_superliga_max_concurrent_requests=0))


@pytest.mark.parametrize("bad_limit", [0, -1, True, False, 1.5, "3"])
def test_client_rejects_invalid_max_concurrent_requests_types(
    bad_limit: Any,
) -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        PlSuperligaClient(settings=_settings(), max_concurrent_requests=bad_limit)


@pytest.mark.parametrize(
    "redirect_location",
    [
        "https://www.pzts.pl/?blackhole",
        "https://www.pzts.pl/wp-admin/",
        "https://www.pzts.pl/wp-admin/login.php",
        "http://www.pzts.pl/rozgrywki-ligowe/",
        "https://evil.example/rozgrywki-ligowe/",
        "https://www.pzts.pl:8443/rozgrywki-ligowe/",
    ],
)
async def test_client_blocks_disallowed_redirects_without_following_or_retrying(
    redirect_location: str,
) -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(302, headers={"Location": redirect_location})

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError, match="Blocked"):
            await client.fetch_index()

    # Only the initial request hit the transport; redirect target was never fetched
    # and the blocked error was not retried.
    assert seen_urls == [PL_SUPERLIGA_INDEX_URL]
