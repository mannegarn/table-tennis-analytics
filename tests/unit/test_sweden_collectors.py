"""Unit tests for the six Sweden collector modules."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import PayloadShapeError
from tt_stats.sweden import (
    discover,
    matches,
    players,
    schedule,
    sm_matches,
    sm_participants,
)
from tt_stats.sweden.land import SbtfCategoryKey, TtstatMatchKey, TtstatSeasonKey


def _season_html(
    *,
    season: str = "2025/2026",
    event: str = "Pingisligan by STIGA herrar",
    part: str = "Grundserien",
    current_page: int = 1,
    total_pages: int = 1,
    ties: list[tuple[int, str, str, str, str]] | None = None,
    expanded_tie_id: int | None = None,
) -> str:
    """Build a minimal ``ttstat.se`` season/tie HTML page."""
    rows_html: list[str] = []
    for tie_id, date_raw, home, away, score in ties or []:
        row_cls = "expanded-row" if expanded_tie_id == tie_id else ""
        rows_html.append(
            f'<tr id="team-match-row-{tie_id}" class="{row_cls}">'
            f'<td class="col-date">{date_raw}</td>'
            f'<td class="col-home">{home}</td>'
            f'<td class="col-hth"></td>'
            f'<td class="col-away">{away}</td>'
            f'<td class="col-score">{score}</td>'
            f"</tr>"
        )
        if expanded_tie_id == tie_id:
            rows_html.append(
                '<tr class="expanded-row"><td colspan="5">'
                '<table class="detail-card-table"><tbody>'
                '<tr><td class="detail-col-num"><span>1</span></td>'
                '<td class="detail-col-home">'
                '<a href="/players/100/teams">Player A</a></td>'
                '<td class="detail-col-hth"></td>'
                '<td class="detail-col-away">'
                '<a href="/players/200/teams">Player B</a></td>'
                '<td class="detail-col-result">'
                "<div>3-1</div><div>11-8, 9-11, 11-7, 11-5</div></td>"
                '<td class="detail-col-score">1-0</td></tr>'
                "</tbody></table></td></tr>"
            )
    return (
        "<html><body>"
        f'<input class="mud-input-slot" value="{season}"/>'
        f'<input class="mud-input-slot" value="{event}"/>'
        f'<input class="mud-input-slot" value="{part}"/>'
        f"<table><tbody>{''.join(rows_html)}</tbody></table>"
        f'<p class="mud-typography">Sida {current_page} av {total_pages}</p>'
        "</body></html>"
    )


def _standings_html(total_played_double: int) -> str:
    """Build a minimal 2-club standings table summing to ``total_played_double``."""
    each = total_played_double // 2
    return (
        "<html><body><table>"
        "<thead><tr><th>Pl</th><th>Lag</th><th>S</th><th>V</th></tr></thead>"
        "<tbody>"
        f"<tr><td>1</td><td>Eslöv</td><td>{each}</td><td>{each}</td></tr>"
        f"<tr><td>2</td><td>SUIF</td><td>{each}</td><td>0</td></tr>"
        "</tbody></table></body></html>"
    )


def _html_resp(html: str) -> ApiResponse:
    raw = html.encode("utf-8")
    return ApiResponse(status_code=200, content=raw, data=html)


# --- discover.py ------------------------------------------------------------


class _FakeDiscoverClient:
    """Minimal stub for ``discover_ttstat_seasons`` and ``discover_sbtf_sm``."""

    def __init__(
        self,
        *,
        club_seasons: dict[int, list[tuple[str, int, str]]],
        season_pages: dict[int, str],
        standings_pages: dict[int, str] | None = None,
        sbtf_events: list[dict[str, Any]] | None = None,
        sbtf_categories: dict[int, list[dict[str, Any]]] | None = None,
    ) -> None:
        self._club_seasons = club_seasons
        self._season_pages = season_pages
        self._standings_pages = standings_pages or {}
        self._sbtf_events = sbtf_events or []
        self._sbtf_categories = sbtf_categories or {}

    async def fetch_ttstat_team_seasons(self, club_id: int) -> ApiResponse:
        rows = self._club_seasons.get(
            club_id, [("2018/2019", 50, "Superettan / Grundserien")]
        )
        trs = "".join(
            f'<tr><td>{s_lbl}</td><td><a href="/seasons/{sid}/team-matches">'
            f"{label}</a></td></tr>"
            for s_lbl, sid, label in rows
        )
        return _html_resp(f"<html><body><table>{trs}</table></body></html>")

    async def fetch_ttstat_medalists(self) -> ApiResponse:
        return _html_resp(
            '<html><body><a href="/seasons/1/team-matches">Old</a></body></html>'
        )

    async def fetch_ttstat_season_matches(self, season_id: int) -> ApiResponse:
        if season_id not in self._season_pages:
            raise ApiPayloadError(f"missing season {season_id}")
        return _html_resp(self._season_pages[season_id])

    async def fetch_ttstat_season_standings(self, season_id: int) -> ApiResponse:
        if season_id not in self._standings_pages:
            raise ApiPayloadError(f"missing standings {season_id}")
        return _html_resp(self._standings_pages[season_id])

    async def fetch_all_sbtf_events(self) -> list[dict[str, Any]]:
        return self._sbtf_events

    async def fetch_sbtf_event_categories(self, event_id: int) -> list[dict[str, Any]]:
        return self._sbtf_categories.get(event_id, [])


def test_discover_seasons_filter_does_not_mark_old_season_current() -> None:
    """Filtering ``--seasons 2022-2023`` computes max_year across all seasons."""
    client = _FakeDiscoverClient(
        club_seasons={
            discover._SEED_CLUB_IDS[0]: [
                ("2022/2023", 101, "Pingisligan by STIGA herrar / Grundserien"),
                ("2025/2026", 202, "Pingisligan by STIGA herrar / Grundserien"),
            ]
        },
        season_pages={
            101: _season_html(
                season="2022/2023",
                ties=[(10, "2023-03-01 18:30", "Eslöv", "SUIF", "4-2")],
            ),
            202: _season_html(
                season="2025/2026",
                ties=[(20, "2026-03-01 18:30", "Eslöv", "SUIF", "4-1")],
            ),
        },
        standings_pages={101: _standings_html(2), 202: _standings_html(2)},
    )
    targets = asyncio.run(
        discover.discover_ttstat_seasons(
            client,  # type: ignore[arg-type]
            start_season=2021,
            seasons_filter={"2022-2023"},
        )
    )
    assert len(targets) == 1
    assert targets[0].season == "2022-2023"
    assert targets[0].is_current_season is False


def test_discover_keeps_prior_season_current_when_ties_still_scheduled() -> None:
    """Opening a next-season fixture shell does not freeze an unfinished season."""
    client = _FakeDiscoverClient(
        club_seasons={
            discover._SEED_CLUB_IDS[0]: [
                ("2025/2026", 202, "Pingisligan by STIGA herrar / Grundserien"),
                ("2026/2027", 303, "Pingisligan by STIGA herrar / Grundserien"),
            ]
        },
        season_pages={
            202: _season_html(
                season="2025/2026",
                ties=[(20, "2026-05-01 18:30", "Eslöv", "SUIF", "")],
            ),
            303: _season_html(
                season="2026/2027",
                ties=[(30, "2026-09-15 18:30", "Eslöv", "SUIF", "")],
            ),
        },
    )
    targets = asyncio.run(
        discover.discover_ttstat_seasons(
            client,  # type: ignore[arg-type]
            start_season=2021,
        )
    )
    by_season = {t.season: t for t in targets}
    assert by_season["2025-2026"].is_current_season is True
    assert by_season["2026-2027"].is_current_season is True


def test_discover_sbtf_sm_extracts_senior_hs_ds_only() -> None:
    """SBTF discovery retains senior Herrar/Damer Singel and skips doubles/youth."""
    client = _FakeDiscoverClient(
        club_seasons={},
        season_pages={},
        sbtf_events=[
            {
                "id": 181,
                "name": "Bordtennis-SM 2026",
                "event_start_date": "2026-03-19",
                "event_end_date": "2026-03-22",
                "event_status": 15,
            }
        ],
        sbtf_categories={
            181: [
                {
                    "id": 1001,
                    "name": "Herrar Singel",
                    "abbr": "HS",
                    "participant_type_id": 1,
                },
                {
                    "id": 1002,
                    "name": "Damer Singel",
                    "abbr": "DS",
                    "participant_type_id": 1,
                },
                {
                    "id": 1003,
                    "name": "Herrar Dubbel",
                    "abbr": "HD",
                    "participant_type_id": 2,
                },
                {
                    "id": 1004,
                    "name": "Herrjuniorer 20",
                    "abbr": "HJ20",
                    "participant_type_id": 1,
                },
            ]
        },
    )
    events, cats = asyncio.run(
        discover.discover_sbtf_sm(client, min_year=2021)  # type: ignore[arg-type]
    )
    assert [e.event_id for e in events] == [181]
    assert [(c.event_category_id, c.gender_category) for c in cats] == [
        (1001, "men"),
        (1002, "women"),
    ]


# --- schedule.py ------------------------------------------------------------


class _FakeScheduleClient:
    """Stub for ``fetch_full_season_schedule`` exercising multi-page + gap probes."""

    def __init__(self, season_page: str, tie_pages: dict[int, str]) -> None:
        self._season_page = season_page
        self._tie_pages = tie_pages

    async def fetch_ttstat_season_matches(self, _season_id: int) -> ApiResponse:
        return _html_resp(self._season_page)

    async def fetch_ttstat_team_match(self, tie_id: int) -> ApiResponse:
        if tie_id not in self._tie_pages:
            raise ApiPayloadError(f"no tie {tie_id}")
        return _html_resp(self._tie_pages[tie_id])


def test_schedule_collects_multipage_and_interleaved_gap_pages() -> None:
    """Outward + Phase 2 interleaved-gap probing finds all 3 pages cleanly."""
    p1 = _season_html(
        current_page=1,
        total_pages=3,
        ties=[(100, "2026-03-10 18:30", "Eslöv", "SUIF", "4-2")],
    )
    p2 = _season_html(
        current_page=2,
        total_pages=3,
        ties=[(101, "2026-03-01 18:30", "Halmstad", "Rekord", "4-1")],
    )
    # Sibling division spans 90..99 with our interleaved Page 3 hidden at tie 95.
    sibling = _season_html(
        event="Pingisligan by STIGA damer",
        current_page=1,
        total_pages=1,
        ties=[
            (90, "2026-02-01 13:00", "Eslöv D", "Köping", "4-0"),
            (99, "2026-02-15 13:00", "Eslöv D", "Halmstad D", "4-2"),
        ],
    )
    p3 = _season_html(
        current_page=3,
        total_pages=3,
        ties=[(95, "2026-02-10 18:30", "Spårvägen", "Kosta", "0-0 (w.o.)")],
    )
    client = _FakeScheduleClient(
        season_page=p1,
        tie_pages={
            100: p1,
            101: p2,
            99: sibling,
            90: sibling,
            95: p3,
        },
    )
    key = TtstatSeasonKey(
        season_id=773,
        season="2025-2026",
        season_start_year=2025,
        gender_scope="M",
        phase="regular",
        event_label="Pingisligan by STIGA herrar",
        part_label="Grundserien",
        expected_ties_count=3,
    )
    resp = asyncio.run(
        schedule.fetch_full_season_schedule(client, key)  # type: ignore[arg-type]
    )
    checked = schedule.check_payload(key, resp.data)
    assert checked.error is None
    assert checked.received_count == 3
    assert resp.data["discovered_pages"] == 3
    assert resp.data["finished_count"] == 2
    assert resp.data["walkover_count"] == 1


def test_schedule_check_payload_rejects_incomplete_pages_and_missing_ties() -> None:
    """``check_payload`` flags incomplete pagination or missing completed ties."""
    key = TtstatSeasonKey(
        season_id=101,
        season="2021-2022",
        season_start_year=2021,
        gender_scope="F",
        phase="regular",
        event_label="Pingisligan by STIGA damer",
        part_label="Grundserien",
        expected_ties_count=30,
    )
    bad_pages = schedule.check_payload(
        key,
        {
            "ties": [],
            "total_pages": 2,
            "discovered_pages": 1,
            "finished_count": 20,
            "walkover_count": 0,
        },
    )
    assert bad_pages.error is not None
    assert "Incomplete pagination" in bad_pages.error

    short_ties = schedule.check_payload(
        key,
        {
            "ties": [{}] * 29,
            "total_pages": 2,
            "discovered_pages": 2,
            "finished_count": 29,
            "walkover_count": 0,
        },
    )
    assert short_ties.error is not None

    # Finished + walkover reaching expected passes cleanly.
    ok = schedule.check_payload(
        key,
        {
            "ties": [{}] * 30,
            "total_pages": 2,
            "discovered_pages": 2,
            "finished_count": 29,
            "walkover_count": 1,
        },
    )
    assert ok.error is None


# --- matches.py, players.py, sm_matches.py, sm_participants.py --------------


def test_matches_fetch_and_check_payload() -> None:
    """``fetch_tie_scorecard`` attaches rubbers and rejects missing tie headers."""

    class _Client:
        async def fetch_ttstat_team_match(self, tie_id: int) -> ApiResponse:
            return _html_resp(
                _season_html(
                    ties=[(tie_id, "2026-03-01 18:30", "Eslöv", "SUIF", "4-2")],
                    expanded_tie_id=tie_id,
                )
            )

    key = TtstatMatchKey(
        tie_id=7731,
        season_id=773,
        season="2025-2026",
        season_start_year=2025,
        gender_scope="M",
        phase="regular",
        schedule_home_score=4,
        schedule_away_score=2,
    )
    resp = asyncio.run(
        matches.fetch_tie_scorecard(_Client(), key)  # type: ignore[arg-type]
    )
    checked = matches.check_payload(key, resp.data)
    assert checked.error is None
    assert checked.received_count == 1

    with pytest.raises(PayloadShapeError, match="tie_id mismatch"):
        matches.check_payload(key, {"tie_id": 9999, "rubbers": []})


def test_players_check_payload_guards_id_and_name() -> None:
    """``players.check_payload`` validates player_id match and non-blank full_name."""
    assert (
        players.check_payload(
            4603, {"player_id": 4603, "full_name": "Truls Möregårdh"}
        ).received_count
        == 1
    )

    with pytest.raises(PayloadShapeError, match="player_id mismatch"):
        players.check_payload(4603, {"player_id": 999, "full_name": "Wrong"})

    with pytest.raises(PayloadShapeError, match="Missing full_name"):
        players.check_payload(4603, {"player_id": 4603, "full_name": "   "})


def test_sm_matches_check_payload_rejects_cross_category_rows() -> None:
    """Cross-category match leakage raises ``PayloadShapeError``."""
    key = SbtfCategoryKey(
        event_category_id=1001,
        event_id=181,
        event_year=2026,
        gender_category="men",
    )
    assert (
        sm_matches.check_payload(
            key, [{"id": 1, "event_category_id": 1001}]
        ).received_count
        == 1
    )

    with pytest.raises(PayloadShapeError, match="Cross-category"):
        sm_matches.check_payload(key, [{"id": 1, "event_category_id": 1002}])


def test_sm_participants_check_payload_rejects_cross_event_rows() -> None:
    """Cross-event participant leakage raises ``PayloadShapeError``."""
    assert (
        sm_participants.check_payload(
            181, {"participants": [{"id": 1, "event_id": 181}]}
        ).received_count
        == 1
    )

    with pytest.raises(PayloadShapeError, match="Cross-event"):
        sm_participants.check_payload(
            181, {"participants": [{"id": 1, "event_id": 150}]}
        )
