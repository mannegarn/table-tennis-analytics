"""Unit tests for Polish Superliga/Ekstraklasa discovery and collector modules."""

from __future__ import annotations

import argparse
import hashlib
from typing import Any

import httpx
import pytest
from tests.unit.test_pl_superliga_parse import (
    _INDEX_HTML,
    _MATCH_FUTURE_HTML,
    _MATCH_RICH_HTML,
    _SEASON_17_HTML,
    _TEAM_843_HTML,
    _league_html_with_sidebar,
    _player_html,
)

from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.pl_superliga_api import PlSuperligaClient
from tt_stats.core.collector import PayloadShapeError, collect
from tt_stats.core.config import Settings
from tt_stats.pl_superliga import discover, matches, players, schedule, teams
from tt_stats.pl_superliga.land import (
    LeagueTarget,
    MatchKey,
    PlayerKey,
    ScheduleKey,
    TeamKey,
)
from tt_stats.pl_superliga.parse import canonical_json_bytes


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


# --- Season CLI argument validation -----------------------------------------


def test_parse_season_arg_and_validate_season_list() -> None:
    assert discover.parse_season_arg("2025-2026") == "2025-2026"
    assert discover.parse_season_arg(" 2021-2022 ") == "2021-2022"
    assert discover.validate_season_list(["2025-2026", "2025-2026", "2024-2025"]) == [
        "2025-2026",
        "2024-2025",
    ]

    for bad in ("", "2025/2026", "2025-2027", "2012-2013", "2101-2102", "abc"):
        with pytest.raises(argparse.ArgumentTypeError):
            discover.parse_season_arg(bad)
        with pytest.raises(ValueError, match="invalid season"):
            discover.validate_season_list([bad])

    with pytest.raises(ValueError, match="cannot be empty"):
        discover.validate_season_list([])
    with pytest.raises(ValueError, match="must be a string"):
        discover.validate_season_list([2025])  # type: ignore[list-item]


# --- discover_targets & CLI main --------------------------------------------


async def test_discover_targets_filters_start_season_and_explicit_seasons() -> None:
    season_16_html = (
        _SEASON_17_HTML.replace("2025/2026", "2024/2025")
        .replace("/liga/73/", "/liga/67/")
        .replace("/liga/74/", "/liga/68/")
        .replace("/liga/75/", "/liga/69/")
    )
    season_13_html = (
        _SEASON_17_HTML.replace("2025/2026", "2021/2022")
        .replace("/liga/73/", "/liga/49/")
        .replace("/liga/74/", "/liga/50/")
        .replace("/liga/75/", "/liga/51/")
    )

    fetched_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        fetched_paths.append(request.url.path)
        if request.url.path == "/rozgrywki-ligowe/":
            return httpx.Response(200, text=_INDEX_HTML)
        if request.url.path == "/rozgrywki-ligowe/sezon/17/":
            return httpx.Response(200, text=_SEASON_17_HTML)
        if request.url.path == "/rozgrywki-ligowe/sezon/16/":
            return httpx.Response(200, text=season_16_html)
        if request.url.path == "/rozgrywki-ligowe/sezon/13/":
            return httpx.Response(200, text=season_13_html)
        return httpx.Response(404, text="not found")

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        targets, current_season = await discover.discover_targets(
            client, start_season=2021
        )

    assert current_season == "2026-2027"
    # sezon/10 (2018-2019) must NOT be fetched when start_season=2021.
    assert "/rozgrywki-ligowe/sezon/10/" not in fetched_paths
    assert [
        (t.season, t.league_id, t.division, t.is_current_season) for t in targets
    ] == [
        ("2026-2027", 79, "men_superliga", True),
        ("2026-2027", 80, "women_ekstraklasa", True),
        ("2025-2026", 73, "men_superliga", False),
        ("2025-2026", 74, "women_ekstraklasa", False),
        ("2024-2025", 67, "men_superliga", False),
        ("2024-2025", 68, "women_ekstraklasa", False),
        ("2021-2022", 49, "men_superliga", False),
        ("2021-2022", 50, "women_ekstraklasa", False),
    ]

    # Explicit past-season filter fetches only that season (no current targets).
    fetched_paths.clear()
    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        only_25, cur = await discover.discover_targets(
            client, start_season=2021, seasons=["2025-2026"]
        )
    assert cur == "2026-2027"
    assert [t.league_id for t in only_25] == [73, 74]
    assert all(not t.is_current_season for t in only_25)
    assert fetched_paths == ["/rozgrywki-ligowe/", "/rozgrywki-ligowe/sezon/17/"]

    # Unknown explicit season raises ValueError.
    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValueError, match="Unknown Polish league season"):
            await discover.discover_targets(
                client, start_season=2021, seasons=["2023-2024"]
            )


async def test_discover_targets_rejects_mismatched_season_and_duplicate_league_id() -> (
    None
):
    # sezon/17 returning 2024/2025 must fail loudly.
    wrong_season_17 = _SEASON_17_HTML.replace("2025/2026", "2024/2025")

    def handler_mismatch(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rozgrywki-ligowe/":
            return httpx.Response(200, text=_INDEX_HTML)
        return httpx.Response(200, text=wrong_season_17)

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_mismatch),
    ) as client:
        with pytest.raises(ApiPayloadError, match="expected '2025-2026'"):
            await discover.discover_targets(
                client, start_season=2021, seasons=["2025-2026"]
            )

    # Duplicate league_id across active and past season must raise ApiPayloadError.
    dup_season_17 = _SEASON_17_HTML.replace("/liga/73/", "/liga/79/")

    def handler_dup(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rozgrywki-ligowe/":
            return httpx.Response(200, text=_INDEX_HTML)
        return httpx.Response(200, text=dup_season_17)

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_dup),
    ) as client:
        with pytest.raises(ApiPayloadError, match="Duplicate league_id=79"):
            await discover.discover_targets(
                client, start_season=2021, seasons=["2026-2027", "2025-2026"]
            )

    # Invalid start_season (bool / out of range) raises ValueError.
    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_dup),
    ) as client:
        for bad_start in (True, False, 2012, 2101):
            with pytest.raises(ValueError, match="Invalid start_season"):
                await discover.discover_targets(client, start_season=bad_start)

    # Past season page with 0 in-scope leagues must fail loudly (not silently skip).
    only_lower_div_17 = _SEASON_17_HTML.replace(
        "Lotto Superliga mężczyzn", "2. liga mężczyzn"
    ).replace("Ekstraklasa kobiet", "2. liga kobiet")

    def handler_empty_past(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rozgrywki-ligowe/":
            return httpx.Response(200, text=_INDEX_HTML)
        return httpx.Response(200, text=only_lower_div_17)

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_empty_past),
    ) as client:
        with pytest.raises(ApiPayloadError, match="no in-scope top-flight leagues"):
            await discover.discover_targets(
                client, start_season=2021, seasons=["2026-2027", "2025-2026"]
            )

    # Multi-task TaskGroup HTTP error must unwrap cleanly into ApiRequestError.
    def handler_404_past(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rozgrywki-ligowe/":
            return httpx.Response(200, text=_INDEX_HTML)
        return httpx.Response(404, text="missing")

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_404_past),
    ) as client:
        with pytest.raises(ApiError):
            await discover.discover_targets(
                client, start_season=2021, seasons=["2025-2026", "2024-2025"]
            )

    # Active season also listed in menu seasons attaches its season_id cleanly.
    index_with_cur_sid = _INDEX_HTML.replace(
        '<a href="/rozgrywki-ligowe/sezon/17/">2025/2026</a>',
        '<a href="/rozgrywki-ligowe/sezon/18/">2026/2027</a>'
        '<a href="/rozgrywki-ligowe/sezon/17/">2025/2026</a>',
        1,
    )

    def handler_cur_sid(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rozgrywki-ligowe/":
            return httpx.Response(200, text=index_with_cur_sid)
        return httpx.Response(404, text="should not fetch sezon/18")

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler_cur_sid),
    ) as client:
        cur_only, _ = await discover.discover_targets(
            client, start_season=2021, seasons=["2026-2027"]
        )
    assert [(t.league_id, t.season_id) for t in cur_only] == [(79, 18), (80, 18)]


def test_discover_main_exit_codes_and_error_boundary(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample = [
        LeagueTarget(
            league_id=79,
            season_id=None,
            season="2026-2027",
            season_start_year=2026,
            division="men_superliga",
            league_name="Lotto Superliga mężczyzn",
            is_current_season=True,
        ),
        LeagueTarget(
            league_id=80,
            season_id=None,
            season="2026-2027",
            season_start_year=2026,
            division="women_ekstraklasa",
            league_name="Ekstraklasa kobiet",
            is_current_season=True,
        ),
    ]

    class _DummyConn:
        def __enter__(self) -> _DummyConn:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    async def _fake_run(**_kwargs: Any) -> tuple[list[LeagueTarget], str]:
        return sample, "2026-2027"

    monkeypatch.setattr(discover, "configure_logging", lambda: None)
    monkeypatch.setattr(discover, "get_settings", _settings)
    monkeypatch.setattr(discover, "quiet_http_logs", lambda _s: None)
    monkeypatch.setattr(discover, "_run_discover", _fake_run)
    monkeypatch.setattr(discover, "get_connection", lambda **_kw: _DummyConn())
    monkeypatch.setattr(discover, "land_league_targets", lambda *_a, **_kw: 2)

    assert discover.main([]) == 0
    assert "Discovered 2 leagues (current season: 2026-2027)" in capsys.readouterr().out

    # Landing error must stay inside main()'s error boundary and return 1.
    def _boom_land(*_a: Any, **_kw: Any) -> int:
        raise ValueError("bad landing")

    monkeypatch.setattr(discover, "land_league_targets", _boom_land)
    assert discover.main([]) == 1
    assert "bad landing" in capsys.readouterr().err

    # ApiError returns exit code 1 cleanly.
    async def _boom_api(**_kwargs: Any) -> tuple[list[LeagueTarget], str]:
        raise ApiPayloadError("pzts down")

    monkeypatch.setattr(discover, "_run_discover", _boom_api)
    assert discover.main([]) == 1
    assert "pzts down" in capsys.readouterr().err

    # Invalid --seasons / --limit arguments fail argparse with exit code 2 across CLIs.
    for cli_main in (
        discover.main,
        schedule.main,
        matches.main,
        teams.main,
        players.main,
    ):
        with pytest.raises(SystemExit) as exc:
            cli_main(["--seasons", "bad-season"])
        assert exc.value.code == 2

    for collect_main in (schedule.main, matches.main, teams.main, players.main):
        with pytest.raises(SystemExit) as exc:
            collect_main(["--limit", "0"])
        assert exc.value.code == 2


# --- Endpoint fetch (canonical JSONB SHA-256) & check_payload tests ---------


async def test_collect_hashes_canonical_jsonb_invariant_to_sidebar_churn() -> None:
    key = ScheduleKey(
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    html_variants = [
        _league_html_with_sidebar("<div>News A - Monday</div>"),
        _league_html_with_sidebar("<div>News B - Tuesday</div>"),
    ]
    hashes: list[str | None] = []

    for html in html_variants:
        transport = httpx.MockTransport(
            lambda _req, body=html: httpx.Response(200, text=body)
        )
        async with PlSuperligaClient(
            settings=_settings(), transport=transport
        ) as client:
            summaries = await collect(schedule.SCHEDULES, [key], client=client)
        assert len(summaries) == 1
        assert summaries[0].error is None
        assert summaries[0].received_count == 4
        hashes.append(summaries[0].payload_sha256)

    assert hashes[0] is not None
    assert hashes[0] == hashes[1]

    # Empty HTTP 200 shell fails cleanly with http_status=200 and error recorded.
    bad_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200, text='<div class="td-main-content"><h1 class="entry-title"></h1></div>'
        )
    )
    async with PlSuperligaClient(
        settings=_settings(), transport=bad_transport
    ) as client:
        bad_summaries = await collect(schedule.SCHEDULES, [key], client=client)
    assert bad_summaries[0].status_code == 200
    assert bad_summaries[0].error is not None
    assert bad_summaries[0].payload_sha256 is None


def test_schedule_check_payload_validation() -> None:
    key = ScheduleKey(
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    valid = {
        "league_id": 73,
        "season": "2025-2026",
        "division": "men_superliga",
        "standings": [{"team_id": 843}],
        "matches": [
            {"match_id": 7331, "is_completed": True, "is_verified_badge": True}
        ],
    }
    checked = schedule.check_payload(key, valid)
    assert checked.received_count == 1
    assert checked.error is None
    assert checked.facts == {"standings": 1}

    with pytest.raises(PayloadShapeError):
        schedule.check_payload(key, "not-a-dict")
    with pytest.raises(PayloadShapeError):
        schedule.check_payload(key, {**valid, "matches": [], "standings": []})

    # Bool league_id and duplicate match_id must fail closed.
    bad = {
        **valid,
        "league_id": True,
        "matches": [
            {"match_id": 7331, "is_completed": True, "is_verified_badge": True},
            {"match_id": 7331, "is_completed": "yes", "is_verified_badge": None},
        ],
    }
    res = schedule.check_payload(key, bad)
    assert res.error is not None
    assert "league_id mismatch" in res.error
    assert "duplicate 'match_id'" in res.error


async def test_match_fetch_and_check_payload_validation() -> None:
    key = MatchKey(
        match_id=7887,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
        schedule_is_verified_badge=True,
    )
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, text=_MATCH_RICH_HTML)
    )
    async with PlSuperligaClient(settings=_settings(), transport=transport) as client:
        summaries = await collect(matches.MATCHES, [key], client=client)
    assert summaries[0].error is None
    assert summaries[0].received_count == 5
    assert summaries[0].facts == {"verified": True}

    # Unplayed -:- tie with 0 rubbers and no tie score fails shape validation.
    future_key = MatchKey(
        match_id=8193,
        league_id=80,
        season="2026-2027",
        season_start_year=2026,
        division="women_ekstraklasa",
    )
    future_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, text=_MATCH_FUTURE_HTML)
    )
    async with PlSuperligaClient(
        settings=_settings(), transport=future_transport
    ) as client:
        future_summaries = await collect(matches.MATCHES, [future_key], client=client)
    assert future_summaries[0].error is not None
    assert "no valid completed/verified" in future_summaries[0].error

    # Full-tie walkover (3:0 tie score with 0 rubbers) is allowed.
    walkover_payload = {
        "match_id": 7887,
        "league_id": 73,
        "division": "men_superliga",
        "season": "2025-2026",
        "home_score": 3,
        "away_score": 0,
        "is_verified": True,
        "rubbers": [],
    }
    wo_checked = matches.check_payload(key, walkover_payload)
    assert wo_checked.received_count == 0
    assert wo_checked.error is None

    # 0-rubber unverified 0:0 or half-missing/bool scores must fail shape validation.
    for bad_scores in (
        {"home_score": 0, "away_score": 0, "is_verified": None},
        {"home_score": 3, "away_score": None, "is_verified": True},
        {"home_score": True, "away_score": 0, "is_verified": True},
        {"home_score": -1, "away_score": 3, "is_verified": True},
    ):
        with pytest.raises(PayloadShapeError):
            matches.check_payload(key, {**walkover_payload, **bad_scores})

    # Navbar-less wrong-league page (league_id=None, division=None, league_name set),
    # float IDs, and duplicate rubber_number must all fail closed.
    bad_checked = matches.check_payload(
        key,
        {
            **walkover_payload,
            "match_id": 7887.0,
            "league_id": None,
            "division": None,
            "league_name": "1. liga mężczyzn",
            "is_verified": "tak",
            "rubbers": [
                {
                    "rubber_number": 1,
                    "home_players": [],
                    "away_players": [],
                    "games": [],
                },
                {
                    "rubber_number": 1,
                    "home_players": [],
                    "away_players": [],
                    "games": [],
                },
            ],
        },
    )
    assert bad_checked.error is not None
    assert "match_id mismatch" in bad_checked.error
    assert "division mismatch" in bad_checked.error
    assert "duplicate 'rubber_number'" in bad_checked.error


async def test_team_and_player_fetch_and_check_payload_validation() -> None:
    team_key = TeamKey(
        team_id=843,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    team_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, text=_TEAM_843_HTML)
    )
    async with PlSuperligaClient(
        settings=_settings(), transport=team_transport
    ) as client:
        t_summaries = await collect(teams.TEAMS, [team_key], client=client)
    assert t_summaries[0].error is None
    assert t_summaries[0].received_count == 2

    # Negative teams.check_payload checks (float team_id, wrong division, dup roster).
    bad_team = teams.check_payload(
        team_key,
        {
            "team_id": 843.0,
            "team_name": "Bogoria",
            "season": "2025-2026",
            "league_id": None,
            "league_name": "1. liga mężczyzn",
            "division": None,
            "roster": [
                {"player_id": 7099, "full_name": "Gionis"},
                {"player_id": 7099, "full_name": "Gionis"},
            ],
        },
    )
    assert bad_team.error is not None
    assert "team_id mismatch" in bad_team.error
    assert "division mismatch" in bad_team.error
    assert "duplicate 'player_id'" in bad_team.error

    # Blocked landing callback rewrites summary + RunRecord with BLOCKED_LANDING_ERROR.
    recorded_runs: list[Any] = []
    async with PlSuperligaClient(
        settings=_settings(), transport=team_transport
    ) as client:
        blocked_summaries = await collect(
            teams.TEAMS,
            [team_key],
            client=client,
            land_chunk=lambda items: [s.key for s, _ in items],
            record=lambda runs: recorded_runs.extend(runs),
        )
    assert blocked_summaries[0].error is not None
    assert "overwrite guard" in blocked_summaries[0].error
    assert recorded_runs[0].status == "failed"
    assert "overwrite guard" in (recorded_runs[0].error or "")

    # Reserve-team player registered in 1. liga (league_id=75) playing up in
    # Superliga (league_id=73) during the SAME season must be accepted!
    player_key = PlayerKey(
        player_id=7082,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    reserve_player_html = _player_html(
        player_id=7082,
        h1_name_html='<span class="uppercase">Dyjas</span> <span>Jakub</span>',
        team_id=999,
        team_name="Bogoria II",
        birthdate_text="ur. 1995 (31 l.)",
        nationality="Polska",
        league_id=75,
        league_name="1. liga mężczyzn (gr. płn.)",
        season="2025/2026",
    )
    player_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, text=reserve_player_html)
    )
    landed_payloads: list[dict[str, Any]] = []

    def _capture(_summary: Any, payload: dict[str, Any]) -> None:
        landed_payloads.append(payload)

    async with PlSuperligaClient(
        settings=_settings(), transport=player_transport
    ) as client:
        p_summaries = await collect(
            players.PLAYERS,
            [player_key],
            client=client,
            land=_capture,
        )
    assert p_summaries[0].error is None
    assert p_summaries[0].received_count == 1
    assert (
        p_summaries[0].payload_sha256
        == hashlib.sha256(canonical_json_bytes(landed_payloads[0])).hexdigest()
    )

    # Wrong season or invalid birth_year fails closed on players.check_payload.
    bad_player = players.check_payload(
        player_key,
        {
            "player_id": 7082,
            "full_name": "Dyjas Jakub",
            "season": "2024-2025",
            "birth_year": True,
        },
    )
    assert bad_player.error is not None
    assert "season mismatch" in bad_player.error
    assert "invalid 'birth_year'" in bad_player.error
