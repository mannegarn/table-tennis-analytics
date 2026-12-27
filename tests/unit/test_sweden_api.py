"""Unit tests for Swedish table tennis routes, classifiers, and async HTTP client."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.sweden_api import (
    SwedenClient,
    classify_sbtf_sm_category,
    classify_sbtf_sm_event,
    parse_ttstat_pingisligan_season,
)
from tt_stats.core.clients.sweden_routes import (
    DEFAULT_SWEDEN_USER_AGENT,
    SBTF_API_BASE_URL,
    SBTF_TENANT,
    TTSTAT_BASE_URL,
    get_sbtf_event_categories_route,
    get_sbtf_event_participants_route,
    get_sbtf_events_route,
    get_sbtf_matches_route,
    get_ttstat_medalists_route,
    get_ttstat_player_route,
    get_ttstat_season_matches_route,
    get_ttstat_season_standings_route,
    get_ttstat_team_match_route,
    get_ttstat_team_seasons_route,
    validate_sweden_positive_id,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES,
    ENDPOINT_SWEDEN_SBTF_EVENT_PARTICIPANTS,
    ENDPOINT_SWEDEN_TTSTAT_MATCH,
    ENDPOINT_SWEDEN_TTSTAT_PLAYER,
    ENDPOINT_SWEDEN_TTSTAT_SEASON,
)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "sweden_min_request_interval_seconds": 0.0,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


def test_sweden_settings_and_endpoint_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "SWEDEN_MAX_CONCURRENT_REQUESTS",
        "SWEDEN_MIN_REQUEST_INTERVAL_SECONDS",
        "SWEDEN_START_SEASON",
        "SWEDEN_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    settings = Settings(_env_file=None)
    assert settings.sweden_max_concurrent_requests == 1
    assert settings.sweden_min_request_interval_seconds == pytest.approx(0.2)
    assert settings.sweden_start_season == 2021
    assert settings.sweden_user_agent == DEFAULT_SWEDEN_USER_AGENT
    assert ENDPOINT_SWEDEN_TTSTAT_SEASON == "sweden_ttstat_season"
    assert ENDPOINT_SWEDEN_TTSTAT_MATCH == "sweden_ttstat_match"
    assert ENDPOINT_SWEDEN_TTSTAT_PLAYER == "sweden_ttstat_player"
    assert ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES == "sweden_sbtf_category_matches"
    assert ENDPOINT_SWEDEN_SBTF_EVENT_PARTICIPANTS == "sweden_sbtf_event_participants"


def test_validate_sweden_positive_id() -> None:
    assert validate_sweden_positive_id(187, name="season_id") == 187
    assert validate_sweden_positive_id("34887", name="tie_id") == 34887
    for bad in (0, -5, True, False, "", "0", "01", " 5 ", "abc", 1.5, None):
        with pytest.raises(ValueError, match="Invalid"):
            validate_sweden_positive_id(bad, name="id")  # type: ignore[arg-type]


def test_sweden_route_builders() -> None:
    r_team = get_ttstat_team_seasons_route(8)
    assert r_team["url"] == f"{TTSTAT_BASE_URL}/teams/8/seasons"
    assert r_team["headers"]["connection"] == "close"

    assert get_ttstat_medalists_route()["url"] == f"{TTSTAT_BASE_URL}/seasons/medalists"
    assert (
        get_ttstat_season_matches_route(773)["url"]
        == f"{TTSTAT_BASE_URL}/seasons/773/team-matches"
    )
    assert (
        get_ttstat_season_standings_route(773)["url"]
        == f"{TTSTAT_BASE_URL}/seasons/773/standings"
    )
    assert (
        get_ttstat_team_match_route(34887)["url"]
        == f"{TTSTAT_BASE_URL}/team-matches/34887"
    )
    assert get_ttstat_player_route(24790)["url"] == f"{TTSTAT_BASE_URL}/players/24790"

    r_evs = get_sbtf_events_route(page=1, limit=200)
    assert r_evs["url"] == f"{SBTF_API_BASE_URL}/ott/v1/get_events"
    assert r_evs["headers"]["tenant"] == SBTF_TENANT
    assert r_evs["params"] == {"page": "1", "limit": "200"}

    r_cats = get_sbtf_event_categories_route(181)
    assert r_cats["params"]["event_id"] == "181"
    assert get_sbtf_matches_route(1475)["params"]["event_category_id"] == "1475"
    assert (
        get_sbtf_event_participants_route(181, page=2, limit=500)["params"]["page"]
        == "2"
    )

    with pytest.raises(ValueError, match="Invalid user_agent"):
        get_ttstat_medalists_route(user_agent="bad\r\nheader")


@pytest.mark.parametrize(
    ("season", "event", "part", "expected"),
    [
        (
            "2021/2022",
            "Pingisligan herrar",
            "Grundserien",
            ("2021-2022", 2021, "M", "regular"),
        ),
        (
            "2025/2026",
            "Pingisligan by STIGA herrar",
            "Slutspel",
            ("2025-2026", 2025, "M", "playoffs"),
        ),
        (
            "2025/2026",
            "Pingisligan by STIGA damer",
            "Mästerskapsserien",
            ("2025-2026", 2025, "F", "championship_group"),
        ),
        (
            "2025/2026",
            "Pingisligan by STIGA damer",
            "Allsvenskan",
            ("2025-2026", 2025, "F", "relegation_group"),
        ),
        ("2026/2027", "Pingisligan damer", "all", ("2026-2027", 2026, "F", "regular")),
        ("2026/2027", "Pingisligan herrar", "", ("2026-2027", 2026, "M", "regular")),
        ("2020/2021", "Pingisligan herrar", "Grundserien", None),
        ("2025/2026", "Superettan herrar", "Grundserien", None),
        ("2025/2026", "Div 1 Herrar Södra", "all", None),
        ("2025/2026", "Pingisligan herrar", "Allsvenskan", None),
        ("2025/2027", "Pingisligan herrar", "Grundserien", None),
    ],
)
def test_parse_ttstat_pingisligan_season(
    season: str,
    event: str,
    part: str,
    expected: tuple[str, int, str, str] | None,
) -> None:
    assert parse_ttstat_pingisligan_season(season, event, part) == expected


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (
            {"id": 181, "name": "Bordtennis-SM 2026", "is_deleted": False},
            (2026, "Bordtennis-SM 2026"),
        ),
        (
            {"id": 150, "name": "Bordtennis-SM 2025", "is_deleted": None},
            (2025, "Bordtennis-SM 2025"),
        ),
        ({"id": 181, "name": "Bordtennis\u2013SM 2026"}, (2026, "Bordtennis-SM 2026")),
        ({"id": 189, "name": "Para-SM 2026"}, None),
        ({"id": 187, "name": "Ungdoms-SM & Para-JSM 2026"}, None),
        ({"id": 190, "name": "Veteran-SM 2026"}, None),
        ({"id": 182, "name": "Lag-SM 2026"}, None),
        ({"id": 487, "name": "Mixed Lag-SM 2027"}, None),
        ({"id": 174, "name": "Mini-SM 2026"}, None),
        ({"id": 188, "name": "Parkinson-SM & Alzheimers-SM 2026"}, None),
        ({"id": 999, "name": "Bordtennis-SM 2026", "is_deleted": True}, None),
        ({"id": 999, "name": "Bordtennis-SM 2026", "is_deleted": 1}, None),
        ({"id": 999, "name": "Bordtennis-SM 2020"}, None),
    ],
)
def test_classify_sbtf_sm_event(
    event: dict[str, Any],
    expected: tuple[int, str] | None,
) -> None:
    assert classify_sbtf_sm_event(event) == expected


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        (
            {
                "id": 1475,
                "category_display_label": "Herrar Singel",
                "abbr": "HS",
                "gender_id": 3,
                "participant_type_id": 1,
                "is_active": True,
            },
            ("men", "Herrar Singel", "HS"),
        ),
        (
            {
                "id": 1474,
                "category_display_label": "Damer Singel",
                "abbr": "DS",
                "gender_id": 2,
                "participant_type_id": 1,
                "is_active": True,
            },
            ("women", "Damer Singel", "DS"),
        ),
        (
            {
                "id": 1480,
                "category_display_label": "H20 Singel",
                "abbr": "H20",
                "gender_id": 3,
                "participant_type_id": 1,
            },
            None,
        ),
        (
            {
                "id": 1479,
                "category_display_label": "D20 Singel",
                "abbr": "D20",
                "gender_id": 2,
                "participant_type_id": 1,
            },
            None,
        ),
        (
            {
                "id": 1477,
                "category_display_label": "Herrar dubbel",
                "abbr": "HD",
                "gender_id": 3,
                "participant_type_id": 3,
            },
            None,
        ),
        (
            {
                "id": 1478,
                "category_display_label": "Mixed dubbel",
                "abbr": "MX",
                "gender_id": 3,
                "participant_type_id": 4,
            },
            None,
        ),
        (
            {
                "id": 1475,
                "category_display_label": "Herrar Singel",
                "abbr": "HS",
                "gender_id": 3,
                "participant_type_id": 1,
                "is_active": False,
            },
            None,
        ),
    ],
)
def test_classify_sbtf_sm_category(
    category: dict[str, Any],
    expected: tuple[str, str, str] | None,
) -> None:
    assert classify_sbtf_sm_category(category) == expected


@pytest.mark.asyncio
async def test_sweden_client_blocks_disallowed_redirects() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/seasons/medalists":
            return httpx.Response(
                302, headers={"Location": "https://www.ttstat.se/admin"}
            )
        return httpx.Response(200, text="ok")

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError, match="Blocked robots-disallowed"):
            await client.fetch_ttstat_medalists()


@pytest.mark.asyncio
async def test_sweden_client_sbtf_pagination_and_validation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["tenant"] == SBTF_TENANT
        if request.url.path.endswith("/get_events"):
            page = int(request.url.params["page"])
            if page == 1:
                return httpx.Response(
                    200, json={"code": 200, "data": [{"id": 150}, {"id": 181}]}
                )
            return httpx.Response(200, json={"code": 200, "data": []})
        if request.url.path.endswith("/get_event_participants"):
            page = int(request.url.params["page"])
            if page == 1:
                return httpx.Response(
                    200,
                    json={
                        "code": 200,
                        "data": {"count": 2, "participants": [{"id": 1}]},
                    },
                )
            return httpx.Response(
                200,
                json={"code": 200, "data": {"count": 2, "participants": [{"id": 2}]}},
            )
        if request.url.path.endswith("/matches"):
            return httpx.Response(200, json={"code": 200, "data": [{"id": 50115}]})
        return httpx.Response(404)

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        events = await client.fetch_all_sbtf_events(limit=2, max_pages=3)
        assert [e["id"] for e in events] == [150, 181]

        parts = await client.fetch_all_sbtf_event_participants(
            181, limit=1, max_pages=3
        )
        assert parts.data == {"count": 2, "participants": [{"id": 1}, {"id": 2}]}
        assert json.loads(parts.content.decode("utf-8")) == parts.data

        matches = await client.fetch_sbtf_category_matches(1475)
        assert matches.data == [{"id": 50115}]


@pytest.mark.asyncio
async def test_sweden_client_sbtf_rejects_bad_envelope_and_truncation() -> None:
    def bad_code(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 400, "data": None})

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(bad_code),
    ) as client:
        with pytest.raises(ApiPayloadError, match="envelope code"):
            await client.fetch_sbtf_event_categories(181)

    def truncated_parts(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 200, "data": {"count": 5, "participants": [{"id": 1}]}},
        )

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(truncated_parts),
    ) as client:
        with pytest.raises(ApiPayloadError, match="exceeded max_pages"):
            await client.fetch_all_sbtf_event_participants(181, limit=1, max_pages=1)


@pytest.mark.asyncio
async def test_sweden_client_sbtf_events_respects_total_and_rejects_stalls() -> None:
    calls = 0

    def full_page_with_total(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"code": 200, "total": 2, "data": [{"id": 150}, {"id": 181}]},
        )

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(full_page_with_total),
    ) as client:
        events = await client.fetch_all_sbtf_events(limit=2, max_pages=3)
    assert [e["id"] for e in events] == [150, 181]
    assert calls == 1

    def stalled_with_total(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 200, "total": 3, "data": [{"id": 150}, {"id": 181}]},
        )

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(stalled_with_total),
    ) as client:
        with pytest.raises(ApiPayloadError, match="2/3 events after page 2"):
            await client.fetch_all_sbtf_events(limit=2, max_pages=3)

    def bad_total(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "total": "2", "data": []})

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(bad_total),
    ) as client:
        with pytest.raises(ApiPayloadError, match="Invalid total"):
            await client.fetch_all_sbtf_events(limit=2, max_pages=3)

    def empty_when_total_nonzero(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "total": 2, "data": []})

    async with SwedenClient(
        settings=_settings(),
        transport=httpx.MockTransport(empty_when_total_nonzero),
    ) as client:
        with pytest.raises(ApiPayloadError, match="0/2 events after page 1"):
            await client.fetch_all_sbtf_events(limit=2, max_pages=3)
