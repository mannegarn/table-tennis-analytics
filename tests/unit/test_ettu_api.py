"""Unit tests for the ETTU Stupa OTT async HTTP client and competition filter."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.ettu_api import (
    ETTU_COMPETITION_FAMILIES,
    EttuClient,
    classify_ettu_competition,
)
from tt_stats.core.clients.ettu_routes import DEFAULT_ETTU_USER_AGENT
from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_ETTU_CATEGORY_MATCHES,
    ENDPOINT_ETTU_EVENT_PARTICIPANTS,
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


def test_ettu_settings_and_endpoint_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "ETTU_MAX_CONCURRENT_REQUESTS",
        "ETTU_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = _settings()
    assert settings.ettu_max_concurrent_requests == 5
    assert settings.ettu_user_agent == DEFAULT_ETTU_USER_AGENT
    assert ENDPOINT_ETTU_CATEGORY_MATCHES == "ettu_category_matches"
    assert ENDPOINT_ETTU_EVENT_PARTICIPANTS == "ettu_event_participants"


def test_ettu_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("ETTU_MAX_CONCURRENT_REQUESTS", "8")
    monkeypatch.setenv("ETTU_USER_AGENT", "custom-ettu-ua")

    settings = Settings(_env_file=None)
    assert settings.ettu_max_concurrent_requests == 8
    assert settings.ettu_user_agent == "custom-ettu-ua"


# --- classify_ettu_competition ----------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # All 12 in-scope senior events observed on ettu.tv on 2026-12-22
        ("2026/27 HYLO ETTU Champions League Men", "champions_league_men"),
        ("2026/27 ETTU Champions League Women", "champions_league_women"),
        ("2025/26 HYLO ETTU Champions League Men", "champions_league_men"),
        ("2025/26 ETTU Champions League Women", "champions_league_women"),
        ("2026/27 ETTU Europe Cup Men", "europe_cup_men"),
        ("2026/27 ETTU Europe Cup Women", "europe_cup_women"),
        ("ETTU Europe Cup Men", "europe_cup_men"),
        ("ETTU Europe Cup Women", "europe_cup_women"),
        ("2025 CCB EUROPE TOP 16", "europe_top_16"),
        ("2026 CCB Europe Top16 Cup", "europe_top_16"),
        ("2026 European Individual Championships", "european_individual_championships"),
        ("2025 European Team Championships", "european_team_championships"),
        # Plausible future naming variants (2027+)
        ("2027 European Teams Championships", "european_team_championships"),
        ("2028 European Individual Championship", "european_individual_championships"),
        ("2027 European Top-16 Cup", "europe_top_16"),
        ("2027 Europe Top\u201316 Cup", "europe_top_16"),
        ("2027/28 ETTU Champions League Womens", "champions_league_women"),
        ("2027/28 ETTU Champions League Men\u2019s", "champions_league_men"),
    ],
)
def test_classify_ettu_competition_accepts_in_scope_events(
    name: str,
    expected: str,
) -> None:
    family = classify_ettu_competition(name)
    assert family == expected
    assert family in ETTU_COMPETITION_FAMILIES


@pytest.mark.parametrize(
    "name",
    [
        # All 25 out-of-scope events observed on ettu.tv on 2026-12-22
        "EYC TEST 2",
        "European U13 Championships ",
        "European U13 Championships Kosta",
        "2026 JOOLA Europe Youth Series Czechia Open",
        "2026 Europe Youth TOP 10",
        "Europe Youth TOP 10",
        "2026 JOOLA Europe Youth Series Serbia Open",
        "2026 JOOLA Europe Youth Series Riga Open ",
        "2026 European Youth Championships",
        "2025 European Youth Championships (Ostrava, CZE)",
        "Romstal EC U21 Cluj",
        "2026 JOOLA Europe Youth Series Portugal Open ",
        "ETTU Europe Trophy Grand Final",
        "2026 JOOLA EYS Bosnia Herzegovina Open ",
        "2026 JOOLA EUROPE YOUTH SERIES - CROATIA OPEN",
        "Europe Trophy - Regional Stage Men - Niš",
        "Europe Trophy - Regional Stage Women - Niš",
        "Europe Trophy - Regional Stage Women - Nicosia",
        "Europe Trophy - Regional Stage Men - Olot",
        "Europe Trophy - Regional Stage Men - Tallin",
        "Europe Trophy - Regional Stage Women - Olot",
        "Europe Trophy - Regional Stage Men - Valletta",
        "2025 JOOLA EUROPE YOUTH SERIES - SERBIA OPEN",
        "2025 JOOLA EUROPE YOUTH SERIES (CZECH OPEN)",
        "2025 JOOLA Europe Youth Series Riga Open (Latvia)",
        # Additional negative guards (including Unicode dashes, plurals, test variants)
        "2027 European Team Championships Qualification Stage 1",
        "2027 European Under-21 Championships",
        "2027 European Team Championships Under\u201321",
        "2027 European Team Championships U\u201321",
        "2027 European Team Championships U\u201119",
        "2027 Europe Top 16 Juniors",
        "2027 Europe Top 16 Cadets",
        "2027 European Veterans Championships",
        "2027 European Para Championships",
        "2027 Champions League Test Men",
        "2027 ETTU Champions League Men TEST_1",
        "2027 ETTU Champions League Men TEST2",
        "2027 ETTU Champions League Men Testing",
        "ETTU Champions League Men and Women Combined",
        "ETTU Champions League",
        "ETTU Europe Cup",
        "",
        "   ",
    ],
)
def test_classify_ettu_competition_rejects_out_of_scope_events(name: str) -> None:
    assert classify_ettu_competition(name) is None


@pytest.mark.parametrize("bad_deleted", [True, 1, "true", "yes"])
def test_classify_ettu_competition_respects_publish_and_delete_flags(
    bad_deleted: Any,
) -> None:
    assert classify_ettu_competition(None) is None
    assert (
        classify_ettu_competition(
            "2026 CCB Europe Top16 Cup",
            published=False,
        )
        is None
    )
    assert (
        classify_ettu_competition(
            "2026 CCB Europe Top16 Cup",
            published=None,
        )
        is None
    )
    assert (
        classify_ettu_competition(
            "2026 CCB Europe Top16 Cup",
            published=True,
            is_deleted=bad_deleted,
        )
        is None
    )
    assert (
        classify_ettu_competition(
            "2026 CCB Europe Top16 Cup",
            published=True,
            is_deleted=None,
        )
        == "europe_top_16"
    )


# --- EttuClient -------------------------------------------------------------


async def test_client_fetches_all_five_endpoints_and_preserves_bytes() -> None:
    seen: list[tuple[str, dict[str, str], str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.url.path,
                dict(request.url.params),
                request.headers.get("tenant", ""),
                request.headers.get("user-agent", ""),
            )
        )
        if request.url.path == "/ott/v1/get_events":
            body = json.dumps({"code": 200, "total": 1, "data": [{"id": 167}]}).encode()
            return httpx.Response(200, content=body)
        if request.url.path == "/ott/v1/get_events_categories":
            body = json.dumps({"code": 200, "data": [{"id": 787}]}).encode()
            return httpx.Response(200, content=body)
        if request.url.path == "/ott/v1/get_stages":
            body = json.dumps(
                {"code": 200, "data": [{"id": 2492, "name": "Group Stage"}]}
            ).encode()
            return httpx.Response(200, content=body)
        if request.url.path == "/ott/v1/matches":
            body = json.dumps([{"id": 73182, "status": "SCORED"}]).encode()
            return httpx.Response(200, content=body)
        if request.url.path == "/ott/v1/get_event_participants":
            body = json.dumps(
                {"code": 200, "data": {"count": 1, "participants": [{"id": 25160}]}}
            ).encode()
            return httpx.Response(200, content=body)
        return httpx.Response(404, json={"detail": "Not Found"})

    async with EttuClient(
        settings=_settings(user_agent="override-ua"),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.max_concurrent_requests == 5
        assert client.persist_cookies is False

        r_events = await client.fetch_events()
        r_cats = await client.fetch_event_categories(167)
        r_stages = await client.fetch_stages(167, 787)
        r_matches = await client.fetch_matches(787)
        r_parts = await client.fetch_event_participants(167)

        assert r_events.data["data"] == [{"id": 167}]
        assert r_cats.data["data"] == [{"id": 787}]
        assert r_stages.data["data"] == [{"id": 2492, "name": "Group Stage"}]
        assert r_matches.data == [{"id": 73182, "status": "SCORED"}]
        assert r_parts.data["data"]["participants"] == [{"id": 25160}]
        for resp in (r_events, r_cats, r_stages, r_matches, r_parts):
            assert resp.status_code == 200
            assert json.loads(resp.content.decode("utf-8")) == resp.data

    assert seen == [
        (
            "/ott/v1/get_events",
            {"page": "1", "limit": "100", "published": "true"},
            "ettu",
            "override-ua",
        ),
        (
            "/ott/v1/get_events_categories",
            {"event_id": "167", "include_subcategories": "true", "sort_by_id": "true"},
            "ettu",
            "override-ua",
        ),
        (
            "/ott/v1/get_stages",
            {
                "event_id": "167",
                "event_category_id": "787",
                "fetch_rule_settings": "true",
            },
            "ettu",
            "override-ua",
        ),
        (
            "/ott/v1/matches",
            {"event_category_id": "787", "load_sub_matches": "true"},
            "ettu",
            "override-ua",
        ),
        (
            "/ott/v1/get_event_participants",
            {"event_id": "167", "page": "1", "limit": "1000"},
            "ettu",
            "override-ua",
        ),
    ]


async def test_fetch_all_events_paginates_with_and_without_total() -> None:
    pages_seen: list[str] = []

    def handler_multi(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        pages_seen.append(page)
        if page == "1":
            return httpx.Response(
                200,
                json={"code": 200, "total": 3, "data": [{"id": "1"}, {"id": "2"}]},
            )
        return httpx.Response(
            200,
            json={"code": 200, "total": 3, "data": [{"id": "2"}, {"id": "3"}]},
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_multi),
    ) as client:
        events = await client.fetch_all_events(limit=2)
        assert [e["id"] for e in events] == ["1", "2", "3"]
    assert pages_seen == ["1", "2"]

    # Missing `total`: stops when a short page arrives
    no_total_pages: list[str] = []

    def handler_no_total(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        no_total_pages.append(page)
        if page == "1":
            return httpx.Response(
                200,
                json={"code": 200, "data": [{"name": "A"}, {"name": "B"}]},
            )
        return httpx.Response(200, json={"code": 200, "data": [{"name": "C"}]})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_no_total),
    ) as client:
        events = await client.fetch_all_events(limit=2)
        assert [e["name"] for e in events] == ["A", "B", "C"]
    assert no_total_pages == ["1", "2"]


async def test_fetch_all_events_raises_on_stall_empty_or_max_pages() -> None:
    # Stalled repeat page while below `total`
    def handler_repeat(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 200, "total": 10, "data": [{"id": 1}, {"id": 2}]},
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_repeat),
    ) as client:
        with pytest.raises(ApiPayloadError, match="pagination stalled"):
            await client.fetch_all_events(limit=2, max_pages=5)

    # Empty page 1 when `total > 0`
    def handler_empty_positive(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "total": 5, "data": []})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_empty_positive),
    ) as client:
        with pytest.raises(ApiPayloadError, match="pagination stalled"):
            await client.fetch_all_events(limit=2)

    # Exhausting `max_pages` while new items keep arriving
    def handler_infinite(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(
            200,
            json={
                "code": 200,
                "total": 100,
                "data": [{"id": page * 10}, {"id": page * 10 + 1}],
            },
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_infinite),
    ) as client:
        with pytest.raises(ApiPayloadError, match="exceeded max_pages=2"):
            await client.fetch_all_events(limit=2, max_pages=2)


async def test_fetch_all_event_participants_single_and_multi_page() -> None:
    # Single page: preserves exact wire bytes without re-serializing
    raw_single = (
        b'{\n  "code": 200, "data": {"count": 1, "participants": [{"id": 10}]}\n}'
    )
    single_pages: list[str] = []

    def handler_single(request: httpx.Request) -> httpx.Response:
        single_pages.append(request.url.params["page"])
        return httpx.Response(200, content=raw_single)

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_single),
    ) as client:
        resp = await client.fetch_all_event_participants(167)
        assert resp.content == raw_single
        assert resp.data["data"]["participants"] == [{"id": 10}]
    assert single_pages == ["1"]

    # Multi-page fallback: merges, deduplicates, and updates count to merged length
    multi_pages: list[str] = []

    def handler_multi(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        multi_pages.append(page)
        if page == "1":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {"count": 3, "participants": [{"id": 10}, {"id": 20}]},
                },
            )
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {"count": 3, "participants": [{"id": 20}, {"id": 30}]},
            },
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_multi),
    ) as client:
        resp = await client.fetch_all_event_participants(167, limit=2)
        assert [p["id"] for p in resp.data["data"]["participants"]] == [10, 20, 30]
        assert resp.data["data"]["count"] == 3
        assert json.loads(resp.content.decode("utf-8")) == resp.data
    assert multi_pages == ["1", "2"]

    # Missing `count` still paginates when page 1 fills `limit`
    no_count_pages: list[str] = []

    def handler_no_count(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        no_count_pages.append(page)
        if page == "1":
            return httpx.Response(
                200,
                json={"code": 200, "data": {"participants": [{"id": 1}, {"id": 2}]}},
            )
        return httpx.Response(
            200,
            json={"code": 200, "data": {"participants": [{"id": 3}]}},
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_no_count),
    ) as client:
        resp = await client.fetch_all_event_participants(167, limit=2)
        assert [p["id"] for p in resp.data["data"]["participants"]] == [1, 2, 3]
        assert resp.data["data"]["count"] == 3
    assert no_count_pages == ["1", "2"]


async def test_fetch_all_event_participants_raises_on_truncation_or_stall() -> None:
    # Empty page 1 with positive count
    def handler_empty(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 200, "data": {"count": 5, "participants": []}},
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_empty),
    ) as client:
        with pytest.raises(ApiPayloadError, match="returned 0/5"):
            await client.fetch_all_event_participants(167)

    # max_pages=1 when page 1 is incomplete
    def handler_partial(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {"count": 10, "participants": [{"id": page}]},
            },
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_partial),
    ) as client:
        with pytest.raises(ApiPayloadError, match="exceeded max_pages=1"):
            await client.fetch_all_event_participants(167, limit=1, max_pages=1)

        with pytest.raises(ApiPayloadError, match="exceeded max_pages=2"):
            await client.fetch_all_event_participants(167, limit=1, max_pages=2)

    # Stalled repeat page while below `count`
    def handler_repeat(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 200, "data": {"count": 5, "participants": [{"id": 1}]}},
        )

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_repeat),
    ) as client:
        with pytest.raises(ApiPayloadError, match="pagination stalled"):
            await client.fetch_all_event_participants(167, limit=1, max_pages=5)


@pytest.mark.parametrize("bad_max_pages", [0, -1, True, False, 1.5, "2", None])
async def test_paginated_helpers_reject_invalid_max_pages(bad_max_pages: Any) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "data": []})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValueError, match="max_pages"):
            await client.fetch_all_events(max_pages=bad_max_pages)

        with pytest.raises(ValueError, match="max_pages"):
            await client.fetch_all_event_participants(167, max_pages=bad_max_pages)


@pytest.mark.parametrize(
    ("endpoint", "body"),
    [
        ("events", ["not-an-envelope"]),
        ("events", {"data": []}),
        ("events", {"code": None, "data": []}),
        ("events", {"code": 200.0, "data": []}),
        ("events", {"code": 500, "data": []}),
        ("events", {"code": True, "data": []}),
        ("events", {"code": 200, "data": None}),
        ("events", {"code": 200, "data": ["not-a-dict"]}),
        ("categories", {"code": 200, "data": {}}),
        ("stages", {"code": 422, "data": []}),
        ("matches", {"code": 200, "data": []}),
        ("matches", ["not-a-dict"]),
        ("participants", {"code": 200, "data": []}),
        ("participants", {"code": 200, "data": {"participants": None}}),
        ("participants", {"code": 200, "data": {"participants": [123]}}),
    ],
)
async def test_client_rejects_malformed_payloads(
    endpoint: str,
    body: Any,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        calls = {
            "events": lambda: client.fetch_events(),
            "categories": lambda: client.fetch_event_categories(167),
            "stages": lambda: client.fetch_stages(167, 787),
            "matches": lambda: client.fetch_matches(787),
            "participants": lambda: client.fetch_event_participants(167),
        }
        with pytest.raises(ApiPayloadError):
            await calls[endpoint]()


@pytest.mark.parametrize(
    ("overrides", "expected_ua"),
    [
        ({}, DEFAULT_ETTU_USER_AGENT),
        ({"ettu_user_agent": "custom-ettu-ua"}, "custom-ettu-ua"),
        (
            {"ettu_user_agent": "custom-ettu-ua", "user_agent": "global-ua"},
            "global-ua",
        ),
    ],
)
async def test_client_user_agent_precedence(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, Any],
    expected_ua: str,
) -> None:
    for var in ("ETTU_USER_AGENT", "USER_AGENT"):
        monkeypatch.delenv(var, raising=False)

    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("user-agent", ""))
        return httpx.Response(200, json=[])

    async with EttuClient(
        settings=_settings(**overrides),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_matches(787)

    assert seen_ua == [expected_ua]


async def test_client_retries_503_and_429_and_fails_fast_on_4xx_and_redirects() -> None:
    attempts = {"503": 0, "429": 0, "422": 0, "401": 0, "302": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        cid = request.url.params.get("event_category_id")
        if cid == "503":
            attempts["503"] += 1
            if attempts["503"] == 1:
                return httpx.Response(503, json={"msg": "busy"})
            return httpx.Response(200, json=[{"id": 1}])
        if cid == "429":
            attempts["429"] += 1
            if attempts["429"] == 1:
                return httpx.Response(
                    429,
                    json={"msg": "rate limit"},
                    headers={"Retry-After": "0"},
                )
            return httpx.Response(200, json=[{"id": 2}])
        if cid == "422":
            attempts["422"] += 1
            return httpx.Response(422, json={"msg": "Invalid Tenant"})
        if cid == "302":
            attempts["302"] += 1
            return httpx.Response(302, headers={"Location": "https://www.ettu.tv/"})
        attempts["401"] += 1
        return httpx.Response(401, json={"msg": "Unauthorized"})

    async with EttuClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=2,
    ) as client:
        assert client.max_concurrent_requests == 2

        ok_503 = await client.fetch_matches(503)
        assert ok_503.data == [{"id": 1}]

        ok_429 = await client.fetch_matches(429)
        assert ok_429.data == [{"id": 2}]

        with pytest.raises(ApiRequestError) as exc_422:
            await client.fetch_matches(422)
        assert exc_422.value.status_code == 422

        with pytest.raises(ApiRequestError) as exc_401:
            await client.fetch_matches(401)
        assert exc_401.value.status_code == 401

        with pytest.raises(ApiRequestError) as exc_302:
            await client.fetch_matches(302)
        assert exc_302.value.status_code == 302

    assert attempts == {"503": 2, "429": 2, "422": 1, "401": 1, "302": 1}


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
            json=[],
            headers={"Set-Cookie": "STUPASESS=abc; Path=/"},
        )

    async with EttuClient(
        settings=_settings(ettu_max_concurrent_requests=2),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(*(client.fetch_matches(i) for i in range(1, 7)))

    assert peak_in_flight <= 2
    assert all(cookie is None for cookie in seen_cookies)

    with pytest.raises(ValueError, match="max_concurrent_requests"):
        EttuClient(settings=_settings(), max_concurrent_requests=0)

    with pytest.raises(ValueError, match="max_concurrent_requests"):
        EttuClient(settings=_settings(ettu_max_concurrent_requests=0))
