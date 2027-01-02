"""Unit tests for ``vm_tests/api_smoke_test.py`` using mocked HTTP transports."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from vm_tests import api_smoke_test as smoke


def _wtt_transport(
    *,
    fail_player: bool = False,
    empty_entries: bool = False,
    empty_details: bool = False,
    fail_minimal: bool = False,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/api/eventcalendar" in url:
            payload = [
                {
                    "rows": [
                        {
                            "EventId": 9991,
                            "Event_Tier_Name": "WTT Series",
                        }
                    ]
                }
            ]
            return httpx.Response(200, json=payload)
        if "GetOfficialResult" in url:
            if empty_entries:
                return httpx.Response(200, json=[])
            payload_list = [
                {
                    "documentCode": "TTEMSINGLES-----------RND1000100--",
                    "resultStatus": "SCHEDULED",
                },
                {
                    "documentCode": "TTEMSINGLES-----------FNL-000100--",
                    "resultStatus": "OFFICIAL",
                    "competitior": [{"competitiorId": "123456"}],
                },
            ]
            return httpx.Response(200, json=payload_list)
        if "/matchdata/matchcentre/" in url:
            if empty_details:
                return httpx.Response(200, json={})
            return httpx.Response(
                200,
                json={
                    "documentCode": "TTEMSINGLES-----------FNL-000100--",
                    "resultStatus": "OFFICIAL",
                },
            )
        if "officialresult_minimal.json" in url:
            if fail_minimal:
                return httpx.Response(200, json=[])
            return httpx.Response(
                200,
                json=[{"documentCode": "TTEMSINGLES-----------8FNL000100----------"}],
            )
        if "Players" in url:
            if fail_player:
                return httpx.Response(403, text="Forbidden")
            return httpx.Response(200, json={"playerId": 123456, "name": "Test"})
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _ttbl_transport(*, fail_schedule: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/gameschedule/" in url:
            if fail_schedule:
                return httpx.Response(403, text="Blocked")
            next_data = {
                "buildId": "build-1234567890",
                "pageProps": {
                    "matches": [
                        {"id": "match-uuid-1", "matchState": "Finished"},
                    ]
                },
            }
            html = (
                "<html><body>"
                f'<script id="__NEXT_DATA__" type="application/json">'
                f"{json.dumps(next_data)}</script>"
                "</body></html>"
            )
            return httpx.Response(200, text=html)
        if "/api/internal/match/" in url:
            return httpx.Response(
                200,
                json={
                    "id": "match-uuid-1",
                    "games": [{"homePlayer": {"id": "player-uuid-1"}}],
                },
            )
        if "/_next/data/build-1234567890/" in url:
            return httpx.Response(
                200,
                json={"pageProps": {"player": {"id": "player-uuid-1"}}},
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _damen_transport(
    *,
    fail_click_tt: bool = False,
    fail_schedule: bool = False,
    gated_report: bool = False,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["user-agent"].startswith("python-httpx/")
        path = request.url.path
        if path.endswith("/home"):
            if fail_click_tt:
                return httpx.Response(403, text="Blocked")
            html = (
                "<html><body>"
                '<a href="/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage'
                '?championship=DTTB+26%2F27">DTTB 26/27</a>'
                "</body></html>"
            )
            return httpx.Response(200, text=html)
        if path.endswith("/groupPage"):
            if fail_schedule:
                return httpx.Response(503, text="Unavailable")
            html = (
                '<html><body><div id="content">'
                "<h1>Deutscher Tischtennis-Bund 2026/27 1. Bundesliga Damen</h1>"
                '<table class="result-set">'
                "<tr><th></th><th>Rang</th><th>Mannschaft</th></tr>"
                "<tr><td></td><td>1</td><td>"
                '<a href="/wa/teamPortrait?teamtable=1">Team A</a></td></tr>'
                "<tr><td></td><td>2</td><td>"
                '<a href="/wa/teamPortrait?teamtable=2">Team B</a></td></tr>'
                "</table>"
                '<table class="result-set">'
                "<tr><th>Tag</th><th>Datum</th><th>Zeit</th><th>Ort</th>"
                "<th>Heimmannschaft</th><th>Gastmannschaft</th><th>Spiele</th>"
                "<th></th><th></th><th></th></tr>"
                "<tr><td>So</td><td>20.09.2026</td><td>14:00</td>"
                '<td><a href="/wa/clubInfoDisplay?club=10">(1)</a></td>'
                "<td>Team A</td><td>Team B</td>"
                '<td><a href="/wa/groupMeetingReport?meeting=16050606'
                '&amp;championship=DTTB+26%2F27&amp;group=518223">6:4</a></td>'
                "<td></td><td></td><td></td></tr>"
                "</table></div></body></html>"
            )
            return httpx.Response(200, text=html)
        if path.endswith("/groupMeetingReport"):
            if gated_report:
                html = (
                    '<html><body><div id="content-row1">'
                    "<h1>Deutscher Tischtennis-Bund 2024/25<br/>"
                    "1. Bundesliga Damen<br/>"
                    "Team A - Team B , 20.09.2024, 14:00 Uhr</h1>"
                    "</div></body></html>"
                )
                return httpx.Response(200, text=html)
            html = (
                '<html><body><div id="content-row1">'
                "<h1>Deutscher Tischtennis-Bund 2026/27<br/>"
                "1. Bundesliga Damen<br/>"
                "Team A - Team B , 20.09.2026, 14:00 Uhr</h1>"
                "<h2>Spielbericht</h2>"
                '<table class="result-set">'
                "<tr><th></th><th>Team A</th><th>Team B</th>"
                "<th>1. Satz</th><th>2. Satz</th><th>3. Satz</th>"
                "<th>4. Satz</th><th>5. Satz</th><th>Sätze</th><th>Spiele</th></tr>"
                "<tr><td>1-2</td>"
                '<td><a href="/wa/playerPortrait?person=101&amp;club=10">'
                "Alpha, One</a></td>"
                '<td><a href="/wa/playerPortrait?person=202&amp;club=20">'
                "Beta, Two</a></td>"
                "<td>11:5</td><td>11:6</td><td>11:7</td><td></td><td></td>"
                "<td>3:0</td><td>1:0</td></tr>"
                '<tr><td colspan="3">&nbsp;</td>'
                '<td colspan="5">Bälle:&nbsp;33:18</td>'
                "<td><b>3:0</b></td><td><b>1:0</b></td></tr>"
                "</table></div></body></html>"
            )
            return httpx.Response(200, text=html)
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _tleague_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/schedule/"):
            html = (
                "<html><body>"
                "<select onchange=\"location.href='?season='+this.value\">"
                '<option value="2026" selected>2026-2027</option>'
                "</select>"
                "</body></html>"
            )
            return httpx.Response(200, text=html)
        if "/schedule/detail.php" in url:
            return httpx.Response(200, text="<html><body>Match Detail</body></html>")
        if url.endswith("/player/"):
            return httpx.Response(200, text="<html><body>Players</body></html>")
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _ettu_transport(*, fail_matches: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("tenant") == "ettu"
        url = str(request.url)
        if "/ott/v1/get_events_categories" in url:
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": [{"id": 295, "abbr": "MS", "name": "Men's Singles"}],
                },
            )
        if "/ott/v1/get_events" in url:
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": [
                        {
                            "id": 70,
                            "name": "2025 CCB EUROPE TOP 16",
                            "published": True,
                            "is_deleted": False,
                            "event_status": 15,
                            "start_date": "2025-02-20",
                            "end_date": "2025-02-23",
                        }
                    ],
                },
            )
        if "/ott/v1/matches" in url:
            if fail_matches:
                return httpx.Response(403, text="Forbidden")
            return httpx.Response(200, json=[{"id": 1001, "status": "SCORED"}])
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _pl_superliga_transport(*, fail_match: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/rozgrywki-ligowe/liga/" in url:
            html = (
                '<html lang="pl-PL"><body><div class="td-main-content-wrap">'
                '<div class="td-pb-span12 td-main-content" role="main">'
                '<div class="td-page-header"><h1 class="entry-title td-page-title">'
                "<span>Lotto Superliga mężczyzn</span><small>2025/2026</small></h1>"
                '</div><div class="td-page-content"><div class="td_block_wrap">'
                '<div class="td-block-title-wrap"><h4 class="td-block-title">'
                "<span>Faza zasadnicza</span></h4></div>"
                '<table class="pzts-leagues-table--matches">'
                "<tr><th>Data</th><th>Numer</th><th>Gospodarz</th>"
                "<th>Gość</th><th>Wynik</th><th>Szczegóły</th></tr>"
                '<tr><td><span class="nowrap">2025-10-22</span><br/>g. 17:00</td>'
                "<td>101<br/>1</td>"
                '<td><div class="pzts-leagues-team__details">'
                '<a href="/rozgrywki-ligowe/druzyna/?id=852">'
                "<strong>Team A</strong></a></div></td>"
                '<td><div class="pzts-leagues-team__details">'
                '<a href="/rozgrywki-ligowe/druzyna/?id=842">'
                "<strong>Team B</strong></a></div></td>"
                '<td><span class="pzts-leagues-result--medium">'
                "<strong>1:3</strong></span></td>"
                '<td><a href="/rozgrywki-ligowe/mecz/?id=7331">Szczegóły</a></td>'
                "</tr></table></div></div></div></div></body></html>"
            )
            return httpx.Response(200, text=html)
        if "/rozgrywki-ligowe/mecz/" in url:
            if fail_match:
                return httpx.Response(403, text="Forbidden")
            html = (
                '<html lang="pl-PL"><body><div class="td-main-content-wrap">'
                '<div class="td-pb-span12 td-main-content" role="main">'
                '<div class="td-page-header"><h1 class="entry-title td-page-title">'
                "<span>Team A - Team B</span>"
                "<small>Lotto Superliga mężczyzn 2025/2026</small></h1></div>"
                '<div class="td-page-content">'
                '<div class="pzts-leagues-match__information">'
                '<div class="pzts-leagues-match__information-item">'
                '<div class="pzts-leagues-match__information-label">Termin:</div>'
                '<div class="pzts-leagues-match__information-value">'
                "2025-10-22 17:00</div></div></div>"
                '<table class="pzts-leagues-table--match">'
                '<tr class="match-header">'
                '<td class="text--right"><div class="team-details">'
                '<a href="/rozgrywki-ligowe/druzyna/852/">Team A</a></div></td>'
                '<td class="text--center">'
                '<span class="pzts-leagues-result--large">'
                "<strong>1:3</strong></span></td>"
                '<td class="text--left"><div class="team-details">'
                '<a href="/rozgrywki-ligowe/druzyna/842/">Team B</a></div></td>'
                "</tr></table></div></div></div></body></html>"
            )
            return httpx.Response(200, text=html)
        if url.rstrip("/").endswith("/rozgrywki-ligowe"):
            html = (
                '<html lang="pl-PL"><body><div class="td-main-content-wrap">'
                '<div class="pzts-leagues-navbar"><div class="td-pb-row">'
                '<div class="td-pb-span12"><h5>2025/2026</h5><ul>'
                '<li><a href="/rozgrywki-ligowe/liga/?id=73">'
                "Lotto Superliga mężczyzn</a></li>"
                '<li><a href="/rozgrywki-ligowe/liga/?id=74">'
                "Ekstraklasa kobiet</a></li>"
                "</ul></div></div></div>"
                '<div class="td-pb-span12 td-main-content" role="main">'
                '<div class="td-page-header"><h1 class="entry-title td-page-title">'
                "Rozgrywki ligowe <small>2025/2026</small></h1></div>"
                "</div></div></body></html>"
            )
            return httpx.Response(200, text=html)
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _mltt_transport(*, fail_results: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/api/seasons"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "0e4e3575-5ac3-4afc-ba87-3930103569f0",
                        "seasonName": "Season 3",
                        "startDate": "2025-09-05",
                        "endDate": "2026-04-25",
                    }
                ],
            )
        if "/api/schedules/" in url and url.endswith("/matches"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": smoke.FALLBACK_MLTT_MATCH_ID,
                        "team1Id": smoke.FALLBACK_MLTT_TEAM1_ID,
                        "team2Id": smoke.FALLBACK_MLTT_TEAM2_ID,
                        "team1": {
                            "id": smoke.FALLBACK_MLTT_TEAM1_ID,
                            "name": "Princeton Revolution",
                            "points": 12,
                        },
                        "team2": {
                            "id": smoke.FALLBACK_MLTT_TEAM2_ID,
                            "name": "Chicago Wind",
                            "points": 9,
                        },
                    }
                ],
            )
        if "/api/results" in url:
            if fail_results:
                return httpx.Response(403, text="Forbidden")
            return httpx.Response(
                200,
                json={
                    "teamA": {
                        "team_score": 12,
                        "team_info": {"id": smoke.FALLBACK_MLTT_TEAM1_ID},
                    },
                    "teamB": {
                        "team_score": 9,
                        "team_info": {"id": smoke.FALLBACK_MLTT_TEAM2_ID},
                    },
                },
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _jtta_transport(
    *, fail_matches: bool = False, empty_matches: bool = False
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/AJ/"):
            html = (
                "<html><head><title>全日本卓球選手権大会</title></head><body>"
                '<a href="result2025/">'
                "2026 年 (令和7年度)</a>"
                "</body></html>"
            )
            return httpx.Response(
                200,
                content=html.encode("euc-jp"),
                headers={"content-type": "text/html; charset=EUC-JP"},
            )
        if "/AJ/result2025/show.cgi" in url:
            if fail_matches:
                return httpx.Response(503, text="Service Unavailable")
            if empty_matches:
                html = (
                    '<html><body><form action="search.cgi" method="get">'
                    '<input name="string"></form></body></html>'
                )
            else:
                html = (
                    '<html><body><form action="search.cgi" method="get">'
                    '<input name="string"></form>'
                    '<table class="game">'
                    '<tr><td colspan="5">男子シングルス 決勝: '
                    '<a href="show.cgi?MS+MS1901">試合番号 1901</a></td></tr>'
                    "<tr>"
                    '<td rowspan="2">1</td>'
                    '<td rowspan="2"><dl><dt><a href="show.cgi?MS+1">松島 輝空</a>'
                    "<dd>木下グループ(神奈川)</dl></td>"
                    "<th>4-0</th>"
                    '<td rowspan="2"><dl><dt><a href="show.cgi?MS+2">篠塚 大登</a>'
                    "<dd>愛知工業大(愛知)</dl></td>"
                    '<td rowspan="2">2</td>'
                    "</tr>"
                    "<tr><td>11-8<br>11-9<br>11-7<br>11-6</td></tr>"
                    '<tr><td colspan="5">勝者: 松島 輝空</td></tr>'
                    "</table></body></html>"
                )
            return httpx.Response(
                200,
                content=html.encode("euc-jp"),
                headers={"content-type": "text/html; charset=EUC-JP"},
            )
        if url.endswith("/AJ/result2025/"):
            html = (
                "<html><head><title>2026年全日本卓球選手権大会</title></head><body>"
                '<nav id="navigation"><ul>'
                '<li><a href="timetable1.shtml">第1日 - 1/20</a></li>'
                "</ul></nav>"
                "</body></html>"
            )
            return httpx.Response(
                200,
                content=html.encode("euc-jp"),
                headers={"content-type": "text/html; charset=EUC-JP"},
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def _china_transport(
    *,
    fail_player: bool = False,
    empty_event: bool = False,
    fail_takkyu: bool = False,
    empty_takkyu: bool = False,
    fail_xaviru: bool = False,
    empty_xaviru: bool = False,
    fail_eleven: bool = False,
    empty_eleven: bool = False,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "zh.wikipedia.org/w/api.php" in url:
            lp, rp = "\uff08", "\uff09"
            wikitext = (
                "==男单签表==\n"
                "{{4TeamBracket|sets=7\n"
                "| RD1=半决赛\n"
                "| RD2=金牌赛\n"
                f"| RD1-team1=樊振东{lp}上海{rp}\n"
                "| RD1-score1-1=11\n"
                "| RD1-score1-2=11\n"
                "| RD1-score1-3=11\n"
                "| RD1-score1-4=11\n"
                f"| RD1-team2=王楚钦{lp}北京{rp}\n"
                "| RD1-score2-1=8\n"
                "| RD1-score2-2=9\n"
                "| RD1-score2-3=7\n"
                "| RD1-score2-4=6\n"
                f"| RD2-team1=樊振东{lp}上海{rp}\n"
                "| RD2-score1-1=11\n"
                "| RD2-score1-2=11\n"
                "| RD2-score1-3=11\n"
                "| RD2-score1-4=11\n"
                f"| RD2-team2=林诗栋{lp}海南{rp}\n"
                "| RD2-score2-1=9\n"
                "| RD2-score2-2=8\n"
                "| RD2-score2-3=7\n"
                "| RD2-score2-4=6\n"
                "}}\n"
            )
            return httpx.Response(
                200,
                json={
                    "parse": {
                        "title": smoke.FALLBACK_CHINA_ZHWIKI_TITLE,
                        "revid": 999999,
                        "wikitext": {"*": wikitext},
                    }
                },
            )
        if "/tournaments/" in url:
            if empty_event:
                return httpx.Response(
                    200, text='<div class="entry-content">Empty</div>'
                )
            html = (
                '<html><body><div class="entry-content"><p>'
                "<strong>ROUND 1</strong><br/>"
                '3 - <img data-image-title="China"/> Shanghai Real Estate<br/>'
                '0 - <img data-image-title="China"/> Shandong Luneng<br/>'
                '<img data-image-title="China"/> '
                '<a href="https://tabletennis.media/players/fan-zhendong/">'
                "Fan Zhendong</a> - "
                '<img data-image-title="China"/> '
                '<a href="https://tabletennis.media/players/wang-chuqin/">'
                "Wang Chuqin</a> 3-0 (11-8, 11-7, 11-9)"
                "</p></div></body></html>"
            )
            return httpx.Response(200, text=html)
        if "/players/" in url:
            if fail_player:
                return httpx.Response(503, text="Service Unavailable")
            html = (
                "<html><body>"
                '<h1 class="entry-title">Fan Zhendong</h1>'
                '<div class="entry-content">'
                "Born: 22/01/1997 Height: 173 cm Nationality: China "
                "Style: Right-handed, Shakehand "
                "Fan Zhendong (Chinese: 樊振东)"
                "</div></body></html>"
            )
            return httpx.Response(200, text=html)
        if "takkyu-topic.com" in url:
            if fail_takkyu:
                return httpx.Response(503, text="Service Unavailable")
            if empty_takkyu:
                return httpx.Response(200, text="<html><body>Empty</body></html>")
            html = (
                "<html><head><title>卓球 中国超級リーグ 2024 第1ステージ 試合結果"
                "</title></head><body><article>"
                "<h2>女子試合結果\uff06アーカイブ動画</h2><h3>第1試合</h3>"
                "<p>・<strong>山東魯能</strong> 3-1 深圳大学</p>"
                "<ol><li><strong>王曼昱</strong> 3-1 孫穎莎"
                "\uff0810-12,11-8,11-9,11-7\uff09</li></ol>"
                "</article></body></html>"
            )
            return httpx.Response(200, text=html)
        if "xaviru.com" in url:
            if fail_xaviru:
                return httpx.Response(403, text="Forbidden")
            if empty_xaviru:
                return httpx.Response(200, text="<html><body>Empty</body></html>")
            html = (
                "<html><head><title>中国･卓球 超級リーグ2025\uff08第1ラウンド\uff09"
                "</title></head><body><article>"
                "<h2>女子【試合結果】</h2><h3>6月9日(月)12:00〜</h3>"
                "<table><thead><tr><th>/</th><th>深圳大学</th>"
                "<th>⭕️ 3 -0 ⚫︎</th><th>上海龍騰</th></tr></thead>"
                "<tbody><tr><td>第2ﾏｯﾁ</td><td>🇨🇳孫穎莎</td>"
                "<td>3 \u2013 0</td><td>🇨🇳楊屹韵</td></tr></tbody></table>"
                "</article></body></html>"
            )
            return httpx.Response(200, text=html)
        if "eleventabletennis.com" in url:
            if fail_eleven:
                return httpx.Response(403, text="Forbidden")
            if empty_eleven:
                return httpx.Response(200, text="<html><body>Empty</body></html>")
            html = (
                "<html><head><title>Chinese National Championships 2026</title></head>"
                "<body><ul>"
                '<li class="mc-row done mc-team" data-g="men-s-team">'
                '<span class="mc-time">'
                '<time datetime="2026-12-20T09:00:00Z">Result</time></span>'
                '<span class="mc-main">'
                '<span class="mc-label">Men\'s team, final</span>'
                '<span class="mc-p won"><span class="nm">Zhejiang</span></span>'
                '<span class="mc-p"><span class="nm">Guangdong</span></span>'
                '</span><span class="mc-sets"><b class="won">3</b><b>0</b></span></li>'
                '<li class="mc-rubs-wrap" data-g="men-s-team">'
                "<details><summary>1 of 3 matches known</summary><ol>"
                '<li class="mc-rub"><span class="mc-main">'
                '<span class="mc-p won"><span class="nm">Yu Jining</span></span>'
                '<span class="mc-p"><span class="nm">Zhou Qihao</span></span>'
                '</span><span class="mc-sets"><b class="won">3</b><b>0</b></span>'
                "</li></ol></details></li></ul></body></html>"
            )
            return httpx.Response(200, text=html)
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


async def test_core_sources_pass() -> None:
    settings = smoke.build_dummy_settings()
    assert settings.postgres_password == "dummy"  # noqa: S105
    assert settings.log_to_file is False

    wtt = await smoke.run_wtt_checks(
        settings, transport=_wtt_transport(), pause_seconds=0.0
    )
    ttbl = await smoke.run_ttbl_checks(
        settings, transport=_ttbl_transport(), pause_seconds=0.0
    )
    damen = await smoke.run_ttbl_damen_checks(
        settings, transport=_damen_transport(), pause_seconds=0.0
    )
    tleague = await smoke.run_tleague_checks(
        settings, transport=_tleague_transport(), pause_seconds=0.0
    )
    ettu = await smoke.run_ettu_checks(
        settings, transport=_ettu_transport(), pause_seconds=0.0
    )
    pl_superliga = await smoke.run_pl_superliga_checks(
        settings, transport=_pl_superliga_transport(), pause_seconds=0.0
    )
    mltt = await smoke.run_mltt_checks(
        settings, transport=_mltt_transport(), pause_seconds=0.0
    )
    jtta = await smoke.run_jtta_checks(
        settings, transport=_jtta_transport(), pause_seconds=0.0
    )
    china = await smoke.run_china_checks(
        settings, transport=_china_transport(), pause_seconds=0.0
    )

    assert len(wtt) == 5
    assert len(ttbl) == 3
    assert len(damen) == 3
    assert len(tleague) == 3
    assert len(ettu) == 3
    assert len(pl_superliga) == 3
    assert len(mltt) == 3
    assert len(jtta) == 3
    assert len(china) == 6
    assert all(
        r.ok and r.status_code == 200
        for r in (
            *wtt,
            *ttbl,
            *damen,
            *tleague,
            *ettu,
            *pl_superliga,
            *mltt,
            *jtta,
            *china,
        )
    )

    # Verify WTT covers all 4 Frontdoor hosts and TTBL Damen/China cover all hosts.
    assert len({r.host for r in wtt}) == 4
    assert {r.host for r in damen} == {"dttb.click-tt.de"}
    assert "meeting=16050606" in damen[2].detail
    assert {r.host for r in ettu} == {"api-eu.stupaevents.com"}
    assert {r.host for r in pl_superliga} == {"www.pzts.pl"}
    assert {r.host for r in mltt} == {"web.mltt.com"}
    assert {r.host for r in jtta} == {"www.japantabletennis.com"}
    assert {r.host for r in china} == {
        "zh.wikipedia.org",
        "tabletennis.media",
        "takkyu-topic.com",
        "www.xaviru.com",
        "eleventabletennis.com",
    }


async def test_failures_are_captured_with_status_code_and_do_not_abort() -> None:
    settings = smoke.build_dummy_settings()

    wtt = await smoke.run_wtt_checks(
        settings, transport=_wtt_transport(fail_player=True), pause_seconds=0.0
    )
    assert [r.ok for r in wtt] == [True, True, True, True, False]
    assert wtt[4].status_code == 403
    assert "FNL-000100" in wtt[2].detail

    # Empty match_entries falls back to FALLBACK_WTT_EVENT_ID for match_details;
    # empty match_details and empty minimal archive both fail explicitly.
    wtt_edge = await smoke.run_wtt_checks(
        settings,
        transport=_wtt_transport(
            empty_entries=True, empty_details=True, fail_minimal=True
        ),
        pause_seconds=0.0,
    )
    assert [r.ok for r in wtt_edge] == [True, True, False, False, True]
    assert str(smoke.FALLBACK_WTT_EVENT_ID) in wtt_edge[2].detail
    assert "empty archived minimal" in wtt_edge[3].detail

    # When click-TT home fails, groupPage and groupMeetingReport checks still run.
    damen = await smoke.run_ttbl_damen_checks(
        settings, transport=_damen_transport(fail_click_tt=True), pause_seconds=0.0
    )
    assert [r.ok for r in damen] == [False, True, True]
    assert damen[0].status_code == 403

    # Failed schedule falls back to FALLBACK_DAMEN_MEETING_ID; gated report fails.
    damen_fallback = await smoke.run_ttbl_damen_checks(
        settings,
        transport=_damen_transport(fail_schedule=True),
        pause_seconds=0.0,
    )
    assert [r.ok for r in damen_fallback] == [True, False, True]
    assert f"meeting={smoke.FALLBACK_DAMEN_MEETING_ID}" in damen_fallback[2].detail

    damen_gated = await smoke.run_ttbl_damen_checks(
        settings,
        transport=_damen_transport(gated_report=True),
        pause_seconds=0.0,
    )
    assert [r.ok for r in damen_gated] == [True, True, False]
    assert "login-gated" in damen_gated[2].detail

    # When TTBL schedule fails, match_detail still runs using fallback ID, and
    # player_profile cleanly reports missing buildId.
    ttbl = await smoke.run_ttbl_checks(
        settings, transport=_ttbl_transport(fail_schedule=True), pause_seconds=0.0
    )
    assert [r.ok for r in ttbl] == [False, True, False]
    assert ttbl[0].status_code == 403
    assert "no buildId" in ttbl[2].detail

    ettu = await smoke.run_ettu_checks(
        settings, transport=_ettu_transport(fail_matches=True), pause_seconds=0.0
    )
    assert [r.ok for r in ettu] == [True, True, False]
    assert ettu[2].status_code == 403

    pl_superliga = await smoke.run_pl_superliga_checks(
        settings,
        transport=_pl_superliga_transport(fail_match=True),
        pause_seconds=0.0,
    )
    assert [r.ok for r in pl_superliga] == [True, True, False]
    assert pl_superliga[2].status_code == 403

    mltt = await smoke.run_mltt_checks(
        settings,
        transport=_mltt_transport(fail_results=True),
        pause_seconds=0.0,
    )
    assert [r.ok for r in mltt] == [True, True, False]
    assert mltt[2].status_code == 403

    jtta = await smoke.run_jtta_checks(
        settings,
        transport=_jtta_transport(fail_matches=True),
        pause_seconds=0.0,
    )
    assert [r.ok for r in jtta] == [True, True, False]
    assert jtta[2].status_code == 503

    jtta_empty = await smoke.run_jtta_checks(
        settings,
        transport=_jtta_transport(empty_matches=True),
        pause_seconds=0.0,
    )
    assert [r.ok for r in jtta_empty] == [True, True, False]
    assert "no MS matches parsed" in jtta_empty[2].detail

    china_fail = await smoke.run_china_checks(
        settings,
        transport=_china_transport(
            fail_player=True, fail_takkyu=True, fail_xaviru=True, fail_eleven=True
        ),
        pause_seconds=0.0,
    )
    assert [r.ok for r in china_fail] == [True, True, False, False, False, False]
    assert china_fail[2].status_code == 503
    assert china_fail[3].status_code == 503
    assert china_fail[4].status_code == 403
    assert china_fail[5].status_code == 403

    china_empty = await smoke.run_china_checks(
        settings,
        transport=_china_transport(
            empty_event=True, empty_takkyu=True, empty_xaviru=True, empty_eleven=True
        ),
        pause_seconds=0.0,
    )
    assert [r.ok for r in china_empty] == [True, False, True, False, False, False]
    assert "no matches parsed" in china_empty[1].detail
    assert "yielded 0" in china_empty[3].detail
    assert "missing the" in china_empty[4].detail
    assert "no team matches parsed" in china_empty[5].detail


def test_format_report_and_save_outputs_and_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sample_results = [
        smoke.CheckResult(
            source="WTT",
            check="calendar",
            host="wtt-website-api.azure-api.net",
            ok=True,
            status_code=200,
            response_bytes=5120,
            elapsed_ms=120,
            detail="year=2023, events=10",
        ),
        smoke.CheckResult(
            source="TTBL Damen",
            check="click_tt_home",
            host="dttb.click-tt.de",
            ok=False,
            status_code=403,
            response_bytes=0,
            elapsed_ms=85,
            detail="HTTP 403 Forbidden\n| Cloudflare",
        ),
    ]

    empty_report = smoke.format_report(
        [],
        run_at=datetime(2026, 12, 9, 19, 30, 0, tzinfo=UTC),
        hostname="gcp-vps-test",
        total_seconds=0.0,
    )
    assert "Summary: 0/0 passed, 0 failed" in empty_report

    report = smoke.format_report(
        sample_results,
        run_at=datetime(2026, 12, 9, 19, 30, 0, tzinfo=UTC),
        hostname="gcp-vps-test",
        total_seconds=1.25,
    )
    assert "PASS" in report
    assert "FAIL" in report
    assert "403" in report
    assert "5,120" in report
    assert "HTTP 403 Forbidden / Cloudflare" in report
    assert "Summary: 1/2 passed, 1 failed" in report

    async def fake_run_all_checks(
        settings: object = None, *, pause_seconds: float = 0.0
    ) -> list[smoke.CheckResult]:
        _ = (settings, pause_seconds)
        return sample_results

    monkeypatch.setattr(smoke, "run_all_checks", fake_run_all_checks)
    exit_code = smoke.main(["--output-dir", str(tmp_path), "--pause", "0"])
    assert exit_code == 1

    captured = capsys.readouterr().out
    assert "Summary: 1/2 passed, 1 failed" in captured
    assert (tmp_path / "latest.txt").exists()
    latest_json = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    assert latest_json["passed"] == 1
    assert latest_json["failed"] == 1
    assert len(latest_json["results"]) == 2

    async def fake_passing_checks(
        settings: object = None, *, pause_seconds: float = 0.0
    ) -> list[smoke.CheckResult]:
        _ = (settings, pause_seconds)
        return [sample_results[0]]

    monkeypatch.setattr(smoke, "run_all_checks", fake_passing_checks)
    assert smoke.main(["--output-dir", str(tmp_path), "--pause", "0"]) == 0


def test_mltt_smoke_helpers_edge_cases() -> None:
    """MLTT triplet extraction and season validation reject malformed inputs."""
    t1 = smoke.FALLBACK_MLTT_TEAM1_ID
    t2 = smoke.FALLBACK_MLTT_TEAM2_ID
    m1 = smoke.FALLBACK_MLTT_MATCH_ID
    m2 = "22222222-2222-4222-8222-222222222222"

    # Non-list, empty, and same-team ties return None (caller falls back).
    assert smoke._extract_mltt_tie_triplet(None) is None
    assert smoke._extract_mltt_tie_triplet([]) is None
    assert (
        smoke._extract_mltt_tie_triplet(
            [
                {
                    "id": m1,
                    "team1Id": t1,
                    "team2Id": t1,
                    "team1": {"points": 12},
                    "team2": {"points": 9},
                }
            ]
        )
        is None
    )

    # Boolean points do not count as scored; falls back to first valid unscored tie,
    # and prefers a genuinely scored tie when present later in the schedule.
    unscored_only = [
        {
            "id": m1,
            "team1Id": t1,
            "team2Id": t2,
            "team1": {"points": True},
            "team2": {"points": False},
        }
    ]
    assert smoke._extract_mltt_tie_triplet(unscored_only) == (m1, t1, t2)

    mixed = [
        *unscored_only,
        {
            "id": m2,
            "team1Id": t2,
            "team2Id": t1,
            "team1": {"points": 11},
            "team2": {"points": 10},
        },
    ]
    assert smoke._extract_mltt_tie_triplet(mixed) == (m2, t2, t1)

    # _validate_mltt_seasons rejects empty and Season 1-only lists.
    empty_resp = smoke.ApiResponse(
        status_code=200,
        content=b"[]",
        data=[],
    )
    with pytest.raises(ValueError, match="empty MLTT seasons list"):
        smoke._validate_mltt_seasons(empty_resp)

    s1_resp = smoke.ApiResponse(
        status_code=200,
        content=b'[{"seasonName":"Season 1"}]',
        data=[{"id": m1, "seasonName": "Season 1"}],
    )
    with pytest.raises(ValueError, match="no in-scope MLTT seasons"):
        smoke._validate_mltt_seasons(s1_resp)

    legacy_name_resp = smoke.ApiResponse(
        status_code=200,
        content=b'[{"name":"Season 3"}]',
        data=[{"id": m1, "name": "Season 3"}],
    )
    with pytest.raises(ValueError, match="no in-scope MLTT seasons"):
        smoke._validate_mltt_seasons(legacy_name_resp)


def test_run_uk_checks_happy_path_and_extractors() -> None:
    """run_uk_checks runs 3 checks covering British League and English Nationals."""
    comps = [
        {"id": 9001, "name": "Senior British Club League 2025/26"},
        {"id": 1001, "name": "Senior British League 2019/20"},
    ]
    div_matches = {
        "matches": [
            {
                "id": 892920,
                "hasResults": False,
                "home": {"teamId": None},
                "away": {"teamId": 2},
            },
            {
                "id": 892922,
                "hasResults": True,
                "home": {"teamId": 1},
                "away": {"teamId": 2},
            },
        ]
    }
    card = {"match": {"id": 892922}, "sets": [{"id": 1}, {"id": 2}], "players": []}
    nationals_card = {
        "eventId": "6014",
        "documentCode": "TTEMSINGLES-----------FNL-000100----------",
        "resultOverallScores": "4-1",
        "competitiors": [
            {"competitiorId": "9293", "competitiorName": "JARVIS Tom"},
            {"competitiorId": "2301", "competitiorName": "WALKER Sam"},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/competitions"):
            return httpx.Response(200, json=comps)
        if path.endswith("/matches/892922/card"):
            return httpx.Response(200, json=card)
        if path.endswith(
            "/GetMatchCardDetails/6014/TTEMSINGLES-----------FNL-000100----------"
        ):
            assert (
                request.headers["origin"]
                == "https://wtt-event-results.azurewebsites.net"
            )
            assert (
                request.headers["referer"]
                == "https://wtt-event-results.azurewebsites.net/"
            )
            return httpx.Response(200, json=nationals_card)
        return httpx.Response(404, json={"error": path})

    results = asyncio.run(
        smoke.run_uk_checks(
            smoke.build_dummy_settings(),
            transport=httpx.MockTransport(handler),
            pause_seconds=0.0,
        )
    )
    assert len(results) == 3
    assert all(r.ok for r in results)
    assert [r.check for r in results] == [
        "competitions",
        "match_card",
        "nationals_match_card",
    ]
    assert smoke._extract_uk_match_id(div_matches) == 892922


def _sweden_transport(*, fail_sbtf: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/seasons/773/team-matches" in url:
            html = (
                "<html><body>"
                '<div class="mud-select"><input value="2026/2027" /></div>'
                '<div class="mud-select"><input value="Pingisligan herrar" /></div>'
                '<div class="mud-select"><input value="Grundserien" /></div>'
                "<table><tbody>"
                '<tr class="round-card-header-row">'
                '<th class="col-date">Omgång 1</th></tr>'
                '<tr id="team-match-row-7607">'
                '<td class="col-date">2026-09-22 18:30</td>'
                '<td class="col-home">Eslövs AI BTK</td>'
                '<td class="col-away">Halmstad BTK</td>'
                '<td class="col-score">5-2</td>'
                "</tr></tbody></table></body></html>"
            )
            return httpx.Response(200, text=html)
        if "/players/24790" in url:
            html = (
                "<html><body>"
                '<h4 class="mud-typography-h4">Nomin Baasan</h4>'
                "<p><strong>Född:</strong> 2004-07-27</p>"
                "<p><strong>Kön:</strong> Kvinna</p>"
                "<p><strong>Land:</strong> SWE</p>"
                "</body></html>"
            )
            return httpx.Response(200, text=html)
        if "/ott/v1/get_events" in url:
            assert request.headers.get("tenant") == "sbtf"
            if fail_sbtf:
                return httpx.Response(503, text="Service Unavailable")
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": [
                        {
                            "id": 181,
                            "name": "Bordtennis-SM 2026",
                            "published": True,
                            "is_deleted": False,
                            "start_date": "2026-03-19",
                            "end_date": "2026-03-22",
                        }
                    ],
                },
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_sweden_checks_happy_path_and_redacts_dob() -> None:
    """run_sweden_checks runs 3 checks and never outputs exact birth dates."""
    settings = smoke.build_dummy_settings()
    ok_results = asyncio.run(
        smoke.run_sweden_checks(
            settings,
            transport=_sweden_transport(),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok and r.status_code == 200 for r in ok_results)
    assert [r.check for r in ok_results] == [
        "ttstat_season",
        "ttstat_player",
        "sbtf_events",
    ]
    assert {r.host for r in ok_results} == {
        "www.ttstat.se",
        "api-eu.stupaevents.com",
    }
    assert "2004-07-27" not in ok_results[1].detail
    assert "has_dob=True" in ok_results[1].detail

    fail_results = asyncio.run(
        smoke.run_sweden_checks(
            settings,
            transport=_sweden_transport(fail_sbtf=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_results] == [True, True, False]
    assert fail_results[2].status_code == 503


def _results_ittf_transport(*, fail_matches: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/champs_d2026.json"):
            return httpx.Response(
                200,
                json=[{"Champ": "TTE3471", "Desc": "ITTF-ATTU Asian Cup Haikou 2026"}],
            )
        if path.endswith("/TTE3471/champ.json"):
            return httpx.Response(
                200,
                json={
                    "champ": "TTE3471",
                    "dates": [{"raw": "2026-02-08"}],
                    "events": [{"Key": "M.SINGLES-----------"}],
                },
            )
        if path.endswith("/TTE3471/match/d2026-02-08.json"):
            if fail_matches:
                return httpx.Response(503, text="Service Unavailable")
            return httpx.Response(
                200,
                json=[{"Key": "M.SINGLES-----------.FNL-.000100--", "Status": 1}],
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_results_ittf_checks_happy_path_and_failure() -> None:
    """run_results_ittf_checks validates index, champ metadata, and day matches."""
    settings = smoke.build_dummy_settings()
    ok_results = asyncio.run(
        smoke.run_results_ittf_checks(
            settings,
            transport=_results_ittf_transport(),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok and r.status_code == 200 for r in ok_results)
    assert [r.check for r in ok_results] == [
        "year_index",
        "champ_meta",
        "day_matches",
    ]
    assert {r.host for r in ok_results} == {"results.ittf.com"}

    fail_results = asyncio.run(
        smoke.run_results_ittf_checks(
            settings,
            transport=_results_ittf_transport(fail_matches=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_results] == [True, True, False]
    assert fail_results[2].status_code == 503


def _utt_transport(
    *,
    fail_match_center: bool = False,
    empty_fixtures: bool = False,
    empty_matches: bool = False,
) -> httpx.MockTransport:
    slug = "7-dempo-goa-challengers-vs-u-mumba-tt-58d932"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/seasons"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": 7,
                            "documentId": "uttseason7docid000000007",
                            "title": "7",
                            "createdAt": "2026-05-26T11:29:23.550Z",
                            "updatedAt": "2026-05-26T11:29:23.550Z",
                            "publishedAt": "2026-05-26T11:29:23.550Z",
                            "activeSeason": True,
                        },
                        {
                            "id": 6,
                            "documentId": "uttseason6docid000000006",
                            "title": "6",
                            "createdAt": "2025-05-01T10:00:00.000Z",
                            "updatedAt": "2025-05-01T10:00:00.000Z",
                            "publishedAt": "2025-05-01T10:00:00.000Z",
                            "activeSeason": False,
                        },
                        {
                            "id": 5,
                            "documentId": "uttseason5docid000000005",
                            "title": "5",
                            "activeSeason": False,
                        },
                    ],
                    "meta": {
                        "pagination": {
                            "page": 1,
                            "pageSize": 25,
                            "pageCount": 1,
                            "total": 3,
                        }
                    },
                },
            )
        if path.endswith("/api/fixtures") and request.url.params.get("season") == "7":
            fixtures = (
                []
                if empty_fixtures
                else [
                    {
                        "season": {"title": "7"},
                        "fixtureTitle": "Final",
                        "title": "Dempo Goa Challengers vs U Mumba TT",
                        "slug": slug,
                        "date": "2026-07-26T14:00:00.000Z",
                        "showMatchCenter": True,
                        "eventStatus": "Completed",
                        "result": "Dempo Goa Challengers won 8-4",
                        "bookTicketLink": None,
                        "place": None,
                        "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                        "team1": {
                            "teamName": "Dempo Goa Challengers",
                            "teamLogo": {
                                "name": "goa.png",
                                "width": 100,
                                "height": 100,
                                "url": "/uploads/goa.png",
                            },
                        },
                        "team2": {
                            "teamName": "U Mumba TT",
                            "teamLogo": {
                                "name": "mumba.png",
                                "width": 100,
                                "height": 100,
                                "url": "/uploads/mumba.png",
                            },
                        },
                        "team1Score": "8",
                        "team2Score": "4",
                    }
                ]
            )
            return httpx.Response(200, json={"data": {"fixturesAndResults": fixtures}})
        if (
            path.endswith("/api/utt/match-center")
            and request.url.params.get("slug") == slug
        ):
            if fail_match_center:
                return httpx.Response(503, text="Service Unavailable")
            matches = (
                []
                if empty_matches
                else [
                    {
                        "id": "rubber-1",
                        "matchTitle": "Match 1",
                        "team_1_players": [
                            {
                                "player_id": "p1docid00000000000000001",
                                "player_name": "Harmeet Desai",
                                "player_image": None,
                                "player_gender": "",
                                "player_nationality": "India",
                            }
                        ],
                        "team_2_players": [
                            {
                                "player_id": "p2docid00000000000000002",
                                "player_name": "Manush Shah",
                                "player_image": None,
                                "player_gender": "",
                                "player_nationality": "India",
                            }
                        ],
                        "team_1_score": "2",
                        "team_2_score": "1",
                        "games": [
                            {
                                "id": "g1",
                                "title": "Game 1",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "8",
                            },
                            {
                                "id": "g2",
                                "title": "Game 2",
                                "team_1_Game_Score": "10",
                                "team_2_Game_Score": "11",
                            },
                            {
                                "id": "g3",
                                "title": "Game 3",
                                "team_1_Game_Score": "11",
                                "team_2_Game_Score": "9",
                            },
                        ],
                        "stats": [],
                    }
                ]
            )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "season": "7",
                        "fixture_title": "Dempo Goa Challengers vs U Mumba TT",
                        "title": "Dempo Goa Challengers vs U Mumba TT",
                        "slug": slug,
                        "tie_id": "686a1234567890abcdef1234",
                        "show_match_center": True,
                        "event_status": "Completed",
                        "book_ticket_link": "",
                        "place": "",
                        "result": "Dempo Goa Challengers won 8-4",
                        "stadium": "Dr Shyama Prasad Mukherjee Indoor Stadium, Goa",
                        "date": "2026-07-26T14:00:00.000Z",
                        "team1": {
                            "team_name": "Dempo Goa Challengers",
                            "team_logo": "",
                            "score": "8",
                        },
                        "team2": {
                            "team_name": "U Mumba TT",
                            "team_logo": "",
                            "score": "4",
                        },
                        "matches": matches,
                    },
                    "poll": False,
                },
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_utt_checks_happy_path_failures_and_helpers() -> None:
    """run_utt_checks validates seasons, fixtures, and match-center payloads."""
    settings = smoke.build_dummy_settings()
    ok_results = asyncio.run(
        smoke.run_utt_checks(
            settings,
            transport=_utt_transport(),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok and r.status_code == 200 for r in ok_results)
    assert [r.source for r in ok_results] == ["UTT", "UTT", "UTT"]
    assert [r.check for r in ok_results] == ["seasons", "fixtures", "match_center"]
    assert {r.host for r in ok_results} == {"ultimatetabletennis.in"}
    assert "in_scope=2, latest=S7" in ok_results[0].detail
    assert "season=S7, fixtures=1, with_slug=1" in ok_results[1].detail
    assert "rubbers=1, games=3" in ok_results[2].detail

    fail_results = asyncio.run(
        smoke.run_utt_checks(
            settings,
            transport=_utt_transport(fail_match_center=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_results] == [True, True, False]
    assert fail_results[2].status_code == 503

    empty_fix = asyncio.run(
        smoke.run_utt_checks(
            settings,
            transport=_utt_transport(empty_fixtures=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in empty_fix] == [True, False, True]
    assert "empty UTT fixtures list" in empty_fix[1].detail

    empty_mc = asyncio.run(
        smoke.run_utt_checks(
            settings,
            transport=_utt_transport(empty_matches=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in empty_mc] == [True, True, False]
    assert "no rubbers found" in empty_mc[2].detail

    # Helper edge cases: below-min seasons rejected, invalid/null slugs skipped.
    assert (
        smoke._extract_utt_season(
            {"data": [{"title": "5", "activeSeason": True}]},
            min_season=6,
        )
        is None
    )
    assert (
        smoke._extract_utt_season(
            {
                "data": [
                    {"title": "6", "activeSeason": False},
                    {"title": "7", "activeSeason": False},
                ]
            },
            min_season=6,
        )
        == 7
    )
    assert (
        smoke._extract_utt_tie_slug(
            {
                "data": {
                    "fixturesAndResults": [
                        {"slug": None, "showMatchCenter": True},
                        {"slug": "bad slug!", "showMatchCenter": True},
                        {"slug": "unshown-tie", "showMatchCenter": False},
                        {
                            "slug": "upcoming-tie",
                            "showMatchCenter": True,
                            "eventStatus": "Upcoming",
                            "team1Score": "0",
                            "team2Score": "0",
                        },
                        {
                            "slug": "bool-score-tie",
                            "showMatchCenter": True,
                            "team1Score": True,
                            "team2Score": False,
                        },
                        {
                            "slug": "completed-tie-1",
                            "showMatchCenter": True,
                            "eventStatus": "Completed",
                            "team1Score": "0",
                            "team2Score": "0",
                        },
                    ]
                }
            }
        )
        == "completed-tie-1"
    )
    assert (
        smoke._extract_utt_tie_slug(
            {
                "data": {
                    "fixturesAndResults": [
                        {
                            "slug": "upcoming-tie",
                            "showMatchCenter": True,
                            "eventStatus": None,
                            "team1Score": "0",
                            "team2Score": "0",
                        },
                        {
                            "slug": "scored-s6-tie",
                            "showMatchCenter": True,
                            "eventStatus": None,
                            "team1Score": "9",
                            "team2Score": "6",
                        },
                    ]
                }
            }
        )
        == "scored-s6-tie"
    )
    assert (
        smoke._extract_utt_tie_slug(
            {
                "data": {
                    "fixturesAndResults": [
                        {"slug": "unshown-tie", "showMatchCenter": False},
                        {
                            "slug": "upcoming-shown-tie",
                            "showMatchCenter": True,
                            "team1Score": "0",
                            "team2Score": "0",
                        },
                    ]
                }
            }
        )
        == "upcoming-shown-tie"
    )
    s5_only = smoke.ApiResponse(
        status_code=200,
        content=b'{"data":[{"title":"5"}]}',
        data={"data": [{"title": "5"}]},
    )
    with pytest.raises(ValueError, match="no in-scope UTT seasons"):
        smoke._validate_utt_seasons(s5_only, min_season=6)


def test_run_ukraine_checks_happy_path_failures_and_helpers() -> None:
    """Ukraine smoke checks cover sitemap, tournament, player overview, and errors."""
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://www.ua-tabletennis.com/tournaments/men-championship-2026</loc></url>"
        "<url><loc>https://www.ua-tabletennis.com/tournaments/under-15-2026</loc></url>"
        "<url><loc>https://www.ua-tabletennis.com/tournaments/super-league-2019</loc></url>"
        "</urlset>"
    )
    tournament_json = {
        "id": "T-1",
        "slug": "men-championship-2026",
        "name": "Championship 2026",
        "start": "2026-03-10T22:00:00Z",
        "end": "2026-03-15T22:00:00Z",
        "series": {
            "slug": "men-championship",
            "name": "Men Championship",
            "isAgeRestricted": False,
        },
        "competitors": [
            {
                "player": {
                    "id": "P-1",
                    "slug": "tretiak-nazar-2004",
                    "name": "Tretiak Nazar",
                }
            }
        ],
        "stages": [{"id": "S-1", "draws": []}],
    }
    player_json = {
        "slug": "tretiak-nazar-2004",
        "name": "Tretiak Nazar",
        "year": 2004,
        "ratings": [
            {
                "type": "ittf",
                "key": "https://ranking.ittf.com/#/players/profile/135966/stats",
            }
        ],
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/sitemap/tournaments.xml":
            return httpx.Response(200, text=sitemap_xml)
        if path == "/en/api/tournaments/men-championship-2026":
            return httpx.Response(200, json=tournament_json)
        if path == "/en/api/players/tretiak-nazar-2004/overview":
            return httpx.Response(200, json=player_json)
        return httpx.Response(404, text="not found")

    settings = smoke.build_dummy_settings()
    results = asyncio.run(
        smoke.run_ukraine_checks(
            settings,
            transport=httpx.MockTransport(_handler),
            pause_seconds=0.0,
        )
    )
    assert len(results) == 3
    assert all(r.ok for r in results)
    assert [r.check for r in results] == [
        "tournaments_sitemap",
        "tournament",
        "player_overview",
    ]
    assert "candidates=1" in results[0].detail
    assert "slug=men-championship-2026" in results[1].detail
    assert "ittf_id=135966" in results[2].detail

    # Validation failure paths
    empty_sitemap = smoke.ApiResponse(
        status_code=200,
        content=b"<urlset/>",
        data='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>',
    )
    with pytest.raises(ValueError, match="no candidate Ukrainian tournaments"):
        smoke._validate_ukraine_sitemap(empty_sitemap, start_year=2021)

    out_of_scope = smoke.ApiResponse(
        status_code=200,
        content=b"{}",
        data={
            **tournament_json,
            "series": {
                "slug": "top-league",
                "name": "Top League",
                "isAgeRestricted": False,
            },
        },
    )
    with pytest.raises(ValueError, match="failed scope check"):
        smoke._validate_ukraine_tournament(
            out_of_scope, slug="men-championship-2026", start_year=2021
        )


def _russia_transport(
    *,
    empty_results: bool = False,
    fail_player: bool = False,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        if host == "plnt.ttfr.ru" and path == "/api/v2/calendar/filters":
            return httpx.Response(
                200,
                json={
                    "season_filter": {
                        "selected_id": 99,
                        "items": [
                            {"id": 99, "name": "2099-2100"},
                            {"id": 34, "name": "2025-2026"},
                            {"id": 14, "name": "2021-2022"},
                            {"id": 13, "name": "2020-2021"},
                        ],
                    },
                    "league_filter": {
                        "selected_id": 1,
                        "items": [
                            {"id": 1, "name": "Премьер-лига"},
                            {"id": 2, "name": "Супер лига"},
                        ],
                    },
                    "gender_filter": {
                        "selected_id": 1,
                        "items": [
                            {"id": 1, "name": "Мужской"},
                            {"id": 2, "name": "Женский"},
                        ],
                    },
                    "tour_filter": {"selected_id": None, "items": []},
                    "team_filter": {"selected_id": None, "items": []},
                },
            )
        if host == "plnt.ttfr.ru" and path == "/api/results/get":
            assert request.url.params.get("seasonId") == "34"
            assert request.url.params.get("leagueId") == "1"
            assert request.url.params.get("sexId") == "1"
            if empty_results:
                # Laravel/PHP returns [] instead of {} when a slice is empty.
                return httpx.Response(200, json={"results": [], "filter": {}})
            return httpx.Response(
                200,
                json={
                    "results": {
                        "2 октября": [
                            {
                                "id": 1001,
                                "count_wins_a": "3",
                                "count_wins_b": "1",
                                "tour": "1 тур",
                                "team_a": {
                                    "id": 10,
                                    "name": "Факел-Газпром",
                                    "logo": None,
                                    "city": "Оренбург",
                                },
                                "team_b": {
                                    "id": 11,
                                    "name": "УГМК",
                                    "logo": None,
                                    "city": "Верхняя Пышма",
                                },
                                "games": [
                                    {
                                        "id": 5001,
                                        "number": 1,
                                        "time": None,
                                        "player_a_status_id": 1,
                                        "player_b_status_id": 1,
                                        "count_wins_a": "3",
                                        "count_wins_b": "2",
                                        "winner_id": 9,
                                        "player_a": {
                                            "id": 9,
                                            "name": "Сидоренко Владимир",
                                            "birth_date": "2002-04-07",
                                            "avatar": None,
                                        },
                                        "player_b": {
                                            "id": 12,
                                            "name": "Скачков Кирилл",
                                            "birth_date": "1987-08-06",
                                            "avatar": None,
                                        },
                                        "sets": [
                                            {
                                                "id": 1,
                                                "number": 1,
                                                "points_a": 11,
                                                "points_b": 10,
                                            },
                                            {
                                                "id": 2,
                                                "number": 2,
                                                "points_a": 9,
                                                "points_b": 11,
                                            },
                                            {
                                                "id": 3,
                                                "number": 3,
                                                "points_a": 11,
                                                "points_b": 8,
                                            },
                                            {
                                                "id": 4,
                                                "number": 4,
                                                "points_a": 10,
                                                "points_b": 11,
                                            },
                                            {
                                                "id": 5,
                                                "number": 5,
                                                "points_a": 7,
                                                "points_b": 6,
                                            },
                                        ],
                                    }
                                ],
                            }
                        ]
                    },
                    "filter": {"season": [], "league": [], "sex": []},
                },
            )
        if host == "ttfr.ru" and path == "/api/fntr/player/9":
            if fail_player:
                return httpx.Response(503, text="Service Unavailable")
            return httpx.Response(
                200,
                json={
                    "id": 9,
                    "age_group_id": 1,
                    "first_name": "Владимир",
                    "last_name": "Сидоренко",
                    "is_rating_payed": True,
                    "gender": "male",
                    "city": "Санкт-Петербург",
                    "img_src": None,
                    "place": 1,
                    "place_by_age_group": 1,
                    "score": 1850,
                    "sport_title": "МСМК",  # noqa: RUF001
                    "playing_hand": None,
                    "birthday": "2002-04-07T00:00:00.000000Z",
                    "region": "Санкт-Петербург",
                    "federal_district": "Северо-Западный",
                    "trainer": [],
                    "racket": None,
                },
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_russia_checks_happy_path_redacts_dob_and_handles_failures() -> None:
    """run_russia_checks tests PLNT + FNTR endpoints and never logs raw DOBs."""
    settings = smoke.build_dummy_settings()
    ok_results = asyncio.run(
        smoke.run_russia_checks(
            settings,
            transport=_russia_transport(),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok and r.status_code == 200 for r in ok_results)
    assert [r.source for r in ok_results] == ["Russia", "Russia", "Russia"]
    assert [r.check for r in ok_results] == [
        "plnt_filters",
        "plnt_results",
        "fntr_player",
    ]
    assert {r.host for r in ok_results} == {"plnt.ttfr.ru", "ttfr.ru"}
    assert "seasons=4, in_scope=3, leagues=2" in ok_results[0].detail
    assert "season=34, dates=1, ties=1, rubbers=1" in ok_results[1].detail
    assert (
        "player_id=9, gender=male, has_dob=True, domestic=True" in ok_results[2].detail
    )
    for result in ok_results:
        assert "2002-04-07" not in result.detail
        assert "1987-08-06" not in result.detail

    empty_results = asyncio.run(
        smoke.run_russia_checks(
            settings,
            transport=_russia_transport(empty_results=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in empty_results] == [True, False, True]
    assert "empty PLNT results" in empty_results[1].detail

    fail_player = asyncio.run(
        smoke.run_russia_checks(
            settings,
            transport=_russia_transport(fail_player=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_player] == [True, True, False]
    assert fail_player[2].status_code == 503

    # Validation edge cases
    old_only = smoke.ApiResponse(
        status_code=200,
        content=b"{}",
        data={
            "season_filter": {"items": [{"id": 13, "name": "2020-2021"}]},
            "league_filter": {"items": [{"id": 1, "name": "Премьер-лига"}]},
            "gender_filter": {"items": [{"id": 1, "name": "Мужской"}]},
        },
    )
    with pytest.raises(ValueError, match="no in-scope PLNT seasons"):
        smoke._validate_russia_plnt_filters(old_only, start_year=2021)

    no_name_player = smoke.ApiResponse(
        status_code=200,
        content=b"{}",
        data={"id": 9, "first_name": "", "last_name": "", "birthday": "2002-04-07"},
    )
    with pytest.raises(ValueError, match="missing first_name or last_name") as exc_info:
        smoke._validate_russia_fntr_player(no_name_player, player_id=9)
    assert "2002-04-07" not in str(exc_info.value)


def _korea_transport(
    *,
    empty_roster: bool = False,
    fail_kttp: bool = False,
    seen_cookies: list[str] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path
        if host == "result.sports.or.kr" and path == "/TT/INF201.do":
            html = (
                "<html><body>"
                "<form id='SearchVO' name='SearchVO'></form>"
                "<p>총게시물 194건</p>"
                "<table>"
                "<tr onclick=\"fnEventInfo('09', '202514178')\">"
                "<td>제79회 전국남녀종합탁구선수권대회</td></tr>"
                "<tr onclick=\"fnEventInfo('09', '201900001')\">"
                "<td>2019 Old Event</td></tr>"
                "</table></body></html>"
            )
            return httpx.Response(
                200,
                text=html,
                headers={"Set-Cookie": "JSESSIONID=ksoc-smoke-cookie-123; Path=/"},
            )
        if host == "result.sports.or.kr" and path == "/TT/INF302.do":
            cookie_hdr = request.headers.get("cookie", "")
            if seen_cookies is not None:
                seen_cookies.append(cookie_hdr)
            assert request.headers.get("referer") == (
                "https://result.sports.or.kr/TT/INF201.do"
            )
            body = request.content.decode("utf-8")
            assert "toCd=202514178" in body
            assert "classCd=09" in body
            if empty_roster:
                return httpx.Response(
                    200, text="<html><body><table></table></body></html>"
                )
            roster_html = (
                "<html><body><table>"
                "<tr><td><a href=\"javascript:fnViewHistory('201307000781');\">"
                "오준성 (남)</a></td><td>2006년생</td></tr>"
                "<tr><td><a href=\"javascript:fnViewHistory('201603007855');\">"
                "이연수 (남)</a></td><td>2004년생</td></tr>"
                "<tr><td><a href=\"javascript:fnViewHistory('201603007855');\">"
                "이연수 (남)</a></td><td>2004년생</td></tr>"
                "</table></body></html>"
            )
            return httpx.Response(200, text=roster_html)
        if host == "www.kttp.kr" and path == "/bbs/get_competition.php":
            assert request.url.params.get("competition_year") == "2026"
            assert request.headers.get("connection") == "close"
            if fail_kttp:
                return httpx.Response(503, text="Service Unavailable")
            return httpx.Response(
                200,
                json=[
                    {
                        "wr_id": 50,
                        "wr_subject": "뉴테스트 토너먼트",
                        "competition_type": "T",
                    },
                    {
                        "wr_id": 35,
                        "wr_subject": "2026 프로탁구리그FINALS IN 광명시",
                        "competition_type": "T",
                    },
                    {
                        "wr_id": 26,
                        "wr_subject": "2026 두나무프로탁구리그시리즈1",
                        "competition_type": "L",
                    },
                ],
            )
        if host == "www.kttp.kr" and path == "/bbs/board.php":
            assert request.url.params.get("bo_table") == "player"
            assert request.url.params.get("teamid") == "163"
            assert request.url.params.get("wr_id") == "643"
            player_html = (
                "<html><body><div class='info-table'><table>"
                "<tr><th>소속팀</th><td>세아</td></tr>"
                "<tr><th>이름</th><td>장우진</td></tr>"
                "<tr><th>생년월일</th><td>1995-09-10</td></tr>"
                "<tr><th>신장</th><td>173cm</td></tr>"
                "</table></div></body></html>"
            )
            return httpx.Response(200, text=player_html)
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_korea_checks_cookies_dob_redaction_and_failures() -> None:
    """run_korea_checks tests KSOC cookies + KTTP endpoints and never logs raw DOBs."""
    settings = smoke.build_dummy_settings()
    seen_cookies: list[str] = []
    ok_results = asyncio.run(
        smoke.run_korea_checks(
            settings,
            transport=_korea_transport(seen_cookies=seen_cookies),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok and r.status_code == 200 for r in ok_results)
    assert [r.source for r in ok_results] == ["Korea", "Korea", "Korea"]
    assert [r.check for r in ok_results] == [
        "ksoc_tournaments",
        "ksoc_roster",
        "kttp_competitions_and_player",
    ]
    assert {r.host for r in ok_results} == {"result.sports.or.kr", "www.kttp.kr"}
    assert seen_cookies == ["JSESSIONID=ksoc-smoke-cookie-123"]
    assert "tournaments=2, in_scope=1, sample=202514178" in ok_results[0].detail
    assert "to_cd=202514178, unique_athletes=2" in ok_results[1].detail
    assert "year=2026, comps=3, real=2, wr_id=643, has_dob=True" in ok_results[2].detail
    for result in ok_results:
        assert "1995-09-10" not in result.detail

    empty_roster = asyncio.run(
        smoke.run_korea_checks(
            settings,
            transport=_korea_transport(empty_roster=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in empty_roster] == [True, False, True]
    assert "no KSOC roster athlete IDs" in empty_roster[1].detail

    fail_kttp = asyncio.run(
        smoke.run_korea_checks(
            settings,
            transport=_korea_transport(fail_kttp=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_kttp] == [True, True, False]
    assert fail_kttp[2].status_code == 503

    # Validation edge case must not leak raw DOB even on error.
    bad_player = smoke.ApiResponse(
        status_code=200,
        content=b"{}",
        data={
            "competitions": [
                {"wr_id": 35, "wr_subject": "2026 Finals", "competition_type": "T"}
            ],
            "player_html": "<div>1995-09-10</div>",
        },
    )
    with pytest.raises(ValueError, match="missing info-table profile") as exc_info:
        smoke._validate_korea_kttp_competitions_and_player(
            bad_player, year=2026, player_wr_id=643
        )
    assert "1995-09-10" not in str(exc_info.value)


def _spain_transport(
    *,
    fail_jornada: bool = False,
    empty_jornada: bool = False,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "resultados.rfetm.es"
        path = request.url.path
        if path == "/":
            return httpx.Response(
                302,
                headers={"Location": "https://resultados.rfetm.es/2026-2027/"},
            )
        if path == "/2026-2027/":
            html = (
                "<html><body>"
                '<nav class="navbar">'
                '<a class="dropdown-item" href="../2025-2026">2025-2026</a>'
                '<a class="dropdown-item" href="../2024-2025">2024-2025</a>'
                '<a class="dropdown-item" href="../2020-2021">2020-2021</a>'
                "</nav>"
                '<div class="col-12 col-md-9"><div class="container principal">'
                '<a href="view.php?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
                '&amp;jornada=0&amp;sexo=M">'
                "SUPERDIVISIÓN MASCULINA</a>"
                '<a href="view.php?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
                '&amp;jornada=0&amp;sexo=F">'
                "SUPERDIVISIÓN FEMENINA</a>"
                '<a href="view.php?liga=Mg==&amp;grupo=1&amp;subgrupo=S'
                '&amp;jornada=0&amp;sexo=M">'
                "DIVISIÓN DE HONOR</a>"
                "</div></div>"
                '<div class="col-12 col-md-3">'
                '<a href="https://rfetm.es/resultados/2026-2027/view.php?liga=MQ==&amp;sexo=M">Trap</a>'
                "</div>"
                "</body></html>"
            )
            return httpx.Response(
                200,
                text=html,
                headers={"Content-Type": "text/html; charset=utf-8"},
            )
        if path == "/2024-2025/view.php":
            if fail_jornada:
                return httpx.Response(503, text="Service Unavailable")
            if empty_jornada:
                empty_html = (
                    '<html><body><div class="col-12 col-md-9">'
                    "<h3>SUPERDIVISIÓN MASCULINA - Temporada 2024-2025</h3>"
                    "</div></body></html>"
                )
                return httpx.Response(
                    200,
                    text=empty_html,
                    headers={"Content-Type": "text/html; charset=utf-8"},
                )
            html = (
                '<html><body><div class="col-12 col-md-9">'
                '<table class="table table-sm">'
                "<tr>"
                '<td colspan="2">27/09/2024<br/>18:00</td>'
                '<td><b><a href="?liga=MQ==&amp;equipo=1348&amp;sexo=M">'
                "LES BORGES</a></b></td>"
                "<td><b>4</b></td><td><b>0</b></td>"
                '<td><b><a href="?liga=MQ==&amp;equipo=24&amp;sexo=M">'
                "PRIEGO</a></b></td>"
                "</tr>"
                '<tr><td colspan="7"><table class="table table-borderer">'
                '<tr><td></td><td class="tdacta">LES BORGES</td>'
                '<td></td><td class="tdacta">PRIEGO</td>'
                "<td>J1</td><td>J2</td><td>J3</td><td>J4</td><td>J5</td>"
                "<td></td><td></td></tr>"
                "<tr><td><b>A</b></td>"
                '<td class="tdacta"><b>Lic:</b> 2856<br/>'
                '<a href="view.php?jugador=2856&amp;tempo=MTA=">'
                "<b>DURAN, MARC</b></a></td>"
                "<td><b>Y</b></td>"
                '<td class="tdacta"><b>Lic:</b> 2054<br/>'
                '<a href="view.php?jugador=2054&amp;tempo=MTA=">'
                "<b>MACHADO, CARLOS</b></a></td>"
                "<td>11-7</td><td>11-8</td><td>11-6</td><td></td><td></td>"
                "<td><b>3 - 0</b></td><td><b>1 - 0</b></td></tr>"
                "</table></td></tr>"
                "</table></div></body></html>"
            )
            return httpx.Response(
                200,
                text=html,
                headers={"Content-Type": "text/html; charset=utf-8"},
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_spain_checks_happy_path_and_failures() -> None:
    """run_spain_checks verifies RFETM redirect, landing page, and jornada sheet."""
    settings = smoke.build_dummy_settings()
    ok_results = asyncio.run(
        smoke.run_spain_checks(
            settings,
            transport=_spain_transport(),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok for r in ok_results)
    assert [r.source for r in ok_results] == ["Spain", "Spain", "Spain"]
    assert [r.check for r in ok_results] == [
        "root_redirect",
        "season_landing",
        "jornada_match_sheet",
    ]
    assert {r.host for r in ok_results} == {"resultados.rfetm.es"}
    assert ok_results[0].status_code == 302
    assert "current_season=2026-2027" in ok_results[0].detail
    assert "season=2026-2027, dropdown=3, divisions=2" in ok_results[1].detail
    assert "season=2024-2025, jornada=1, ties=1, rubbers=1" in ok_results[2].detail

    empty_res = asyncio.run(
        smoke.run_spain_checks(
            settings,
            transport=_spain_transport(empty_jornada=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in empty_res] == [True, True, False]
    assert "no played ties/rubbers" in empty_res[2].detail

    fail_res = asyncio.run(
        smoke.run_spain_checks(
            settings,
            transport=_spain_transport(fail_jornada=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_res] == [True, True, False]
    assert fail_res[2].status_code == 503


def _multisport_transport(
    *,
    fail_de: bool = False,
    api_error_query: bool = False,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("accept") == "application/json"
        ua = request.headers.get("user-agent") or ""
        assert "PingPongStats/1.0" in ua
        assert request.url.path == "/w/api.php"
        action = request.url.params.get("action")
        host = request.url.host

        if host == "en.wikipedia.org" and action == "parse":
            return httpx.Response(
                200,
                headers={"content-type": "application/json; charset=utf-8"},
                json={
                    "parse": {
                        "title": smoke.FALLBACK_MULTISPORT_EN_TITLE,
                        "pageid": 74912345,
                        "revid": 1234567890,
                        "wikitext": {"*": "{{8TeamBracket|RD1=Quarterfinals}}"},
                    }
                },
            )
        if host == "de.wikipedia.org" and action == "parse":
            if fail_de:
                return httpx.Response(503, text="Service Unavailable")
            return httpx.Response(
                200,
                headers={"content-type": "application/json; charset=utf-8"},
                json={
                    "parse": {
                        "title": smoke.FALLBACK_MULTISPORT_DE_TITLE,
                        "pageid": 13123456,
                        "revid": 245678901,
                        "wikitext": {"*": "== Männer ==\n{{Turnierplan16}}"},
                    }
                },
            )
        if host == "en.wikipedia.org" and action == "query":
            if api_error_query:
                return httpx.Response(
                    200,
                    headers={"content-type": "application/json; charset=utf-8"},
                    json={
                        "error": {
                            "code": "badtitle",
                            "info": "The requested page title is invalid.",
                        }
                    },
                )
            return httpx.Response(
                200,
                headers={"content-type": "application/json; charset=utf-8"},
                json={
                    "batchcomplete": "",
                    "query": {
                        "redirects": [{"from": "Wang Chuqin", "to": "Wang Chuqin"}],
                        "pages": {
                            "101": {
                                "pageid": 101,
                                "ns": 0,
                                "title": "Wang Chuqin",
                            },
                            "102": {
                                "pageid": 102,
                                "ns": 0,
                                "title": "Fan Zhendong",
                            },
                        },
                    },
                },
            )
        return httpx.Response(404, text="Not Found")

    return httpx.MockTransport(handler)


def test_run_multisport_checks_happy_path_and_failures() -> None:
    """run_multisport_checks verifies en/de MediaWiki parse and en query endpoints."""
    settings = smoke.build_dummy_settings()
    ok_results = asyncio.run(
        smoke.run_multisport_checks(
            settings,
            transport=_multisport_transport(),
            pause_seconds=0.0,
        )
    )
    assert len(ok_results) == 3
    assert all(r.ok for r in ok_results)
    assert [r.source for r in ok_results] == [
        "Multi-Sport",
        "Multi-Sport",
        "Multi-Sport",
    ]
    assert [r.check for r in ok_results] == [
        "en_wiki_parse",
        "de_wiki_parse",
        "en_wiki_query",
    ]
    assert [r.host for r in ok_results] == [
        "en.wikipedia.org",
        "de.wikipedia.org",
        "en.wikipedia.org",
    ]
    assert "lang=en, page_id=74912345, revid=1234567890" in ok_results[0].detail
    assert "lang=de, page_id=13123456, revid=245678901" in ok_results[1].detail
    assert "titles=2, redirects=0, disambig=0" in ok_results[2].detail

    fail_de_res = asyncio.run(
        smoke.run_multisport_checks(
            settings,
            transport=_multisport_transport(fail_de=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_de_res] == [True, False, True]
    assert fail_de_res[1].status_code == 503

    api_err_res = asyncio.run(
        smoke.run_multisport_checks(
            settings,
            transport=_multisport_transport(api_error_query=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in api_err_res] == [True, True, False]
    assert "badtitle" in api_err_res[2].detail


_FIXTURES_ROOT = Path(__file__).resolve().parents[1] / "fixtures"


def _germany_dm_transport(*, fail_subdir: bool = False) -> httpx.MockTransport:
    index_html = (_FIXTURES_ROOT / "germany_dm" / "index_excerpt.html").read_text(
        encoding="utf-8"
    )
    turnierinfo_xml = (
        _FIXTURES_ROOT / "germany_dm" / "2026_turnierinfo.xml"
    ).read_text(encoding="utf-8")
    subdir = "94_nationale_deutsche_meisterschaften_2026-06-05"

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/index.php"):
            return httpx.Response(
                200,
                text=index_html,
                headers={"content-type": "text/html; charset=utf-8"},
            )
        if path.endswith("/getSubdir.php"):
            if fail_subdir:
                return httpx.Response(
                    500,
                    text="error",
                    headers={"content-type": "text/plain"},
                )
            return httpx.Response(
                200,
                text=f"./{subdir}/index.html",
                headers={"content-type": "text/plain; charset=utf-8"},
            )
        if path.endswith(f"/{subdir}/turnierinfo.xml"):
            return httpx.Response(
                200,
                text=turnierinfo_xml,
                headers={"content-type": "application/xml; charset=utf-8"},
            )
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(_handler)


def test_run_germany_dm_checks_happy_path_and_failure() -> None:
    """run_germany_dm_checks verifies MKTT index, getSubdir, and turnierinfo."""
    settings = smoke.build_dummy_settings()
    ok_res = asyncio.run(
        smoke.run_germany_dm_checks(
            settings,
            transport=_germany_dm_transport(),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in ok_res] == [True, True, True]
    assert [r.source for r in ok_res] == ["Germany DM", "Germany DM", "Germany DM"]

    fail_res = asyncio.run(
        smoke.run_germany_dm_checks(
            settings,
            transport=_germany_dm_transport(fail_subdir=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_res] == [True, False, False]
    assert "skipped" in fail_res[2].detail


def _usa_transport(*, fail_roster: bool = False) -> httpx.MockTransport:
    index_bytes = (_FIXTURES_ROOT / "usa" / "index.html").read_bytes()
    summary_bytes = (_FIXTURES_ROOT / "usa" / "summary_4625.html").read_bytes()
    roster_bytes = (_FIXTURES_ROOT / "usa" / "roster_3912.html").read_bytes()

    def _handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params
        t_param = query.get("t")
        if t_param is None:
            return httpx.Response(
                200,
                content=index_bytes,
                headers={"content-type": "text/html"},
            )
        if t_param == "103":
            return httpx.Response(
                200,
                content=summary_bytes,
                headers={"content-type": "text/html"},
            )
        if t_param == "100":
            if fail_roster:
                return httpx.Response(404, text="missing")
            return httpx.Response(
                200,
                content=roster_bytes,
                headers={"content-type": "text/html"},
            )
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(_handler)


def test_run_usa_checks_happy_path_and_failure() -> None:
    """run_usa_checks verifies Omnipong index, t=103 summary, and t=100 roster."""
    settings = smoke.build_dummy_settings()
    ok_res = asyncio.run(
        smoke.run_usa_checks(
            settings,
            transport=_usa_transport(),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in ok_res] == [True, True, True]
    assert [r.source for r in ok_res] == ["USA", "USA", "USA"]

    fail_res = asyncio.run(
        smoke.run_usa_checks(
            settings,
            transport=_usa_transport(fail_roster=True),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in fail_res] == [True, True, False]


class _FakeYdl:
    def __init__(
        self,
        opts: dict[str, object],
        *,
        fail_search: bool = False,
        fail_resolve: bool = False,
        stream_url: str = "https://rr1---sn-test.googlevideo.com/videoplayback?id=1",
        entries: list[dict[str, object]] | None = None,
    ) -> None:
        self._opts = opts
        self._fail_search = fail_search
        self._fail_resolve = fail_resolve
        self._stream_url = stream_url
        self._entries = entries

    def __enter__(self) -> _FakeYdl:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def extract_info(self, url: str, *, download: bool = False) -> dict[str, object]:
        assert download is False
        if url.startswith("ytsearch"):
            if self._fail_search:
                raise RuntimeError("HTTP Error 429: Too Many Requests")
            if self._entries is not None:
                return {"entries": self._entries}
            return {
                "entries": [
                    {
                        "_type": "playlist",
                        "id": "PL1234567890",
                        "url": "https://www.youtube.com/playlist?list=PL1234567890",
                    },
                    {
                        "id": "UC123456789",
                        "url": "https://www.youtube.com/channel/UC123456789",
                    },
                    {"id": "dQw4w9WgXcQ", "title": "WTT Match"},
                ]
            }
        if self._fail_resolve:
            raise RuntimeError("Sign in to confirm you're not a bot")
        return {
            "url": self._stream_url,
            "format_id": "18",
            "height": 360,
            "http_headers": {
                "User-Agent": "TestAgent/1.0",
                "range": "bytes=0-999999",
            },
        }


def test_youtube_stream_url_allowlist() -> None:
    """_is_allowed_youtube_stream_url accepts only strict HTTPS googlevideo hosts."""
    assert smoke._is_allowed_youtube_stream_url(
        "https://rr1---sn-test.googlevideo.com/videoplayback"
    )
    assert smoke._is_allowed_youtube_stream_url(
        "https://googlevideo.com:443/videoplayback"
    )
    for bad_url in (
        "http://rr1.googlevideo.com/videoplayback",
        "https://rr1.googlevideo.com:8443/videoplayback",
        "https://rr1.googlevideo.com:badport/videoplayback",
        "https://user:pass@rr1.googlevideo.com/videoplayback",
        "https://.googlevideo.com/videoplayback",
        "https://a|b.googlevideo.com/videoplayback",
        "https://evilgooglevideo.com/videoplayback",
        "https://googlevideo.com.evil.com/videoplayback",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "http://169.254.169.254/computeMetadata/v1/",
    ):
        assert not smoke._is_allowed_youtube_stream_url(bad_url), bad_url


def test_run_youtube_sponsor_checks_happy_path_and_failures() -> None:
    """run_youtube_sponsor_checks verifies search, resolve, SSRF guards, and reads."""
    settings = smoke.build_dummy_settings()

    def _stream_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("range") == "bytes=0-1023"
        assert request.headers.get("user-agent") == "TestAgent/1.0"
        return httpx.Response(206, content=b"x" * 1024)

    ok_res = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts),
            transport=httpx.MockTransport(_stream_handler),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in ok_res] == [True, True, True]
    assert [r.check for r in ok_res] == [
        "yt_dlp_search",
        "yt_dlp_stream_resolve",
        "stream_range_fetch",
    ]
    assert "entries=1, first_id=dQw4w9WgXcQ" in ok_res[0].detail
    assert ok_res[2].status_code == 206
    assert ok_res[2].response_bytes == 1024

    # HTTP 200 full-video response is strictly capped at 1,024 bytes.
    bounded_200 = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts),
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, content=b"y" * 10_000)
            ),
            pause_seconds=0.0,
        )
    )
    assert bounded_200[2].ok is True
    assert bounded_200[2].status_code == 200
    assert bounded_200[2].response_bytes == 1024

    # HTTP 403 preserves status_code; empty body fails cleanly.
    forbidden = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts),
            transport=httpx.MockTransport(lambda _req: httpx.Response(403, text="no")),
            pause_seconds=0.0,
        )
    )
    assert forbidden[2].ok is False
    assert forbidden[2].status_code == 403

    empty_stream = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts),
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(206, content=b"")
            ),
            pause_seconds=0.0,
        )
    )
    assert empty_stream[2].ok is False
    assert empty_stream[2].status_code == 206

    # Redirect to a non-googlevideo host is blocked by the request guard hook.
    def _ssrf_redirect(request: httpx.Request) -> httpx.Response:
        if request.url.host == "rr1---sn-test.googlevideo.com":
            return httpx.Response(
                302, headers={"location": "http://169.254.169.254/latest/meta-data/"}
            )
        raise AssertionError("Guard failed to block SSRF redirect")

    blocked_redirect = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts),
            transport=httpx.MockTransport(_ssrf_redirect),
            pause_seconds=0.0,
        )
    )
    assert blocked_redirect[2].ok is False
    assert "Blocked disallowed YouTube stream URL" in blocked_redirect[2].detail

    # Disallowed initial stream URL from yt-dlp is rejected before fetching.
    bad_host = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(
                opts, stream_url="https://evil.example/video.mp4"
            ),
            transport=httpx.MockTransport(_stream_handler),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in bad_host] == [True, False, False]
    assert "unexpected non-YouTube stream host" in bad_host[1].detail

    bot_block = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts, fail_resolve=True),
            transport=httpx.MockTransport(_stream_handler),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in bot_block] == [True, False, False]
    assert "not a bot" in bot_block[1].detail
    assert "skipped" in bot_block[2].detail

    search_fail = asyncio.run(
        smoke.run_youtube_sponsor_checks(
            settings,
            ydl_factory=lambda opts: _FakeYdl(opts, fail_search=True),
            transport=httpx.MockTransport(_stream_handler),
            pause_seconds=0.0,
        )
    )
    assert [r.ok for r in search_fail] == [False, False, False]
    assert "skipped" in search_fail[1].detail
    assert "skipped" in search_fail[2].detail


def test_run_all_checks_covers_all_twenty_sources_and_youtube(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_all_checks invokes all 20 match sources plus YouTube (68 checks total)."""
    runner_counts: tuple[tuple[str, int], ...] = (
        ("run_wtt_checks", 5),
        ("run_ttbl_checks", 3),
        ("run_ttbl_damen_checks", 3),
        ("run_tleague_checks", 3),
        ("run_ettu_checks", 3),
        ("run_pl_superliga_checks", 3),
        ("run_mltt_checks", 3),
        ("run_jtta_checks", 3),
        ("run_uk_checks", 3),
        ("run_china_checks", 6),
        ("run_sweden_checks", 3),
        ("run_results_ittf_checks", 3),
        ("run_utt_checks", 3),
        ("run_ukraine_checks", 3),
        ("run_russia_checks", 3),
        ("run_korea_checks", 3),
        ("run_spain_checks", 3),
        ("run_multisport_checks", 3),
        ("run_germany_dm_checks", 3),
        ("run_usa_checks", 3),
        ("run_youtube_sponsor_checks", 3),
    )
    assert len(runner_counts) == 21
    called: list[str] = []

    for name, count in runner_counts:

        async def _fake(
            settings: object,
            *,
            pause_seconds: float = 0.0,
            _name: str = name,
            _count: int = count,
        ) -> list[smoke.CheckResult]:
            _ = (settings, pause_seconds)
            called.append(_name)
            return [
                smoke.CheckResult(
                    source=_name,
                    check=f"c{i}",
                    host="example.test",
                    ok=True,
                    status_code=200,
                    response_bytes=10,
                    elapsed_ms=1,
                    detail="ok",
                )
                for i in range(_count)
            ]

        monkeypatch.setattr(smoke, name, _fake)

    results = asyncio.run(smoke.run_all_checks(pause_seconds=0.0))
    assert called == [name for name, _ in runner_counts]
    assert len(results) == 68
