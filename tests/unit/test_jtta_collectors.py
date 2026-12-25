"""Unit tests for JTTA All-Japan discovery and collector payload validators."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.jtta_api import JttaClient
from tt_stats.core.clients.jtta_routes import DEFAULT_JTTA_USER_AGENT
from tt_stats.core.collector import PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.jtta import discover as discover_mod
from tt_stats.jtta.discover import (
    discover_targets,
    parse_fiscal_year_arg,
    validate_fiscal_year_list,
)
from tt_stats.jtta.land import MatchSheetKey, TimetableKey
from tt_stats.jtta.matches import _fetch_match_sheet
from tt_stats.jtta.matches import check_payload as check_matches_payload
from tt_stats.jtta.timetables import _fetch_timetable, _validate_optional_limit
from tt_stats.jtta.timetables import check_payload as check_timetable_payload


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "jtta_max_concurrent_requests": 2,
        "jtta_start_fiscal_year": 2020,
        "jtta_user_agent": DEFAULT_JTTA_USER_AGENT,
        "user_agent": None,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


# --- CLI & list validators --------------------------------------------------


def test_parse_fiscal_year_arg_and_list_validation() -> None:
    assert parse_fiscal_year_arg(" 2025 ") == 2025
    with pytest.raises(argparse.ArgumentTypeError):
        parse_fiscal_year_arg("1999")
    with pytest.raises(argparse.ArgumentTypeError):
        parse_fiscal_year_arg("abc")

    assert validate_fiscal_year_list([2025, 2020, 2025]) == [2025, 2020]
    with pytest.raises(ValueError, match="cannot be empty"):
        validate_fiscal_year_list([])
    with pytest.raises(ValueError, match="fiscal_year"):
        validate_fiscal_year_list([True])

    assert _validate_optional_limit(None) is None
    assert _validate_optional_limit(3) == 3
    for bad in (0, -1, True, False, 1.5, "3"):
        with pytest.raises(ValueError, match="limit"):
            _validate_optional_limit(bad)  # type: ignore[arg-type]


# --- discover_targets & discover.main ---------------------------------------


async def test_discover_targets_filters_start_year_and_unwraps_errors() -> None:
    archive_html = """<html><body><ul>
      <li><a href="result2019/">2020 年 (令和元年度)</a>
      <li><a href="result2024/">2025 年 (令和6年度)</a>
      <li><a href="result2025/">2026 年 (令和7年度)</a>
    </ul></body></html>"""

    ed2024_html = """<html><nav id="navigation">
      <a href="timetable1.shtml">第1日 - 1/21</a>
      <a href="timetable5.shtml">第5日 - 1/25</a>
      <a href="timetable5.shtml">第6日 - 1/26</a>
    </nav></html>"""

    ed2025_html = """<html><nav id="navigation">
      <a href="timetable1.shtml">第1日 - 1/20</a>
      <a href="timetable5.shtml">第5日 - 1/24</a>
      <a href="timetable5.shtml">第6日 - 1/25</a>
    </nav></html>"""

    fail_2025 = False

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/AJ/":
            return httpx.Response(200, content=archive_html.encode("euc_jp"))
        if request.url.path == "/AJ/result2024/":
            return httpx.Response(200, content=ed2024_html.encode("euc_jp"))
        if request.url.path == "/AJ/result2025/":
            if fail_2025:
                return httpx.Response(404, content=b"missing")
            return httpx.Response(200, content=ed2025_html.encode("euc_jp"))
        return httpx.Response(404, content=b"not found")

    async with JttaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        editions, timetables, current_fy = await discover_targets(
            client, start_fiscal_year=2020
        )
        assert current_fy == 2025
        assert [
            (e.fiscal_year, e.event_year, e.is_current_edition) for e in editions
        ] == [
            (2024, 2025, False),
            (2025, 2026, True),
        ]
        assert len(timetables) == 4

        ed_only, tt_only, targeted_current = await discover_targets(
            client, years=[2024], start_fiscal_year=2020
        )
        assert targeted_current == 2025
        assert [e.fiscal_year for e in ed_only] == [2024]
        assert ed_only[0].is_current_edition is False
        assert len(tt_only) == 2

        with pytest.raises(ValueError, match="Unknown JTTA fiscal year"):
            await discover_targets(client, years=[2021], start_fiscal_year=2020)

        with pytest.raises(ApiPayloadError, match="No in-scope"):
            await discover_targets(client, start_fiscal_year=2030)

        # TaskGroup error unwraps cleanly to ApiRequestError (not ExceptionGroup).
        fail_2025 = True
        with pytest.raises(ApiRequestError) as exc_info:
            await discover_targets(client, start_fiscal_year=2020)
        assert exc_info.value.status_code == 404


def test_discover_main_success_and_error_boundary(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(discover_mod, "configure_logging", lambda: None)
    monkeypatch.setattr(discover_mod, "get_settings", lambda: _settings())
    monkeypatch.setattr(discover_mod, "quiet_http_logs", lambda _s: None)

    class _DummyConn:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *_a: object) -> None:
            return None

    async def _fake_run(**_kw: Any) -> tuple[list[Any], list[Any], int]:
        return [], [], 2025

    monkeypatch.setattr(discover_mod, "_run_discover", _fake_run)
    monkeypatch.setattr(discover_mod, "get_connection", lambda **_kw: _DummyConn())
    monkeypatch.setattr(
        discover_mod, "land_discovery_targets", lambda *_a, **_kw: (6, 40)
    )

    assert discover_mod.main([]) == 0
    assert "Discovered 6 editions and 40 timetables" in capsys.readouterr().out

    async def _boom(**_kw: Any) -> tuple[list[Any], list[Any], int]:
        raise ApiPayloadError("bad archive")

    monkeypatch.setattr(discover_mod, "_run_discover", _boom)
    assert discover_mod.main([]) == 1
    assert "JTTA discovery failed: bad archive" in capsys.readouterr().err


# --- _fetch_timetable & _fetch_match_sheet raw byte preservation ------------


async def test_fetch_helpers_preserve_raw_euc_jp_bytes_and_wrap_parse_errors() -> None:
    tt_html = (
        '<html><body><div id="content">'
        "<h4>第6日 - 1月25日</h4>"
        '<table class="timetable">'
        "<thead><tr><th></th><td>14:00</td></tr></thead>"
        '<tr><th>1</th><td><a href="show.cgi?MS1901">1901</a></td></tr>'
        "</table></div></body></html>"
    )
    tt_bytes = tt_html.encode("euc_jp")

    ms_html = (
        '<html><body><form action="search.cgi"></form>'
        '<table class="game">'
        '<tr><td colspan="5">男子シングルス 決勝: '
        '<a href="show.cgi?MS+MS1901">試合番号 1901</a></td></tr>'
        "<tr><td>1</td><td><dl><dt><a href='show.cgi?MS+1'>松島 輝空</a>"
        "<dd>木下グループ(神奈川)</dl></td><th>4-0</th>"
        "<td><dl><dt><a href='show.cgi?MS+2'>篠塚 大登</a>"
        "<dd>愛知工業大(愛知)</dl></td><td>2</td></tr>"
        "<tr><td>11-9<br>11-8<br>11-6<br>11-5</td></tr>"
        '<tr><td colspan="5">勝者: 松島 輝空</td></tr></table></body></html>'
    )
    ms_bytes = ms_html.encode("euc_jp")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("timetable5.shtml"):
            return httpx.Response(200, content=tt_bytes)
        if request.url.path.endswith("show.cgi"):
            return httpx.Response(200, content=ms_bytes)
        return httpx.Response(200, content=b"<html>broken</html>")

    async with JttaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        tt_resp = await _fetch_timetable(
            client, TimetableKey(fiscal_year=2025, timetable_file="timetable5.shtml")
        )
        assert tt_resp.content == tt_bytes
        assert len(tt_resp.data["slots"]) == 1

        ms_resp = await _fetch_match_sheet(
            client, MatchSheetKey(fiscal_year=2025, category="MS")
        )
        assert ms_resp.content == ms_bytes
        assert len(ms_resp.data["matches"]) == 1

        with pytest.raises(ApiPayloadError) as exc_info:
            await _fetch_timetable(
                client,
                TimetableKey(fiscal_year=2025, timetable_file="timetable1.shtml"),
            )
        assert exc_info.value.status_code == 200


# --- timetables.check_payload & matches.check_payload -----------------------


def test_timetable_check_payload_validates_key_types_and_slots() -> None:
    key = TimetableKey(fiscal_year=2025, timetable_file="timetable5.shtml")
    good: dict[str, Any] = {
        "fiscal_year": 2025,
        "event_year": 2026,
        "timetable_file": "timetable5.shtml",
        "day_headings": [{"heading": "第5日 - 1月24日", "date": "2026-01-24"}],
        "slots": [
            {
                "match_code": "MS1901",
                "category": "MS",
                "match_date": "2026-01-25",
                "start_time_jst": "14:00",
                "table_number": "1",
                "day_heading": "第6日 - 1月25日",
                "source": "table",
            }
        ],
    }
    checked = check_timetable_payload(key, good)
    assert checked.received_count == 1
    assert checked.error is None

    # Valid 0-slot page (e.g. junior-only or doubles-only day).
    checked_zero = check_timetable_payload(key, {**good, "slots": []})
    assert checked_zero.received_count == 0
    assert checked_zero.error is None

    with pytest.raises(PayloadShapeError):
        check_timetable_payload(key, [])

    assert check_timetable_payload(key, {**good, "fiscal_year": True}).error is not None
    assert (
        check_timetable_payload(key, {**good, "fiscal_year": 2025.0}).error is not None
    )
    assert (
        check_timetable_payload(
            key, {**good, "timetable_file": "timetable1.shtml"}
        ).error
        is not None
    )
    assert (
        check_timetable_payload(
            key, {**good, "slots": [{**good["slots"][0], "category": "MD"}]}
        ).error
        is not None
    )
    assert (
        check_timetable_payload(
            key, {**good, "slots": [{**good["slots"][0], "match_code": "WS2901"}]}
        ).error
        is not None
    )
    assert (
        check_timetable_payload(
            key, {**good, "slots": [good["slots"][0], good["slots"][0]]}
        ).error
        is not None
    )


def test_matches_check_payload_validates_key_types_rows_and_empty_guard() -> None:
    today = datetime.now(UTC).date()
    key = MatchSheetKey(
        fiscal_year=2025,
        category="MS",
        effective_end_date=date(2026, 1, 25),
    )
    good: dict[str, Any] = {
        "fiscal_year": 2025,
        "event_year": 2026,
        "category": "MS",
        "matches": [
            {
                "match_code": "MS1901",
                "match_number": 1901,
                "category": "MS",
                "round_label_ja": "決勝",
                "overall_score_raw": "4-0",
                "game_scores_raw": ["11-9", "11-8", "11-6", "11-5"],
            }
        ],
    }
    checked = check_matches_payload(key, good)
    assert checked.received_count == 1
    assert checked.error is None

    # Active tournament (effective_end_date >= today) allows 0 matches cleanly.
    active_key = MatchSheetKey(
        fiscal_year=2025,
        category="MS",
        effective_end_date=today + timedelta(days=2),
    )
    checked_active_zero = check_matches_payload(active_key, {**good, "matches": []})
    assert checked_active_zero.received_count == 0
    assert checked_active_zero.error is None

    # Completed/historical edition returning 0 matches must fail validation.
    completed_key = MatchSheetKey(
        fiscal_year=2020,
        category="MS",
        effective_end_date=today - timedelta(days=1),
    )
    checked_completed_zero = check_matches_payload(
        completed_key,
        {"fiscal_year": 2020, "category": "MS", "matches": []},
    )
    assert checked_completed_zero.error is not None
    assert "returned 0 matches" in checked_completed_zero.error

    with pytest.raises(PayloadShapeError):
        check_matches_payload(key, "not-a-dict")

    assert check_matches_payload(key, {**good, "fiscal_year": 2025.0}).error is not None
    assert check_matches_payload(key, {**good, "category": "WS"}).error is not None
    assert (
        check_matches_payload(
            key, {**good, "matches": [{**good["matches"][0], "match_code": "MSxyz"}]}
        ).error
        is not None
    )
    assert (
        check_matches_payload(
            key, {**good, "matches": [{**good["matches"][0], "match_number": 1902}]}
        ).error
        is not None
    )
    assert (
        check_matches_payload(
            key, {**good, "matches": [{**good["matches"][0], "game_scores_raw": []}]}
        ).error
        is not None
    )
    assert (
        check_matches_payload(
            key, {**good, "matches": [good["matches"][0], good["matches"][0]]}
        ).error
        is not None
    )
