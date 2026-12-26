"""Unit tests for the India UTT async HTTP client, routes, and parsers."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.utt_api import (
    UttClient,
    parse_utt_season_title,
    serialize_utt_json_bytes,
)
from tt_stats.core.clients.utt_routes import (
    DEFAULT_UTT_USER_AGENT,
    MAX_UTT_SEASON_NUMBER,
    UTT_BASE_URL,
    UTT_FIXTURES_URL,
    UTT_MATCH_CENTER_URL,
    UTT_SEASONS_URL,
    get_utt_fixtures_route,
    get_utt_match_center_route,
    get_utt_seasons_route,
    validate_utt_document_id,
    validate_utt_season_number,
    validate_utt_slug,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_UTT_FIXTURES,
    ENDPOINT_UTT_MATCH_CENTER,
)

SAMPLE_SLUG = "7-dempo-goa-challengers-vs-dabang-delhi-ttc-2a0f81"
SAMPLE_DOC_ID = "abc123def456ghi789jkl012"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


def _sample_seasons_payload() -> dict[str, Any]:
    return {
        "data": [
            {
                "id": 7,
                "documentId": SAMPLE_DOC_ID,
                "title": "7",
                "publishedAt": "2026-05-26T11:29:23.550Z",
                "activeSeason": True,
            },
            {
                "id": 6,
                "documentId": "xyz987uvw654rst321opq098",
                "title": "6",
                "publishedAt": "2025-05-01T10:00:00.000Z",
                "activeSeason": False,
            },
        ],
        "meta": {
            "pagination": {
                "page": 1,
                "pageSize": 25,
                "pageCount": 1,
                "total": 2,
            }
        },
    }


def _sample_fixtures_payload(season: int = 7) -> dict[str, Any]:
    return {
        "data": {
            "fixturesAndResults": [
                {
                    "season": {"title": str(season)},
                    "fixtureTitle": "Semi-Finals",
                    "title": "Dempo Goa Challengers vs Dabang Delhi T.T.C.",
                    "slug": SAMPLE_SLUG,
                    "date": "2026-07-24T14:00:00.000Z",
                    "showMatchCenter": True,
                    "eventStatus": "Completed",
                    "team1Score": "8",
                    "team2Score": "4",
                }
            ]
        }
    }


def _sample_match_center_payload(
    *,
    slug: str = SAMPLE_SLUG,
    season: str = "7",
) -> dict[str, Any]:
    return {
        "data": {
            "season": season,
            "fixture_title": "Dempo Goa Challengers vs Dabang Delhi T.T.C.",
            "title": "Dempo Goa Challengers vs Dabang Delhi T.T.C.",
            "slug": slug,
            "event_status": "Completed",
            "date": "2026-07-24T14:00:00.000Z",
            "team1": {"team_name": "Dempo Goa Challengers", "score": "8"},
            "team2": {"team_name": "Dabang Delhi T.T.C.", "score": "4"},
            "matches": [
                {
                    "id": "m1",
                    "matchTitle": "Match 1",
                    "team_1_players": [
                        {"player_id": "p1", "player_name": "Harmeet Desai"}
                    ],
                    "team_2_players": [
                        {"player_id": "p2", "player_name": "Sathiyan Gnanasekaran"}
                    ],
                    "team_1_score": "2",
                    "team_2_score": "1",
                    "games": [
                        {
                            "id": "g1",
                            "title": "Game 1",
                            "team_1_Game_Score": "11",
                            "team_2_Game_Score": "9",
                        }
                    ],
                    "stats": [],
                }
            ],
        },
        "poll": False,
    }


# --- config & endpoint constants --------------------------------------------


def test_utt_settings_and_endpoint_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "UTT_MAX_CONCURRENT_REQUESTS",
        "UTT_START_SEASON",
        "UTT_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = _settings()
    assert settings.utt_max_concurrent_requests == 3
    assert settings.utt_start_season == 6
    assert settings.utt_user_agent == DEFAULT_UTT_USER_AGENT
    assert ENDPOINT_UTT_FIXTURES == "utt_fixtures"
    assert ENDPOINT_UTT_MATCH_CENTER == "utt_match_center"


def test_utt_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("UTT_MAX_CONCURRENT_REQUESTS", "4")
    monkeypatch.setenv("UTT_START_SEASON", "7")
    monkeypatch.setenv("UTT_USER_AGENT", "custom-utt-ua")

    settings = Settings(_env_file=None)
    assert settings.utt_max_concurrent_requests == 4
    assert settings.utt_start_season == 7
    assert settings.utt_user_agent == "custom-utt-ua"


# --- parsers & deterministic JSON bytes -------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", 1),
        ("6", 6),
        ("7", 7),
        ("  12  ", 12),
        (str(MAX_UTT_SEASON_NUMBER), MAX_UTT_SEASON_NUMBER),
    ],
)
def test_parse_utt_season_title_accepts_valid_titles(
    raw: str,
    expected: int,
) -> None:
    assert parse_utt_season_title(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "   ",
        "0",
        "06",
        "-1",
        "6.5",
        "Season 6",
        "7 Test",
        str(MAX_UTT_SEASON_NUMBER + 1),
        "\uff16",
        "9" * 100,
        6,
        True,
    ],
)
def test_parse_utt_season_title_rejects_invalid_values(raw: Any) -> None:
    assert parse_utt_season_title(raw) is None


def test_serialize_utt_json_bytes_uses_sorted_keys() -> None:
    first = serialize_utt_json_bytes({"b": 1, "a": {"z": 2, "y": 3}})
    second = serialize_utt_json_bytes({"a": {"y": 3, "z": 2}, "b": 1})
    assert first == second
    assert first == b'{"a":{"y":3,"z":2},"b":1}'


# --- route builders & validators --------------------------------------------


@pytest.mark.parametrize(
    "bad_season",
    [0, -1, MAX_UTT_SEASON_NUMBER + 1, True, False, 6.0, "6", None],
)
def test_validate_utt_season_number_rejects_bad_values(bad_season: Any) -> None:
    with pytest.raises(ValueError, match="season_number"):
        validate_utt_season_number(bad_season)


@pytest.mark.parametrize(
    "bad_slug",
    [
        "",
        "   ",
        f" {SAMPLE_SLUG}",
        f"{SAMPLE_SLUG} ",
        "../secret",
        "slug?season=6",
        "slug&x=1",
        "slug with spaces",
        "slug\nnewline",
        "slug-\u00e9",
        "a" * 257,
        123,
        True,
        None,
    ],
)
def test_validate_utt_slug_rejects_bad_values(bad_slug: Any) -> None:
    with pytest.raises(ValueError, match="slug"):
        validate_utt_slug(bad_slug)


@pytest.mark.parametrize(
    "bad_doc_id",
    ["", "   ", f" {SAMPLE_DOC_ID}", "bad/id", "bad id", "a" * 129, 123, None],
)
def test_validate_utt_document_id_rejects_bad_values(bad_doc_id: Any) -> None:
    with pytest.raises(ValueError, match="season_document_id"):
        validate_utt_document_id(bad_doc_id)


def test_utt_routes_build_canonical_https_urls_params_and_headers() -> None:
    assert UTT_BASE_URL == "https://ultimatetabletennis.in"

    seasons = get_utt_seasons_route()
    assert seasons["method"] == "GET"
    assert seasons["url"] == UTT_SEASONS_URL
    assert seasons["headers"]["origin"] == UTT_BASE_URL
    assert seasons["headers"]["referer"] == f"{UTT_BASE_URL}/schedule-results"
    assert seasons["headers"]["user-agent"] == DEFAULT_UTT_USER_AGENT

    fixtures = get_utt_fixtures_route(6)
    assert fixtures["url"] == UTT_FIXTURES_URL
    assert fixtures["params"] == {"season": "6"}

    mc = get_utt_match_center_route(SAMPLE_SLUG)
    assert mc["url"] == UTT_MATCH_CENTER_URL
    assert mc["params"] == {"slug": SAMPLE_SLUG}


@pytest.mark.parametrize(
    "bad_ua",
    [
        None,
        "",
        "   ",
        " leading-space",
        "trailing-space ",
        "bad\r\nheader",
        "bad\x00null",
        "bad\x7fdel",
        "non-ascii-\u00e9",
        123,
    ],
)
def test_utt_routes_and_client_reject_bad_user_agent(
    bad_ua: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("USER_AGENT", raising=False)
    monkeypatch.delenv("UTT_USER_AGENT", raising=False)

    with pytest.raises(ValueError, match="user_agent"):
        get_utt_seasons_route(user_agent=bad_ua)

    if isinstance(bad_ua, str):
        with pytest.raises(ValueError, match="user_agent"):
            UttClient(settings=_settings(utt_user_agent=bad_ua, user_agent=None))
        if bad_ua:
            with pytest.raises(ValueError, match="user_agent"):
                UttClient(settings=_settings(user_agent=bad_ua))


@pytest.mark.parametrize("bad_limit", [0, -2, True, False, 1.5, "3"])
def test_utt_client_rejects_bad_concurrency_before_init(bad_limit: Any) -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        UttClient(settings=_settings(), max_concurrent_requests=bad_limit)


def test_utt_client_rejects_bad_settings_concurrency() -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        UttClient(settings=_settings(utt_max_concurrent_requests=0))


# --- HTTP behavior: UA precedence, cookies, redirects, retries, concurrency -


async def test_utt_client_user_agent_precedence_and_no_cookies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("USER_AGENT", "UTT_USER_AGENT"):
        monkeypatch.delenv(var, raising=False)

    observed_uas: list[str] = []
    observed_cookies: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed_uas.append(request.headers["user-agent"])
        observed_cookies.append(request.headers.get("cookie"))
        return httpx.Response(
            200,
            json=_sample_seasons_payload(),
            headers={"Set-Cookie": "sid=should_not_persist; Path=/"},
        )

    for cfg in (
        _settings(),
        _settings(utt_user_agent="utt-only/1.0"),
        _settings(utt_user_agent="utt-only/1.0", user_agent="global-override/2.0"),
    ):
        async with UttClient(
            settings=cfg,
            transport=httpx.MockTransport(handler),
        ) as client:
            assert client.persist_cookies is False
            await client.fetch_seasons()
            await client.fetch_seasons()

    assert observed_uas == [
        DEFAULT_UTT_USER_AGENT,
        DEFAULT_UTT_USER_AGENT,
        "utt-only/1.0",
        "utt-only/1.0",
        "global-override/2.0",
        "global-override/2.0",
    ]
    assert observed_cookies == [None] * 6


async def test_utt_client_does_not_follow_redirects() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/api"})

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError) as exc_info:
            await client.fetch_seasons()
    assert exc_info.value.status_code == 302


async def test_utt_client_retries_503_and_fails_fast_on_404() -> None:
    attempts = {"seasons": 0, "mc": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            attempts["seasons"] += 1
            if attempts["seasons"] < 2:
                return httpx.Response(503, text="busy")
            return httpx.Response(200, json=_sample_seasons_payload())
        attempts["mc"] += 1
        return httpx.Response(404, text="not found")

    async with UttClient(
        settings=_settings(max_retry_attempts=3),
        transport=httpx.MockTransport(handler),
    ) as client:
        resp = await client.fetch_seasons()
        assert resp.status_code == 200
        with pytest.raises(ApiRequestError) as exc_info:
            await client.fetch_match_center(SAMPLE_SLUG)

    assert attempts == {"seasons": 2, "mc": 1}
    assert exc_info.value.status_code == 404


async def test_utt_client_bounds_concurrency() -> None:
    in_flight = 0
    peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        slug = request.url.params["slug"]
        return httpx.Response(200, json=_sample_match_center_payload(slug=slug))

    async with UttClient(
        settings=_settings(utt_max_concurrent_requests=2),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.max_concurrent_requests == 2
        await asyncio.gather(
            *(client.fetch_match_center(f"tie-{idx}") for idx in range(6))
        )

    assert peak <= 2


# --- envelope validation: seasons, fixtures, match-center -------------------


async def test_fetch_seasons_preserves_wire_bytes_and_validates_envelope() -> None:
    wire_bytes = b'{\n  "data": [{"id": 7, "documentId": "abc", "title": "7"}]\n}'

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=wire_bytes,
            headers={"content-type": "application/json"},
        )

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_seasons()

    assert response.content == wire_bytes
    assert response.data["data"][0]["title"] == "7"


@pytest.mark.parametrize(
    "bad_body",
    [
        [],
        {"data": {}},
        {"data": ["not-an-object"]},
        {"data": [], "meta": "bad"},
        {"data": [], "meta": {"pagination": "bad"}},
        {"data": [], "meta": {"pagination": {"pageCount": True}}},
        {"data": [], "meta": {"pagination": {"pageCount": 2}}},
        {"data": [], "meta": {"pagination": {"total": -1}}},
        {"data": [], "meta": {"pagination": {"total": 1}}},
    ],
)
async def test_fetch_seasons_rejects_bad_envelopes(bad_body: Any) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(bad_body).encode("utf-8"))

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_seasons()


async def test_fetch_fixtures_valid_and_empty_array() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        season = request.url.params["season"]
        if season == "7":
            return httpx.Response(200, json=_sample_fixtures_payload(7))
        return httpx.Response(200, json={"data": {"fixturesAndResults": []}})

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        s7 = await client.fetch_fixtures(7)
        s8 = await client.fetch_fixtures(8)

    assert len(s7.data["data"]["fixturesAndResults"]) == 1
    assert s8.data["data"]["fixturesAndResults"] == []


@pytest.mark.parametrize(
    "bad_body",
    [
        [],
        {"data": []},
        {"data": {"fixturesAndResults": {}}},
        {"data": {"fixturesAndResults": ["bad"]}},
        {"data": {"fixturesAndResults": [{"season": "7"}]}},
        {"data": {"fixturesAndResults": [{"season": {"title": "6"}}]}},
        {"data": {"fixturesAndResults": [{"season": {"title": True}}]}},
        {"data": {"fixturesAndResults": [{"season": {"title": "bad"}}]}},
    ],
)
async def test_fetch_fixtures_rejects_bad_or_mismatched_envelopes(
    bad_body: Any,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(bad_body).encode("utf-8"))

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_fixtures(7)


async def test_fetch_match_center_valid_and_rejects_bad_envelopes() -> None:
    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_sample_match_center_payload())

    async with UttClient(
        settings=_settings(),
        transport=httpx.MockTransport(ok_handler),
    ) as client:
        resp = await client.fetch_match_center(SAMPLE_SLUG)
    assert resp.data["data"]["slug"] == SAMPLE_SLUG

    bad_bodies: list[Any] = [
        [],
        {"data": [], "poll": False},
        {"data": {"slug": SAMPLE_SLUG, "matches": []}, "poll": "no"},
        {"data": {"slug": "other-slug", "matches": []}, "poll": False},
        {"data": {"matches": []}, "poll": False},
        {"data": {"slug": SAMPLE_SLUG, "matches": {}}, "poll": False},
        {"data": {"slug": SAMPLE_SLUG, "matches": ["bad"]}, "poll": False},
        {
            "data": {"slug": SAMPLE_SLUG, "matches": [], "team1": "bad"},
            "poll": False,
        },
        {
            "data": {"slug": SAMPLE_SLUG, "matches": [], "team2": []},
            "poll": False,
        },
    ]
    for bad_body in bad_bodies:

        def bad_handler(
            _request: httpx.Request,
            body: Any = bad_body,
        ) -> httpx.Response:
            return httpx.Response(200, content=json.dumps(body).encode("utf-8"))

        async with UttClient(
            settings=_settings(),
            transport=httpx.MockTransport(bad_handler),
        ) as client:
            with pytest.raises(ApiPayloadError):
                await client.fetch_match_center(SAMPLE_SLUG)
