"""Unit tests for TTBL schedule discovery and gameday schedule collection."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.collector import PayloadShapeError, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_GAMEDAY, RunRecord
from tt_stats.ttbl.discover import discover_gamedays, parse_gamedays, parse_seasons
from tt_stats.ttbl.land import GamedayKey, GamedayTarget
from tt_stats.ttbl.schedule import GAMEDAYS, check_payload
from tt_stats.ttbl.schedule import main as schedule_main


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


def _html(next_data: dict[str, Any]) -> bytes:
    encoded = json.dumps(next_data)
    return (
        '<html><script id="__NEXT_DATA__" type="application/json">'
        f"{encoded}</script></html>"
    ).encode()


# --- discover parsers & client flow -----------------------------------------


def test_parse_seasons_extracts_slugs_and_single_current_season() -> None:
    next_data = {
        "props": {
            "pageProps": {
                "seasons": [
                    {
                        "startYear": 2026,
                        "endYear": 2027,
                        "isCurrentSeason": True,
                        "bundesliga": {"status": "Preseason"},
                    },
                    {
                        "startYear": 2025,
                        "endYear": 2026,
                        "isCurrentSeason": False,
                        "bundesliga": {"status": "Preseason"},
                    },
                ]
            }
        }
    }
    slugs, current = parse_seasons(next_data)
    assert slugs == ["2026-2027", "2025-2026"]
    assert current == "2026-2027"


@pytest.mark.parametrize(
    "seasons",
    [
        [],
        [{"startYear": 2026, "endYear": 2027, "isCurrentSeason": False}],
        [
            {"startYear": 2026, "endYear": 2027, "isCurrentSeason": True},
            {"startYear": 2025, "endYear": 2026, "isCurrentSeason": True},
        ],
        [{"startYear": True, "endYear": 2027, "isCurrentSeason": True}],
    ],
)
def test_parse_seasons_rejects_invalid_or_ambiguous_seasons(
    seasons: list[dict[str, Any]],
) -> None:
    next_data = {"props": {"pageProps": {"seasons": seasons}}}
    with pytest.raises(ApiPayloadError):
        parse_seasons(next_data)


def test_parse_gamedays_handles_normal_and_playoffs_and_rejects_duplicates() -> None:
    next_data = {
        "props": {
            "pageProps": {
                "gamedays": [
                    {"index": 24, "name": "Finale", "type": "Finals"},
                    {"index": 1, "name": "1. Spieltag", "type": "Normal"},
                    {"index": 23, "name": "Halbfinale", "type": "SemiFinals"},
                ]
            }
        }
    }
    targets = parse_gamedays(next_data, season="2025-2026", is_current_season=False)
    assert targets == [
        GamedayTarget("2025-2026", 1, "1. Spieltag", "Normal", False, "bundesliga"),
        GamedayTarget("2025-2026", 23, "Halbfinale", "SemiFinals", False, "bundesliga"),
        GamedayTarget("2025-2026", 24, "Finale", "Finals", False, "bundesliga"),
    ]

    pokal_targets = parse_gamedays(
        {
            "props": {
                "pageProps": {
                    "gamedays": [
                        {"index": 4, "name": "Liebherr Pokal-Finale", "type": "Normal"},
                        {"index": 1, "name": "Achtelfinale", "type": "Normal"},
                    ]
                }
            }
        },
        season="2025-2026",
        is_current_season=False,
        competition="pokal",
    )
    assert pokal_targets == [
        GamedayTarget("2025-2026", 1, "Achtelfinale", "Normal", False, "pokal"),
        GamedayTarget(
            "2025-2026", 4, "Liebherr Pokal-Finale", "Normal", False, "pokal"
        ),
    ]

    dup_data = {
        "props": {
            "pageProps": {
                "gamedays": [
                    {"index": 1, "name": "A", "type": "Normal"},
                    {"index": 1, "name": "B", "type": "Normal"},
                ]
            }
        }
    }
    with pytest.raises(ApiPayloadError, match="Duplicate gameday index"):
        parse_gamedays(dup_data, season="2025-2026", is_current_season=False)


async def test_discover_gamedays_reuses_current_page_and_validates_seasons() -> None:
    seen_paths: list[str] = []
    seasons_list = [
        {"startYear": 2026, "endYear": 2027, "isCurrentSeason": True},
        {"startYear": 2025, "endYear": 2026, "isCurrentSeason": False},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if "/pokal/" in request.url.path:
            if "/2025-2026/" in request.url.path:
                gamedays = [{"index": 1, "name": "Achtelfinale", "type": "Normal"}]
            else:
                gamedays = [
                    {"index": 1, "name": "Achtelfinale", "type": "Normal"},
                    {"index": 4, "name": "Pokal-Finale", "type": "Normal"},
                ]
        elif "/2025-2026/" in request.url.path:
            gamedays = [{"index": 1, "name": "1. Spieltag", "type": "Normal"}]
        else:
            gamedays = [
                {"index": 1, "name": "1. Spieltag", "type": "Normal"},
                {"index": 23, "name": "Halbfinale", "type": "SemiFinals"},
            ]
        return httpx.Response(
            200,
            content=_html(
                {
                    "buildId": "b1",
                    "props": {
                        "pageProps": {
                            "seasons": seasons_list,
                            "gamedays": gamedays,
                        }
                    },
                }
            ),
        )

    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        targets, current_seasons = await discover_gamedays(client)
        assert current_seasons == {
            "bundesliga": "2026-2027",
            "pokal": "2026-2027",
        }
        assert len(targets) == 6
        assert [t for t in targets if t.competition == "pokal"] == [
            GamedayTarget("2026-2027", 1, "Achtelfinale", "Normal", True, "pokal"),
            GamedayTarget("2026-2027", 4, "Pokal-Finale", "Normal", True, "pokal"),
            GamedayTarget("2025-2026", 1, "Achtelfinale", "Normal", False, "pokal"),
        ]
        assert seen_paths == [
            "/en/bundesliga/gameschedule/current/current/all",
            "/en/pokal/gameschedule/current/current/all",
            "/en/bundesliga/gameschedule/2025-2026/current/all",
            "/en/pokal/gameschedule/2025-2026/current/all",
        ]

        pokal_only, pokal_current = await discover_gamedays(
            client, seasons=["2025-2026"], competitions=("pokal", "pokal")
        )
        assert pokal_current == {"pokal": "2026-2027"}
        assert pokal_only == [
            GamedayTarget("2025-2026", 1, "Achtelfinale", "Normal", False, "pokal")
        ]

        with pytest.raises(ValueError, match="Unknown TTBL season"):
            await discover_gamedays(client, seasons=["1999-2000"])
        with pytest.raises(ValueError, match="at least one competition"):
            await discover_gamedays(client, competitions=())
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            await discover_gamedays(client, competitions=("cup",))


# --- schedule check_payload & collect wiring --------------------------------


def test_check_payload_validates_matches_and_selected_gameday() -> None:
    key = GamedayKey("2025-2026", 1)

    ok = check_payload(
        key,
        {
            "pageProps": {
                "selectedGameday": {"index": 1},
                "matches": [
                    {"id": "m-1", "matchState": "Finished"},
                    {"id": "m-2", "matchState": "Inactive"},
                ],
            }
        },
    )
    assert (ok.received_count, ok.error) == (2, None)

    empty = check_payload(key, {"pageProps": {"matches": []}})
    assert (empty.received_count, empty.error) == (0, None)

    with pytest.raises(PayloadShapeError, match="pageProps"):
        check_payload(key, {"wrong": {}})

    with pytest.raises(PayloadShapeError, match="match rows"):
        check_payload(key, {"pageProps": {"matches": None}})

    bad_row = check_payload(
        key, {"pageProps": {"matches": [{"id": "", "matchState": "Finished"}]}}
    )
    assert bad_row.error is not None
    assert "missing non-empty 'id'" in bad_row.error

    wrong_gd = check_payload(
        key,
        {"pageProps": {"selectedGameday": {"index": 2}, "matches": []}},
    )
    assert wrong_gd.error is not None
    assert "selectedGameday.index" in wrong_gd.error

    pokal_ok = check_payload(
        GamedayKey("2025-2026", 4, competition="pokal"),
        {
            "pageProps": {
                "selectedGameday": {"index": 4, "league": "Pokal"},
                "matches": [{"id": "pokal-r16", "matchState": "Finished"}],
            }
        },
    )
    assert (pokal_ok.received_count, pokal_ok.error) == (1, None)


async def test_schedule_collect_bootstraps_build_id_once_and_uses_entity_key() -> None:
    html_calls = 0
    seen_paths: list[str] = []
    recorded: list[RunRecord] = []
    landed: list[tuple[GamedayKey, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal html_calls
        seen_paths.append(request.url.path)
        if request.url.path == "/en/bundesliga/gameschedule/current/current/all":
            html_calls += 1
            return httpx.Response(200, content=_html({"buildId": "fresh-id-9"}))
        return httpx.Response(
            200,
            json={"pageProps": {"matches": [{"id": "m-1", "matchState": "Finished"}]}},
        )

    keys = [
        GamedayKey("2025-2026", 1),
        GamedayKey("2025-2026", 2),
        GamedayKey("2025-2026", 1, competition="pokal"),
    ]
    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results = await collect(
            GAMEDAYS,
            keys,
            client=client,
            land_chunk=lambda items: landed.extend(
                (s.key, s.received_count) for s, _ in items
            ),
            record=recorded.extend,
        )

    assert html_calls == 1
    assert all(r.error is None for r in results)
    assert landed == [
        (GamedayKey("2025-2026", 1, "bundesliga"), 1),
        (GamedayKey("2025-2026", 2, "bundesliga"), 1),
        (GamedayKey("2025-2026", 1, "pokal"), 1),
    ]
    assert "/_next/data/fresh-id-9/en/pokal/gameschedule/2025-2026/1/all.json" in (
        seen_paths
    )
    assert [(r.endpoint, r.entity_key, r.status) for r in recorded] == [
        (ENDPOINT_TTBL_GAMEDAY, "2025-2026:1", "succeeded"),
        (ENDPOINT_TTBL_GAMEDAY, "2025-2026:2", "succeeded"),
        (ENDPOINT_TTBL_GAMEDAY, "pokal:2025-2026:1", "succeeded"),
    ]


def test_schedule_main_rejects_non_positive_limit_before_db_or_settings() -> None:
    with pytest.raises(SystemExit) as caught:
        schedule_main(["--limit", "0"])
    assert caught.value.code == 2


async def test_schedule_collect_refreshes_build_id_on_mid_deploy_404() -> None:
    html_calls = 0
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal html_calls
        seen_paths.append(request.url.path)
        if request.url.path == "/en/bundesliga/gameschedule/current/current/all":
            html_calls += 1
            bid = "stale-id" if html_calls == 1 else "rotated-id"
            return httpx.Response(200, content=_html({"buildId": bid}))
        if "/_next/data/stale-id/en/pokal/" in request.url.path:
            return httpx.Response(404, text="Not Found")
        if "/_next/data/rotated-id/en/pokal/" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "pageProps": {"matches": [{"id": "m-1", "matchState": "Finished"}]}
                },
            )
        return httpx.Response(500)

    async with TtblClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        results = await collect(
            GAMEDAYS,
            [GamedayKey("2025-2026", 1, competition="pokal")],
            client=client,
        )
        assert client.build_id == "rotated-id"

    assert html_calls == 2
    assert (
        "/_next/data/rotated-id/en/pokal/gameschedule/2025-2026/1/all.json"
        in seen_paths
    )
    assert len(results) == 1
    assert results[0].error is None
    assert results[0].received_count == 1


async def test_schedule_main_land_chunk_forwards_blocked_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tt_stats.ttbl.schedule as schedule_mod

    captured: dict[str, Any] = {}
    blocked_key = GamedayKey("2025-2026", 1)

    class _FakeClient:
        build_id = "bid-2"

        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            return None

    monkeypatch.setattr(schedule_mod, "TtblClient", _FakeClient)
    monkeypatch.setattr(
        schedule_mod,
        "land_gamedays_chunk",
        lambda _conn, _items, *, build_id: [blocked_key] if build_id == "bid-2" else [],
    )

    def fake_collector_main(*_args: Any, **kwargs: Any) -> int:
        captured["client_factory"] = kwargs["client_factory"]
        captured["land_chunk"] = kwargs["land_chunk"]
        return 0

    monkeypatch.setattr(schedule_mod, "collector_main", fake_collector_main)
    assert schedule_main([]) == 0
    async with captured["client_factory"]():
        assert captured["land_chunk"](object(), []) == [blocked_key]
