"""Unit tests for DTTB click-TT HTML parsers (groupPage & groupMeetingReport)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ttbl_damen_clicktt_parser import (
    parse_clicktt_group_page,
    parse_clicktt_meeting_report,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "ttbl_damen"


def _fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


# --- Real groupPage HTML fixtures -------------------------------------------


def test_parse_group_page_regular_season_2026_2027() -> None:
    payload = parse_clicktt_group_page(
        _fixture("group_page_518223_2026_2027_regular.html"),
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    json.dumps(payload)

    assert payload["schema_version"] == 1
    assert payload["source"] == "click_tt"
    assert payload["season"] == "2026-2027"
    assert payload["competition_type"] == "ligen"
    assert payload["group_id"] == "518223"
    assert payload["championship"] == "DTTB 26/27"
    assert "1. Bundesliga Damen" in payload["title"]

    teams = payload["teams"]
    assert len(teams) == 8
    weinheim = teams[0]
    assert weinheim["teamtable_id"] == "4296938"
    assert weinheim["team_name"] == "TTC 1946 Weinheim"
    assert weinheim["rank"] == 1
    assert weinheim["meetings_played"] == 7
    assert (weinheim["wins"], weinheim["draws"], weinheim["losses"]) == (6, 1, 0)
    assert (weinheim["rubbers_for"], weinheim["rubbers_against"]) == (41, 13)
    assert weinheim["rubbers_diff"] == 28
    assert (weinheim["points_for"], weinheim["points_against"]) == (13, 1)
    assert weinheim["page_state"] == "rueckrunde"

    langenselbold = next(t for t in teams if t["team_name"] == "TG 1953 Langenselbold")
    assert langenselbold["rubbers_diff"] == -5

    meetings = payload["meetings"]
    assert len(meetings) == 56
    done = [m for m in meetings if m["state"] == "done"]
    scheduled = [m for m in meetings if m["state"] == "scheduled"]
    assert len(done) == 28
    assert len(scheduled) == 28
    assert all(m["meeting_id"] is not None for m in done)
    assert all(m["meeting_id"] is None for m in scheduled)
    assert all(
        m["home_teamtable_id"] is not None and m["away_teamtable_id"] is not None
        for m in meetings
    )

    # Row 0 & Row 1 verify same-date carryover (tabelle-rowspan) and CEST -> UTC
    m0 = meetings[0]
    assert m0["meeting_id"] == "16050606"
    assert m0["weekday_raw"] == "So"
    assert m0["date_raw"] == "20.09.2026"
    assert m0["date_iso"] == "2026-09-20"
    assert m0["time_raw"] == "14:00"
    assert m0["start_date_local"] == "2026-09-20T14:00:00"
    assert m0["start_date_utc"] == "2026-09-20T12:00:00+00:00"
    assert m0["home_club_id"] == "20726"
    assert m0["hall_label"] == "(2)"
    assert (m0["matches_home"], m0["matches_away"]) == (6, 4)
    assert m0["is_approved"] is True
    assert m0["is_meeting_complete"] is True

    m1 = meetings[1]
    assert m1["meeting_id"] == "16050605"
    assert m1["weekday_raw"] == "So"
    assert m1["date_raw"] == "20.09.2026"
    assert m1["time_raw"] == "15:00"
    assert m1["start_date_utc"] == "2026-09-20T13:00:00+00:00"
    assert m1["home_club_id"] == "592"
    assert m1["home_team_name"] == "TG 1953 Langenselbold"
    assert m1["away_team_name"] == "ESV Weil"

    # Verify relocation flags (v, t/v, h/v) are split cleanly from HH:MM
    rescheduled = [m for m in meetings if m["reschedule_flag"] is not None]
    assert len(rescheduled) >= 5
    flags = {m["reschedule_flag"] for m in rescheduled}
    assert {"v", "t/v", "h/v"}.issubset(flags)
    for m in rescheduled:
        assert m["time_raw"] is not None
        assert ":" in m["time_raw"]
        assert " " not in m["time_raw"]
        assert m["start_date_utc"] is not None
        assert m["reschedule_title"] is not None

    # Scheduled future tie (CET +01:00 in January)
    future = scheduled[0]
    assert future["date_iso"] == "2027-01-08"
    assert future["time_raw"] == "20:00"
    assert future["start_date_utc"] == "2027-01-08T19:00:00+00:00"
    assert future["score_raw"] is None
    assert future["matches_home"] is None
    assert future["is_meeting_complete"] is False


def test_parse_group_page_playoff_reversed_table_order_and_rounds() -> None:
    payload = parse_clicktt_group_page(
        _fixture("group_page_512477_2025_2026_playoff.html"),
        season="2025-2026",
        competition_type="ligen",
        group_id="512477",
        championship="DTTB 25/26",
    )
    json.dumps(payload)

    assert len(payload["teams"]) == 4
    assert all(t["teamtable_id"] is not None for t in payload["teams"])
    assert all(t["rank"] is None for t in payload["teams"])

    meetings = payload["meetings"]
    assert len(meetings) == 6
    assert [m["round_name"] for m in meetings] == [
        "Finale",
        "Finale",
        "Halbfinale",
        "Halbfinale",
        "Halbfinale",
        "Halbfinale",
    ]
    assert [m["match_number"] for m in meetings] == ["5", "6", "1", "2", "3", "4"]
    # Two-pass parse ensures teamtable_ids resolve even though schedule came first.
    assert all(
        m["home_teamtable_id"] is not None and m["away_teamtable_id"] is not None
        for m in meetings
    )
    # Date carryover within Halbfinale (17.04.2026 shared by Nr. 1 & 2)
    assert meetings[2]["date_iso"] == "2026-04-17"
    assert meetings[3]["date_iso"] == "2026-04-17"
    assert meetings[3]["time_raw"] == "19:30"


def test_parse_group_page_pokal_quali_populated_and_empty() -> None:
    populated = parse_clicktt_group_page(
        _fixture("group_page_493099_2025_2026_pokal_quali.html"),
        season="2025-2026",
        competition_type="pokalspiele",
        group_id="493099",
        championship="DTTB Pokal 25/26",
    )
    assert len(populated["teams"]) == 3
    assert len(populated["meetings"]) == 3
    assert all(m["state"] == "done" for m in populated["meetings"])
    assert [m["date_iso"] for m in populated["meetings"]] == [
        "2026-01-10",
        "2026-01-10",
        "2026-01-10",
    ]
    assert all(
        m["home_teamtable_id"] is not None and m["away_teamtable_id"] is not None
        for m in populated["meetings"]
    )

    empty = parse_clicktt_group_page(
        _fixture("group_page_518229_2026_2027_pokal_quali_empty.html"),
        season="2026-2027",
        competition_type="pokalspiele",
        group_id="518229",
        championship="DTTB Pokal 26/27",
    )
    assert len(empty["teams"]) == 3
    assert empty["meetings"] == []


def test_parse_group_page_pokal_final_four_with_blank_ort() -> None:
    payload = parse_clicktt_group_page(
        _fixture("group_page_493100_2025_2026_pokal_ff.html"),
        season="2025-2026",
        competition_type="pokalspiele",
        group_id="493100",
        championship="DTTB Pokal 25/26",
    )
    assert len(payload["teams"]) == 4
    assert len(payload["meetings"]) == 3
    final_tie = payload["meetings"][2]
    assert final_tie["meeting_id"] == "15808624"
    assert final_tie["home_club_id"] is None
    assert final_tie["hall_label"] is None
    assert final_tie["date_iso"] == "2026-01-11"
    assert final_tie["time_raw"] == "15:20"
    assert (final_tie["matches_home"], final_tie["matches_away"]) == (0, 3)


# --- Real groupMeetingReport HTML fixtures ----------------------------------


def test_parse_meeting_report_liga_full() -> None:
    payload = parse_clicktt_meeting_report(
        _fixture("meeting_report_16050605_liga.html"),
        meeting_id="16050605",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    json.dumps(payload)

    assert payload["schema_version"] == 1
    assert payload["source"] == "click_tt"
    assert payload["meeting_id"] == "16050605"
    assert payload["is_login_gated"] is False
    assert payload["is_stub_unplayed"] is False
    assert payload["has_rubber_table"] is True

    hdr = payload["header"]
    assert hdr["championship_label"] == "Deutscher Tischtennis-Bund 2026/27"
    assert hdr["group_name"] == "1. Bundesliga Damen"
    assert hdr["home_team_name"] == "TG 1953 Langenselbold"
    assert hdr["away_team_name"] == "ESV Weil"
    assert hdr["home_club_id"] == "592"
    assert hdr["away_club_id"] == "1352"
    assert hdr["date_raw"] == "20.09.2026"
    assert hdr["date_iso"] == "2026-09-20"
    assert hdr["scheduled_time_raw"] == "15:00"
    assert hdr["start_time_raw"] == "15:00"
    assert hdr["end_time_raw"] == "17:59"
    assert hdr["start_date_local"] == "2026-09-20T15:00:00"
    assert hdr["start_date_utc"] == "2026-09-20T13:00:00+00:00"
    assert hdr["end_date_local"] == "2026-09-20T17:59:00"
    assert hdr["end_date_utc"] == "2026-09-20T15:59:00+00:00"
    assert hdr["spectators"] == 290
    assert hdr["is_approved"] is True
    assert hdr["remarks_raw"] is None
    assert hdr["pdf_href"] is not None
    assert "MeetingReportTTFOP" in hdr["pdf_href"]
    assert hdr["totals"] == {
        "balls_home": 315,
        "balls_guest": 292,
        "sets_home": 19,
        "sets_guest": 14,
        "matches_home": 6,
        "matches_guest": 2,
    }

    rubbers = payload["rubbers"]
    assert len(rubbers) == 10
    assert [r["rubber_index"] for r in rubbers] == list(range(1, 11))
    assert [r["match_name"] for r in rubbers] == [
        "D1-D1",
        "D2-D2",
        "1-2",
        "2-1",
        "3-4",
        "4-3",
        "1-1",
        "2-2",
        "3-3",
        "4-4",
    ]
    assert [r["game_type"] for r in rubbers[:3]] == ["double", "double", "single"]

    r1 = rubbers[0]
    assert r1["home_players"] == [
        {
            "person_id": "2125993",
            "club_id": "592",
            "firstname": "Sally",
            "lastname": "Moyland",
            "raw_name": "Moyland, Sally",
            "is_absent": False,
        },
        {
            "person_id": "1221338",
            "club_id": "592",
            "firstname": "Sophia",
            "lastname": "Klee",
            "raw_name": "Klee, Sophia",
            "is_absent": False,
        },
    ]
    assert (r1["set1_home"], r1["set1_guest"]) == (11, 5)
    assert (r1["set2_home"], r1["set2_guest"]) == (11, 2)
    assert (r1["set3_home"], r1["set3_guest"]) == (11, 5)
    assert r1["set4_home"] is None
    assert (r1["games_home"], r1["games_guest"]) == (33, 12)
    assert (r1["sets_home"], r1["sets_guest"]) == (3, 0)
    assert (r1["matches_home"], r1["matches_guest"]) == (1, 0)
    assert r1["is_played"] is True

    # Unplayed rubbers 9 & 10 remain present with is_played=False
    assert rubbers[8]["is_played"] is False
    assert rubbers[8]["sets_home"] is None
    assert rubbers[8]["games_home"] is None
    assert rubbers[9]["is_played"] is False


def test_parse_meeting_report_doubles_absent_slot() -> None:
    payload = parse_clicktt_meeting_report(
        _fixture("meeting_report_16050627_doubles_absent.html"),
        meeting_id="16050627",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    r2 = payload["rubbers"][1]
    assert r2["rubber_index"] == 2
    assert r2["match_name"] == "D2-D2"
    assert r2["game_type"] == "double"
    assert r2["home_wo"] is False
    assert r2["guest_wo"] is True
    assert r2["away_players"] == [
        {
            "person_id": "1503529",
            "club_id": "20726",
            "firstname": "Annett",
            "lastname": "Kaufmann",
            "raw_name": "Kaufmann, Annett",
            "is_absent": False,
        },
        {
            "person_id": None,
            "club_id": None,
            "firstname": None,
            "lastname": "nicht anwesend",
            "raw_name": "nicht anwesend",
            "is_absent": True,
        },
    ]
    assert (r2["set1_home"], r2["set1_guest"]) == (11, 4)
    assert (r2["set2_home"], r2["set2_guest"]) == (11, 8)
    assert (r2["set3_home"], r2["set3_guest"]) == (11, 6)
    assert r2["is_played"] is True


def test_parse_meeting_report_singles_absent_slot() -> None:
    payload = parse_clicktt_meeting_report(
        _fixture("meeting_report_15838448_singles_absent.html"),
        meeting_id="15838448",
        season="2025-2026",
        competition_type="ligen",
        group_id="512477",
        championship="DTTB 25/26",
    )
    r7 = payload["rubbers"][6]
    assert r7["rubber_index"] == 7
    assert r7["match_name"] == "1-1"
    assert r7["game_type"] == "single"
    assert r7["home_wo"] is False
    assert r7["guest_wo"] is True
    assert r7["home_players"][0]["person_id"] == "2858751"
    assert r7["away_players"] == [
        {
            "person_id": None,
            "club_id": None,
            "firstname": None,
            "lastname": "nicht anwesend",
            "raw_name": "nicht anwesend",
            "is_absent": True,
        }
    ]
    assert (r7["set1_home"], r7["set1_guest"]) == (11, 0)
    assert (r7["set2_home"], r7["set2_guest"]) == (11, 0)
    assert (r7["set3_home"], r7["set3_guest"]) == (11, 0)
    assert (r7["sets_home"], r7["sets_guest"]) == (3, 0)
    assert (r7["matches_home"], r7["matches_guest"]) == (1, 0)


def test_parse_meeting_report_pokal_played_doubles_and_3_0() -> None:
    played_d1 = parse_clicktt_meeting_report(
        _fixture("meeting_report_15808425_pokal_doubles.html"),
        meeting_id="15808425",
        season="2025-2026",
        competition_type="pokalspiele",
        group_id="493100",
        championship="DTTB Pokal 25/26",
    )
    assert len(played_d1["rubbers"]) == 5
    assert [r["match_name"] for r in played_d1["rubbers"]] == [
        "1-2",
        "2-1",
        "3-3",
        "1-1",
        "D1-D1",
    ]
    assert played_d1["rubbers"][4]["game_type"] == "double"
    assert played_d1["rubbers"][4]["is_played"] is True
    assert played_d1["header"]["totals"] == {
        "balls_home": 190,
        "balls_guest": 207,
        "sets_home": 8,
        "sets_guest": 13,
        "matches_home": 2,
        "matches_guest": 3,
    }

    sweep = parse_clicktt_meeting_report(
        _fixture("meeting_report_15808624_pokal_3_0.html"),
        meeting_id="15808624",
        season="2025-2026",
        competition_type="pokalspiele",
        group_id="493100",
        championship="DTTB Pokal 25/26",
    )
    assert len(sweep["rubbers"]) == 5
    assert [r["is_played"] for r in sweep["rubbers"]] == [
        True,
        True,
        True,
        False,
        False,
    ]
    assert sweep["rubbers"][4]["match_name"] == "D1-D1"
    assert len(sweep["rubbers"][4]["home_players"]) == 2
    assert len(sweep["rubbers"][4]["away_players"]) == 2


def test_parse_meeting_report_future_stub_and_login_gated() -> None:
    stub = parse_clicktt_meeting_report(
        _fixture("meeting_report_16391166_future_stub.html"),
        meeting_id="16391166",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    assert stub["is_stub_unplayed"] is True
    assert stub["is_login_gated"] is False
    assert stub["has_rubber_table"] is False
    assert stub["rubbers"] == []
    assert stub["header"]["home_team_name"] == "ttc berlin eastside"
    assert stub["header"]["away_team_name"] == "TTG Bingen/Münster-Sarmsheim"
    assert stub["header"]["spectators"] is None
    assert stub["header"]["is_approved"] is False
    assert stub["header"]["totals"]["matches_home"] == 0
    assert stub["header"]["totals"]["matches_guest"] == 0
    assert stub["header"]["start_date_utc"] == "2027-01-08T19:00:00+00:00"

    gated = parse_clicktt_meeting_report(
        _fixture("meeting_report_14907212_login_gated.html"),
        meeting_id="14907212",
        season="2024-2025",
        competition_type="ligen",
        group_id="466540",
        championship="DTTB 24/25",
    )
    assert gated["is_login_gated"] is True
    assert gated["is_stub_unplayed"] is False
    assert gated["has_rubber_table"] is False
    assert gated["rubbers"] == []
    assert gated["header"]["totals"] is None
    assert gated["header"]["home_team_name"] == "SV DJK Kolbermoor"
    assert gated["header"]["away_team_name"] == "TSV Dachau 65"
    assert gated["header"]["date_iso"] == "2024-10-26"


# --- Synthetic edge cases ---------------------------------------------------


def test_parse_group_page_synthetic_na_w_neutral_venue_blank_zeit_and_spacers() -> None:
    html = """
    <html><body><div id="content">
      <h1>Deutscher Tischtennis-Bund 2023/24 Play-Off</h1>
      <table class="result-set">
        <tr><td colspan="12">Finale</td></tr>
        <tr><td colspan="12">&nbsp;</td></tr>
        <tr>
          <th>Tag</th><th>Datum</th><th>Zeit</th><th>Ort</th><th>Nr.</th>
          <th>Heimmannschaft</th><th>Gastmannschaft</th><th>Spiele</th>
          <th></th><th></th><th></th>
        </tr>
        <tr>
          <td>So</td><td>30.06.2024</td><td>13:00</td>
          <td><span title="Süwag Energie ARENA, Frankfurt">(H)</span></td>
          <td>116</td><td>Team Alpha</td><td>Team Beta</td>
          <td><span>6:0</span></td>
          <td title="Mannschaft nicht angetreten">NA&nbsp;</td>
          <td>Note A</td>
          <td><img alt="Spielbericht genehmigt" title="Spielbericht genehmigt"/></td>
        </tr>
        <tr>
          <td>Mo</td><td>01.07.2024</td><td>&nbsp;</td>
          <td></td>
          <td>117</td><td>Team Beta</td><td>Team Alpha</td>
          <td><span>0:6</span></td>
          <td title="Wertung gegen Mannschaft">W&nbsp;</td>
          <td></td>
          <td></td>
        </tr>
        <tr>
          <td>Di</td><td>02.07.2024</td><td>18:00</td>
          <td></td>
          <td>118</td><td>Team Alpha</td><td>Team Beta</td>
          <td><span>0:0</span></td>
          <td></td><td></td><td></td>
        </tr>
      </table>
      <table class="result-set">
        <tr><th>Mannschaft</th></tr>
        <tr><td><a href="/wa/teamPortrait?teamtable=101">Team Alpha</a></td></tr>
        <tr><td><a href="/wa/teamPortrait?teamtable=102">Team Beta</a></td></tr>
      </table>
    </div></body></html>
    """
    payload = parse_clicktt_group_page(
        html,
        season="2023-2024",
        competition_type="ligen",
        group_id="444485",
        championship="DTTB 23/24",
    )
    meetings = payload["meetings"]
    assert len(meetings) == 3

    # Blank spacer row did NOT overwrite round_name="Finale"
    assert [m["round_name"] for m in meetings] == ["Finale", "Finale", "Finale"]

    # Row 1: NA walkover + neutral venue (H)
    m0 = meetings[0]
    assert m0["hall_label"] == "(H)"
    assert m0["neutral_venue"] == "Süwag Energie ARENA, Frankfurt"
    assert m0["home_club_id"] is None
    assert m0["status_flag"] == "NA"
    assert m0["team_home_wo"] is False
    assert m0["team_guest_wo"] is True
    assert m0["is_forfeit_or_ruling"] is True
    assert m0["note_raw"] == "Note A"
    assert m0["is_approved"] is True
    assert m0["state"] == "done"
    assert (m0["home_teamtable_id"], m0["away_teamtable_id"]) == ("101", "102")

    # Row 2: W ruling (not WO) + blank Zeit
    m1 = meetings[1]
    assert m1["date_iso"] == "2024-07-01"
    assert m1["time_raw"] is None
    assert m1["start_date_local"] is None
    assert m1["start_date_utc"] is None
    assert m1["status_flag"] == "W"
    assert m1["team_home_wo"] is False
    assert m1["team_guest_wo"] is False
    assert m1["is_forfeit_or_ruling"] is True
    assert m1["state"] == "done"

    # Row 3: 0:0 without meeting_id or status_flag stays scheduled
    m2 = meetings[2]
    assert m2["state"] == "scheduled"
    assert m2["is_meeting_complete"] is False


def test_parse_meeting_report_synthetic_edge_cases(
    caplog: pytest.LogCaptureFixture,
) -> None:
    html = """
    <html><body><div id="content-row1">
      <h1>Deutscher Tischtennis-Bund 2026/27<br/>1. Bundesliga Damen<br/>
      TTG Bingen/Münster-Sarmsheim - ESV Weil , 10.01.2027, 22:30 Uhr</h1>
      <h2>Spielbericht</h2>
      <table class="result-set">
        <tr>
          <th></th><th>TTG Bingen/Münster-Sarmsheim</th><th>ESV Weil</th>
          <th>1. Satz</th><th>2. Satz</th><th>3. Satz</th>
          <th>4. Satz</th><th>5. Satz</th>
          <th>Sätze</th><th>Spiele</th>
        </tr>
        <tr>
          <td>D1-D1</td>
          <td>nicht anwesend<br/>
            <a href="/wa/playerPortrait?person=111&amp;club=10">SingleName</a>
          </td>
          <td>&nbsp;</td>
          <td>0:11</td><td>0:11</td><td>0:11</td><td></td><td></td>
          <td>0:3</td><td>0:1</td>
        </tr>
        <tr>
          <td>1-2</td>
          <td>Unlinked, Player</td>
          <td><a href="/wa/playerPortrait?person=222&amp;club=20">Away, One</a></td>
          <td>11:9</td><td>11:9</td><td>11:9</td><td></td><td></td>
          <td>3:0</td><td>1:0</td>
        </tr>
        <tr>
          <td>2-1</td>
          <td><a href="/wa/playerPortrait?person=333&amp;club=99">Other, Club</a></td>
          <td><a href="/wa/playerPortrait?person=222&amp;club=20">Away, One</a></td>
          <td></td><td></td><td></td><td></td><td></td>
          <td></td><td></td>
        </tr>
        <tr>
          <td colspan="3">&nbsp;</td>
          <td colspan="5">Bälle:&nbsp;33:60</td>
          <td><b>3:3</b></td><td><b>1:1</b></td>
        </tr>
      </table>
      <p>Spielbeginn: 22:30 Uhr - Spielende: 00:45 Uhr</p>
      <p>Bemerkungen: Verletzung im 2. Satz</p>
      <p>Spielbericht durch Spielleiter genehmigt.</p>
    </div></body></html>
    """
    with caplog.at_level(logging.WARNING):
        payload = parse_clicktt_meeting_report(
            html,
            meeting_id="999999",
            season="2026-2027",
            competition_type="ligen",
            group_id="518223",
            championship="DTTB 26/27",
        )

    hdr = payload["header"]
    # Midnight rollover: 2027-01-10 22:30 CET -> 2027-01-11 00:45 CET
    assert hdr["start_date_local"] == "2027-01-10T22:30:00"
    assert hdr["start_date_utc"] == "2027-01-10T21:30:00+00:00"
    assert hdr["end_date_local"] == "2027-01-11T00:45:00"
    assert hdr["end_date_utc"] == "2027-01-10T23:45:00+00:00"
    assert hdr["remarks_raw"] == "Verletzung im 2. Satz"
    assert hdr["home_club_id"] == "10"

    # D1-D1: slot 1 absent, slot 2 comma-less name; empty away cell -> [] (not absent)
    r1 = payload["rubbers"][0]
    assert r1["home_wo"] is True
    assert r1["guest_wo"] is False
    assert r1["home_players"][0]["is_absent"] is True
    assert r1["home_players"][1] == {
        "person_id": "111",
        "club_id": "10",
        "firstname": None,
        "lastname": "SingleName",
        "raw_name": "SingleName",
        "is_absent": False,
    }
    assert r1["away_players"] == []

    # Unlinked player text preserved + logged warning
    r2 = payload["rubbers"][1]
    assert r2["home_players"][0]["person_id"] is None
    assert r2["home_players"][0]["lastname"] == "Unlinked"
    assert r2["home_players"][0]["firstname"] == "Player"
    assert r2["home_players"][0]["is_absent"] is False
    assert any(
        "clicktt_meeting_report_unlinked_player_text" in rec.message
        for rec in caplog.records
    )
    assert any(
        "clicktt_meeting_report_multiple_club_ids" in rec.message
        for rec in caplog.records
    )


def test_parse_meeting_report_3col_non_zero_is_not_unplayed_stub() -> None:
    html = """
    <html><body><div id="content-row1">
      <h1>DTTB 2026/27<br/>1. Bundesliga Damen<br/>
        Team A - Team B , 01.02.2027, 14:00 Uhr</h1>
      <h2>Spielbericht</h2>
      <table class="result-set">
        <tr><th>Heimmannschaft</th><th>Gastmannschaft</th><th>Spiele</th></tr>
        <tr><td>Team A</td><td>Team B</td><td><b>6:0</b></td></tr>
      </table>
    </div></body></html>
    """
    payload = parse_clicktt_meeting_report(
        html,
        meeting_id="12345",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    assert payload["is_stub_unplayed"] is False
    assert payload["has_rubber_table"] is False
    assert payload["is_login_gated"] is False
    assert payload["header"]["totals"]["matches_home"] == 6
    assert payload["header"]["totals"]["matches_guest"] == 0


@pytest.mark.parametrize(
    "bad_html",
    [
        "<html><body><p>Willkommen zu nuLiga</p></body></html>",
        "<html><body><div id='content'></div></body></html>",
        "<html><body><div id='content'><h1>   </h1></div></body></html>",
    ],
)
def test_parsers_reject_missing_content_or_h1(bad_html: str) -> None:
    with pytest.raises(ApiPayloadError):
        parse_clicktt_group_page(
            bad_html,
            season="2026-2027",
            competition_type="ligen",
            group_id="518223",
            championship="DTTB 26/27",
        )
    with pytest.raises(ApiPayloadError):
        parse_clicktt_meeting_report(
            bad_html,
            meeting_id="16050605",
            season="2026-2027",
            competition_type="ligen",
            group_id="518223",
            championship="DTTB 26/27",
        )


def test_parse_meeting_report_schema_exact_keys() -> None:
    payload: dict[str, Any] = parse_clicktt_meeting_report(
        _fixture("meeting_report_16050605_liga.html"),
        meeting_id="16050605",
        season="2026-2027",
        competition_type="ligen",
        group_id="518223",
        championship="DTTB 26/27",
    )
    assert set(payload.keys()) == {
        "schema_version",
        "source",
        "meeting_id",
        "season",
        "competition_type",
        "group_id",
        "championship",
        "is_login_gated",
        "is_stub_unplayed",
        "has_rubber_table",
        "header",
        "rubbers",
    }
    assert set(payload["header"].keys()) == {
        "title",
        "championship_label",
        "group_name",
        "home_team_name",
        "away_team_name",
        "home_club_id",
        "away_club_id",
        "date_raw",
        "date_iso",
        "scheduled_time_raw",
        "start_time_raw",
        "end_time_raw",
        "start_date_local",
        "start_date_utc",
        "end_date_local",
        "end_date_utc",
        "spectators",
        "referee_raw",
        "remarks_raw",
        "is_approved",
        "approval_text",
        "pdf_href",
        "last_modified_raw",
        "totals",
    }
