"""Unit tests for the UK British Clubs League async HTTP client and routes."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.uk_api import (
    UkClient,
    parse_uk_premier_competition,
    parse_uk_premier_division_stage,
)
from tt_stats.core.clients.uk_routes import (
    DEFAULT_UK_USER_AGENT,
    UK_API_BASE_URL,
    UK_TENANT_HOST,
    UK_WEB_BASE_URL,
    get_uk_competition_divisions_route,
    get_uk_competitions_route,
    get_uk_division_matches_route,
    get_uk_division_route,
    get_uk_match_card_route,
    validate_uk_positive_id,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_UK_DIVISION_MATCHES,
    ENDPOINT_UK_MATCH_CARD,
)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "uk_min_request_interval_seconds": 0.0,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


# --- config & endpoint constants --------------------------------------------


def test_uk_settings_and_endpoint_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "UK_MAX_CONCURRENT_REQUESTS",
        "UK_MIN_REQUEST_INTERVAL_SECONDS",
        "UK_START_SEASON",
        "UK_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    settings = Settings(_env_file=None)
    assert settings.uk_max_concurrent_requests == 2
    assert settings.uk_min_request_interval_seconds == pytest.approx(0.6)
    assert settings.uk_start_season == 2021
    assert settings.uk_user_agent == DEFAULT_UK_USER_AGENT
    assert ENDPOINT_UK_DIVISION_MATCHES == "uk_division_matches"
    assert ENDPOINT_UK_MATCH_CARD == "uk_match_card"


def test_uk_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("UK_MAX_CONCURRENT_REQUESTS", "3")
    monkeypatch.setenv("UK_MIN_REQUEST_INTERVAL_SECONDS", "0.25")
    monkeypatch.setenv("UK_START_SEASON", "2022")
    monkeypatch.setenv("UK_USER_AGENT", "custom-uk-ua")

    settings = Settings(_env_file=None)
    assert settings.uk_max_concurrent_requests == 3
    assert settings.uk_min_request_interval_seconds == pytest.approx(0.25)
    assert settings.uk_start_season == 2022
    assert settings.uk_user_agent == "custom-uk-ua"


# --- competition & division parsers -----------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Senior British League 2021/22", ("senior_premier", 2021, "2021-2022")),
        ("Senior British League 2022/23", ("senior_premier", 2022, "2022-2023")),
        ("Senior British Club League 2024/25", ("senior_premier", 2024, "2024-2025")),
        ("Senior British Club League 2026-27", ("senior_premier", 2026, "2026-2027")),
        (
            "  Senior   British  Club  League 2025/26  ",
            ("senior_premier", 2025, "2025-2026"),
        ),
        ("Womens British League 2021/22", ("women_premier", 2021, "2021-2022")),
        ("Women's British League 2022/23", ("women_premier", 2022, "2022-2023")),
        ("Women's British Club League 2024/25", ("women_premier", 2024, "2024-2025")),
        ("Womens British Club League 2026/27", ("women_premier", 2026, "2026-2027")),
        ("Women's British Club League 2099-00", ("women_premier", 2099, "2099-2100")),
    ],
)
def test_parse_uk_premier_competition_accepts_in_scope_names(
    name: str,
    expected: tuple[str, int, str],
) -> None:
    assert parse_uk_premier_competition(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        None,
        "",
        "   ",
        "Junior British League (Boys) 2021/22",
        "Junior British League (Girls) 2023/24",
        "Youth British Club League (Boys open) 2026-27",
        "Youth British Club League (Girls) 2026-27",
        "Veteran British League (Men) 2021/22",
        "Veterans British Club League (Women) 2025/26",
        "Senior British Club League 2025/27",  # non-consecutive span
        "Senior British Club League 2025/25",
        "Senior British Club League 2025",
        123,
    ],
)
def test_parse_uk_premier_competition_rejects_out_of_scope_names(name: Any) -> None:
    assert parse_uk_premier_competition(name) is None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Premier Division", "regular"),
        ("  premier   division  ", "regular"),
        ("Premier Division Top Half", "top_half"),
        ("Premier Division Bottom Half", "bottom_half"),
        ("Championship Division", None),
        ("Division 1", None),
        ("Division 1 Top Half", None),
        ("National A (1)-Halton TTC", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_uk_premier_division_stage(name: Any, expected: str | None) -> None:
    assert parse_uk_premier_division_stage(name) == expected


# --- routes & ID validation -------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [(1, 1), (8606, 8606), ("12800", 12800)])
def test_validate_uk_positive_id_accepts_valid_values(
    raw: int | str,
    expected: int,
) -> None:
    assert validate_uk_positive_id(raw, name="division_id") == expected


@pytest.mark.parametrize(
    "bad_id",
    [
        0,
        -1,
        True,
        False,
        1.5,
        "",
        " ",
        "08606",
        " 8606",
        "8606 ",
        "8606/../../etc",
        "abc",
        "1" * 19,
        10**18,
        None,
    ],
)
def test_validate_uk_positive_id_rejects_bad_values(bad_id: Any) -> None:
    with pytest.raises(ValueError, match="division_id"):
        validate_uk_positive_id(bad_id, name="division_id")


def test_uk_routes_build_canonical_urls_and_headers() -> None:
    active = get_uk_competitions_route()
    assert active["method"] == "GET"
    assert active["url"] == f"{UK_API_BASE_URL}/competitions"
    assert active["headers"]["Tenant"] == UK_TENANT_HOST
    assert active["headers"]["origin"] == UK_WEB_BASE_URL
    assert active["headers"]["user-agent"] == DEFAULT_UK_USER_AGENT

    archived = get_uk_competitions_route(archived=True)
    assert archived["url"] == f"{UK_API_BASE_URL}/competitions/archives"

    divs = get_uk_competition_divisions_route(3074)
    assert divs["url"] == f"{UK_API_BASE_URL}/competitions/3074/divisions"

    div = get_uk_division_route("8606")
    assert div["url"] == f"{UK_API_BASE_URL}/divisions/8606"

    results = get_uk_division_matches_route(8606)
    assert results["url"] == f"{UK_API_BASE_URL}/divisions/8606/matches/results"

    upcoming = get_uk_division_matches_route(12800, upcoming=True)
    assert upcoming["url"] == f"{UK_API_BASE_URL}/divisions/12800/matches/upcoming"

    card = get_uk_match_card_route(892888)
    assert card["url"] == f"{UK_API_BASE_URL}/matches/892888/card"


@pytest.mark.parametrize("bad_flag", [1, 0, "true", None])
def test_uk_routes_reject_non_bool_flags(bad_flag: Any) -> None:
    with pytest.raises(ValueError, match="archived"):
        get_uk_competitions_route(archived=bad_flag)
    with pytest.raises(ValueError, match="upcoming"):
        get_uk_division_matches_route(8606, upcoming=bad_flag)


@pytest.mark.parametrize(
    "bad_ua",
    [
        None,
        "",
        "   ",
        " leading",
        "trailing ",
        "bad\r\nheader",
        "bad\x00null",
        "bad\x7fdel",
        "non-ascii-\u00e9",
        123,
    ],
)
def test_uk_routes_and_client_reject_bad_user_agent(
    bad_ua: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("USER_AGENT", raising=False)
    monkeypatch.delenv("UK_USER_AGENT", raising=False)

    with pytest.raises(ValueError, match="user_agent"):
        get_uk_competitions_route(user_agent=bad_ua)

    if isinstance(bad_ua, str):
        with pytest.raises(ValueError, match="user_agent"):
            UkClient(settings=_settings(uk_user_agent=bad_ua, user_agent=None))
        if bad_ua:
            with pytest.raises(ValueError, match="user_agent"):
                UkClient(settings=_settings(user_agent=bad_ua))


@pytest.mark.parametrize("bad_limit", [0, -1, True, False, 1.5, "2"])
def test_uk_client_rejects_bad_concurrency(bad_limit: Any) -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        UkClient(settings=_settings(), max_concurrent_requests=bad_limit)


@pytest.mark.parametrize(
    "bad_interval",
    [-0.1, True, False, float("nan"), float("inf"), "0.5"],
)
def test_uk_client_rejects_bad_min_request_interval(bad_interval: Any) -> None:
    with pytest.raises(ValueError, match="min_request_interval_seconds"):
        UkClient(settings=_settings(), min_request_interval_seconds=bad_interval)


# --- user-agent precedence, tenant header, cookies, pacing ------------------


async def test_uk_client_sends_tenant_header_and_user_agent_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("USER_AGENT", "UK_USER_AGENT"):
        monkeypatch.delenv(var, raising=False)

    observed: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append((request.headers["Tenant"], request.headers["user-agent"]))
        return httpx.Response(200, json=[])

    cases = [
        _settings(),
        _settings(uk_user_agent="uk-only/1.0"),
        _settings(uk_user_agent="uk-only/1.0", user_agent="global-override/2.0"),
    ]
    for cfg in cases:
        async with UkClient(
            settings=cfg,
            transport=httpx.MockTransport(handler),
        ) as client:
            await client.fetch_competitions()

    assert observed == [
        (UK_TENANT_HOST, DEFAULT_UK_USER_AGENT),
        (UK_TENANT_HOST, "uk-only/1.0"),
        (UK_TENANT_HOST, "global-override/2.0"),
    ]


async def test_uk_client_rejects_cookies_across_requests() -> None:
    seen_cookies: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cookies.append(request.headers.get("cookie"))
        return httpx.Response(
            200,
            headers={"set-cookie": "session=secret; Path=/"},
            json=[],
        )

    async with UkClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.persist_cookies is False
        await client.fetch_competitions()
        await client.fetch_competitions()

    assert seen_cookies == [None, None]


async def test_uk_client_paces_consecutive_requests() -> None:
    timestamps: list[float] = []

    def handler(_: httpx.Request) -> httpx.Response:
        timestamps.append(asyncio.get_running_loop().time())
        return httpx.Response(200, json=[])

    async with UkClient(
        settings=_settings(uk_min_request_interval_seconds=0.05),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=2,
    ) as client:
        assert client.min_request_interval_seconds == pytest.approx(0.05)
        await asyncio.gather(
            client.fetch_competitions(),
            client.fetch_competitions(),
            client.fetch_competitions(),
        )

    assert len(timestamps) == 3
    timestamps.sort()
    assert timestamps[-1] - timestamps[0] >= 0.08


# --- payload parsing & validation -------------------------------------------


async def test_fetch_competitions_and_divisions_preserve_wire_bytes() -> None:
    comp_bytes = json.dumps(
        [{"id": 4527, "name": "Senior British Club League 2026-27"}]
    ).encode("utf-8")
    div_bytes = json.dumps([{"id": 12800, "name": "Premier Division"}]).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/competitions"):
            return httpx.Response(200, content=comp_bytes)
        if request.url.path.endswith("/competitions/4527/divisions"):
            return httpx.Response(200, content=div_bytes)
        return httpx.Response(404)

    async with UkClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        comps = await client.fetch_competitions()
        divs = await client.fetch_competition_divisions(4527)

    assert comps.content == comp_bytes
    assert divs.content == div_bytes
    assert divs.data == [{"id": 12800, "name": "Premier Division"}]


async def test_fetch_division_and_matches_validate_ids() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/divisions/8606"):
            return httpx.Response(200, json={"id": 8606, "name": "Premier Division"})
        if request.url.path.endswith("/divisions/8606/matches/results"):
            return httpx.Response(
                200,
                json={"matches": [{"id": 892888, "divisionId": 8606}], "total": 1},
            )
        if request.url.path.endswith("/divisions/8606/matches/upcoming"):
            return httpx.Response(200, json={"matches": [], "total": 0})
        return httpx.Response(404)

    async with UkClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        div = await client.fetch_division(8606)
        results = await client.fetch_division_matches(8606)
        upcoming = await client.fetch_division_matches(8606, upcoming=True)

    assert div.data["id"] == 8606
    assert len(results.data["matches"]) == 1
    assert upcoming.data["matches"] == []


async def test_fetch_match_card_validates_structure() -> None:
    card = {
        "match": {"id": 892888, "date": "2026-04-12T12:30:00Z"},
        "sets": [{"id": 8994908, "homeScore": 3, "awayScore": 0, "players": []}],
        "players": [{"userId": "bbd49059-a136-4843-910a-ba2b97444bce"}],
        "playing": [],
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=card))

    async with UkClient(settings=_settings(), transport=transport) as client:
        resp = await client.fetch_match_card(892888)

    assert resp.data["match"]["id"] == 892888
    assert len(resp.data["sets"]) == 1


@pytest.mark.parametrize(
    "bad_payload",
    [
        [],
        {"match": None, "sets": [], "players": []},
        {"match": {"id": 999999}, "sets": [], "players": []},
        {"match": {"id": True}, "sets": [], "players": []},
        {"match": {"id": 892888}, "sets": "not-a-list", "players": []},
        {"match": {"id": 892888}, "sets": [123], "players": []},
        {"match": {"id": 892888}, "sets": [], "players": None},
    ],
)
async def test_fetch_match_card_rejects_malformed_payload(bad_payload: Any) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_payload))
    async with UkClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_match_card(892888)


@pytest.mark.parametrize(
    "bad_payload",
    [
        [],
        {"matches": "bad"},
        {"matches": [123]},
        {"matches": [{"id": 1, "divisionId": 9999}]},
        {"matches": [{"id": 1, "divisionId": True}]},
    ],
)
async def test_fetch_division_matches_rejects_malformed_payload(
    bad_payload: Any,
) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_payload))
    async with UkClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_division_matches(8606)


async def test_uk_client_retries_429_and_fails_fast_on_404() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if request.url.path.endswith("/competitions"):
            if attempts == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    async with UkClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        resp = await client.fetch_competitions()
        assert resp.data == []
        assert attempts == 2

        with pytest.raises(ApiRequestError) as exc:
            await client.fetch_match_card(892888)
        assert exc.value.status_code == 404
        assert attempts == 3
