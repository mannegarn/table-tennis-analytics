"""Unit tests for TTBL Damen discovery, schedule, and match collectors."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ttbl_damen_api import (
    DiscoveredChampionship,
    TtblDamenClient,
)
from tt_stats.core.collector import PayloadShapeError, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_TTBL_DAMEN_GROUP,
    ENDPOINT_TTBL_DAMEN_MATCH,
    RunRecord,
)
from tt_stats.ttbl_damen import discover, matches, schedule
from tt_stats.ttbl_damen.discover import discover_groups, merge_championships
from tt_stats.ttbl_damen.land import GroupKey, GroupTarget, MatchKey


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


# --- merge_championships & discover_groups ----------------------------------


def test_merge_championships_preserves_current_for_ligen_and_pokal() -> None:
    home = [
        DiscoveredChampionship("2026-2027", 2026, "ligen", "DTTB 26/27", True),
        DiscoveredChampionship(
            "2026-2027", 2026, "pokalspiele", "DTTB Pokal 26/27", True
        ),
    ]
    archive = [
        DiscoveredChampionship("2026-2027", 2026, "ligen", "DTTB 26/27", False),
        DiscoveredChampionship(
            "2026-2027", 2026, "pokalspiele", "DTTB Pokal 26/27", False
        ),
        DiscoveredChampionship("2025-2026", 2025, "ligen", "DTTB 25/26", False),
        DiscoveredChampionship(
            "2025-2026", 2025, "pokalspiele", "DTTB Pokal 25/26", False
        ),
        DiscoveredChampionship("2019-2020", 2019, "ligen", "DTTB 19/20", False),
    ]

    merged = merge_championships(home, archive)
    assert [(c.season, c.competition_type, c.is_current_season) for c in merged] == [
        ("2026-2027", "ligen", True),
        ("2026-2027", "pokalspiele", True),
        ("2025-2026", "ligen", False),
        ("2025-2026", "pokalspiele", False),
        ("2019-2020", "ligen", False),
    ]

    merged_ligen = merge_championships(home, archive, competition_types=("ligen",))
    assert [
        (c.season, c.competition_type, c.is_current_season) for c in merged_ligen
    ] == [
        ("2026-2027", "ligen", True),
        ("2025-2026", "ligen", False),
        ("2019-2020", "ligen", False),
    ]


async def test_discover_groups_applies_start_season_and_explicit_seasons() -> None:
    home_html = (
        '<a href="/cgi-bin/WebObjects/ClickNTTV.woa/wa/leaguePage'
        '?championship=DTTB+26/27">26/27</a>'
        '<a href="/cgi-bin/WebObjects/ClickNTTV.woa/wa/leaguePage'
        '?championship=DTTB+Pokal+26/27">Pokal 26/27</a>'
    )
    archive_html = (
        '<a href="/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage'
        '?championship=DTTB+26%2F27">26/27</a>'
        '<a href="/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage'
        '?championship=DTTB+25%2F26">25/26</a>'
        '<a href="/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage'
        '?championship=DTTB+Pokal+25%2F26">Pokal 25/26</a>'
        '<a href="/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage'
        '?championship=DTTB+19%2F20">19/20</a>'
    )
    league_26 = (
        "<h2>Damen</h2>"
        '<a href="/click-tt/DTTB/26-27/ligen/1-bl/gruppe/6001/tabelle/gesamt">'
        "1. Bundesliga Damen</a>"
    )
    pokal_26 = (
        "<h2>Damen</h2>"
        '<a href="/click-tt/DTTB/26-27/pokalspiele/ff/gruppe/6101/spielplan/gesamt">'
        "DTTB-Pokal Damen Final Four</a>"
    )
    league_25 = (
        "<h2>Damen</h2>"
        '<a href="/click-tt/DTTB/25-26/ligen/1-bl/gruppe/5001/tabelle/gesamt">'
        "1. Bundesliga Damen</a>"
        '<a href="/click-tt/DTTB/25-26/ligen/1-bl-po/gruppe/5002/spielplan/gesamt">'
        "1. Bundesliga Damen Play-Off</a>"
    )
    pokal_25 = (
        "<h2>Damen</h2>"
        '<a href="/click-tt/DTTB/25-26/pokalspiele/quali-a/gruppe/5101/tabelle/gesamt">'
        "Qualifikationsturnier FF Gr A</a>"
    )

    page_by_champ = {
        "DTTB 26/27": league_26,
        "DTTB Pokal 26/27": pokal_26,
        "DTTB 25/26": league_25,
        "DTTB Pokal 25/26": pokal_25,
    }
    seen_championships: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/home"):
            return httpx.Response(200, text=home_html)
        if request.url.path.endswith("/championshipArchive"):
            assert request.url.params.get("federation") == "DTTB"
            return httpx.Response(200, text=archive_html)
        if request.url.path.endswith("/leaguePage"):
            champ = request.url.params["championship"]
            seen_championships.append(champ)
            return httpx.Response(200, text=page_by_champ[champ])
        return httpx.Response(404)

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        targets, current_seasons = await discover_groups(client, start_season=2021)
        assert current_seasons == {
            "ligen": "2026-2027",
            "pokalspiele": "2026-2027",
        }
        assert seen_championships == [
            "DTTB 26/27",
            "DTTB Pokal 26/27",
            "DTTB 25/26",
            "DTTB Pokal 25/26",
        ]
        assert targets == [
            GroupTarget(
                "2026-2027",
                "6001",
                "26-27",
                "ligen",
                "1-bl",
                "1. Bundesliga Damen",
                "RegularSeason",
                True,
            ),
            GroupTarget(
                "2026-2027",
                "6101",
                "26-27",
                "pokalspiele",
                "ff",
                "DTTB-Pokal Damen Final Four",
                "PokalFinalFour",
                True,
            ),
            GroupTarget(
                "2025-2026",
                "5001",
                "25-26",
                "ligen",
                "1-bl",
                "1. Bundesliga Damen",
                "RegularSeason",
                False,
            ),
            GroupTarget(
                "2025-2026",
                "5002",
                "25-26",
                "ligen",
                "1-bl-po",
                "1. Bundesliga Damen Play-Off",
                "PlayOff",
                False,
            ),
            GroupTarget(
                "2025-2026",
                "5101",
                "25-26",
                "pokalspiele",
                "quali-a",
                "Qualifikationsturnier FF Gr A",
                "PokalQuali",
                False,
            ),
        ]

        seen_championships.clear()
        explicit_targets, _ = await discover_groups(
            client, start_season=2021, seasons=["2025-2026", "2025-2026"]
        )
        assert seen_championships == ["DTTB 25/26", "DTTB Pokal 25/26"]
        assert [t.group_id for t in explicit_targets] == ["5001", "5002", "5101"]

        with pytest.raises(ValueError, match="Unknown TTBL Damen season"):
            await discover_groups(client, start_season=2021, seasons=["2099-2100"])

        with pytest.raises(ApiPayloadError, match="start_season >= 2099"):
            await discover_groups(client, start_season=2099)


async def test_discover_groups_rejects_empty_and_duplicate_current_seasons() -> None:
    def empty_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html></html>")

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(empty_handler)
    ) as client:
        with pytest.raises(ApiPayloadError, match="No DTTB championships"):
            await discover_groups(client, start_season=2021)

    ambiguous_home = (
        '<a href="/wa/leaguePage?championship=DTTB+26/27">26/27</a>'
        '<a href="/wa/leaguePage?championship=DTTB+25/26">25/26</a>'
    )

    def ambiguous_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/home"):
            return httpx.Response(200, text=ambiguous_home)
        return httpx.Response(200, text="<html></html>")

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(ambiguous_handler)
    ) as client:
        with pytest.raises(ApiPayloadError, match="Multiple current seasons"):
            await discover_groups(client, start_season=2021)


def test_discover_main_handles_errors_and_happy_path(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(discover, "configure_logging", lambda: None)
    monkeypatch.setattr(discover, "get_settings", _settings)
    monkeypatch.setattr(discover, "quiet_http_logs", lambda _s: None)

    async def _fail(**_kwargs: Any) -> tuple[list[GroupTarget], dict[str, str]]:
        raise ApiPayloadError("bad html")

    monkeypatch.setattr(discover, "_run_discover", _fail)
    assert discover.main([]) == 1
    assert "TTBL Damen discovery failed" in capsys.readouterr().err

    class _FakeConn:
        def __enter__(self) -> _FakeConn:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    async def _ok(**_kwargs: Any) -> tuple[list[GroupTarget], dict[str, str]]:
        return (
            [
                GroupTarget(
                    "2026-2027",
                    "6001",
                    "26-27",
                    "ligen",
                    "1-bl",
                    "1. Bundesliga Damen",
                    "RegularSeason",
                    True,
                ),
                GroupTarget(
                    "2026-2027",
                    "6101",
                    "26-27",
                    "pokalspiele",
                    "ff",
                    "DTTB-Pokal Damen Final Four",
                    "PokalFinalFour",
                    True,
                ),
            ],
            {"ligen": "2026-2027", "pokalspiele": "2026-2027"},
        )

    landed_calls: list[tuple[int, dict[str, str] | None]] = []

    def _fake_land(
        _conn: Any,
        targets: list[GroupTarget],
        *,
        current_seasons: dict[str, str] | None = None,
    ) -> int:
        landed_calls.append((len(targets), current_seasons))
        return len(targets)

    monkeypatch.setattr(discover, "_run_discover", _ok)
    monkeypatch.setattr(discover, "get_connection", lambda **_kw: _FakeConn())
    monkeypatch.setattr(discover, "land_group_targets", _fake_land)

    assert discover.main([]) == 0
    assert landed_calls == [(2, {"ligen": "2026-2027", "pokalspiele": "2026-2027"})]
    output = capsys.readouterr().out
    assert "Discovered 2 groups across 1 season" in output
    assert "current: ligen=2026-2027, pokalspiele=2026-2027" in output


# --- schedule & matches check_payload ---------------------------------------


def test_schedule_check_payload_validates_date_and_round_buckets() -> None:
    key = GroupKey(
        "2025-2026",
        "492634",
        "25-26",
        "ligen",
        "1-bundesliga-damen",
        "RegularSeason",
    )

    ok_date = schedule.check_payload(
        key,
        {
            "data": {
                "meetings": [
                    {
                        "2025-09-21": [
                            {"meeting_id": "101", "state": "done"},
                            {"meeting_id": 102, "state": None},
                        ]
                    }
                ]
            }
        },
    )
    assert (ok_date.received_count, ok_date.error) == (2, None)

    ok_empty = schedule.check_payload(key, {"data": {"meetings": []}})
    assert (ok_empty.received_count, ok_empty.error) == (0, None)

    for bad in [
        ["not-dict"],
        {"data": None},
        {"data": {"meetings": "not-list"}},
        {"data": {"meetings": ["not-bucket-dict"]}},
        {"data": {"meetings": [{"2025-09-21": "not-list"}]}},
        {"data": {"meetings": [{"2025-09-21": [123]}]}},
    ]:
        with pytest.raises(PayloadShapeError):
            schedule.check_payload(key, bad)

    bad_fields = schedule.check_payload(
        key,
        {
            "data": {
                "meetings": [
                    {
                        "3": [
                            {"meeting_id": True, "state": 123},
                            {"meeting_id": "  ", "state": "done"},
                        ]
                    }
                ]
            }
        },
    )
    assert bad_fields.received_count == 2
    assert bad_fields.error is not None
    assert "missing valid 'meeting_id'" in bad_fields.error
    assert "invalid 'state'" in bad_fields.error


def test_matches_check_payload_validates_report_and_allows_null_state() -> None:
    key = MatchKey(
        "14900123",
        "2025-2026",
        "492634",
        "25-26",
        "ligen",
        "1-bundesliga-damen",
        "RegularSeason",
        "done",
    )

    ok = matches.check_payload(
        key,
        {
            "meetingId": 14900123,
            "meetingReport": {
                "meeting_state": None,
                "match": [{"match_uuid": "r1"}, {"match_uuid": "r2"}],
            },
        },
    )
    assert (ok.received_count, ok.error) == (2, None)

    for bad in [
        ["not-dict"],
        {"meetingReport": None},
        {"meetingReport": {"match": None}},
    ]:
        with pytest.raises(PayloadShapeError):
            matches.check_payload(key, bad)

    mismatch = matches.check_payload(
        key,
        {"meetingId": "999", "meetingReport": {"match": []}},
    )
    assert mismatch.error is not None
    assert "meetingId mismatch" in mismatch.error


# --- async collect & CLI wiring ---------------------------------------------


async def test_schedule_and_matches_collect_land_valid_and_fail_fast_on_403() -> None:
    schedule_payload = {
        "data": {"meetings": [{"2025-09-21": [{"meeting_id": "101", "state": "done"}]}]}
    }
    match_payload = {
        "meetingId": "101",
        "meetingReport": {"meeting_state": None, "match": [{"match_uuid": "r1"}]},
    }
    group_records: list[RunRecord] = []
    match_records: list[RunRecord] = []
    landed_groups: list[str] = []
    landed_matches: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "gruppe/492634/spielplan" in request.url.path:
            return httpx.Response(200, content=json.dumps(schedule_payload).encode())
        if "gruppe/492999/spielplan" in request.url.path:
            return httpx.Response(403, text="Forbidden")
        if "spielbericht/101/" in request.url.path:
            return httpx.Response(200, content=json.dumps(match_payload).encode())
        return httpx.Response(403, text="Forbidden")

    g_ok = GroupKey("2025-2026", "492634", "25-26", "ligen", "1-bl", "RegularSeason")
    g_403 = GroupKey("2025-2026", "492999", "25-26", "ligen", "1-bl-po", "PlayOff")
    m_ok = MatchKey(
        "101", "2025-2026", "492634", "25-26", "ligen", "1-bl", "RegularSeason", "done"
    )
    m_403 = MatchKey(
        "102", "2025-2026", "492634", "25-26", "ligen", "1-bl", "RegularSeason", "done"
    )

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        g_results = await collect(
            schedule.GROUPS,
            [g_ok, g_403],
            client=client,
            land_chunk=lambda items: landed_groups.extend(
                s.key.group_id for s, _ in items
            ),
            record=group_records.extend,
        )
        m_results = await collect(
            matches.MATCHES,
            [m_ok, m_403],
            client=client,
            land_chunk=lambda items: landed_matches.extend(
                s.key.meeting_id for s, _ in items
            ),
            record=match_records.extend,
        )

    assert [r.error is None for r in g_results] == [True, False]
    assert landed_groups == ["492634"]
    assert [
        (r.endpoint, r.entity_key, r.status, r.http_status) for r in group_records
    ] == [
        (ENDPOINT_TTBL_DAMEN_GROUP, "2025-2026:492634", "succeeded", 200),
        (ENDPOINT_TTBL_DAMEN_GROUP, "2025-2026:492999", "failed", 403),
    ]
    assert group_records[0].received_count == 1

    assert [r.error is None for r in m_results] == [True, False]
    assert landed_matches == ["101"]
    assert [
        (r.endpoint, r.entity_key, r.status, r.http_status) for r in match_records
    ] == [
        (ENDPOINT_TTBL_DAMEN_MATCH, "101", "succeeded", 200),
        (ENDPOINT_TTBL_DAMEN_MATCH, "102", "failed", 403),
    ]
    assert match_records[0].received_count == 1


def test_schedule_and_matches_main_limit_validation_and_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(SystemExit) as sched_exit:
        schedule.main(["--limit", "0"])
    assert sched_exit.value.code == 2

    with pytest.raises(SystemExit) as match_exit:
        matches.main(["--limit", "0"])
    assert match_exit.value.code == 2

    seen_concurrency: list[int] = []

    def _fake_collector_main(*_args: Any, **kwargs: Any) -> int:
        seen_concurrency.append(kwargs["concurrency"](_settings()))
        assert kwargs["ingest_schema"] == "ingest_ttbl_damen"
        assert kwargs["ids_flag"] == "--seasons"
        return 0

    monkeypatch.setattr(schedule, "collector_main", _fake_collector_main)
    monkeypatch.setattr(matches, "collector_main", _fake_collector_main)

    assert schedule.main([]) == 0
    assert matches.main([]) == 0
    assert seen_concurrency == [3, 3]
