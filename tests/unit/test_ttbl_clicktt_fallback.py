"""Unit tests for the TTBL click-TT fallback collector."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.ttbl_damen_api import TtblDamenClient
from tt_stats.core.collector import FetchSummary, PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_CLICKTT_MATCH, RunRecord
from tt_stats.ttbl import clicktt_fallback
from tt_stats.ttbl.clicktt_fallback import (
    CLICKTT_FALLBACK_GROUPS,
    ClickTtGroupSpec,
    ClickTtMeeting,
    PendingStub,
    berlin_date_from_unix,
    check_payload,
    configured_stubs,
    normalize_team_name,
    pair_stubs_to_meetings,
    parse_schedule_meetings,
    run_fallback,
)
from tt_stats.ttbl.land import ClickTtMatchKey, MatchKey
from tt_stats.ttbl.matches import check_payload as ttbl_check_payload

_GROUP = CLICKTT_FALLBACK_GROUPS[("bundesliga", "2023-2024")]
_GROUP_PATH = "/click-tt/DTTB/23--24/ligen/TTBL_Play-offs/gruppe/444482"

#: The six real 2023-2024 play-off ties: (ttbl match_id, gameday, unix start,
#: home, away, click-TT meeting_id, click-TT ISO start).
_PLAYOFFS = [
    (
        "340f6cac-2f3e-47cb-9f6e-e03cda0ee4cd",
        23,
        1716213600,
        "TSV Bad Königshofen",
        "Borussia Düsseldorf",
        "14607634",
        "2024-05-20T14:00:00.000+00:00",
    ),
    (
        "2bd32389-f6c2-421c-97b6-36c72c7ce165",
        23,
        1716483600,
        "SV Werder Bremen",
        "1. FC Saarbrücken-TT",
        "14607635",
        "2024-05-23T17:00:00.000+00:00",
    ),
    (
        "9a223ca1-0333-4a65-8a14-acde5e8f3e7b",
        23,
        1716483600,
        "Borussia Düsseldorf",
        "TSV Bad Königshofen",
        "14607636",
        "2024-05-23T17:00:00.000+00:00",
    ),
    (
        "b485d4de-39eb-4a4c-8034-f13dc4f444ee",
        23,
        1716721200,
        "Borussia Düsseldorf",
        "TSV Bad Königshofen",
        "14607641",
        "2024-05-26T11:00:00.000+00:00",
    ),
    (
        "2d20a407-26b5-485b-913a-314a067749eb",
        23,
        1716728400,
        "1. FC Saarbrücken-TT",
        "SV Werder Bremen",
        "14607639",
        "2024-05-26T13:00:00.000+00:00",
    ),
    (
        "b6bca239-6b46-4cf9-812e-2e9949b975ae",
        24,
        1719745200,
        "Borussia Düsseldorf",
        "1. FC Saarbrücken-TT",
        "14663862",
        "2024-06-30T11:00:00.000+00:00",
    ),
]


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


def _stub(
    match_id: str,
    start: int | None,
    home: str | None,
    away: str | None,
    *,
    gameday_index: int = 23,
    season: str = "2023-2024",
    competition: str = "bundesliga",
) -> PendingStub:
    return PendingStub(
        match_id=match_id,
        competition=competition,
        season=season,
        gameday_index=gameday_index,
        home_team_name=home,
        away_team_name=away,
        start_unix_seconds=start,
    )


def _playoff_stubs() -> list[PendingStub]:
    return [
        _stub(match_id, start, home, away, gameday_index=gameday)
        for match_id, gameday, start, home, away, _, _ in _PLAYOFFS
    ]


def _meeting(meeting_id: str, iso: str, home: str, away: str) -> ClickTtMeeting:
    return ClickTtMeeting(meeting_id, datetime.fromisoformat(iso), home, away)


def _playoff_meetings() -> list[ClickTtMeeting]:
    return [
        _meeting(meeting_id, iso, home, away)
        for _, _, _, home, away, meeting_id, iso in _PLAYOFFS
    ]


def _schedule_payload() -> dict[str, Any]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for _, _, _, home, away, meeting_id, iso in _PLAYOFFS:
        buckets.setdefault(iso[:10], []).append(
            {
                "meeting_id": meeting_id,
                "date": iso,
                "team_home": home,
                "team_away": away,
                "state": "done",
            }
        )
    return {"data": {"meetings": [{day: rows} for day, rows in buckets.items()]}}


def _rubber(
    name: str,
    *,
    matches: tuple[int, int] = (0, 0),
    sets: tuple[int, int] = (0, 0),
    game_type: str = "single",
) -> dict[str, Any]:
    return {
        "match_name": name,
        "game_type": game_type,
        "matches_home": matches[0],
        "matches_guest": matches[1],
        "sets_home": sets[0],
        "sets_guest": sets[1],
    }


def _report(meeting_id: str | int, played: int = 4) -> dict[str, Any]:
    rubbers = [
        _rubber(f"{i}-{i}", matches=(1, 0), sets=(3, 1)) for i in range(1, played + 1)
    ]
    rubbers += [_rubber("D1-D1", game_type="double")] * (5 - played)
    return {"meetingId": meeting_id, "meetingReport": {"match": rubbers}}


def _key(meeting_id: str = "14607634") -> ClickTtMatchKey:
    return ClickTtMatchKey(
        meeting_id=meeting_id,
        ttbl_match_id="340f6cac-2f3e-47cb-9f6e-e03cda0ee4cd",
        competition="bundesliga",
        season="2023-2024",
        gameday_index=23,
        group_id="444482",
        group_path=_GROUP_PATH,
    )


# --- curated group + normalization -------------------------------------------


def test_curated_group_and_path() -> None:
    expected = ClickTtGroupSpec("23--24", "ligen", "TTBL_Play-offs", "444482")
    assert expected == _GROUP
    assert _GROUP.group_path == _GROUP_PATH


def test_normalize_team_name_folds_case_umlauts_and_punctuation() -> None:
    assert normalize_team_name("1. FC Saarbrücken-TT") == "1fcsaarbrueckentt"
    assert normalize_team_name("1.FC Saarbruecken TT") == "1fcsaarbrueckentt"
    assert normalize_team_name("TSV Bad Königshofen") == normalize_team_name(
        "tsv bad koenigshofen"
    )
    assert normalize_team_name("Borussia Düsseldorf") != normalize_team_name(
        "Borussia Dortmund"
    )


def test_berlin_date_uses_local_calendar_day() -> None:
    # 2024-05-19 22:30 UTC is already 2024-05-20 00:30 in Berlin (CEST).
    assert berlin_date_from_unix(1716157800).isoformat() == "2024-05-20"
    assert berlin_date_from_unix(1716213600).isoformat() == "2024-05-20"


# --- pairing -----------------------------------------------------------------


def test_pairing_maps_all_six_playoff_ties_one_to_one() -> None:
    keys = pair_stubs_to_meetings(_playoff_stubs(), _playoff_meetings(), group=_GROUP)

    assert [(k.ttbl_match_id, k.meeting_id) for k in keys] == [
        (match_id, meeting_id) for match_id, _, _, _, _, meeting_id, _ in _PLAYOFFS
    ]
    assert {k.group_id for k in keys} == {"444482"}
    assert {k.group_path for k in keys} == {_GROUP_PATH}
    assert [k.gameday_index for k in keys] == [23, 23, 23, 23, 23, 24]


def test_pairing_separates_same_timestamp_semifinals_by_teams() -> None:
    # Both 2024-05-23 semi-finals start at 17:00 UTC; input order is reversed
    # to prove the teams, not the order, decide the pairing.
    stubs = [s for s in _playoff_stubs() if s.start_unix_seconds == 1716483600]
    keys = pair_stubs_to_meetings(
        list(reversed(stubs)), _playoff_meetings(), group=_GROUP
    )
    assert {(k.ttbl_match_id, k.meeting_id) for k in keys} == {
        ("2bd32389-f6c2-421c-97b6-36c72c7ce165", "14607635"),
        ("9a223ca1-0333-4a65-8a14-acde5e8f3e7b", "14607636"),
    }


def test_pairing_uses_berlin_date_not_utc_date() -> None:
    late = _meeting("1", "2024-05-19T22:30:00+00:00", "Team A", "Team B")
    stub = _stub("ttbl-1", 1716199200, "Team A", "Team B")  # 2024-05-20 10:00Z
    keys = pair_stubs_to_meetings([stub], [late], group=_GROUP)
    assert [(k.ttbl_match_id, k.meeting_id) for k in keys] == [("ttbl-1", "1")]


def test_pairing_raises_when_a_stub_has_no_meeting() -> None:
    stubs = [*_playoff_stubs(), _stub("ghost", 1716213600, "Team X", "Team Y")]
    with pytest.raises(ValueError, match="ghost: 0 click-TT meetings"):
        pair_stubs_to_meetings(stubs, _playoff_meetings(), group=_GROUP)


def test_pairing_raises_when_home_and_away_are_swapped() -> None:
    stub = _stub("swapped", 1716213600, "Borussia Düsseldorf", "TSV Bad Königshofen")
    with pytest.raises(ValueError, match="swapped: 0 click-TT meetings"):
        pair_stubs_to_meetings([stub], _playoff_meetings(), group=_GROUP)


def test_pairing_raises_when_a_stub_matches_several_meetings() -> None:
    meetings = [
        *_playoff_meetings(),
        _meeting(
            "99999999",
            "2024-05-20T16:00:00+00:00",
            "TSV Bad Königshofen",
            "Borussia Düsseldorf",
        ),
    ]
    with pytest.raises(ValueError, match=r"340f6cac.*: 2 click-TT meetings"):
        pair_stubs_to_meetings(_playoff_stubs(), meetings, group=_GROUP)


def test_pairing_raises_when_two_stubs_claim_one_meeting() -> None:
    first, *_ = _playoff_stubs()
    duplicate = _stub(
        "dup", first.start_unix_seconds, first.home_team_name, first.away_team_name
    )
    with pytest.raises(ValueError, match="dup: click-TT meeting 14607634 already"):
        pair_stubs_to_meetings([first, duplicate], _playoff_meetings(), group=_GROUP)


def test_pairing_raises_on_missing_time_or_team_names() -> None:
    stubs = [
        _stub("no-time", None, "A", "B"),
        _stub("no-home", 1716213600, None, "B"),
    ]
    with pytest.raises(ValueError, match="no-time: missing start time") as caught:
        pair_stubs_to_meetings(stubs, _playoff_meetings(), group=_GROUP)
    assert "no-home: missing start time or team names" in str(caught.value)


def test_configured_stubs_keeps_only_curated_seasons() -> None:
    stubs = [
        _stub("a", 1, "A", "B"),
        _stub("b", 1, "A", "B", season="2024-2025"),
        _stub("c", 1, "A", "B", competition="pokal"),
    ]
    assert [s.match_id for s in configured_stubs(stubs)] == ["a"]


# --- schedule parsing --------------------------------------------------------


def test_parse_schedule_meetings_reads_rows_and_skips_unusable_ones() -> None:
    payload = _schedule_payload()
    payload["data"]["meetings"].append(
        {
            "2024-07-01": [
                {"meeting_id": None, "date": "2024-07-01T10:00:00+00:00"},
                {"meeting_id": "1", "date": "not-a-date", "team_home": "A"},
                {
                    "meeting_id": "2",
                    "date": "2024-07-01T10:00:00",  # naive: no time zone
                    "team_home": "A",
                    "team_away": "B",
                },
                {
                    "meeting_id": 3,
                    "date": "2024-07-01T10:00:00+00:00",
                    "team_home": " A ",
                    "team_away": "B",
                },
            ]
        }
    )
    meetings = parse_schedule_meetings(payload)

    assert [m.meeting_id for m in meetings] == [
        *(meeting_id for _, _, _, _, _, meeting_id, _ in _PLAYOFFS),
        "3",
    ]
    assert meetings[-1].home_team_name == "A"
    assert meetings[0].start == datetime(2024, 5, 20, 14, tzinfo=UTC)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ([], "expected schedule JSON object"),
        ({"data": None}, "missing 'data' object"),
        ({"data": {"meetings": {}}}, "missing 'data.meetings' list"),
        ({"data": {"meetings": ["x"]}}, "expected bucket object"),
        ({"data": {"meetings": [{"d": "x"}]}}, "meetings in bucket"),
    ],
)
def test_parse_schedule_meetings_rejects_bad_shapes(
    payload: object, message: str
) -> None:
    with pytest.raises(PayloadShapeError, match=message):
        parse_schedule_meetings(payload)


# --- payload validation ------------------------------------------------------


def test_check_payload_counts_only_played_rubbers() -> None:
    ok = check_payload(_key(), _report("14607634", played=4))
    assert (ok.received_count, ok.error) == (4, None)

    int_id = check_payload(_key(), _report(14607634, played=3))
    assert (int_id.received_count, int_id.error) == (3, None)

    sets_only = {
        "meetingReport": {"match": [_rubber("1-1", sets=(2, 1)), _rubber("2-2")]}
    }
    assert check_payload(_key(), sets_only).received_count == 1


def test_check_payload_fails_when_no_rubber_was_played() -> None:
    checked = check_payload(_key(), _report("14607634", played=0))
    assert checked.received_count == 0
    assert checked.error is not None
    assert "no played rubbers among 5 rows" in checked.error


def test_check_payload_flags_meeting_id_mismatch() -> None:
    checked = check_payload(_key(), _report("14607635"))
    assert checked.error is not None
    assert "meetingId mismatch" in checked.error


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (["x"], "expected match report JSON object"),
        ({"meetingReport": None}, "missing 'meetingReport' object"),
        ({"meetingReport": {"match": None}}, "rubber rows"),
        ({"meetingReport": {"match": []}}, "has no rubber rows"),
        ({"meetingReport": {"match": ["x"]}}, "row 0 is not an object"),
    ],
)
def test_check_payload_rejects_bad_shapes(payload: object, message: str) -> None:
    with pytest.raises(PayloadShapeError, match=message):
        check_payload(_key(), payload)


# --- ttbl.de matches warning -------------------------------------------------


def test_ttbl_matches_warns_on_finished_tie_with_zero_games(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl.matches")
    key = MatchKey("stub-1", "2023-2024", 23, "Finished")

    checked = ttbl_check_payload(key, {"id": "stub-1", "games": []})

    assert (checked.received_count, checked.error) == (0, None)
    warnings = [
        r for r in caplog.records if r.getMessage() == "ttbl_match_finished_empty_games"
    ]
    assert len(warnings) == 1
    extra = {
        name: getattr(warnings[0], name)
        for name in ("match_id", "season", "competition", "gameday_index")
    }
    assert extra == {
        "match_id": "stub-1",
        "season": "2023-2024",
        "competition": "bundesliga",
        "gameday_index": 23,
    }


def test_ttbl_matches_does_not_warn_when_games_exist_or_not_finished(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl.matches")
    finished = MatchKey("m-1", "2025-2026", 1, "Finished")
    live = MatchKey("m-2", "2025-2026", 1, "Live")

    ttbl_check_payload(
        finished,
        {"id": "m-1", "games": [{"index": 1, "gameState": "Finished"}]},
    )
    ttbl_check_payload(live, {"id": "m-2", "games": []})

    assert not [
        r for r in caplog.records if r.getMessage() == "ttbl_match_finished_empty_games"
    ]


# --- end to end with a mock transport ----------------------------------------


def _handler(seen: list[str], reports: dict[str, dict[str, Any]]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen.append(path)
        if "/spielplan/" in path:
            assert path.startswith(f"{_GROUP_PATH}/spielplan/")
            return httpx.Response(200, content=json.dumps(_schedule_payload()))
        if "/spielbericht/" in path:
            assert path.startswith(f"{_GROUP_PATH}/spielbericht/")
            meeting_id = path.split("/spielbericht/")[1].split("/")[0]
            return httpx.Response(200, content=json.dumps(reports[meeting_id]))
        return httpx.Response(404)

    return handler


async def test_run_fallback_pairs_fetches_lands_and_records() -> None:
    seen: list[str] = []
    reports = {
        meeting_id: _report(meeting_id) for _, _, _, _, _, meeting_id, _ in _PLAYOFFS
    }
    reports["14663862"] = _report("14663862", played=0)
    landed: list[tuple[FetchSummary[ClickTtMatchKey], Any]] = []
    recorded: list[RunRecord] = []

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(_handler(seen, reports))
    ) as client:
        results = await run_fallback(
            client,
            _playoff_stubs(),
            land_chunk=lambda items: landed.extend(items),
            record=recorded.extend,
        )

    assert sum("/spielplan/" in path for path in seen) == 1
    assert sum("/spielbericht/" in path for path in seen) == 6
    assert [r.key.meeting_id for r in results if r.error is None] == [
        "14607634",
        "14607635",
        "14607636",
        "14607641",
        "14607639",
    ]
    failed = [r for r in results if r.error is not None]
    assert [r.key.ttbl_match_id for r in failed] == [
        "b6bca239-6b46-4cf9-812e-2e9949b975ae"
    ]
    assert [s.key.meeting_id for s, _ in landed] == [
        "14607634",
        "14607635",
        "14607636",
        "14607641",
        "14607639",
    ]
    assert all(s.received_count == 4 for s, _ in landed)
    assert landed[0][1]["meetingReport"]["match"][0]["match_name"] == "1-1"
    assert {r.endpoint for r in recorded} == {ENDPOINT_TTBL_CLICKTT_MATCH}
    assert [(r.entity_key, r.status) for r in recorded] == [
        (match_id, "failed" if meeting_id == "14663862" else "succeeded")
        for match_id, _, _, _, _, meeting_id, _ in _PLAYOFFS
    ]
    assert all(r.reason == "missing_rubbers" for r in results)


async def test_run_fallback_limit_and_pairing_failure() -> None:
    seen: list[str] = []
    reports = {
        meeting_id: _report(meeting_id) for _, _, _, _, _, meeting_id, _ in _PLAYOFFS
    }
    landed: list[Any] = []

    async with TtblDamenClient(
        settings=_settings(), transport=httpx.MockTransport(_handler(seen, reports))
    ) as client:
        limited = await run_fallback(
            client,
            _playoff_stubs(),
            land_chunk=lambda items: landed.extend(items),
            record=None,
            limit=2,
        )
        assert [r.key.meeting_id for r in limited] == ["14607634", "14607635"]

        seen.clear()
        with pytest.raises(ValueError, match="ghost: 0 click-TT meetings"):
            await run_fallback(
                client,
                [*_playoff_stubs(), _stub("ghost", 1716213600, "X", "Y")],
                land_chunk=lambda items: landed.extend(items),
                record=None,
            )
        assert not any("/spielbericht/" in path for path in seen)


# --- main --------------------------------------------------------------------


class _FakeConnection:
    def __enter__(self) -> _FakeConnection:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _patch_main(monkeypatch: pytest.MonkeyPatch, stubs: list[PendingStub]) -> None:
    monkeypatch.setattr(clicktt_fallback, "configure_logging", lambda: None)
    monkeypatch.setattr(clicktt_fallback, "get_settings", _settings)
    monkeypatch.setattr(clicktt_fallback, "quiet_http_logs", lambda _s: None)
    monkeypatch.setattr(
        clicktt_fallback,
        "get_connection",
        lambda **_kwargs: _FakeConnection(),
    )
    monkeypatch.setattr(
        clicktt_fallback, "pending_stubs", lambda _conn, seasons=None: stubs
    )


def test_main_returns_zero_without_network_when_nothing_is_configured(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_main(monkeypatch, [_stub("other", 1, "A", "B", season="2024-2025")])

    def _no_client(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no client may be built when nothing is pending")

    monkeypatch.setattr(clicktt_fallback, "TtblDamenClient", _no_client)

    assert clicktt_fallback.main([]) == 0
    assert "Nothing pending" in capsys.readouterr().out


def test_main_returns_one_when_pairing_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_main(monkeypatch, _playoff_stubs())

    async def _fail(*_args: object, **_kwargs: object) -> None:
        raise ValueError("click-TT pairing failed: x")

    monkeypatch.setattr(clicktt_fallback, "run_fallback", _fail)
    assert clicktt_fallback.main(["--seasons", "2023-2024"]) == 1


def test_main_rejects_non_positive_limit_before_db_or_settings() -> None:
    with pytest.raises(SystemExit) as caught:
        clicktt_fallback.main(["--limit", "0"])
    assert caught.value.code == 2
