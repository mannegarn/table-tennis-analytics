"""Unit tests for MLTT discovery, schedule, and match collectors."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.mltt_api import MlttClient
from tt_stats.core.collector import (
    BLOCKED_LANDING_ERROR,
    PayloadShapeError,
    collect,
)
from tt_stats.core.config import DEFAULT_MLTT_USER_AGENT, Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_MLTT_MATCH_RESULT,
    ENDPOINT_MLTT_SCHEDULE_MATCHES,
    RunRecord,
)
from tt_stats.mltt import discover as mltt_discover
from tt_stats.mltt import matches as mltt_matches
from tt_stats.mltt import schedule as mltt_schedule
from tt_stats.mltt.land import (
    MAX_PG_INT32,
    MatchKey,
    ScheduleKey,
    ScheduleTarget,
    SeasonTarget,
    count_populated_rubbers,
    land_matches_chunk,
    land_schedule_matches_chunk,
)

SEASON_1_ID = "52751ffd-6f72-41f0-81a2-c171c2ca6483"
SEASON_2_ID = "f3a48cd5-61a1-4c22-9b6e-caa6e9ee8824"
SEASON_3_ID = "0e4e3575-5ac3-4afc-ba87-3930103569f0"
SEASON_4_ID = "ddffddb8-d852-4f6d-a7b2-2d16bce79828"
SCHED_S2_ID = "c2b034bd-298e-451f-a8af-e44718d00d0c"
SCHED_S3_ID = "c54b8ec5-aac1-4d61-a7ec-a66dbc0a9572"
SCHED_S4_ID = "63ffbac2-a4ce-4706-8276-1fe63e3a781d"
MATCH_ID = "50945b42-c6e3-48fb-8904-6f2c37c8bf05"
MATCH_ID_2 = "61945b42-c6e3-48fb-8904-6f2c37c8bf06"
TEAM_1_ID = "cd2c2f52-aeec-4b44-8402-960f13d70929"
TEAM_2_ID = "5c7cb5f2-3b17-488c-b1b3-d42df7fd4b8d"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "mltt_user_agent": DEFAULT_MLTT_USER_AGENT,
        "mltt_max_concurrent_requests": 3,
        "mltt_start_season": 2,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


def _played_result_payload(
    *,
    team1_id: str = TEAM_1_ID,
    team2_id: str = TEAM_2_ID,
    populated_slots: int = 5,
    team_a_score: int | None = None,
    team_b_score: int | None = None,
) -> dict[str, Any]:
    player_a = {"id": "a1018eea-628e-41ff-910a-c67c72306804", "name": "Player A"}
    player_b = {"id": "7f405420-cd93-49a3-b4d2-a3f8c953473a", "name": "Player B"}

    def _slot(slot_index: int, *, is_doubles: bool = False) -> dict[str, Any]:
        active = slot_index < populated_slots
        if is_doubles:
            return {
                "round_score": 2 if active else 0,
                "playerA": player_a if active else None,
                "playerB": player_b if active else None,
                "gm_1": 11 if active else 0,
                "gm_2": 8 if active else 0,
                "gm_3": 11 if active else 0,
            }
        return {
            "round_score": 2 if active else 0,
            "player": player_a if active else None,
            "gm_1": 11 if active else 0,
            "gm_2": 9 if active else 0,
            "gm_3": 11 if active else 0,
        }

    def _side(team_id: str, score: int) -> dict[str, Any]:
        return {
            "team_info": {"id": team_id, "name": "Team"},
            "team_score": score,
            "singles_1": _slot(0),
            "singles_2": _slot(1),
            "singles_3": _slot(2),
            "singles_4": _slot(3),
            "doubles_1": _slot(4, is_doubles=True),
            "golden_game": {"round_score": 6 if populated_slots > 0 else 0},
            "free_agents": [],
        }

    score_a = (
        (13 if populated_slots > 0 else 0) if team_a_score is None else team_a_score
    )
    score_b = (
        (8 if populated_slots > 0 else 0) if team_b_score is None else team_b_score
    )
    return {
        "teamA": _side(team1_id, score_a),
        "teamB": _side(team2_id, score_b),
    }


# --- CLI argument, season list, & ISO date validation -----------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("2", 2), (" 10 ", 10), (str(MAX_PG_INT32), MAX_PG_INT32)],
)
def test_parse_positive_season_arg_valid(raw: str, expected: int) -> None:
    assert mltt_discover.parse_positive_season_arg(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        " ",
        "0",
        "-1",
        "abc",
        "2.5",
        "\uff12",
        str(MAX_PG_INT32 + 1),
        "999999999999",
        "1" * 5000,
    ],
)
def test_parse_positive_season_arg_invalid(raw: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        mltt_discover.parse_positive_season_arg(raw)


def test_validate_season_number_list_dedupes_and_rejects_bad_values() -> None:
    assert mltt_discover.validate_season_number_list([3, 2, 3]) == [3, 2]
    for bad in ([], [0], [-2], [True], [1, True], ["2"], [MAX_PG_INT32 + 1]):
        with pytest.raises(ValueError, match="seasons"):
            mltt_discover.validate_season_number_list(bad)  # type: ignore[arg-type]


def test_parse_iso_date_strict_format_and_utc_offset() -> None:
    parse = mltt_discover._parse_iso_date
    assert parse(None, field_name="startDate", context="ctx") is None
    assert parse("", field_name="startDate", context="ctx") is None
    assert parse("   ", field_name="startDate", context="ctx") is None
    assert parse("2026-09-11", field_name="startDate", context="ctx") == date(
        2026, 9, 11
    )
    assert parse(
        "2026-09-11T07:00:00.000Z", field_name="startDateTime", context="ctx"
    ) == date(2026, 9, 11)
    assert parse(
        "2026-09-11 12:30:00", field_name="startDateTime", context="ctx"
    ) == date(2026, 9, 11)
    # Non-UTC offset timestamps normalize to UTC calendar date.
    assert parse(
        "2026-09-11t23:30:00-04:00", field_name="startDateTime", context="ctx"
    ) == date(2026, 9, 12)
    assert parse(
        "2026-09-12T01:00:00+04:00", field_name="startDateTime", context="ctx"
    ) == date(2026, 9, 11)

    for bad in (
        "2026-W01-1",
        "2026W011",
        "20260911",
        "0001-01-01",
        "2026-02-29",
        "not-a-date",
        12345,
        True,
    ):
        with pytest.raises(ApiPayloadError):
            parse(bad, field_name="startDate", context="ctx")


# --- discover_targets -------------------------------------------------------


async def test_discover_targets_skips_out_of_scope_even_with_bad_ids() -> None:
    seasons_payload = [
        {
            # Below start_season=2 with malformed UUID and bad date -> safely skipped.
            "id": "not-a-uuid-s1",
            "seasonName": "Season 1",
            "startDate": "bad-date",
            "endDate": "bad-date",
        },
        {
            # Non-season entry with malformed UUID -> safely skipped.
            "id": "not-a-uuid-combine",
            "seasonName": "Season 4 Combine",
            "startDate": "2026-08-01",
            "endDate": "2026-08-03",
        },
        {
            "id": SEASON_2_ID.upper(),
            "seasonName": "Season 2",
            "startDate": "2024-09-13",
            "endDate": "2025-04-27",
        },
        {
            "id": SEASON_4_ID,
            "seasonName": "Season 4",
            # Real upstream typo: endDate precedes startDate.
            "startDate": "2026-09-01",
            "endDate": "2026-04-30",
        },
    ]
    schedules_by_season: dict[str, list[dict[str, Any]]] = {
        SEASON_2_ID: [
            {
                "id": SCHED_S2_ID.upper(),
                "venue": "  Viking Pavilion  ",
                "city": "Portland",
                "state": "   ",  # blank optional string -> None
                "startDate": "2024-09-13",
                "endDate": None,  # missing endDate -> defaults to startDate
            }
        ],
        SEASON_4_ID: [
            {
                "id": SCHED_S4_ID,
                "venue": "Gas South Convention Center",
                "city": "Duluth",
                "state": "Georgia",
                "startDate": "2026-09-11",
                "endDate": "2026-09-13",
            }
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(200, json=seasons_payload)
        sid = request.url.params["seasonId"]
        items = schedules_by_season[sid]
        return httpx.Response(
            200,
            json={
                "data": items,
                "pagination": {
                    "page": 1,
                    "limit": 100,
                    "total": str(len(items)),
                    "totalPages": 1 if items else 0,
                    "hasNextPage": False,
                },
            },
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        seasons, schedules, current_num = await mltt_discover.discover_targets(
            client, start_season=2
        )

    assert current_num == 4
    assert [(s.season_number, s.season, s.is_current_season) for s in seasons] == [
        (2, "2024-2025", False),
        (4, "2026-2027", True),
    ]
    assert seasons[1].start_date == date(2026, 9, 1)
    assert seasons[1].end_date == date(2026, 4, 30)
    assert len(schedules) == 2
    assert schedules[0].schedule_id == SCHED_S2_ID
    assert schedules[0].venue == "Viking Pavilion"
    assert schedules[0].state is None
    assert schedules[0].end_date == date(2024, 9, 13)


async def test_discover_targets_targeted_fetches_only_requested_and_min_year() -> None:
    seasons_payload = [
        {
            "id": SEASON_1_ID,
            "seasonName": "Season 1",
            "startDate": "2023-09-15",
            "endDate": "2024-04-28",
        },
        {
            "id": SEASON_2_ID,
            "seasonName": "Season 2",
            "startDate": None,  # derives year from min(start_date, end_date).year
            "endDate": None,
        },
        {
            "id": SEASON_4_ID,
            "seasonName": "Season 4",
            "startDate": "2026-09-01",
            "endDate": "2026-04-30",
        },
    ]
    fetched_season_ids: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(200, json=seasons_payload)
        sid = request.url.params["seasonId"]
        fetched_season_ids.append(sid)
        items: list[dict[str, Any]] = (
            [
                {
                    "id": SCHED_S2_ID,
                    "venue": "Viking Pavilion",
                    # Inverted schedule dates: min(start, end).year == 2024.
                    "startDateTime": "2025-01-13T07:00:00.000Z",
                    "endDateTime": "2024-09-15T07:00:00.000Z",
                }
            ]
            if sid == SEASON_2_ID
            else []
        )
        return httpx.Response(
            200,
            json={
                "data": items,
                "pagination": {
                    "page": 1,
                    "total": str(len(items)),
                    "totalPages": 1 if items else 0,
                    "hasNextPage": False,
                },
            },
        )

    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        seasons, schedules, current_num = await mltt_discover.discover_targets(
            client, seasons=[2], start_season=2
        )
        assert fetched_season_ids == [SEASON_2_ID]

        # Explicitly requesting Season 1 (0 schedules) is allowed without error.
        s1_seasons, s1_schedules, s1_current = await mltt_discover.discover_targets(
            client, seasons=[1], start_season=2
        )

    assert current_num == 4
    assert len(seasons) == 1
    assert seasons[0].season_number == 2
    assert seasons[0].season == "2024-2025"
    assert seasons[0].is_current_season is False
    assert len(schedules) == 1
    assert s1_current == 4
    assert [s.season_number for s in s1_seasons] == [1]
    assert s1_schedules == []


async def test_discover_targets_targeted_ignores_bad_season_below_start() -> None:
    seasons_payload = [
        {
            "id": "bad-uuid-s1",
            "seasonName": "Season 1",
            "startDate": "bad-date",
        },
        {
            "id": SEASON_2_ID,
            "seasonName": "Season 2",
            "startDate": "2024-09-13",
            "endDate": "2025-04-27",
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(200, json=seasons_payload)
        return httpx.Response(
            200,
            json={
                "data": [{"id": SCHED_S2_ID, "startDate": "2024-09-13"}],
                "pagination": {"page": 1, "total": "1", "totalPages": 1},
            },
        )

    async with MlttClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        seasons, schedules, current_num = await mltt_discover.discover_targets(
            client, seasons=[2], start_season=2
        )

    assert current_num == 2
    assert [s.season_number for s in seasons] == [2]
    assert len(schedules) == 1


async def test_discover_targets_rejects_errors_duplicates_and_unwraps_taskgroup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Invalid start_season (explicit and resolved via settings).
    transport_ok = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json=[
                {
                    "id": SEASON_2_ID,
                    "seasonName": "Season 2",
                    "startDate": "2024-09-13",
                    "endDate": "2025-04-27",
                }
            ],
        )
    )
    async with MlttClient(settings=_settings(), transport=transport_ok) as client:
        with pytest.raises(ValueError, match="Unknown MLTT season"):
            await mltt_discover.discover_targets(client, seasons=[9], start_season=2)
        for bad_start in (0, -1, True, MAX_PG_INT32 + 1):
            with pytest.raises(ValueError, match="start_season"):
                await mltt_discover.discover_targets(client, start_season=bad_start)

        class _BadSettings:
            mltt_start_season = 0

        monkeypatch.setattr(mltt_discover, "get_settings", lambda: _BadSettings())
        with pytest.raises(ValueError, match="start_season"):
            await mltt_discover.discover_targets(client, start_season=None)

    # 2. Empty /api/seasons -> ApiPayloadError.
    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[])),
    ) as client:
        with pytest.raises(ApiPayloadError, match="No seasons returned"):
            await mltt_discover.discover_targets(client, start_season=2)

    # 3. Duplicate season_id -> ApiPayloadError.
    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json=[
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 2",
                        "startDate": "2024-09-13",
                    },
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 3",
                        "startDate": "2025-09-05",
                    },
                ],
            )
        ),
    ) as client:
        with pytest.raises(ApiPayloadError, match="duplicate season_id"):
            await mltt_discover.discover_targets(client, start_season=2)

    # 4. Duplicate season_number -> ApiPayloadError.
    async with MlttClient(
        settings=_settings(),
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json=[
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 2",
                        "startDate": "2024-09-13",
                    },
                    {
                        "id": SEASON_3_ID,
                        "seasonName": "Season 2",
                        "startDate": "2024-09-13",
                    },
                ],
            )
        ),
    ) as client:
        with pytest.raises(ApiPayloadError, match="duplicate season_number"):
            await mltt_discover.discover_targets(client, start_season=2)

    # 5. Intra-season duplicate schedule_id -> ApiPayloadError (unwrapped).
    class _DupScheduleClient:
        async def fetch_all_schedules(self, _season_id: str) -> list[dict[str, Any]]:
            return [
                {"id": SCHED_S2_ID, "startDate": "2024-09-13"},
                {"id": SCHED_S2_ID.upper(), "startDate": "2024-09-20"},
            ]

    with pytest.raises(ApiPayloadError, match="duplicate schedule_id"):
        await mltt_discover._fetch_season_schedules(
            _DupScheduleClient(),  # type: ignore[arg-type]
            season_id=SEASON_2_ID,
            season_number=2,
        )

    # 6. Cross-season duplicate schedule_id -> ApiPayloadError.
    def dup_sched_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 2",
                        "startDate": "2024-09-13",
                    },
                    {
                        "id": SEASON_3_ID,
                        "seasonName": "Season 3",
                        "startDate": "2025-09-05",
                    },
                ],
            )
        return httpx.Response(
            200,
            json={
                "data": [{"id": SCHED_S2_ID, "startDate": "2025-09-05"}],
                "pagination": {"page": 1, "total": "1", "totalPages": 1},
            },
        )

    async with MlttClient(
        settings=_settings(), transport=httpx.MockTransport(dup_sched_handler)
    ) as client:
        with pytest.raises(ApiPayloadError, match="duplicate schedule_id"):
            await mltt_discover.discover_targets(client, start_season=2)

    # 7. Out-of-range season_start_year -> ApiPayloadError.
    def bad_year_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 2",
                        "startDate": "2020-09-13",
                    }
                ],
            )
        return httpx.Response(
            200,
            json={
                "data": [{"id": SCHED_S2_ID, "startDate": "2024-09-13"}],
                "pagination": {"page": 1, "total": "1", "totalPages": 1},
            },
        )

    async with MlttClient(
        settings=_settings(), transport=httpx.MockTransport(bad_year_handler)
    ) as client:
        with pytest.raises(ApiPayloadError, match="out-of-range season_start_year"):
            await mltt_discover.discover_targets(client, start_season=2)

    # 8. TaskGroup unwraps HTTP ApiRequestError cleanly (not ExceptionGroup).
    def failing_sched_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 2",
                        "startDate": "2024-09-13",
                    }
                ],
            )
        return httpx.Response(500, text="server error")

    async with MlttClient(
        settings=_settings(), transport=httpx.MockTransport(failing_sched_handler)
    ) as client:
        with pytest.raises(ApiRequestError):
            await mltt_discover.discover_targets(client, start_season=2)

    # 9. Full discovery with 0 schedules across all seasons -> ApiPayloadError.
    def empty_sched_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/seasons":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": SEASON_2_ID,
                        "seasonName": "Season 2",
                        "startDate": "2024-09-13",
                    }
                ],
            )
        return httpx.Response(
            200,
            json={"data": [], "pagination": {"page": 1, "total": "0", "totalPages": 0}},
        )

    async with MlttClient(
        settings=_settings(), transport=httpx.MockTransport(empty_sched_handler)
    ) as client:
        with pytest.raises(ApiPayloadError, match="No MLTT schedules discovered"):
            await mltt_discover.discover_targets(client, start_season=2)


def test_discover_main_reports_counts_and_catches_landing_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(mltt_discover, "configure_logging", lambda: None)
    monkeypatch.setattr(mltt_discover, "get_settings", lambda: _settings())
    monkeypatch.setattr(mltt_discover, "quiet_http_logs", lambda _: None)

    sample_season = SeasonTarget(
        season_id=SEASON_2_ID,
        season_number=2,
        season="2024-2025",
        season_start_year=2024,
        season_name="Season 2",
        start_date=date(2024, 9, 13),
        end_date=date(2025, 4, 27),
        is_current_season=True,
        raw_season={"id": SEASON_2_ID},
    )
    sample_sched = ScheduleTarget(
        schedule_id=SCHED_S2_ID,
        season_id=SEASON_2_ID,
        venue="Viking Pavilion",
        city="Portland",
        state="Oregon",
        start_date=date(2024, 9, 13),
        end_date=date(2024, 9, 15),
        raw_schedule={"id": SCHED_S2_ID},
    )

    class _DummyConn:
        def __enter__(self) -> _DummyConn:
            return self

        def __exit__(self, *_: object) -> None:
            return None

    async def _fake_run(
        **_: Any,
    ) -> tuple[list[SeasonTarget], list[ScheduleTarget], int]:
        return [sample_season], [sample_sched], 2

    monkeypatch.setattr(mltt_discover, "_run_discover", _fake_run)
    monkeypatch.setattr(mltt_discover, "get_connection", lambda **_: _DummyConn())
    monkeypatch.setattr(
        mltt_discover, "land_discovery_targets", lambda *_args, **_kw: (1, 1)
    )

    assert mltt_discover.main(["--seasons", "2"]) == 0
    assert "Discovered 1 season and 1 schedule" in capsys.readouterr().out

    def _bad_land(*_args: Any, **_kw: Any) -> tuple[int, int]:
        raise ValueError("bad batch")

    monkeypatch.setattr(mltt_discover, "land_discovery_targets", _bad_land)
    assert mltt_discover.main([]) == 1
    assert "MLTT discovery failed: bad batch" in capsys.readouterr().err


# --- schedule collector checks & CLI wiring ---------------------------------


def test_schedule_check_payload_validates_rows_and_edge_cases() -> None:
    key = ScheduleKey(schedule_id=SCHED_S3_ID.upper(), season_id=SEASON_3_ID)
    checked = mltt_schedule.check_payload(
        key,
        [
            {
                "id": MATCH_ID,
                "scheduleId": SCHED_S3_ID.lower(),
                "team1Id": TEAM_1_ID,
                "team2Id": TEAM_2_ID,
                "team1": {"id": TEAM_1_ID.upper(), "points": 8},
                "team2": {"id": TEAM_2_ID, "points": "13"},
            },
            # Nested-only team IDs without top-level team1Id/team2Id.
            {
                "id": MATCH_ID_2,
                "scheduleId": SCHED_S3_ID,
                "team1": {"id": TEAM_1_ID, "points": 0},
                "team2": {"id": TEAM_2_ID, "points": 0},
            },
            # Future Championship tie before semifinal winners are known (null teams).
            {
                "id": "aaaaaaaa-bbbb-4ccc-8ddd-000000000077",
                "scheduleId": SCHED_S3_ID,
                "team1Id": None,
                "team2Id": None,
                "team1": {"id": None, "points": 0},
                "team2": {"id": None, "points": 0},
            },
        ],
    )
    assert checked.received_count == 3
    assert checked.error is None
    assert checked.facts == {"played_ties": 1}

    with pytest.raises(PayloadShapeError):
        mltt_schedule.check_payload(key, {"data": []})

    bad_ids = mltt_schedule.check_payload(
        key,
        [
            {"id": True, "scheduleId": True},
            {
                "id": MATCH_ID,
                "scheduleId": SCHED_S3_ID,
                "team1Id": TEAM_1_ID,
                "team2Id": TEAM_1_ID,
            },
            {
                # Conflicting top-level vs nested team ID.
                "id": MATCH_ID,
                "scheduleId": SCHED_S3_ID,
                "team1Id": TEAM_1_ID,
                "team1": {"id": TEAM_2_ID},
                "team2Id": TEAM_2_ID,
            },
        ],
    )
    assert bad_ids.error is not None
    assert "invalid 'id'" in bad_ids.error
    assert "scheduleId True" in bad_ids.error
    assert "identical team1Id and team2Id" in bad_ids.error
    assert "conflicting team1Id" in bad_ids.error

    bad_teams = mltt_schedule.check_payload(
        key,
        [
            {
                # Non-dict team1.
                "id": MATCH_ID,
                "scheduleId": SCHED_S3_ID,
                "team1": "Team A",
                "team2Id": TEAM_2_ID,
            },
            {
                # Half-missing teams.
                "id": MATCH_ID,
                "scheduleId": SCHED_S3_ID,
                "team1Id": TEAM_1_ID,
                "team2Id": None,
            },
            {
                # Scored tie with both teams missing.
                "id": MATCH_ID,
                "scheduleId": SCHED_S3_ID,
                "team1Id": None,
                "team2Id": None,
                "team1": {"id": None, "points": 13},
                "team2": {"id": None, "points": 8},
            },
        ],
    )
    assert bad_teams.error is not None
    assert "invalid 'team1': expected object" in bad_teams.error
    assert "only one team assigned" in bad_teams.error
    assert "scored tie (21 pts) with missing teams" in bad_teams.error


async def test_schedule_collect_records_run_and_blocked_overwrite() -> None:
    key = ScheduleKey(schedule_id=SCHED_S3_ID, season_id=SEASON_3_ID)
    runs: list[RunRecord] = []

    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[]))
    async with MlttClient(settings=_settings(), transport=transport) as client:
        summaries = await collect(
            mltt_schedule.SCHEDULE_MATCHES,
            [key],
            client=client,
            land_chunk=lambda items: [s.key for s, _ in items],  # simulate block
            record=runs.extend,
        )

    assert len(summaries) == 1
    assert summaries[0].error == BLOCKED_LANDING_ERROR
    assert len(runs) == 1
    assert runs[0].endpoint == ENDPOINT_MLTT_SCHEDULE_MATCHES
    assert runs[0].entity_key == SCHED_S3_ID
    assert runs[0].status == "failed"


def test_schedule_and_matches_main_cli_wiring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_sched: dict[str, Any] = {}
    captured_matches: dict[str, Any] = {}

    def _fake_sched_main(endpoint: Any, argv: Any, **kwargs: Any) -> int:
        captured_sched["endpoint"] = endpoint
        captured_sched["argv"] = argv
        captured_sched.update(kwargs)
        return 0

    def _fake_matches_main(endpoint: Any, argv: Any, **kwargs: Any) -> int:
        captured_matches["endpoint"] = endpoint
        captured_matches["argv"] = argv
        captured_matches.update(kwargs)
        return 0

    monkeypatch.setattr(mltt_schedule, "collector_main", _fake_sched_main)
    monkeypatch.setattr(mltt_matches, "collector_main", _fake_matches_main)

    assert mltt_schedule.main(["--seasons", "2", "--limit", "3"]) == 0
    assert captured_sched["endpoint"] is mltt_schedule.SCHEDULE_MATCHES
    assert captured_sched["argv"] == ["--seasons", "2", "--limit", "3"]
    assert captured_sched["ids_flag"] == "--seasons"
    assert captured_sched["ids_type"] is mltt_discover.parse_positive_season_arg
    assert captured_sched["ingest_schema"] == "ingest_mltt"
    assert captured_sched["land_chunk"] is land_schedule_matches_chunk
    assert captured_sched["concurrency"](_settings(mltt_max_concurrent_requests=4)) == 4

    assert mltt_matches.main(["--limit", "5"]) == 0
    assert captured_matches["endpoint"] is mltt_matches.MATCH_RESULTS
    assert captured_matches["argv"] == ["--limit", "5"]
    assert captured_matches["ids_flag"] == "--seasons"
    assert captured_matches["ids_type"] is mltt_discover.parse_positive_season_arg
    assert captured_matches["ingest_schema"] == "ingest_mltt"
    assert captured_matches["land_chunk"] is land_matches_chunk
    assert (
        captured_matches["concurrency"](_settings(mltt_max_concurrent_requests=2)) == 2
    )


# --- matches collector checks & populated-rubber counting -------------------


def test_count_populated_rubbers_and_match_check_payload() -> None:
    assert count_populated_rubbers(_played_result_payload(populated_slots=5)) == 5
    assert count_populated_rubbers(_played_result_payload(populated_slots=2)) == 2
    assert count_populated_rubbers(_played_result_payload(populated_slots=0)) == 0
    assert count_populated_rubbers("not-a-dict") == 0

    # Empty/placeholder player dicts and boolean True scores must NOT count.
    placeholder_payload = _played_result_payload(populated_slots=0)
    placeholder_payload["teamA"]["singles_1"]["player"] = {}
    placeholder_payload["teamA"]["singles_2"]["player"] = {
        "id": None,
        "name": "   ",
        "spindexId": "",
    }
    placeholder_payload["teamA"]["singles_3"]["round_score"] = True
    placeholder_payload["teamB"]["singles_3"]["gm_1"] = True
    assert count_populated_rubbers(placeholder_payload) == 0

    # Real spindexId-only player dict counts as populated.
    spindex_payload = _played_result_payload(populated_slots=0)
    spindex_payload["teamB"]["singles_4"]["player"] = {"spindexId": "M1012"}
    assert count_populated_rubbers(spindex_payload) == 1

    # String-digit scores on teamB alone count as populated.
    str_payload = _played_result_payload(populated_slots=0)
    str_payload["teamB"]["singles_1"]["gm_2"] = "11"
    assert count_populated_rubbers(str_payload) == 1

    played_key = MatchKey(
        match_id=MATCH_ID,
        schedule_id=SCHED_S3_ID,
        season_id=SEASON_3_ID,
        team1_id=TEAM_1_ID.upper(),
        team2_id=TEAM_2_ID.upper(),
        schedule_team1_points=13,
        schedule_team2_points=8,
    )
    ok = mltt_matches.check_payload(
        played_key, _played_result_payload(populated_slots=5)
    )
    assert ok.received_count == 5
    assert ok.error is None
    assert ok.facts == {"team_a_score": 13, "team_b_score": 8}

    # Unplayed tie (0-0 schedule points, 0-0 result score, 0 populated rubbers) passes.
    unplayed_key = MatchKey(
        match_id=MATCH_ID,
        schedule_id=SCHED_S3_ID,
        season_id=SEASON_3_ID,
        team1_id=TEAM_1_ID,
        team2_id=TEAM_2_ID,
        schedule_team1_points=0,
        schedule_team2_points=0,
    )
    upcoming = mltt_matches.check_payload(
        unplayed_key, _played_result_payload(populated_slots=0)
    )
    assert upcoming.received_count == 0
    assert upcoming.error is None

    # Scored tie (schedule points > 0) with 0 populated rubbers MUST fail validation.
    broken_sched = mltt_matches.check_payload(
        played_key, _played_result_payload(populated_slots=0)
    )
    assert broken_sched.received_count == 0
    assert broken_sched.error is not None
    assert "0 populated rubbers" in broken_sched.error

    # Tie with result team_score > 0 and 0 populated rubbers MUST also fail validation.
    broken_result = mltt_matches.check_payload(
        unplayed_key,
        _played_result_payload(populated_slots=0, team_a_score=13, team_b_score=8),
    )
    assert broken_result.error is not None
    assert "0 populated rubbers" in broken_result.error

    with pytest.raises(PayloadShapeError):
        mltt_matches.check_payload(played_key, [])

    swapped = mltt_matches.check_payload(
        played_key,
        _played_result_payload(team1_id=TEAM_2_ID, team2_id=TEAM_1_ID),
    )
    assert swapped.error is not None
    assert "teamA.team_info.id" in swapped.error

    # Malformed fields on teamA.
    malformed = _played_result_payload(populated_slots=5)
    malformed["teamA"]["team_info"]["id"] = True
    malformed["teamA"]["team_score"] = -1
    malformed["teamA"]["singles_1"] = []
    malformed["teamA"]["golden_game"] = "bad"
    malformed["teamA"]["free_agents"] = {}
    checked_bad = mltt_matches.check_payload(played_key, malformed)
    assert checked_bad.error is not None
    assert "teamA.team_info.id" in checked_bad.error
    assert "invalid teamA.team_score" in checked_bad.error
    assert "invalid teamA.singles_1" in checked_bad.error
    assert "invalid teamA.golden_game" in checked_bad.error
    assert "invalid teamA.free_agents" in checked_bad.error

    # Missing teamB side.
    missing_b = _played_result_payload(populated_slots=5)
    del missing_b["teamB"]
    checked_missing_b = mltt_matches.check_payload(played_key, missing_b)
    assert checked_missing_b.error is not None
    assert "missing or non-object 'teamB'" in checked_missing_b.error


async def test_matches_collect_records_run_on_success_and_block() -> None:
    key_ok = MatchKey(
        match_id=MATCH_ID,
        schedule_id=SCHED_S3_ID,
        season_id=SEASON_3_ID,
        team1_id=TEAM_1_ID,
        team2_id=TEAM_2_ID,
    )
    key_blocked = MatchKey(
        match_id=MATCH_ID_2,
        schedule_id=SCHED_S3_ID,
        season_id=SEASON_3_ID,
        team1_id=TEAM_1_ID,
        team2_id=TEAM_2_ID,
    )
    runs: list[RunRecord] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["matchId"] == MATCH_ID:
            return httpx.Response(200, json=_played_result_payload(populated_slots=5))
        return httpx.Response(200, json=_played_result_payload(populated_slots=0))

    async with MlttClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        summaries = await collect(
            mltt_matches.MATCH_RESULTS,
            [key_ok, key_blocked],
            client=client,
            land_chunk=lambda items: [s.key for s, _ in items if s.key == key_blocked],
            record=runs.extend,
        )

    assert len(summaries) == 2
    assert summaries[0].error is None
    assert summaries[0].received_count == 5
    assert summaries[0].fetched_at.tzinfo == UTC
    assert summaries[1].error == BLOCKED_LANDING_ERROR

    assert len(runs) == 2
    assert runs[0].endpoint == ENDPOINT_MLTT_MATCH_RESULT
    assert runs[0].entity_key == MATCH_ID
    assert runs[0].status == "succeeded"
    assert isinstance(runs[0].started_at, datetime)
    assert runs[1].endpoint == ENDPOINT_MLTT_MATCH_RESULT
    assert runs[1].entity_key == MATCH_ID_2
    assert runs[1].status == "failed"
    assert runs[1].error == BLOCKED_LANDING_ERROR
