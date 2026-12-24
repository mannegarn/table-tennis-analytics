"""Unit tests for the MLTT async HTTP client, routes, and season parser."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.mltt_api import (
    MLTT_RUBBER_SLOTS,
    MlttClient,
    parse_mltt_season_number,
)
from tt_stats.core.clients.mltt_routes import (
    DEFAULT_MLTT_USER_AGENT,
    MAX_MLTT_PAGE_LIMIT,
    MLTT_RESULTS_URL,
    MLTT_SCHEDULES_URL,
    MLTT_SEASONS_URL,
    MLTT_WEB_BASE_URL,
    get_mltt_results_route,
    get_mltt_schedule_matches_route,
    get_mltt_schedules_route,
    get_mltt_seasons_route,
    validate_mltt_uuid,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_MLTT_MATCH_RESULT,
    ENDPOINT_MLTT_SCHEDULE_MATCHES,
)

SEASON_2_ID = "f3a48cd5-61a1-4c22-9b6e-caa6e9ee8824"
SEASON_3_ID = "0e4e3575-5ac3-4afc-ba87-3930103569f0"
SCHEDULE_ID = "c54b8ec5-aac1-4d61-a7ec-a66dbc0a9572"
SCHEDULE_ID_2 = "af4d7ed6-6360-4a9f-bc0f-7dea0dc15d8a"
SCHEDULE_ID_3 = "8e3e3c6c-2903-467b-83ad-49094ee87862"
MATCH_ID = "50945b42-c6e3-48fb-8904-6f2c37c8bf05"
TEAM_1_ID = "cd2c2f52-aeec-4b44-8402-960f13d70929"
TEAM_2_ID = "5c7cb5f2-3b17-488c-b1b3-d42df7fd4b8d"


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


def _sample_side(
    team_id: str,
    team_name: str,
    *,
    team_score: int = 13,
    played: bool = True,
) -> dict[str, Any]:
    player_a = (
        {
            "id": "a1018eea-628e-41ff-910a-c67c72306804",
            "spindexId": "M1061",
            "name": "Hampus Nordberg",
            "gender": "Male",
            "residence": "Sweden",
            "citizenship": "Sweden",
            "usEligible": False,
            "playingHand": "Right",
            "mlttRating": 2707,
        }
        if played
        else None
    )
    player_b = (
        {
            "id": "7f405420-cd93-49a3-b4d2-a3f8c953473a",
            "spindexId": "M1058",
            "name": "Nikhil Kumar",
            "gender": "Male",
            "residence": "United States",
            "citizenship": "United States",
            "usEligible": True,
            "playingHand": "Left",
            "mlttRating": 2764,
        }
        if played
        else None
    )
    return {
        "team_info": {
            "id": team_id,
            "name": team_name,
            "region": "West",
            "players": [player_a] if player_a is not None else [],
        },
        "team_score": team_score if played else 0,
        "singles_1": {
            "round_score": 2 if played else 0,
            "player": player_a,
            "gm_1": 11 if played else 0,
            "gm_2": 7 if played else 0,
            "gm_3": 11 if played else 0,
        },
        "singles_2": {
            "round_score": 2 if played else 0,
            "player": player_a,
            "gm_1": 11 if played else 0,
            "gm_2": 10 if played else 0,
            "gm_3": 11 if played else 0,
        },
        "singles_3": {
            "round_score": 1 if played else 0,
            "player": player_a,
            "gm_1": 8 if played else 0,
            "gm_2": 11 if played else 0,
            "gm_3": 9 if played else 0,
        },
        "singles_4": {
            "round_score": 2 if played else 0,
            "player": player_a,
            "gm_1": 11 if played else 0,
            "gm_2": 11 if played else 0,
            "gm_3": 6 if played else 0,
        },
        "doubles_1": {
            "round_score": 0,
            "playerA": player_a,
            "playerB": player_b,
            "gm_1": 9 if played else 0,
            "gm_2": 10 if played else 0,
            "gm_3": 8 if played else 0,
        },
        "golden_game": {
            "round_score": 6 if played else 0,
            "score": 21 if played else 0,
            "players": [player_a] if player_a is not None else [],
            "playerScores": {"a1018eea-628e-41ff-910a-c67c72306804": "4"}
            if played
            else {},
        },
        "free_agents": [],
    }


def _sample_result_payload(
    *,
    team1_id: str = TEAM_1_ID,
    team2_id: str = TEAM_2_ID,
    played: bool = True,
) -> dict[str, Any]:
    return {
        "teamA": _sample_side(
            team1_id,
            "Carolina Gold Rush",
            team_score=8 if played else 0,
            played=played,
        ),
        "teamB": _sample_side(
            team2_id,
            "Portland Paddlers",
            team_score=13 if played else 0,
            played=played,
        ),
    }


# --- config & endpoint constants --------------------------------------------


def test_mltt_settings_and_endpoint_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "MLTT_MAX_CONCURRENT_REQUESTS",
        "MLTT_START_SEASON",
        "MLTT_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = _settings()
    assert settings.mltt_max_concurrent_requests == 3
    assert settings.mltt_start_season == 2
    assert settings.mltt_user_agent == DEFAULT_MLTT_USER_AGENT
    assert ENDPOINT_MLTT_SCHEDULE_MATCHES == "mltt_schedule_matches"
    assert ENDPOINT_MLTT_MATCH_RESULT == "mltt_match_result"


def test_mltt_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("MLTT_MAX_CONCURRENT_REQUESTS", "4")
    monkeypatch.setenv("MLTT_START_SEASON", "1")
    monkeypatch.setenv("MLTT_USER_AGENT", "custom-mltt-ua")

    settings = Settings(_env_file=None)
    assert settings.mltt_max_concurrent_requests == 4
    assert settings.mltt_start_season == 1
    assert settings.mltt_user_agent == "custom-mltt-ua"


# --- parse_mltt_season_number -----------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Season 1", 1),
        ("Season 2", 2),
        ("Season 3", 3),
        ("Season 4", 4),
        ("  season   12  ", 12),
        ("SEASON 5", 5),
    ],
)
def test_parse_mltt_season_number_accepts_valid_names(
    name: str,
    expected: int,
) -> None:
    assert parse_mltt_season_number(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        None,
        "",
        "   ",
        "Season 0",
        "Season 01",
        "Season -1",
        "Season 2.5",
        "Season 2 Test",
        "Season 3 Preseason",
        "Season 4 Combine",
        "Season 4 Exhibition",
        "Preseason 2",
        "Season \uff12",  # fullwidth digit '2'
        "Season " + "9" * 5000,
        2,
    ],
)
def test_parse_mltt_season_number_rejects_out_of_scope_names(name: Any) -> None:
    assert parse_mltt_season_number(name) is None


# --- routes & UUID validation -----------------------------------------------


def test_validate_mltt_uuid_normalizes_uppercase() -> None:
    assert validate_mltt_uuid(SEASON_2_ID.upper(), name="season_id") == SEASON_2_ID


@pytest.mark.parametrize(
    "bad_uuid",
    [
        "",
        "   ",
        f" {SEASON_2_ID}",
        f"{SEASON_2_ID} ",
        f"{SEASON_2_ID}\n",
        "not-a-uuid",
        "../../etc/passwd",
        "f3a48cd5-61a1-4c22-9b6e-caa6e9ee882g",
        "f3a48cd561a14c229b6ecaa6e9ee8824",
        123,
        True,
        None,
    ],
)
def test_validate_mltt_uuid_rejects_bad_values(bad_uuid: Any) -> None:
    with pytest.raises(ValueError, match="season_id"):
        validate_mltt_uuid(bad_uuid, name="season_id")


def test_mltt_routes_build_canonical_urls_params_and_headers() -> None:
    seasons = get_mltt_seasons_route()
    assert seasons["method"] == "GET"
    assert seasons["url"] == MLTT_SEASONS_URL
    assert seasons["headers"]["origin"] == MLTT_WEB_BASE_URL
    assert seasons["headers"]["referer"] == f"{MLTT_WEB_BASE_URL}/results"
    assert seasons["headers"]["user-agent"] == DEFAULT_MLTT_USER_AGENT

    schedules_all = get_mltt_schedules_route(page=2, limit=25)
    assert schedules_all["url"] == MLTT_SCHEDULES_URL
    assert schedules_all["params"] == {"page": "2", "limit": "25"}

    schedules_one = get_mltt_schedules_route(SEASON_3_ID.upper(), page=1, limit=100)
    assert schedules_one["params"] == {
        "page": "1",
        "limit": "100",
        "seasonId": SEASON_3_ID,
    }

    matches = get_mltt_schedule_matches_route(SCHEDULE_ID.upper())
    assert matches["url"] == f"{MLTT_SCHEDULES_URL}/{SCHEDULE_ID}/matches"

    results = get_mltt_results_route(
        MATCH_ID.upper(),
        TEAM_1_ID.upper(),
        TEAM_2_ID.upper(),
    )
    assert results["url"] == MLTT_RESULTS_URL
    assert results["params"] == {
        "matchId": MATCH_ID,
        "team1Id": TEAM_1_ID,
        "team2Id": TEAM_2_ID,
    }


@pytest.mark.parametrize("bad_page", [0, -1, True, False, 1.5, "1"])
def test_schedules_route_rejects_bad_page(bad_page: Any) -> None:
    with pytest.raises(ValueError, match="page"):
        get_mltt_schedules_route(page=bad_page)


@pytest.mark.parametrize(
    "bad_limit",
    [0, -1, MAX_MLTT_PAGE_LIMIT + 1, True, False, 10.5, "10"],
)
def test_schedules_route_rejects_bad_limit(bad_limit: Any) -> None:
    with pytest.raises(ValueError, match="limit"):
        get_mltt_schedules_route(limit=bad_limit)


def test_results_route_rejects_identical_team_ids() -> None:
    with pytest.raises(ValueError, match="distinct"):
        get_mltt_results_route(MATCH_ID, TEAM_1_ID, TEAM_1_ID.upper())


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
def test_mltt_routes_and_client_reject_bad_user_agent(
    bad_ua: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("USER_AGENT", raising=False)
    monkeypatch.delenv("MLTT_USER_AGENT", raising=False)

    with pytest.raises(ValueError, match="user_agent"):
        get_mltt_seasons_route(user_agent=bad_ua)

    if isinstance(bad_ua, str):
        with pytest.raises(ValueError, match="user_agent"):
            MlttClient(settings=_settings(mltt_user_agent=bad_ua, user_agent=None))
        if bad_ua:
            with pytest.raises(ValueError, match="user_agent"):
                MlttClient(settings=_settings(user_agent=bad_ua))


@pytest.mark.parametrize("bad_limit", [0, -2, True, False, 1.5, "3"])
def test_mltt_client_rejects_bad_concurrency_before_init(bad_limit: Any) -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        MlttClient(settings=_settings(), max_concurrent_requests=bad_limit)


def test_mltt_client_rejects_bad_settings_concurrency() -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        MlttClient(settings=_settings(mltt_max_concurrent_requests=0))


# --- user-agent precedence, cookies, wire bytes -----------------------------


async def test_mltt_client_user_agent_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("USER_AGENT", "MLTT_USER_AGENT"):
        monkeypatch.delenv(var, raising=False)

    observed: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        observed.append(request.headers["user-agent"])
        return httpx.Response(200, json=[])

    cases = [
        _settings(),
        _settings(mltt_user_agent="mltt-only/1.0"),
        _settings(mltt_user_agent="mltt-only/1.0", user_agent="global-override/2.0"),
    ]
    for cfg in cases:
        async with MlttClient(
            settings=cfg,
            transport=httpx.MockTransport(handler),
        ) as client:
            await client.fetch_seasons()

    assert observed == [
        DEFAULT_MLTT_USER_AGENT,
        "mltt-only/1.0",
        "global-override/2.0",
    ]


async def test_mltt_client_rejects_cookies_across_requests() -> None:
    seen_cookies: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cookies.append(request.headers.get("cookie"))
        return httpx.Response(
            200,
            headers={"set-cookie": "session=secret; Path=/"},
            json=[],
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.persist_cookies is False
        await client.fetch_seasons()
        await client.fetch_seasons()

    assert seen_cookies == [None, None]


# --- fetch_seasons ----------------------------------------------------------


async def test_fetch_seasons_preserves_wire_bytes_and_parses_real_shape() -> None:
    raw_bytes = json.dumps(
        [
            {
                "id": SEASON_2_ID,
                "seasonName": "Season 2",
                "startDate": "2024-09-13",
                "endDate": "2025-04-27",
                "events": [],
            }
        ],
        indent=2,
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == MLTT_SEASONS_URL
        return httpx.Response(
            200,
            content=raw_bytes,
            headers={"content-type": "application/json"},
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_seasons()

    assert response.status_code == 200
    assert response.content == raw_bytes
    assert len(response.data) == 1
    assert response.data[0]["id"] == SEASON_2_ID


@pytest.mark.parametrize("bad_body", [{"data": []}, ["not-a-dict"], "oops", 42])
async def test_fetch_seasons_rejects_non_dict_list(bad_body: Any) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_body))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_seasons()


# --- fetch_schedules & fetch_all_schedules ----------------------------------


async def test_fetch_all_schedules_handles_empty_season_1() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.params["seasonId"] == SEASON_2_ID
        return httpx.Response(
            200,
            json={
                "data": [],
                "pagination": {
                    "page": 1,
                    "limit": 100,
                    "total": "0",
                    "totalPages": 0,
                    "hasNextPage": False,
                    "hasPreviousPage": False,
                },
            },
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        schedules = await client.fetch_all_schedules(SEASON_2_ID)

    assert schedules == []
    assert calls == 1


async def test_fetch_all_schedules_paginates_string_total_and_dedupes_case() -> None:
    pages = {
        "1": {
            "data": [
                {"id": SCHEDULE_ID, "venue": "Venue 1", "seasonId": SEASON_3_ID},
                {"id": SCHEDULE_ID_2, "venue": "Venue 2", "seasonId": SEASON_3_ID},
            ],
            "pagination": {
                "page": 1,
                "limit": 2,
                "total": "3",
                "totalPages": 2,
                "hasNextPage": True,
                "hasPreviousPage": False,
            },
        },
        "2": {
            "data": [
                # Real hex UUID in uppercase must deduplicate against lowercase page 1.
                {
                    "id": SCHEDULE_ID_2.upper(),
                    "venue": "Venue 2",
                    "seasonId": SEASON_3_ID.upper(),
                },
                {"id": SCHEDULE_ID_3, "venue": "Venue 3"},
            ],
            "pagination": {
                "page": 2,
                "limit": 2,
                "total": "3",
                "totalPages": 2,
                "hasNextPage": False,
                "hasPreviousPage": True,
            },
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        assert request.url.params["limit"] == "2"
        return httpx.Response(200, json=pages[page])

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        schedules = await client.fetch_all_schedules(SEASON_3_ID, limit=2)

    assert [s["venue"] for s in schedules] == ["Venue 1", "Venue 2", "Venue 3"]


async def test_fetch_all_schedules_handles_int_total_and_total_growth() -> None:
    pages = {
        "1": {
            "data": [{"id": 101}, {"id": 102}],
            "pagination": {"page": 1, "total": 2, "totalPages": 2, "hasNextPage": True},
        },
        "2": {
            "data": [{"id": 102}, {"id": 103}],
            "pagination": {
                "page": 2,
                "total": 3,
                "totalPages": 2,
                "hasNextPage": False,
            },
        },
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json=pages[req.url.params["page"]])
    )
    async with MlttClient(settings=_settings(), transport=transport) as client:
        schedules = await client.fetch_all_schedules(limit=2)

    assert [s["id"] for s in schedules] == [101, 102, 103]


async def test_fetch_all_schedules_respects_total_pages_without_total() -> None:
    # Server caps page size at 1 even though client requested limit=10:
    # totalPages=2 must keep fetching page 2 instead of truncating on short page.
    pages = {
        "1": {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"page": 1, "totalPages": "2"},
        },
        "2": {
            "data": [{"id": SCHEDULE_ID_2}],
            "pagination": {"page": 2, "totalPages": "2"},
        },
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json=pages[req.url.params["page"]])
    )
    async with MlttClient(settings=_settings(), transport=transport) as client:
        schedules = await client.fetch_all_schedules(limit=10)

    assert [s["id"] for s in schedules] == [SCHEDULE_ID, SCHEDULE_ID_2]


async def test_fetch_all_schedules_stops_at_max_pages_1_when_total_pages_is_1() -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "data": [{"id": SCHEDULE_ID}, {"id": SCHEDULE_ID_2}],
                "pagination": {"page": 1, "totalPages": 1},
            },
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        schedules = await client.fetch_all_schedules(limit=2, max_pages=1)

    assert len(schedules) == 2
    assert calls == 1


async def test_fetch_all_schedules_falls_back_to_has_next_page_and_json_dedupe() -> (
    None
):
    pages = {
        "1": {
            "data": [{"venue": "Alpha", "id": True}, {"venue": "Beta"}],
            "pagination": {"page": 1, "hasNextPage": True},
        },
        "2": {
            "data": [{"venue": "Beta"}, {"venue": "Gamma"}],
            "pagination": {"page": 2, "hasNextPage": False},
        },
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json=pages[req.url.params["page"]])
    )
    async with MlttClient(settings=_settings(), transport=transport) as client:
        schedules = await client.fetch_all_schedules(limit=2)

    assert [s["venue"] for s in schedules] == ["Alpha", "Beta", "Gamma"]


async def test_fetch_all_schedules_falls_back_to_short_page_without_metadata() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={
                "data": [{"venue": "No ID Venue"}],
                "pagination": {},
            },
        )
    )
    async with MlttClient(settings=_settings(), transport=transport) as client:
        schedules = await client.fetch_all_schedules(limit=10)

    assert schedules == [{"venue": "No ID Venue"}]


@pytest.mark.parametrize("bad_max_pages", [0, -1, True, False, 2.5, "5"])
async def test_fetch_all_schedules_rejects_bad_max_pages(bad_max_pages: Any) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(500))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ValueError, match="max_pages"):
            await client.fetch_all_schedules(max_pages=bad_max_pages)


async def test_fetch_all_schedules_fails_loudly_when_max_pages_exhausted() -> None:
    ids = [SCHEDULE_ID, SCHEDULE_ID_2]

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        # Total grows from 5 to 6 on page 2; error should report latest total (6).
        total = "5" if page == 1 else "6"
        return httpx.Response(
            200,
            json={
                "data": [{"id": ids[page - 1]}],
                "pagination": {
                    "page": page,
                    "limit": 1,
                    "total": total,
                    "totalPages": 6,
                    "hasNextPage": True,
                },
            },
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError, match=r"max_pages=2.*expected 6") as exc:
            await client.fetch_all_schedules(limit=1, max_pages=2)
    assert exc.value.status_code == 200


@pytest.mark.parametrize(
    "payload",
    [
        # Empty page 1 while total > 0
        {
            "data": [],
            "pagination": {"total": "4", "totalPages": 1, "hasNextPage": False},
        },
        # Contradictory total=0 with returned items
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"total": "0", "totalPages": 0, "hasNextPage": False},
        },
        # Contradictory total=0 with hasNextPage=True
        {
            "data": [],
            "pagination": {"total": "0", "totalPages": 0, "hasNextPage": True},
        },
        # Contradictory totalPages=0 with total > 0 and returned items
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"total": "1", "totalPages": 0, "hasNextPage": False},
        },
        # Contradictory totalPages=0 alone with returned items
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"totalPages": 0},
        },
        # Contradictory totalPages=2 with hasNextPage=False on page 1
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"totalPages": 2, "hasNextPage": False},
        },
        # Contradictory totalPages=1 with hasNextPage=True on page 1
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"totalPages": 1, "hasNextPage": True},
        },
        # hasNextPage=False before reaching total (no totalPages)
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"total": "5", "hasNextPage": False},
        },
        # Exhausted totalPages before reaching total
        {
            "data": [{"id": SCHEDULE_ID}],
            "pagination": {"total": "5", "totalPages": 1, "hasNextPage": False},
        },
        # Stalled empty page while hasNextPage=True (no total)
        {"data": [], "pagination": {"hasNextPage": True}},
        # Stalled empty page while totalPages=2 (no total/hasNextPage)
        {"data": [], "pagination": {"totalPages": 2}},
        # Wrong pagination.page echoed back
        {"data": [], "pagination": {"page": 2, "total": "0", "totalPages": 0}},
        {"data": [], "pagination": {"page": 0}},
        {"data": [], "pagination": {"page": True}},
        # Invalid pagination field types / huge digit string
        {"data": [], "pagination": {"total": "-1"}},
        {"data": [], "pagination": {"total": "NaN"}},
        {"data": [], "pagination": {"total": "9" * 5000}},
        {"data": [], "pagination": {"total": True}},
        {"data": [], "pagination": {"totalPages": -1}},
        {"data": [], "pagination": {"totalPages": "bad"}},
        {"data": [], "pagination": {"hasNextPage": "true"}},
        # Missing pagination object / non-dict root
        {"data": []},
        [],
    ],
)
async def test_fetch_all_schedules_rejects_malformed_or_contradictory_pagination(
    payload: Any,
) -> None:
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=payload)

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_all_schedules(limit=2)
    assert calls == 1


@pytest.mark.parametrize(
    "bad_season_field",
    [SEASON_2_ID, True, 123],
)
async def test_fetch_schedules_rejects_mismatched_season_id(
    bad_season_field: Any,
) -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={
                "data": [{"id": SCHEDULE_ID, "seasonId": bad_season_field}],
                "pagination": {"page": 1, "total": "1", "totalPages": 1},
            },
        )
    )
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError, match="seasonId"):
            await client.fetch_schedules(SEASON_3_ID)


@pytest.mark.parametrize(
    "pagination",
    [
        {"total": "3", "totalPages": 3, "hasNextPage": True},
        {"hasNextPage": True},
    ],
)
async def test_fetch_all_schedules_fails_on_duplicate_stalled_page(
    pagination: dict[str, Any],
) -> None:
    duplicate_item = {"id": SCHEDULE_ID}

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(
            200,
            json={
                "data": [duplicate_item],
                "pagination": {"page": page, **pagination},
            },
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError, match="stalled"):
            await client.fetch_all_schedules(limit=1)


# --- fetch_schedule_matches -------------------------------------------------


async def test_fetch_schedule_matches_validates_schedule_id_alignment() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json=[
                {"id": MATCH_ID, "scheduleId": SCHEDULE_ID.upper()},
                {"id": "00000000-0000-4000-8000-000000000099", "scheduleId": None},
            ],
        )
    )
    async with MlttClient(settings=_settings(), transport=transport) as client:
        response = await client.fetch_schedule_matches(SCHEDULE_ID)

    assert len(response.data) == 2


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"data": []},
        ["not-a-dict"],
        [{"id": MATCH_ID, "scheduleId": SEASON_2_ID}],
        [{"id": MATCH_ID, "scheduleId": True}],
        [{"id": MATCH_ID, "scheduleId": 123}],
    ],
)
async def test_fetch_schedule_matches_rejects_bad_or_mismatched_payload(
    bad_payload: Any,
) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_payload))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_schedule_matches(SCHEDULE_ID)


# --- fetch_match_result -----------------------------------------------------


@pytest.mark.parametrize("played", [True, False])
async def test_fetch_match_result_accepts_played_and_upcoming_ties(
    played: bool,
) -> None:
    payload = _sample_result_payload(
        team1_id=TEAM_1_ID.upper(),
        team2_id=TEAM_2_ID.upper(),
        played=played,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["matchId"] == MATCH_ID
        assert request.url.params["team1Id"] == TEAM_1_ID
        assert request.url.params["team2Id"] == TEAM_2_ID
        return httpx.Response(200, json=payload)

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.fetch_match_result(
            MATCH_ID.upper(),
            TEAM_1_ID.upper(),
            TEAM_2_ID.upper(),
        )

    assert response.data["teamA"]["team_info"]["id"].lower() == TEAM_1_ID
    assert response.data["teamB"]["team_info"]["id"].lower() == TEAM_2_ID


async def test_fetch_match_result_allows_nullable_and_string_optional_fields() -> None:
    payload = _sample_result_payload(played=False)
    payload["teamA"]["team_score"] = None
    payload["teamB"]["team_score"] = "0"
    payload["teamA"]["doubles_1"] = None
    payload["teamB"].pop("singles_4")
    payload["teamA"]["golden_game"] = None
    payload["teamB"].pop("free_agents")
    payload["teamA"]["free_agents"] = ["raw-id"]

    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        response = await client.fetch_match_result(MATCH_ID, TEAM_1_ID, TEAM_2_ID)

    assert response.status_code == 200


async def test_fetch_match_result_rejects_unknown_match_200_empty_shell() -> None:
    # Real upstream behavior observed 2026-12-24: unknown matchIds return HTTP 200
    # with an all-zero payload missing team_info on both sides.
    zero_slots = {
        slot: {"round_score": 0, "gm_1": 0, "gm_2": 0, "gm_3": 0}
        for slot in MLTT_RUBBER_SLOTS
    }
    empty_shell = {
        "teamA": {"team_score": 0, **zero_slots},
        "teamB": {"team_score": 0, **zero_slots},
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=empty_shell))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError, match="team_info"):
            await client.fetch_match_result(MATCH_ID, TEAM_1_ID, TEAM_2_ID)


async def test_fetch_match_result_rejects_swapped_and_team_b_mismatch() -> None:
    swapped = _sample_result_payload(team1_id=TEAM_2_ID, team2_id=TEAM_1_ID)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=swapped))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError, match=r"teamA\.team_info\.id"):
            await client.fetch_match_result(MATCH_ID, TEAM_1_ID, TEAM_2_ID)

    bad_b = _sample_result_payload(team1_id=TEAM_1_ID, team2_id=SEASON_2_ID)
    transport_b = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_b))
    async with MlttClient(settings=_settings(), transport=transport_b) as client:
        with pytest.raises(ApiPayloadError, match=r"teamB\.team_info\.id"):
            await client.fetch_match_result(MATCH_ID, TEAM_1_ID, TEAM_2_ID)


@pytest.mark.parametrize("bad_root", [[], "oops", 123, None])
async def test_fetch_match_result_rejects_non_dict_root(bad_root: Any) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_root))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_match_result(MATCH_ID, TEAM_1_ID, TEAM_2_ID)


@pytest.mark.parametrize(
    "mutator",
    [
        lambda p: p.pop("teamB"),
        lambda p: p.__setitem__("teamA", []),
        lambda p: p["teamA"].__setitem__("team_score", True),
        lambda p: p["teamA"].__setitem__("team_score", -1),
        lambda p: p["teamA"].__setitem__("team_score", "abc"),
        lambda p: p["teamA"].__setitem__("singles_3", "bad"),
        lambda p: p["teamB"].__setitem__("doubles_1", []),
        lambda p: p["teamA"].__setitem__("golden_game", "invalid"),
        lambda p: p["teamB"].__setitem__("free_agents", "invalid"),
    ],
)
async def test_fetch_match_result_rejects_malformed_fields(mutator: Any) -> None:
    payload = _sample_result_payload()
    mutator(payload)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_match_result(MATCH_ID, TEAM_1_ID, TEAM_2_ID)


# --- retries, redirects, and concurrency ------------------------------------


async def test_mltt_client_retries_503_and_429_and_does_not_retry_404_or_302() -> None:
    attempts = 0

    def flaky_handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, text="upstream busy")
        if attempts == 2:
            return httpx.Response(429, headers={"Retry-After": "0"}, text="rate limit")
        return httpx.Response(200, json=[])

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(flaky_handler),
    ) as client:
        resp = await client.fetch_seasons()
    assert resp.data == []
    assert attempts == 3

    for status in (404, 302):
        err_attempts = 0

        def error_handler(_: httpx.Request, code: int = status) -> httpx.Response:
            nonlocal err_attempts
            err_attempts += 1
            headers = {"location": "https://evil.example/"} if code == 302 else {}
            return httpx.Response(code, headers=headers, json={"error": "nope"})

        async with MlttClient(
            settings=_settings(),
            transport=httpx.MockTransport(error_handler),
        ) as client:
            with pytest.raises(ApiRequestError) as exc_info:
                await client.fetch_schedule_matches(SCHEDULE_ID)
        assert exc_info.value.status_code == status
        assert err_attempts == 1


async def test_mltt_client_enforces_concurrency_semaphore() -> None:
    in_flight = 0
    max_seen = 0
    reached_two = asyncio.Event()

    async def slow_handler(_: httpx.Request) -> httpx.Response:
        nonlocal in_flight, max_seen
        in_flight += 1
        max_seen = max(max_seen, in_flight)
        if in_flight == 2:
            reached_two.set()
        await asyncio.wait_for(reached_two.wait(), timeout=2.0)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, content=json.dumps([]).encode("utf-8"))

    async with MlttClient(
        settings=_settings(mltt_max_concurrent_requests=2),
        transport=httpx.MockTransport(slow_handler),
    ) as client:
        await asyncio.gather(*(client.fetch_seasons() for _ in range(6)))

    assert max_seen == 2
