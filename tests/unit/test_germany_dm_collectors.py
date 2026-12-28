"""Unit tests for Germany DM discovery, collectors, and empty-overwrite guards."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.germany_dm_api import GermanyDmClient
from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.collector import FetchSummary, PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.germany_dm import discover as discover_mod
from tt_stats.germany_dm.discover import (
    discover_targets,
    parse_event_year_arg,
    validate_event_year_list,
)
from tt_stats.germany_dm.draws import _fetch_draw
from tt_stats.germany_dm.draws import check_payload as check_draw_payload
from tt_stats.germany_dm.land import (
    DrawKey,
    DrawTarget,
    EditionKey,
    EditionTarget,
    land_discovery_targets,
    land_draws_chunk,
    land_schedules_chunk,
    land_starters_chunk,
)
from tt_stats.germany_dm.schedules import _fetch_schedule
from tt_stats.germany_dm.schedules import check_payload as check_schedule_payload
from tt_stats.germany_dm.starters import _fetch_starters, _validate_optional_limit
from tt_stats.germany_dm.starters import check_payload as check_starters_payload

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "germany_dm"
_SHA = "a" * 64
_NOW = datetime(2026, 6, 8, 12, 0, tzinfo=UTC)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


# --- CLI & list validators --------------------------------------------------


def test_cli_year_and_limit_validators() -> None:
    assert parse_event_year_arg(" 2026 ") == 2026
    with pytest.raises(argparse.ArgumentTypeError):
        parse_event_year_arg("1999")
    with pytest.raises(argparse.ArgumentTypeError):
        parse_event_year_arg("bad")

    assert validate_event_year_list([2026, 2021, 2026]) == [2026, 2021]
    with pytest.raises(ValueError, match="cannot be empty"):
        validate_event_year_list([])

    assert _validate_optional_limit(None) is None
    assert _validate_optional_limit(5) == 5
    for bad in (0, -2, True, "5"):
        with pytest.raises(ValueError, match="limit"):
            _validate_optional_limit(bad)  # type: ignore[arg-type]


# --- discover_targets & discover.main ---------------------------------------


async def test_discover_targets_handles_groups_straight_ko_and_404_fallback() -> None:
    index_html = (FIXTURES / "index_excerpt.html").read_text(encoding="utf-8")
    info_2026 = (FIXTURES / "2026_turnierinfo.xml").read_text(encoding="utf-8")
    info_2021 = (FIXTURES / "2021_turnierinfo.xml").read_text(encoding="utf-8")
    type1_2026 = (FIXTURES / "2026_type_1.html").read_text(encoding="utf-8")
    ko1_2021 = (FIXTURES / "2021_ko_type_1_0_0.html").read_text(encoding="utf-8")
    ko2_2021 = (FIXTURES / "2021_ko_type_2_0_0.html").read_text(encoding="utf-8")
    type2_2026 = (
        "<html><head><title>94. NDM</title></head><body><div id='mktt_Content_up'>"
        "<a href='./group_1.html'>Gruppe A</a>"
        "<a href='./ko_type_2_0_0.html'>KO-FELD</a>"
        "</div></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/index.php"):
            return httpx.Response(200, text=index_html)
        if path.endswith("/getSubdir.php"):
            mktt_id = request.url.params.get("id")
            if mktt_id == "9bcfb68a":
                return httpx.Response(200, text="./dm_2026/index.html")
            if mktt_id == "471514ed":
                return httpx.Response(200, text="./89._dm_2021/index.html")
            return httpx.Response(404, text="not found")
        if path.endswith("/dm_2026/turnierinfo.xml"):
            return httpx.Response(
                200,
                text=info_2026,
                headers={"content-type": "application/xml"},
            )
        if path.endswith("/dm_2026/type_1.html"):
            return httpx.Response(200, text=type1_2026)
        if path.endswith("/dm_2026/type_2.html"):
            return httpx.Response(200, text=type2_2026)
        if path.endswith("/89._dm_2021/turnierinfo.xml"):
            return httpx.Response(
                200,
                text=info_2021,
                headers={"content-type": "application/xml"},
            )
        # Simulate 404 on type_1/type_2 for 2021 so discover falls back to ko_type_*.
        if path.endswith("/89._dm_2021/type_1.html") or path.endswith(
            "/89._dm_2021/type_2.html"
        ):
            return httpx.Response(404, text="missing")
        if path.endswith("/89._dm_2021/ko_type_1_0_0.html"):
            return httpx.Response(200, text=ko1_2021)
        if path.endswith("/89._dm_2021/ko_type_2_0_0.html"):
            return httpx.Response(200, text=ko2_2021)
        return httpx.Response(404, text="not found")

    async with GermanyDmClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        min_request_interval_seconds=0.0,
    ) as client:
        editions, draws, current_year = await discover_targets(
            client,
            years=[2021, 2026],
            start_year=2021,
        )
        assert current_year == 2026
        assert [(e.event_year, e.city, e.is_current_edition) for e in editions] == [
            (2021, "Bremen", False),
            (2026, "Erfurt", True),
        ]
        # 2021: 2 KO draws; 2026: 8 MS groups + 1 MS KO + 1 WS group + 1 WS KO = 11.
        draws_2021 = [d for d in draws if d.event_year == 2021]
        draws_2026 = [d for d in draws if d.event_year == 2026]
        assert len(draws_2021) == 2
        assert len(draws_2026) == 11

        # Targeted older year keeps current_event_year = 2026.
        ed_2021, _, targeted_cur = await discover_targets(
            client, years=[2021], start_year=2021
        )
        assert targeted_cur == 2026
        assert ed_2021[0].is_current_edition is False

        with pytest.raises(ValueError, match="Unknown Germany DM year"):
            await discover_targets(client, years=[2015], start_year=2021)

        with pytest.raises(ApiPayloadError, match="No in-scope"):
            await discover_targets(client, start_year=2030)


def test_discover_main_success_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discover_mod, "configure_logging", lambda: None)
    monkeypatch.setattr(discover_mod, "get_settings", lambda: _settings())
    monkeypatch.setattr(discover_mod, "quiet_http_logs", lambda _s: None)

    class _DummyConn:
        def __enter__(self) -> object:
            return object()

        def __exit__(self, *_a: object) -> None:
            return None

    async def _fake_run(**_kw: Any) -> tuple[list[Any], list[Any], int]:
        return [], [], 2026

    monkeypatch.setattr(discover_mod, "_run_discover", _fake_run)
    monkeypatch.setattr(discover_mod, "get_connection", lambda **_kw: _DummyConn())
    monkeypatch.setattr(
        discover_mod, "land_discovery_targets", lambda *_a, **_kw: (6, 60)
    )
    assert discover_mod.main([]) == 0

    async def _boom(**_kw: Any) -> tuple[list[Any], list[Any], int]:
        raise ApiPayloadError("bad mktt index")

    monkeypatch.setattr(discover_mod, "_run_discover", _boom)
    assert discover_mod.main([]) == 1


# --- Fetch helpers & payload validators -------------------------------------


async def test_fetch_helpers_preserve_raw_bytes() -> None:
    st_bytes = (FIXTURES / "2026_starters_excerpt.html").read_bytes()
    zp_bytes = (FIXTURES / "2026_zeitplan_excerpt.html").read_bytes()
    grp_bytes = (FIXTURES / "2026_group_9.html").read_bytes()
    ko_bytes = (FIXTURES / "2026_ko_type_1_0_0.html").read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/starters.html"):
            return httpx.Response(200, content=st_bytes)
        if request.url.path.endswith("/zeitplan.html"):
            return httpx.Response(200, content=zp_bytes)
        if request.url.path.endswith("/group_9.html"):
            return httpx.Response(200, content=grp_bytes)
        if request.url.path.endswith("/ko_type_1_0_0.html"):
            return httpx.Response(200, content=ko_bytes)
        return httpx.Response(404, content=b"missing")

    async with GermanyDmClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        min_request_interval_seconds=0.0,
    ) as client:
        ekey = EditionKey(
            event_year=2026,
            subdir="dm_2026",
            start_date=date(2026, 6, 5),
            effective_end_date=date(2026, 6, 7),
        )
        st_resp = await _fetch_starters(client, ekey)
        assert st_resp.content == st_bytes
        assert len(st_resp.data["players"]) == 8

        zp_resp = await _fetch_schedule(client, ekey)
        assert zp_resp.content == zp_bytes
        assert len(zp_resp.data["slots"]) == 7

        grp_resp = await _fetch_draw(
            client,
            DrawKey(
                event_year=2026,
                subdir="dm_2026",
                draw_file="group_9.html",
                category="MS",
                stage="group",
                group_label="A",
                start_date=date(2026, 6, 5),
            ),
        )
        assert grp_resp.content == grp_bytes
        assert len(grp_resp.data["matches"]) == 3

        ko_resp = await _fetch_draw(
            client,
            DrawKey(
                event_year=2026,
                subdir="dm_2026",
                draw_file="ko_type_1_0_0.html",
                category="MS",
                stage="ko",
            ),
        )
        assert ko_resp.content == ko_bytes
        assert len(ko_resp.data["matches"]) == 15


def test_check_payload_empty_completed_guards_and_validation() -> None:
    today = datetime.now(UTC).date()
    completed = EditionKey(
        event_year=2021,
        subdir="dm_2021",
        effective_end_date=today - timedelta(days=2),
    )
    active = EditionKey(
        event_year=2027,
        subdir="dm_2027",
        effective_end_date=today + timedelta(days=2),
    )

    # Completed edition with 0 starters/slots/decided matches MUST fail validation.
    assert (
        check_starters_payload(completed, {"event_year": 2021, "players": []}).error
        is not None
    )
    assert (
        check_starters_payload(active, {"event_year": 2027, "players": []}).error
        is None
    )
    assert (
        check_schedule_payload(completed, {"event_year": 2021, "slots": []}).error
        is not None
    )
    assert (
        check_schedule_payload(active, {"event_year": 2027, "slots": []}).error is None
    )

    completed_draw = DrawKey(
        event_year=2021,
        subdir="dm_2021",
        draw_file="ko_type_1_0_0.html",
        category="MS",
        stage="ko",
        effective_end_date=today - timedelta(days=2),
    )
    active_draw = DrawKey(
        event_year=2027,
        subdir="dm_2027",
        draw_file="ko_type_1_0_0.html",
        category="MS",
        stage="ko",
        effective_end_date=today + timedelta(days=2),
    )
    # Draw containing only unscored "0-0" / Scheduled stubs has 0 decided matches!
    stub_payload = {
        "event_year": 2021,
        "category": "MS",
        "stage": "ko",
        "draw_file": "ko_type_1_0_0.html",
        "matches": [
            {
                "match_key": "MS:F:M1",
                "category": "MS",
                "stage": "ko",
                "round_code": "F",
                "game_state": "Finished",
                "is_bye": False,
                "is_walkover": False,
                "overall_score_raw": "0-0",
                "game_scores_raw": ["0-0"],
            }
        ],
    }
    checked_stub = check_draw_payload(completed_draw, stub_payload)
    assert checked_stub.received_count == 0
    assert checked_stub.error is not None
    assert "0 decided matches" in checked_stub.error

    checked_active_empty = check_draw_payload(
        active_draw,
        {**stub_payload, "event_year": 2027, "matches": []},
    )
    assert checked_active_empty.received_count == 0
    assert checked_active_empty.error is None

    with pytest.raises(PayloadShapeError):
        check_draw_payload(completed_draw, [])


# --- Empty-reply overwrite protection in land.py ----------------------------


class _FakeOverwriteCursor:
    """Simulates psycopg returning=True cursor for ON CONFLICT WHERE guards."""

    def __init__(self, returning_rows: list[tuple[int] | None]) -> None:
        self._rows = returning_rows
        self._idx = 0
        self.executed_sql: list[str] = []

    def executemany(
        self,
        sql: str,
        params: Any,
        *,
        returning: bool = False,
    ) -> None:
        _ = (params, returning)
        self.executed_sql.append(sql)
        self._idx = 0

    def fetchone(self) -> tuple[int] | None:
        return self._rows[self._idx]

    def nextset(self) -> bool:
        self._idx += 1
        return self._idx < len(self._rows)

    def __enter__(self) -> _FakeOverwriteCursor:
        return self

    def __exit__(self, *_a: object) -> None:
        return None


class _FakeConnection:
    def __init__(self, returning_rows: list[tuple[int] | None]) -> None:
        self.cur = _FakeOverwriteCursor(returning_rows)

    @contextmanager
    def transaction(self) -> Any:
        yield

    def cursor(self) -> _FakeOverwriteCursor:
        return self.cur


def test_land_empty_overwrite_guards_block_zero_replies_and_validate_counts() -> None:
    ekey = EditionKey(event_year=2026, subdir="dm_2026")
    dkey = DrawKey(
        event_year=2026,
        subdir="dm_2026",
        draw_file="group_9.html",
        category="MS",
        stage="group",
        group_label="A",
    )

    # 1. Starters: blocked when DB returns None (existing row had received_count > 0).
    empty_st_summary = FetchSummary(
        key=ekey,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA,
        fetched_at=_NOW,
        error=None,
    )
    conn_blocked = _FakeConnection([None])
    blocked_st = land_starters_chunk(
        conn_blocked,  # type: ignore[arg-type]
        [(empty_st_summary, {"event_year": 2026, "players": []})],
    )
    assert blocked_st == [ekey]
    assert (
        "WHERE ingest_germany_dm.starters_raw.received_count = 0"
        in (conn_blocked.cur.executed_sql[0])
    )

    # 2. Schedules: blocked on empty reply; mismatch raises ValueError before DB write.
    conn_sched = _FakeConnection([None])
    blocked_sc = land_schedules_chunk(
        conn_sched,  # type: ignore[arg-type]
        [(empty_st_summary, {"event_year": 2026, "slots": []})],
    )
    assert blocked_sc == [ekey]
    with pytest.raises(ValueError, match="received_count"):
        land_schedules_chunk(
            conn_sched,  # type: ignore[arg-type]
            [(empty_st_summary, {"event_year": 2026, "slots": [{"a": 1}]})],
        )

    # 3. Draws: 0-0 stub has 0 decided matches -> blocked from overwriting real data.
    empty_draw_summary = FetchSummary(
        key=dkey,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA,
        fetched_at=_NOW,
        error=None,
    )
    unscored_stub = {
        "event_year": 2026,
        "matches": [
            {
                "match_key": "MS:GA:M1",
                "game_state": "Finished",
                "is_bye": False,
                "is_walkover": False,
                "overall_score_raw": "0-0",
                "game_scores_raw": ["0-0"],
            }
        ],
    }
    conn_draw = _FakeConnection([None])
    blocked_dr = land_draws_chunk(
        conn_draw,  # type: ignore[arg-type]
        [(empty_draw_summary, unscored_stub)],
    )
    assert blocked_dr == [dkey]
    assert (
        "WHERE ingest_germany_dm.draws_raw.received_count = 0"
        in (conn_draw.cur.executed_sql[0])
    )

    # Inflating received_count=1 for an unscored stub must fail loudly.
    bad_summary = FetchSummary(
        key=dkey,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA,
        fetched_at=_NOW,
        error=None,
    )
    with pytest.raises(ValueError, match="decided matches count"):
        land_draws_chunk(
            conn_draw,  # type: ignore[arg-type]
            [(bad_summary, unscored_stub)],
        )


def test_land_discovery_targets_rejects_inconsistent_batches() -> None:
    dummy_conn = _FakeConnection([])
    assert land_discovery_targets(dummy_conn, [], []) == (0, 0)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="without edition_targets"):
        land_discovery_targets(
            dummy_conn,  # type: ignore[arg-type]
            [],
            [
                DrawTarget(
                    event_year=2026,
                    draw_file="ko_type_1_0_0.html",
                    category="MS",
                    stage="ko",
                )
            ],
        )

    ed = EditionTarget(
        event_year=2026,
        mktt_id="9bcfb68a",
        subdir="dm_2026",
        edition_number=94,
        edition_label="94. NDM",
        city="Erfurt",
        start_date=date(2026, 6, 5),
        end_date=date(2026, 6, 7),
        last_updated_at=_NOW,
        is_current_edition=True,
        raw_edition={"ok": True},
    )
    with pytest.raises(ValueError, match="group_label=None"):
        land_discovery_targets(
            dummy_conn,  # type: ignore[arg-type]
            [ed],
            [
                DrawTarget(
                    event_year=2026,
                    draw_file="ko_type_1_0_0.html",
                    category="MS",
                    stage="ko",
                    group_label="A",
                )
            ],
            current_event_year=2026,
        )
