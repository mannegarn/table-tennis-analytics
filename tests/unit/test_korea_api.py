"""Unit tests for KSOC and KTTP routes, clients, session recovery, and pagination."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.korea_api import KsocClient, KttpClient
from tt_stats.core.clients.korea_routes import (
    KSOC_INF301_URL,
    format_kttp_competition_key,
    get_ksoc_match_detail_route,
    get_kttp_results_page_route,
    parse_kttp_competition_key,
    validate_ksoc_to_cd,
)
from tt_stats.core.config import Settings
from tt_stats.korea.parse_ksoc import KsocSessionExpiredError


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        postgres_password="test",  # noqa: S106
        korea_ksoc_max_concurrent_requests=3,
        korea_ksoc_min_request_interval_seconds=0.0,
        korea_kttp_max_concurrent_requests=1,
        korea_kttp_min_request_interval_seconds=0.0,
        request_jitter_seconds=0.0,
        max_retry_attempts=2,
        retry_wait_min_seconds=0.01,
        retry_wait_max_seconds=0.02,
    )


def _inf201_page(
    *,
    page: int,
    total_pages: int,
    total_count: int,
    rows: list[tuple[str, str, str]],
) -> str:
    tr_html = "".join(
        f"<tr onclick=\"javascript:fnEventInfo('09','{to_cd}')\">"
        f"<td>1</td><td>{name}</td><td>충북</td><td>{dates}</td><td>대회완료</td></tr>"
        for to_cd, name, dates in rows
    )
    return (
        f"<html><body>"
        f"<form id='SearchVO'><input name='classCd' value='09'/>"
        f"<input name='pageIndex' value='{page}'/></form>"
        f"<div>총게시물 {total_count}건 | 페이지 : {page} / {total_pages}</div>"
        f"<table><tbody>{tr_html}</tbody></table>"
        f"<ul class='paging'><li class='active'><a href='#'>{page}</a></li>"
        f"<li class='last'>"
        f"<a onclick='linkPage({total_pages});return false;'>끝</a></li></ul>"
        f"</body></html>"
    )


def _inf306_html(p1_id: str, p2_id: str) -> str:
    return f"""
    <html><body>
      <div class="boxType02 pcView">
        <div class="teamName win">
          <a href='javascript:fnEventPlayerHistory("{p1_id}")'>오준성</a>
        </div>
        <div>
          <div class="boardTable01"><table><caption>전적</caption><tbody>
            <tr><td>승</td><td>결과</td><td>패</td></tr>
            <tr><td>3</td><td>점수</td><td>0</td></tr>
            <tr><td colspan="3">사유코드 : </td></tr>
          </tbody></table></div>
          <div class="boardTable01"><table><caption>세부전적</caption><tbody>
            <tr><td>11</td><td>1세트</td><td>8</td></tr>
          </tbody></table></div>
        </div>
        <div class="teamName">
          <a href='javascript:fnEventPlayerHistory("{p2_id}")'>박규현</a>
        </div>
      </div>
    </body></html>
    """


def _kttp_cp_result_page(
    *,
    total_count: int,
    comp_num: int,
    page: int,
    max_page: int,
    slots: list[tuple[str, str]],
) -> str:
    cards_html = ""
    for tid, slot in slots:
        go_url = (
            "https://www.kttp.kr/bbs/page.php"
            f"?tournament_id={tid}&competition_id={comp_num}#{slot}"
        )
        cards_html += f"""
        <div class="game-div_container result_page">
          <h2 class="game-div_info_div_title">결승</h2>
          <span class="game-div_info_div_entry_span">2025 프로탁구리그 |</span>
          <span class="game-div_info_div_table_span">Table 1</span>
          <span id="t_status_0" class="game-div_info_div_table_span">경기종료</span>
          <div class="game-div_result_div_player1">
            <div class="player_name">장우진(세아)</div>
            <span class="player_score_total win_total_game">3</span>
            <div class="player_score_game">
              <span>11</span><span>11</span><span>11</span>
            </div>
          </div>
          <div class="game-div_result_div_player2">
            <div class="player_name">박규현(미래에셋증권)</div>
            <span class="player_score_total">0</span>
            <div class="player_score_game">
              <span>8</span><span>9</span><span>7</span>
            </div>
          </div>
          <input type="button" value="MATCH INFO" onclick="go_game('{go_url}')">
        </div>
        """
    return f"""
    <html><body>
      <div id="bo_list_total"><span>Total {total_count}건</span></div>
      <select id="tournament_id_select">
        <option value="">대진표선택</option>
        <option value="83">파이널리그 남자개인단식</option>
      </select>
      {cards_html}
      <nav class="pg_wrap"><strong class="pg_current">{page}</strong>
        <a href="./board.php?bo_table=cp_result&amp;page={max_page}"
           class="pg_end">맨끝</a>
      </nav>
    </body></html>
    """


def test_korea_routes_validators_and_headers() -> None:
    assert validate_ksoc_to_cd("202514180") == "202514180"
    assert validate_ksoc_to_cd("G2007") == "G2007"
    assert validate_ksoc_to_cd("y2018") == "y2018"
    with pytest.raises(ValueError, match="Invalid KSOC to_cd"):
        validate_ksoc_to_cd("bad-cd")

    assert format_kttp_competition_key(23, "T") == "23-T"
    assert parse_kttp_competition_key("16-L") == (16, "L")
    with pytest.raises(ValueError, match="Invalid KTTP competition_key"):
        parse_kttp_competition_key("23|T")

    inf306 = get_ksoc_match_detail_route(
        to_cd="202514180",
        kind_cd="A",
        detail_class_cd="09A11",
        gubun="T",
        rh_cd="099000",
        search_vo={"searchApprovalGb": "Y", "searchEntryGb": "1"},
    )
    assert inf306["headers"]["referer"] == KSOC_INF301_URL
    assert inf306["data"]["searchApprovalGb"] == "Y"
    assert inf306["data"]["rhCd"] == "099000"
    assert inf306["data"]["gubun"] == "T"

    kttp_res = get_kttp_results_page_route(
        competition_year=2025,
        competition_num=23,
        competition_type="T",
        page=2,
    )
    assert kttp_res["params"]["competition_year"] == "2025"
    assert kttp_res["params"]["competition_id"] == "23|T"
    assert kttp_res["headers"]["connection"] == "close"


async def test_ksoc_host_allowlist_blocks_disallowed_urls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="ok")

    async with KsocClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError, match="Blocked disallowed KSOC"):
            await client.post_form(url="https://evil.example.com/TT/INF201.do", data={})
        with pytest.raises(ApiRequestError, match="Blocked non-standard port"):
            await client.post_form(
                url="https://result.sports.or.kr:8443/TT/INF201.do", data={}
            )


async def test_ksoc_concurrent_session_reinit_no_deadlock_no_clobber() -> None:
    """3 concurrent workers expiring trigger 1 reinit; stale Set-Cookie is ignored."""
    init_calls = 0
    saw_fresh_session = 0
    seen_cookies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal init_calls, saw_fresh_session
        path = request.url.path
        cookie_hdr = request.headers.get("cookie", "")
        if path == "/TT/INF201.do" and request.method == "GET":
            init_calls += 1
            sid = f"sid-{init_calls}"
            return httpx.Response(
                200,
                text=_inf201_page(
                    page=1,
                    total_pages=1,
                    total_count=1,
                    rows=[
                        (
                            "202514180",
                            "제79회 전국남녀종합탁구선수권대회 본선",
                            "2026.01.21 ~ 2026.01.27",
                        )
                    ],
                ),
                headers={"Set-Cookie": f"JSESSIONID={sid}; Path=/"},
            )
        if path == "/TT/INF306.do":
            seen_cookies.append(cookie_hdr)
            if "JSESSIONID=sid-1" in cookie_hdr:
                # Simulate session expiry (302 on first, soft pageInit on others)
                # plus a hostile stale Set-Cookie that must NOT overwrite sid-2!
                if len(seen_cookies) == 1:
                    return httpx.Response(
                        302,
                        headers={
                            "Location": "/TT/INF201.do",
                            "Set-Cookie": "JSESSIONID=stale-bad; Path=/",
                        },
                    )
                return httpx.Response(
                    200,
                    text=(
                        "<html><head><script>function pageInit(){"
                        'var frm=document.SearchVO;frm.action="/TT/INF201.do";'
                        "frm.submit();}</script></head>"
                        '<body onload="pageInit()"></body></html>'
                    ),
                    headers={"Set-Cookie": "JSESSIONID=stale-bad; Path=/"},
                )
            saw_fresh_session += 1
            return httpx.Response(
                200,
                text=_inf306_html("201307000781", "201203008748"),
                # Even a late non-INF201 response trying to set a cookie is ignored.
                headers={"Set-Cookie": "JSESSIONID=rogue; Path=/"},
            )
        return httpx.Response(404)

    async with KsocClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.persist_cookies is True
        results = await asyncio.gather(
            *[
                client.fetch_match_detail(
                    to_cd="202514180",
                    kind_cd="A",
                    detail_class_cd="09A11",
                    gubun="T",
                    match_slot_key=f"09100{i}",
                    rh_cd=f"09100{i}",
                )
                for i in (1, 2, 3)
            ]
        )
        assert len(results) == 3
        # Exactly 1 initial session + 1 shared reinit (NOT 3 reinits!)
        assert init_calls == 2
        assert saw_fresh_session == 3
        assert client.session_generation == 2
        assert client._http.cookies.get("JSESSIONID") == "sid-2"


async def test_ksoc_reinit_capped_at_one_retry() -> None:
    init_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal init_calls
        if request.url.path == "/TT/INF201.do" and request.method == "GET":
            init_calls += 1
            return httpx.Response(
                200,
                text=_inf201_page(
                    page=1,
                    total_pages=1,
                    total_count=1,
                    rows=[
                        (
                            "202514180",
                            "제79회 전국남녀종합탁구선수권대회 본선",
                            "2026.01.21 ~ 2026.01.27",
                        )
                    ],
                ),
                headers={"Set-Cookie": f"JSESSIONID=s{init_calls}; Path=/"},
            )
        return httpx.Response(302, headers={"Location": "/TT/INF201.do"})

    async with KsocClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(KsocSessionExpiredError):
            await client.fetch_roster("202514180")
        assert init_calls == 2


async def test_ksoc_divisions_uses_json_ajax_and_inf201_pagination_guards() -> None:
    ajax_content_types: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/TT/INF201.do":
            if request.method == "GET":
                return httpx.Response(
                    200,
                    text=_inf201_page(
                        page=1,
                        total_pages=2,
                        total_count=2,
                        rows=[
                            (
                                "202514180",
                                "제79회 전국남녀종합탁구선수권대회 본선",
                                "2026.01.21 ~ 2026.01.27",
                            )
                        ],
                    ),
                )
            form = parse_qs(request.content.decode("utf-8"))
            page = int(form["pageIndex"][0])
            return httpx.Response(
                200,
                text=_inf201_page(
                    page=page,
                    total_pages=2,
                    total_count=2,
                    rows=[("202106887", "유소년대회", "0000.00.00 ~ 0000.00.00")],
                ),
            )
        if request.url.path == "/TT/INF202.do":
            return httpx.Response(
                200,
                text=(
                    "<form id='SearchVO'><input name='toCd' value='202514180'/></form>"
                    '<a onclick=\'fnEventSchedule("A","09A11")\'>남자부</a>'
                ),
            )
        if request.url.path == "/TT/code/selectDetailClassCdListAjax.do":
            ct = request.headers.get("content-type", "")
            ajax_content_types.append(ct)
            if "application/json" not in ct:
                return httpx.Response(415)
            body = json.loads(request.content.decode("utf-8"))
            assert body == {"classCd": "09", "toCd": "202514180", "kindCd": "A"}
            return httpx.Response(
                200,
                json={
                    "RESULT_CODE": "0000000",
                    "LIST": [
                        {"DETAIL_CLASS_CD": "09A11", "DETAIL_CLASS_NM": "개인전"},
                        {"DETAIL_CLASS_CD": "09A12", "DETAIL_CLASS_NM": "개인복식"},
                    ],
                },
            )
        return httpx.Response(404)

    async with KsocClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        rows = await client.fetch_all_tournaments(max_pages=5)
        assert [r["to_cd"] for r in rows] == ["202514180", "202106887"]
        assert rows[1]["start_date"] is None

        with pytest.raises(ApiPayloadError, match="exceeding max_pages=1"):
            await client.fetch_all_tournaments(max_pages=1)

        div_resp = await client.fetch_event_divisions("202514180")
        assert len(ajax_content_types) == 1
        assert "application/json" in ajax_content_types[0]
        assert len(div_resp.data["divisions"]) == 2
        assert [d["is_active"] for d in div_resp.data["divisions"]] == [True, False]


async def test_kttp_client_pagination_fallback_guard_and_429_hook() -> None:
    seen_connection_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_connection_headers.append(request.headers.get("connection", ""))
        page = int(request.url.params.get("page", "1"))
        comp_id = request.url.params.get("hid_competition_id")
        if comp_id == "99":
            # Simulate unfiltered 500 fallback returning card from comp 23!
            return httpx.Response(
                200,
                text=_kttp_cp_result_page(
                    total_count=1,
                    comp_num=23,
                    page=1,
                    max_page=1,
                    slots=[("83", "4-1")],
                ),
            )
        if comp_id == "88":
            # Simulate repeated page 1 cards on page 2!
            return httpx.Response(
                200,
                text=_kttp_cp_result_page(
                    total_count=2,
                    comp_num=88,
                    page=page,
                    max_page=2,
                    slots=[("83", "4-1")],
                ),
            )
        if page == 1:
            return httpx.Response(
                200,
                text=_kttp_cp_result_page(
                    total_count=2,
                    comp_num=23,
                    page=1,
                    max_page=2,
                    slots=[("83", "4-1")],
                ),
            )
        return httpx.Response(
            200,
            text=_kttp_cp_result_page(
                total_count=2,
                comp_num=23,
                page=2,
                max_page=2,
                slots=[("83", "3-1")],
            ),
        )

    async with KttpClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.persist_cookies is False
        resp = await client.fetch_competition_results(
            competition_year=2025,
            competition_num=23,
            competition_type="T",
            competition_name_ko="2025 Final",
            max_pages=5,
        )
        assert resp.data["total_count"] == 2
        assert [c["card_key"] for c in resp.data["cards"]] == [
            "23-T:83:4-1",
            "23-T:83:3-1",
        ]
        assert all(h == "close" for h in seen_connection_headers)

        # Unfiltered fallback guard rejects mismatched competition_id
        with pytest.raises(ApiPayloadError, match="filter fallback detected"):
            await client.fetch_competition_results(
                competition_year=2025,
                competition_num=99,
                competition_type="T",
                competition_name_ko="Other",
            )

        # Duplicate card slot across pages fails loudly
        with pytest.raises(ApiPayloadError, match="Duplicate/repeated KTTP card slot"):
            await client.fetch_competition_results(
                competition_year=2025,
                competition_num=88,
                competition_type="T",
                competition_name_ko="Dup",
            )

        # max_pages exhaustion fails loudly
        with pytest.raises(ApiPayloadError, match="hit max_pages=1"):
            await client.fetch_competition_results(
                competition_year=2025,
                competition_num=23,
                competition_type="T",
                competition_name_ko="2025 Final",
                max_pages=1,
            )


async def test_kttp_429_pause_hook_and_host_allowlist() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0.01"})
        return httpx.Response(
            200,
            json=[{"wr_id": "23", "wr_subject": "2025 Final", "competition_type": "T"}],
        )

    async with KttpClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        comps = await client.fetch_competitions(2025)
        assert len(comps) == 1
        assert calls == 2
        assert client._next_request_at > 0.0

        with pytest.raises(ApiRequestError, match="Blocked disallowed KTTP"):
            await client.get_json(url="https://example.org/bbs/get_competition.php")


async def test_ksoc_inf202_to_cd_mismatch_and_discover_failure_run_persistence() -> (
    None
):
    from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KSOC_TOURNAMENTS, RunRecord
    from tt_stats.korea.discover import discover_korea_targets

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/TT/INF201.do":
            return httpx.Response(
                200,
                text=_inf201_page(
                    page=1,
                    total_pages=1,
                    total_count=1,
                    rows=[
                        (
                            "202514180",
                            "제79회 전국남녀종합탁구선수권대회",
                            "2026.01.21 ~ 2026.01.27",
                        )
                    ],
                ),
            )
        if request.url.path == "/TT/INF202.do":
            # Mismatched toCd from session drift MUST fail loudly!
            return httpx.Response(
                200,
                text=(
                    "<form id='SearchVO'><input name='toCd' value='202499999'/></form>"
                ),
            )
        return httpx.Response(404)

    async with KsocClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiPayloadError, match="toCd mismatch"):
            await client.fetch_event_divisions("202514180")

    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    recorded: list[RunRecord] = []
    async with KsocClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(failing_handler),
    ) as bad_client:
        with pytest.raises(ApiRequestError):
            await discover_korea_targets(
                bad_client,
                None,
                include_kttp=False,
                runs_out=recorded,
            )
    assert len(recorded) == 1
    assert recorded[0].endpoint == ENDPOINT_KOREA_KSOC_TOURNAMENTS
    assert recorded[0].status == "failed"
