"""Unit tests for Japan T.League discover, schedule, match, and player collectors."""

from __future__ import annotations

import hashlib
from contextlib import nullcontext
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.tleague_api import TleagueClient
from tt_stats.core.collector import PayloadShapeError, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import STATUS_FAILED, STATUS_SUCCEEDED, RunRecord
from tt_stats.tleague import discover, matches, players, schedule
from tt_stats.tleague.land import (
    MatchKey,
    MatchLandingData,
    PlayerKey,
    ScheduleKey,
    SeasonTarget,
)

_C = "\uff1a"
_LP = "\uff08"
_RP = "\uff09"

_DROPDOWN_HTML = """
<html><body>
  <select onchange="location.href='./?season='+this.value">
    <option selected="" value="2026">2026-2027</option>
    <option value="2025">2025-2026</option>
    <option value="2021">2021-2022</option>
    <option value="2020">2020-2021</option>
  </select>
</body></html>
"""

_MINI_SCHEDULE_HTML = """
<html><head><title>Ｔリーグ 2026-2027 日程</title></head><body><table>
  <tr>
    <td>2026年08月01日(土) 13:30試合開始</td>
    <td>女子</td>
    <td><a href="/team/np-mallets/">ニッペM</a></td>
    <td><b>3 - 2</b><a href="/schedule/detail.php?id=1280">詳細</a></td>
    <td><a href="/team/red-elf/">日本生命</a></td>
    <td>HOS</td>
  </tr>
</table></body></html>
"""

_MINI_MATCH_HTML = f"""
<html><head><title>試合結果{_LP}2026年8月1日{_RP} | 2026-2027</title></head><body>
<div class="container">
  <div>2026年08月01日(土)</div>
  <div>開始時間{_C}13:39</div>
</div>
<div class="container">
  <h2>第2マッチ</h2>
  <div class="row">
    <div class="col-5">
      <a href="/player/detail.php?player=30076&amp;year=2026">佐藤 瞳</a>
      <div class="display-4">3</div>
    </div>
    <div class="col-5">
      <a href="/player/detail.php?player=30055&amp;year=2026">赤江 夏星</a>
      <div class="display-4">0</div>
    </div>
    <table class="table game-data-table">
      <tr><th>佐藤</th><td>11</td><td class="serve">1</td></tr>
      <tr><th>赤江</th><td>5</td><td></td></tr>
    </table>
  </div>
</div>
</body></html>
"""

_MINI_PLAYER_HTML = """
<html><head><title>佐藤 瞳 | 2026-2027シーズン 選手</title></head><body>
  <select onchange="location.href='./detail.php?player=30076&year='+this.value">
    <option value="2026" selected>2026-2027</option>
  </select>
  <div class="player-detail-name">佐藤 瞳</div>
  <div class="player-detail-roma">Hitomi SATO</div>
</body></html>
"""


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


# --- discover ---------------------------------------------------------------


async def test_discover_seasons_filters_by_start_season_and_explicit_list() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=_DROPDOWN_HTML)

    async with TleagueClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        targets, current = await discover.discover_seasons(client, start_season=2021)
        assert current == "2026-2027"
        assert targets == [
            SeasonTarget("2026-2027", 2026, True),
            SeasonTarget("2025-2026", 2025, False),
            SeasonTarget("2021-2022", 2021, False),
        ]

        selected, _ = await discover.discover_seasons(
            client, start_season=2021, seasons=["2020-2021", "2025-2026"]
        )
        assert [t.season for t in selected] == ["2025-2026", "2020-2021"]

        with pytest.raises(ValueError, match=r"Unknown T\.League season"):
            await discover.discover_seasons(
                client, start_season=2021, seasons=["1999-2000"]
            )

        with pytest.raises(ApiPayloadError, match="matched start_season >= 2030"):
            await discover.discover_seasons(client, start_season=2030)


async def test_discover_seasons_rejects_empty_and_multi_current_dropdown() -> None:
    async with TleagueClient(
        settings=_settings(),
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="<html/>")),
    ) as client:
        with pytest.raises(ApiPayloadError, match=r"No T\.League seasons found"):
            await discover.discover_seasons(client, start_season=2021)

    multi_html = """
    <select onchange="location.href='./?season='+this.value">
      <option selected value="2026">2026-2027</option>
      <option selected value="2025">2025-2026</option>
    </select>
    """
    async with TleagueClient(
        settings=_settings(),
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, text=multi_html)),
    ) as client:
        with pytest.raises(ApiPayloadError, match="Multiple current seasons"):
            await discover.discover_seasons(client, start_season=2021)


def test_discover_main_success_and_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(discover, "configure_logging", lambda: None)
    monkeypatch.setattr(discover, "get_settings", lambda: _settings())
    monkeypatch.setattr(discover, "quiet_http_logs", lambda _s: None)

    async def _fake_run(**_kwargs: Any) -> tuple[list[SeasonTarget], str]:
        return [SeasonTarget("2026-2027", 2026, True)], "2026-2027"

    monkeypatch.setattr(discover, "_run_discover", _fake_run)
    monkeypatch.setattr(discover, "get_connection", lambda **_kw: nullcontext(object()))
    monkeypatch.setattr(discover, "land_season_targets", lambda _c, t, **_kw: len(t))

    assert discover.main([]) == 0
    assert "Discovered 1 season" in capsys.readouterr().out

    async def _boom(**_kwargs: Any) -> tuple[list[SeasonTarget], str | None]:
        raise ApiPayloadError("bad dropdown")

    monkeypatch.setattr(discover, "_run_discover", _boom)
    assert discover.main([]) == 1
    assert "bad dropdown" in capsys.readouterr().err


# --- schedule, matches, players check_payload & collect ---------------------


async def test_fetch_and_check_preserve_raw_bytes_and_parse_html() -> None:
    sched_bytes = _MINI_SCHEDULE_HTML.encode("utf-8")
    match_bytes = _MINI_MATCH_HTML.encode("utf-8")
    player_bytes = _MINI_PLAYER_HTML.encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/schedule/":
            return httpx.Response(200, content=sched_bytes)
        if request.url.path == "/schedule/detail.php":
            return httpx.Response(200, content=match_bytes)
        return httpx.Response(200, content=player_bytes)

    async with TleagueClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        s_key = ScheduleKey("2026-2027", 2026)
        s_resp = await schedule.SCHEDULES.fetch(client, s_key)
        assert s_resp.content == sched_bytes
        s_checked = schedule.check_payload(s_key, s_resp.data)
        assert s_checked.received_count == 1
        assert s_checked.error is None
        assert isinstance(s_checked.payload, dict)

        m_key = MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason")
        m_resp = await matches.MATCHES.fetch(client, m_key)
        assert m_resp.content == match_bytes
        m_checked = matches.check_payload(m_key, m_resp.data)
        assert m_checked.received_count == 1
        assert m_checked.error is None
        assert isinstance(m_checked.payload, MatchLandingData)
        assert m_checked.payload.raw_html == _MINI_MATCH_HTML

        p_key = PlayerKey("30076", "2026-2027", 2026)
        p_resp = await players.PLAYERS.fetch(client, p_key)
        assert p_resp.content == player_bytes
        p_checked = players.check_payload(p_key, p_resp.data)
        assert p_checked.received_count == 1
        assert p_checked.error is None
        assert isinstance(p_checked.payload, dict)


async def test_collect_isolates_parse_error_and_records_http_status_and_sha() -> None:
    good_bytes = _MINI_MATCH_HTML.encode("utf-8")
    bad_bytes = b"<html><title>TOP</title><body>redirected</body></html>"
    wrong_season_bytes = _MINI_MATCH_HTML.replace("2026-2027", "2024-2025").encode(
        "utf-8"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        tie_id = request.url.params.get("id")
        if tie_id == "1280":
            return httpx.Response(200, content=good_bytes)
        if tie_id == "8888":
            return httpx.Response(200, content=wrong_season_bytes)
        return httpx.Response(200, content=bad_bytes)

    landed: list[tuple[Any, Any]] = []
    recorded: list[RunRecord] = []

    k_good = MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason")
    k_bad = MatchKey("9999", "2026-2027", 2026, "W", "RegularSeason")
    k_wrong = MatchKey("8888", "2026-2027", 2026, "W", "RegularSeason")

    async with TleagueClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        summaries = await collect(
            matches.MATCHES,
            [k_good, k_bad, k_wrong],
            client=client,
            land_chunk=lambda items: landed.extend(items),
            record=lambda runs: recorded.extend(runs),
            chunk_size=10,
        )

    assert len(summaries) == 3
    assert len(landed) == 1
    assert landed[0][0].key == k_good
    assert isinstance(landed[0][1], MatchLandingData)

    by_key = {run.entity_key: run for run in recorded}
    assert by_key["1280"].status == STATUS_SUCCEEDED
    assert by_key["9999"].status == STATUS_FAILED
    assert by_key["9999"].http_status == 200
    assert by_key["9999"].payload_sha256 == hashlib.sha256(bad_bytes).hexdigest()
    assert by_key["8888"].status == STATUS_FAILED
    assert by_key["8888"].http_status == 200
    assert (
        by_key["8888"].payload_sha256 == hashlib.sha256(wrong_season_bytes).hexdigest()
    )
    assert by_key["8888"].error is not None
    assert "season mismatch" in by_key["8888"].error


def test_check_payload_rejects_invalid_shapes_and_mismatches() -> None:
    s_key = ScheduleKey("2026-2027", 2026)
    with pytest.raises(PayloadShapeError):
        schedule.check_payload(s_key, 123)
    with pytest.raises(PayloadShapeError, match="0 ties"):
        schedule.check_payload(s_key, {"ties": []})
    bad_sched = schedule.check_payload(
        s_key,
        {
            "ties": [
                {
                    "tie_id": "0123",
                    "gender": "X",
                    "stage": "Cup",
                    "is_finished": "true",
                },
                {
                    "tie_id": "0",
                    "gender": "M",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
            ]
        },
    )
    assert bad_sched.error is not None
    assert "0123" in bad_sched.error
    assert "'0'" in bad_sched.error

    m_key = MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason")
    with pytest.raises(PayloadShapeError, match="empty raw_html"):
        matches.check_payload(m_key, MatchLandingData(payload={}, raw_html="   "))
    with pytest.raises(PayloadShapeError, match="0 rubber"):
        matches.check_payload(m_key, {"tie_id": "1280", "rubbers": []})
    unplayed_only = matches.check_payload(
        m_key,
        MatchLandingData(
            payload={"tie_id": "9999", "rubbers": [{"is_played": False}]},
            raw_html="<html/>",
        ),
    )
    assert unplayed_only.error is not None
    assert "tie_id mismatch" in unplayed_only.error
    assert "0 played rubbers" in unplayed_only.error

    p_key = PlayerKey("30076", "2026-2027", 2026)
    with pytest.raises(PayloadShapeError):
        players.check_payload(p_key, [])
    bad_player = players.check_payload(p_key, {"player_id": "99999", "name_ja": " "})
    assert bad_player.error is not None
    assert "player_id mismatch" in bad_player.error
    assert "name_ja" in bad_player.error


def test_collector_mains_wire_ingest_tleague_schema_and_entity_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, Any]] = []

    def _fake_collector_main(endpoint: Any, argv: Any, **kwargs: Any) -> int:
        captured.append({"endpoint": endpoint, "argv": argv, **kwargs})
        return 0

    monkeypatch.setattr(schedule, "collector_main", _fake_collector_main)
    monkeypatch.setattr(matches, "collector_main", _fake_collector_main)
    monkeypatch.setattr(players, "collector_main", _fake_collector_main)

    assert schedule.main([]) == 0
    assert matches.main([]) == 0
    assert players.main([]) == 0

    settings = _settings(tleague_max_concurrent_requests=4)
    for call in captured:
        assert call["ingest_schema"] == "ingest_tleague"
        assert call["concurrency"](settings) == 4

    assert schedule.SCHEDULES.entity_key(ScheduleKey("2026-2027", 2026)) == "2026-2027"
    assert (
        matches.MATCHES.entity_key(
            MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason")
        )
        == "1280"
    )
    assert (
        players.PLAYERS.entity_key(PlayerKey("30076", "2026-2027", 2026))
        == "30076:2026"
    )


async def test_collect_player_falls_back_to_earlier_season() -> None:
    requested_years: list[str | None] = []
    not_found_bytes = "選手が見つかりません。".encode()
    fallback_html = (
        _MINI_PLAYER_HTML.replace("2026-2027", "2023-2024")
        .replace('value="2026"', 'value="2023"')
        .replace("player=30076", "player=30004")
        .replace("佐藤 瞳", "高橋 航太郎")
        .replace("Hitomi SATO", "Kotaro TAKAHASHI")
    )
    fallback_bytes = fallback_html.encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        requested_years.append(request.url.params.get("year"))
        if request.url.params.get("year") == "2024":
            return httpx.Response(200, content=not_found_bytes)
        return httpx.Response(200, content=fallback_bytes)

    landed: list[tuple[Any, Any]] = []
    recorded: list[RunRecord] = []
    key = PlayerKey(
        "30004",
        "2024-2025",
        2024,
        fallback_season_years=(2023, 2022),
    )

    async with TleagueClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        summaries = await collect(
            players.PLAYERS,
            [key],
            client=client,
            land_chunk=lambda items: landed.extend(items),
            record=lambda runs: recorded.extend(runs),
            chunk_size=10,
        )

    assert requested_years == ["2024", "2023"]
    assert len(summaries) == 1
    assert summaries[0].error is None
    assert summaries[0].received_count == 1
    assert len(landed) == 1
    assert landed[0][1]["season"] == "2024-2025"
    assert landed[0][1]["season_start_year"] == 2024
    assert landed[0][1]["profile_source_season"] == "2023-2024"
    assert landed[0][1]["profile_source_season_start_year"] == 2023
    assert landed[0][1]["name_ja"] == "高橋 航太郎"

    assert len(recorded) == 1
    assert recorded[0].status == STATUS_SUCCEEDED
    assert recorded[0].http_status == 200
    assert recorded[0].received_count == 1
    assert recorded[0].payload_sha256 == hashlib.sha256(fallback_bytes).hexdigest()


async def test_collect_player_isolates_fallback_parse_error_and_handles_not_found() -> (
    None
):
    not_found_bytes = "選手が見つかりません。".encode()
    empty_shell_bytes = (
        "<html><head><title>| 2023-2024シーズン 選手</title></head><body></body></html>"
    ).encode()
    redirect_bytes = b"<html><title>TOP</title><body>redirected</body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        pid = request.url.params.get("player")
        year = request.url.params.get("year")
        if pid == "30112" and year == "2023":
            return httpx.Response(200, content=redirect_bytes)
        if pid == "10147" and year == "2023":
            return httpx.Response(200, content=empty_shell_bytes)
        return httpx.Response(200, content=not_found_bytes)

    landed: list[tuple[Any, Any]] = []
    recorded: list[RunRecord] = []
    k_bad = PlayerKey("30112", "2024-2025", 2024, fallback_season_years=(2023,))
    k_missing = PlayerKey("10147", "2024-2025", 2024, fallback_season_years=(2023,))

    async with TleagueClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        summaries = await collect(
            players.PLAYERS,
            [k_bad, k_missing],
            client=client,
            land_chunk=lambda items: landed.extend(items),
            record=lambda runs: recorded.extend(runs),
            chunk_size=10,
        )

    assert len(summaries) == 2
    assert len(landed) == 1
    assert landed[0][0].key == k_missing
    assert landed[0][0].received_count == 0
    assert landed[0][1] == {
        "player_id": "10147",
        "season": "2024-2025",
        "season_start_year": 2024,
        "not_found": True,
        "attempted_season_years": [2024, 2023],
    }

    by_key = {run.entity_key: run for run in recorded}
    assert by_key["30112:2024"].status == STATUS_FAILED
    assert by_key["30112:2024"].http_status == 200
    assert (
        by_key["30112:2024"].payload_sha256
        == hashlib.sha256(redirect_bytes).hexdigest()
    )
    assert by_key["30112:2024"].error is not None
    assert "missing .player-detail-name" in by_key["30112:2024"].error

    assert by_key["10147:2024"].status == STATUS_SUCCEEDED
    assert by_key["10147:2024"].received_count == 0
    assert by_key["10147:2024"].http_status == 200
    assert (
        by_key["10147:2024"].payload_sha256
        == hashlib.sha256(empty_shell_bytes).hexdigest()
    )

    bad_sentinel = players.check_payload(
        k_missing,
        {"player_id": "99999", "not_found": True},
    )
    assert bad_sentinel.error is not None
    assert "player_id mismatch" in bad_sentinel.error


async def test_collect_player_records_failure_when_fallback_raises_http_error() -> None:
    not_found_bytes = "選手が見つかりません。".encode()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("year") == "2024":
            return httpx.Response(200, content=not_found_bytes)
        return httpx.Response(404, text="Not Found")

    landed: list[tuple[Any, Any]] = []
    recorded: list[RunRecord] = []
    key = PlayerKey("30124", "2024-2025", 2024, fallback_season_years=(2023,))

    async with TleagueClient(
        settings=_settings(), transport=httpx.MockTransport(handler)
    ) as client:
        summaries = await collect(
            players.PLAYERS,
            [key],
            client=client,
            land_chunk=lambda items: landed.extend(items),
            record=lambda runs: recorded.extend(runs),
            chunk_size=10,
        )

    assert landed == []
    assert len(summaries) == 1
    assert summaries[0].error is not None
    assert len(recorded) == 1
    assert recorded[0].entity_key == "30124:2024"
    assert recorded[0].status == STATUS_FAILED
    assert recorded[0].http_status == 404
