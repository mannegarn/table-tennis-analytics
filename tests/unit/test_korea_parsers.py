"""Unit tests for KSOC and KTTP HTML/JSON parsers and classifiers."""

from __future__ import annotations

from datetime import date

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.korea.parse_ksoc import (
    classify_ksoc_division,
    classify_ksoc_tournament,
    parse_ksoc_date_range,
    parse_ksoc_detail_class_ajax,
    parse_ksoc_match_detail_page,
    parse_ksoc_roster_page,
    parse_ksoc_schedule_page,
    parse_ksoc_tournaments_page,
    strip_ksoc_affiliation_suffix,
)
from tt_stats.korea.parse_kttp import (
    parse_kttp_competitions,
    parse_kttp_player_detail_page,
    parse_kttp_results_page,
    parse_kttp_team_roster_page,
    parse_kttp_teams_page,
    sanitize_kttp_text,
)


def test_ksoc_tournament_classification_all_families_and_date_year() -> None:
    # Jan 2026 Nationals with prior-year toCd prefix must pass by GREATEST(start, end)
    assert classify_ksoc_tournament(
        "제79회 전국남녀종합탁구선수권대회 본선",
        start_date=date(2026, 1, 21),
        end_date=date(2026, 1, 27),
        start_year=2021,
    ) == ("nationals", 79, True, True, None)

    assert classify_ksoc_tournament(
        "제77회 전국남녀종합탁구선수권대회 단식결선TOP32",
        start_date=date(2023, 12, 9),
        end_date=date(2023, 12, 15),
    ) == ("nationals", 77, True, True, None)

    assert classify_ksoc_tournament(
        "제72회 전국남녀종별탁구선수권대회",
        start_date=date(2026, 3, 20),
        end_date=date(2026, 3, 27),
    ) == ("jongbyeol", 72, False, True, None)

    # 학생종별 / 중고학생종별 MUST be excluded
    assert (
        classify_ksoc_tournament(
            "제57회 전국남녀학생종별탁구선수권대회",
            start_date=date(2025, 8, 1),
            end_date=date(2025, 8, 5),
        )[3]
        is False
    )

    # Co-hosted 37th President's Cup MUST remain active presidents_cup
    assert classify_ksoc_tournament(
        "제37회 대통령기 전국탁구대회 겸 제50회 전국소년체육대회",
        start_date=date(2021, 8, 27),
        end_date=date(2021, 9, 2),
    ) == ("presidents_cup", 37, False, True, None)

    assert classify_ksoc_tournament(
        "제105회 전국체육대회",
        start_date=date(2024, 10, 13),
        end_date=date(2024, 10, 17),
    ) == ("national_sports_festival", 105, False, True, None)

    # Senior trials included, U12 호프스 excluded
    assert classify_ksoc_tournament(
        "2023 국가대표 최종선발전",
        start_date=date(2023, 4, 2),
        end_date=date(2023, 4, 4),
    ) == ("trials", None, False, True, None)
    assert (
        classify_ksoc_tournament(
            "2026 호프스(U12) 국가대표 선발전",
            start_date=date(2026, 5, 1),
            end_date=date(2026, 5, 3),
        )[3]
        is False
    )

    # Corporate included
    assert classify_ksoc_tournament(
        "2025 추계 회장기 실업탁구대회",
        start_date=date(2025, 9, 1),
        end_date=date(2025, 9, 6),
    ) == ("corporate", None, False, True, None)

    # Pre-2021 and missing dates excluded cleanly
    assert classify_ksoc_tournament(
        "제74회 전국남녀종합탁구선수권대회",
        start_date=date(2020, 12, 1),
        end_date=date(2020, 12, 7),
        start_year=2021,
    ) == ("excluded", 74, False, False, "before_start_year:2020")

    assert classify_ksoc_tournament(
        "유소년대회",
        start_date=None,
        end_date=None,
    ) == ("excluded", None, False, False, "missing_date")


def test_ksoc_date_range_handles_zero_dates_and_short_end() -> None:
    assert parse_ksoc_date_range("0000.00.00 ~ 0000.00.00") == (None, None)
    assert parse_ksoc_date_range("2021.01.29") == (date(2021, 1, 29), date(2021, 1, 29))
    assert parse_ksoc_date_range("2025.12.28 ~ 01.02") == (
        date(2025, 12, 28),
        date(2026, 1, 2),
    )


def test_ksoc_division_strict_code_classification() -> None:
    # Even non-standard labels like '내셔날'/'코리아' activate by exact detailClassCd
    ajax_payload = {
        "RESULT_CODE": "0000000",
        "LIST": [
            {"DETAIL_CLASS_CD": "09311", "DETAIL_CLASS_NM": "내셔날"},
            {"DETAIL_CLASS_CD": "09611", "DETAIL_CLASS_NM": "코리아"},
            {"DETAIL_CLASS_CD": "09301", "DETAIL_CLASS_NM": "단체전"},
            {"DETAIL_CLASS_CD": "09312", "DETAIL_CLASS_NM": "내셔날남자복식"},
            {"DETAIL_CLASS_CD": "09913", "DETAIL_CLASS_NM": "혼합복식"},
            {"DETAIL_CLASS_CD": "09111", "DETAIL_CLASS_NM": "개인단식"},
        ],
    }
    parsed = parse_ksoc_detail_class_ajax(ajax_payload, to_cd="202208541", kind_cd="3")
    by_code = {d["detail_class_cd"]: d for d in parsed}
    assert by_code["09311"]["is_active"] is True
    assert by_code["09311"]["gender"] == "M"
    assert by_code["09611"]["is_active"] is True
    assert by_code["09611"]["gender"] == "F"
    assert by_code["09301"]["is_active"] is False
    assert by_code["09301"]["exclusion_reason"] == "team_event_excluded"
    assert by_code["09312"]["exclusion_reason"] == "doubles_excluded"
    assert by_code["09913"]["exclusion_reason"] == "mixed_doubles_excluded"
    assert by_code["09111"]["is_active"] is False
    assert classify_ksoc_division("09A11") == ("M", True, None)
    assert classify_ksoc_division("09B11") == ("F", True, None)


def test_ksoc_schedule_mixed_t_and_l_with_html_entities_and_stubs() -> None:
    html_text = """
    <html><body>
      <form id="SearchVO">
        <input name="classCd" value="09" />
        <input name="toCd" value="202513466" />
        <input name="searchApprovalGb" value="A" />
      </form>
      <table><tr><td>Meta</td></tr></table>
      <table>
        <tr><th>세부종목</th><th>라운드</th><th>대진</th></tr>
        <tr onclick="fnEventLeagueResult(
            &#34;3&#34;,&#34;09311&#34;,&#34;1&#34;,&#34;1&#34;,&#34;1&#34;,&#34;I&#34;)">
          <td>개인전</td><td>A조</td>
          <td>
            <span class="teamL">김민혁</span><span class="vs">:</span>
            <span class="teamR">김예능</span><br>
            <span class="teamL">(패) 2</span><span class="vs">:</span>
            <span class="teamR">3 (승)</span>
          </td>
        </tr>
        <tr onclick="fnEventTournamentResult(
            &#34;3&#34;,&#34;09311&#34;,&#34;091003&#34;,&#34;I&#34;)">
          <td>개인전</td><td>예선 3</td>
          <td>
            <span class="teamL">안재현</span><span class="vs">:</span>
            <span class="teamR">문선웅</span><br>
            <span class="teamL">(패) </span><span class="vs">:</span>
            <span class="teamR"> (승)</span>
          </td>
        </tr>
        <tr onclick="fnEventTournamentResult(
            &#34;3&#34;,&#34;09311&#34;,&#34;097004&#34;,&#34;I&#34;)">
          <td>개인전</td><td>8강 4</td>
          <td>
            <span class="teamL">선수A</span><span class="vs">:</span>
            <span class="teamR">선수B</span><br>
            <span class="teamL">(무) </span><span class="vs">:</span>
            <span class="teamR"> (무)</span>
          </td>
        </tr>
      </table>
    </body></html>
    """
    parsed = parse_ksoc_schedule_page(
        html_text, to_cd="202513466", kind_cd="3", detail_class_cd="09311"
    )
    assert parsed["search_vo"]["searchApprovalGb"] == "A"
    assert len(parsed["matches"]) == 3

    m_league, m_wo, m_stub = parsed["matches"]
    assert m_league["gubun"] == "L"
    assert m_league["match_slot_key"] == "1:1:1"
    assert m_league["is_unplayed_stub"] is False

    # Walkover has (패):(승) with empty score -> MUST NOT be marked as unplayed stub
    assert m_wo["gubun"] == "T"
    assert m_wo["match_slot_key"] == "091003"
    assert m_wo["p1_result_tag"] == "패"
    assert m_wo["p2_result_tag"] == "승"
    assert m_wo["is_unplayed_stub"] is False

    # (무):(무) MUST be marked as unplayed stub
    assert m_stub["is_unplayed_stub"] is True


def test_ksoc_match_detail_parses_strictly_pcview_never_mobview() -> None:
    html_text = """
    <html><body>
      <button class="homeBtn pcView">Home</button>
      <div class="boxType02 height01 pcView">
        <div class="teamName win">
          <a href='javascript:fnEventPlayerHistory("201307000781")'>오준성</a>
        </div>
        <div>
          <div class="boardTable01"><table><caption>전적</caption><tbody>
            <tr><td> 승 </td><td>결과</td><td> 패 </td></tr>
            <tr><td> 3 </td><td>점수</td><td> 2 </td></tr>
            <tr><td colspan="3"> 사유코드 : </td></tr>
          </tbody></table></div>
          <div class="boardTable01"><table><caption>세부전적</caption><tbody>
            <tr><td>점수</td><td>세트</td><td>점수</td></tr>
            <tr><td> 6 </td><td> 1세트 </td><td> 11 </td></tr>
            <tr><td> 11 </td><td> 2세트 </td><td> 7 </td></tr>
            <tr><td> 12 </td><td> 5세트 </td><td> 10 </td></tr>
          </tbody></table></div>
        </div>
        <div class="teamName">
          <a href='javascript:fnEventPlayerHistory("201203008748")'>박규현</a>
        </div>
      </div>
      <!-- mobile view duplicates sets and strips idNo -->
      <div class="mobView">
        <div class="teamName">
          <a href='javascript:fnEventPlayerHistory("")'>오준성</a>
        </div>
        <div class="boardTable01"><table><caption>세부전적</caption><tbody>
          <tr><td>99</td><td>1세트</td><td>99</td></tr>
        </tbody></table></div>
        <div class="teamName">
          <a href='javascript:fnEventPlayerHistory("")'>박규현</a>
        </div>
      </div>
    </body></html>
    """
    payload, count = parse_ksoc_match_detail_page(
        html_text,
        to_cd="202514180",
        kind_cd="A",
        detail_class_cd="09A11",
        gubun="T",
        match_slot_key="099000",
        round_label_ko="결승",
    )
    assert count == 1
    assert payload["p1_id_no"] == "201307000781"
    assert payload["p2_id_no"] == "201203008748"
    assert payload["sets"] == [
        {"game_number": 1, "p1_points": 6, "p2_points": 11},
        {"game_number": 2, "p1_points": 11, "p2_points": 7},
        {"game_number": 5, "p1_points": 12, "p2_points": 10},
    ]

    # Empty - | - match returns received_count = 0
    empty_html = """
    <html><body><div class="pcView">
      <div class="teamName"><a>A</a></div>
      <div><div class="boardTable01"><table><caption>전적</caption><tbody>
        <tr><td>-</td><td>결과</td><td>-</td></tr>
        <tr><td></td><td>점수</td><td></td></tr>
        <tr><td colspan="3">사유코드 : </td></tr>
      </tbody></table></div></div>
      <div class="teamName"><a>B</a></div>
    </div></body></html>
    """
    _, empty_count = parse_ksoc_match_detail_page(
        empty_html,
        to_cd="202514180",
        kind_cd="A",
        detail_class_cd="09A11",
        gubun="T",
        match_slot_key="097004",
    )
    assert empty_count == 0


def test_ksoc_roster_dedupes_and_strips_affiliation_suffixes() -> None:
    assert strip_ksoc_affiliation_suffix("근화여자고등학교 (2)") == "근화여자고등학교"
    assert strip_ksoc_affiliation_suffix("미래에셋증권 (여)") == "미래에셋증권"

    html_text = """
    <html><body>
      <table><tr><td>meta</td></tr></table>
      <table>
        <tr>
          <th>소속(학년)</th><th>시도</th><th>성명(성별)</th>
          <th>출생년도</th><th>세부종목 참가팀</th>
        </tr>
        <tr>
          <td>근화여자고등학교 (2)</td><td>경북</td>
          <td><a href="javascript:fnViewHistory('201603007855');">이연수 (남)</a></td>
          <td>2004년생</td><td>단체전</td>
        </tr>
        <tr>
          <td>근화여자고등학교 (2)</td><td>경북</td>
          <td><a href="javascript:fnViewHistory('201603007855');">이연수 (남)</a></td>
          <td>2004년생</td><td>개인전</td>
        </tr>
      </table>
    </body></html>
    """
    parsed = parse_ksoc_roster_page(html_text, to_cd="202514180")
    assert len(parsed["athletes"]) == 1
    ath = parsed["athletes"][0]
    assert ath["id_no"] == "201603007855"
    assert ath["name_ko"] == "이연수"
    assert ath["gender"] == "M"
    assert ath["birth_year"] == 2004
    assert ath["affiliation_clean"] == "근화여자고등학교"
    assert ath["events_ko"] == "단체전, 개인전"


def test_ksoc_tournaments_page_parses_entities_and_zero_date() -> None:
    html_text = """
    <html><body>
      <form id="SearchVO"><input name="classCd" value="09"/></form>
      <span>총게시물 2건</span><span>페이지 : 1 / 1</span>
      <table><tbody>
        <tr onclick="javascript:fnEventInfo(&#39;09&#39;,&#39;202514180&#39;)">
          <td>2</td><td>제79회 전국남녀종합탁구선수권대회 본선</td><td>충북, 제천</td>
          <td>2026.01.21 ~ 2026.01.27</td><td>대회완료</td>
        </tr>
        <tr onclick="javascript:fnEventInfo(&#39;09&#39;,&#39;202106887&#39;)">
          <td>1</td><td>유소년대회</td><td>충북</td>
          <td>0000.00.00 ~ 0000.00.00</td><td>대회완료</td>
        </tr>
      </tbody></table>
    </body></html>
    """
    parsed = parse_ksoc_tournaments_page(html_text)
    assert parsed["total_count"] == 2
    assert parsed["total_pages"] == 1
    assert parsed["rows"][0]["start_date"] == "2026-01-21"
    assert parsed["rows"][1]["start_date"] is None
    assert parsed["rows"][1]["end_date"] is None


def test_kttp_competitions_results_teams_rosters_and_player_detail() -> None:
    assert sanitize_kttp_text("장우진|\xa0(세아)\x07") == "장우진 (세아)"

    comps = parse_kttp_competitions(
        [
            {
                "wr_id": "23",
                "wr_subject": "2025 두나무 프로탁구리그 Final",
                "competition_type": "T",
            },
            {"wr_id": "40", "wr_subject": "뉴테스트 리그", "competition_type": "L"},
            {"wr_id": "50", "wr_subject": "뉴테스트 토너먼트", "competition_type": "T"},
        ],
        competition_year=2025,
    )
    by_key = {c["competition_key"]: c for c in comps}
    assert set(by_key) == {"23-T", "40-L", "50-T"}
    assert by_key["23-T"]["is_active"] is True
    assert by_key["40-L"]["is_active"] is False
    assert by_key["50-T"]["exclusion_reason"] == "test_competition"

    # KTTP results: keeps '경기중' completed card, flags doubles via BOTH label and '/',
    # preserves 7-5 Game 5 first_to_6_deuce score, sanitizes '|' and '\xa0'.
    cp_html = """
    <html><body>
      <div id="bo_list_total"><span>Total 2건</span></div>
      <select id="tournament_id_select">
        <option value="">대진표선택</option>
        <option value="89">남자단식</option>
        <option value="87">남자복식</option>
      </select>
      <div class="game-div_container result_page">
        <h2 class="game-div_info_div_title">결승</h2>
        <span class="game-div_info_div_entry_span">2026 시리즈1 |</span>
        <span class="game-div_info_div_table_span">Table 1</span>
        <span id="t_status_0" class="game-div_info_div_table_span">경기중</span>
        <div class="game-div_result_div_player1">
          <div class="player_name">장우진|(&nbsp;세아)</div>
          <span class="player_score_total win_total_game">3</span>
          <div class="player_score_game">
            <span>11</span><span>9</span><span>11</span><span>8</span><span>7</span>
          </div>
        </div>
        <div class="game-div_result_div_player2">
          <div class="player_name">박규현(미래에셋증권)</div>
          <span class="player_score_total">2</span>
          <div class="player_score_game">
            <span>8</span><span>11</span><span>7</span><span>11</span><span>5</span>
          </div>
        </div>
        <input type="button" value="MATCH INFO" onclick="go_game(
          'https://www.kttp.kr/bbs/page.php?tournament_id=89&competition_id=27#4-1'
        )">
      </div>
      <div class="game-div_container result_page">
        <h2 class="game-div_info_div_title">복식 결승</h2>
        <span class="game-div_info_div_entry_span">2026 시리즈1 |</span>
        <span class="game-div_info_div_table_span">Table 2</span>
        <span id="t_status_1" class="game-div_info_div_table_span">경기종료</span>
        <div class="game-div_result_div_player1">
          <div class="player_name">선수1/선수2(세아)</div>
          <span class="player_score_total win_total_game">3</span>
          <div class="player_score_game">
            <span>11</span><span>11</span><span>11</span>
          </div>
        </div>
        <div class="game-div_result_div_player2">
          <div class="player_name">선수3/선수4(미래에셋증권)</div>
          <span class="player_score_total">0</span>
          <div class="player_score_game">
            <span>5</span><span>6</span><span>7</span>
          </div>
        </div>
        <input type="button" value="MATCH INFO" onclick="go_game(
          'https://www.kttp.kr/bbs/page.php?tournament_id=87&competition_id=27#4-1'
        )">
      </div>
    </body></html>
    """
    res = parse_kttp_results_page(
        cp_html, competition_year=2026, competition_num=27, competition_type="T"
    )
    assert len(res["cards"]) == 2
    c_singles, c_doubles = res["cards"]
    assert c_singles["status_ko"] == "경기중"
    assert c_singles["is_doubles"] is False
    assert c_singles["gender"] == "M"
    assert c_singles["p1_name_ko"] == "장우진"
    assert c_singles["p1_team_ko"] == "세아"
    assert "|" not in c_singles["card_key"]
    assert c_singles["sets"][-1] == {"game_number": 5, "p1_points": 7, "p2_points": 5}
    assert c_doubles["is_doubles"] is True

    # Teams & roster (skips BOTH gubun=3 and gubun=4 coaches!)
    teams_html = """
    <html><body>
      <ul class="team_ul" data-tab="mans_team">
        <li class="content_li">
          <a href="https://www.kttp.kr/bbs/board.php?bo_table=player&gender_type=1&teamid=163">img</a>
          <p class="content_name">세아</p>
        </li>
      </ul>
      <ul class="team_ul" data-tab="womans_team">
        <li class="content_li">
          <a href="https://www.kttp.kr/bbs/board.php?bo_table=player&gender_type=2&teamid=165">img</a>
          <p class="content_name">대한항공</p>
        </li>
      </ul>
    </body></html>
    """
    teams = parse_kttp_teams_page(teams_html)
    assert teams == [
        {"team_id": 163, "gender": "M", "gender_type": 1, "team_name_ko": "세아"},
        {"team_id": 165, "gender": "F", "gender_type": 2, "team_name_ko": "대한항공"},
    ]

    roster_html = """
    <html><body>
      <h3 class="section_h3">감독/코치</h3>
      <ul>
        <li class="content_li">
          <a href="https://www.kttp.kr/bbs/board.php?bo_table=player&gubun=3&teamid=163&wr_id=559">img</a>
          <p class="content_name">감독님 (감독)</p>
        </li>
        <li class="content_li">
          <a href="https://www.kttp.kr/bbs/board.php?bo_table=player&gubun=4&teamid=163&wr_id=560">img</a>
          <p class="content_name">코치님 (코치)</p>
        </li>
      </ul>
      <h3 class="section_h3">선수소개</h3>
      <ul>
        <li class="content_li">
          <a href="https://www.kttp.kr/bbs/board.php?bo_table=player&gubun=3&teamid=163&wr_id=561">img</a>
          <p class="content_name">숨은코치</p>
        </li>
        <li class="content_li">
          <a href="https://www.kttp.kr/bbs/board.php?bo_table=player&teamid=163&wr_id=643">img</a>
          <p class="content_name">장우진</p>
        </li>
      </ul>
    </body></html>
    """
    roster = parse_kttp_team_roster_page(
        roster_html,
        team_id=163,
        gender="M",
        team_name_ko="세아",
        snapshot_year=2026,
    )
    assert roster["players"] == [
        {
            "wr_id": 643,
            "name_ko": "장우진",
            "team_id": 163,
            "team_name_ko": "세아",
            "gender": "M",
        }
    ]

    # Player detail: valid DOB + bad DOB fallback
    detail_html = """
    <html><body><div class="info-table"><table><tbody>
      <tr><td>소속팀</td><td>세아</td></tr>
      <tr><td>이름</td><td>홍길동</td></tr>
      <tr><td>생년월일</td><td>1999-02-30</td></tr>
      <tr><td>신장</td><td>173cm</td></tr>
      <tr><td>최종출신학교</td><td>대전 동산고</td></tr>
      <tr><td>플레이스타일</td><td>오른손 쉐이크 올라운드</td></tr>
      <tr><td>사용라켓</td><td>비스카리아</td></tr>
      <tr><td>러버(전면)</td><td>테너지 05</td></tr>
      <tr><td>러버(후면)</td><td>디그닉스 09c</td></tr>
    </tbody></table></div></body></html>
    """
    profile, pcount = parse_kttp_player_detail_page(
        detail_html, wr_id=999, team_id=163, gender="M"
    )
    assert pcount == 1
    assert profile["dob"] is None  # invalid Feb 30 handled safely without crash!
    assert profile["height_cm"] == 173
    assert profile["alma_mater_ko"] == "대전 동산고"

    with pytest.raises(ApiPayloadError, match=r"Missing div\.info-table"):
        parse_kttp_player_detail_page(
            "<html><body>no table</body></html>", wr_id=1, team_id=163, gender="M"
        )


def test_review_fixes_dash_placeholders_cross_event_guards_and_minor_parsers() -> None:
    # Minor 2: 제0회 does not emit 0; <a href="javascript:fnEventInfo(...)"> works.
    assert (
        classify_ksoc_tournament(
            "제0회 전국남녀종합탁구선수권대회",
            start_date=date(2025, 1, 10),
            end_date=date(2025, 1, 15),
        )[1]
        is None
    )
    href_html = """
    <html><body>
      <form id="SearchVO"><input name="classCd" value="09"/></form>
      <span>총게시물 1건</span><span>페이지 : 1 / 1</span>
      <table><tbody>
        <tr><td>1</td>
            <td><a href="javascript:fnEventInfo('09','202514180')">대회</a></td>
            <td>충북</td><td>2026.01.21 ~ 2026.01.27</td><td>완료</td></tr>
      </tbody></table>
    </body></html>
    """
    assert parse_ksoc_tournaments_page(href_html)["rows"][0]["to_cd"] == "202514180"

    # High 2: Dash placeholders and "00" in 점수 / 사유코드 yield received_count = 0
    dash_html = """
    <html><body><div class="pcView">
      <div class="teamName"><a>A</a></div>
      <div><div class="boardTable01"><table><caption>전적</caption><tbody>
        <tr><td>-</td><td>결과</td><td>-</td></tr>
        <tr><td>-</td><td>점수</td><td>00</td></tr>
        <tr><td colspan="3">사유코드 : -</td></tr>
      </tbody></table></div></div>
      <div class="teamName"><a>B</a></div>
    </div></body></html>
    """
    dash_payload, dash_count = parse_ksoc_match_detail_page(
        dash_html,
        to_cd="202514180",
        kind_cd="A",
        detail_class_cd="09A11",
        gubun="T",
        match_slot_key="097004",
    )
    assert dash_count == 0
    assert dash_payload["p1_sets_raw"] == ""
    assert dash_payload["reason_code_ko"] == ""

    # High 3: Cross-event toCd & cross-division detailClassCd raise ApiPayloadError.
    wrong_event_sched = """
    <html><body>
      <form id="SearchVO"><input name="toCd" value="202499999"/></form>
      <table><tr><td>meta</td></tr></table>
      <table><tr><th>세부종목</th><th>라운드</th><th>대진</th></tr></table>
    </body></html>
    """
    with pytest.raises(ApiPayloadError, match="toCd mismatch"):
        parse_ksoc_schedule_page(
            wrong_event_sched, to_cd="202514180", kind_cd="A", detail_class_cd="09A11"
        )

    wrong_div_sched = """
    <html><body>
      <form id="SearchVO"><input name="toCd" value="202514180"/></form>
      <table><tr><td>meta</td></tr></table>
      <table>
        <tr><th>세부종목</th><th>라운드</th><th>대진</th></tr>
        <tr onclick="fnEventTournamentResult('B','09B11','091001','I')">
          <td>개인전</td><td>예선</td><td></td>
        </tr>
      </table>
    </body></html>
    """
    with pytest.raises(ApiPayloadError, match="division mismatch"):
        parse_ksoc_schedule_page(
            wrong_div_sched, to_cd="202514180", kind_cd="A", detail_class_cd="09A11"
        )

    # Minor 3: KTTP anchored "test" word boundary + spaced DOB "1995. 09. 10"
    comps = parse_kttp_competitions(
        [
            {"wr_id": "24", "wr_subject": "2026 Contest Cup", "competition_type": "T"},
            {"wr_id": "25", "wr_subject": "2026 Test Cup", "competition_type": "T"},
        ],
        competition_year=2026,
    )
    assert comps[0]["is_active"] is True
    assert comps[1]["is_active"] is False

    spaced_dob_html = """
    <html><body><div class="info-table"><table><tbody>
      <tr><td>이름</td><td>홍길동</td></tr>
      <tr><td>생년월일</td><td>1995. 09. 10</td></tr>
    </tbody></table></div></body></html>
    """
    sp_profile, sp_count = parse_kttp_player_detail_page(
        spaced_dob_html, wr_id=777, team_id=163, gender="M"
    )
    assert sp_count == 1
    assert sp_profile["dob"] == "1995-09-10"

    # Compound KSOC default tags (기권승 / 기권패) count as resolved in parser & lander.
    from tt_stats.korea.land import count_ksoc_match_detail

    wo_tag_html = """
    <html><body><div class="pcView">
      <div class="teamName"><a>A</a></div>
      <div><div class="boardTable01"><table><caption>전적</caption><tbody>
        <tr><td>기권승</td><td>결과</td><td>기권패</td></tr>
        <tr><td>0</td><td>점수</td><td>0</td></tr>
        <tr><td colspan="3">사유코드 : -</td></tr>
      </tbody></table></div></div>
      <div class="teamName"><a>B</a></div>
    </div></body></html>
    """
    wo_payload, wo_count = parse_ksoc_match_detail_page(
        wo_tag_html,
        to_cd="202514180",
        kind_cd="A",
        detail_class_cd="09A11",
        gubun="T",
        match_slot_key="097005",
    )
    assert wo_count == 1
    assert count_ksoc_match_detail(wo_payload) == 1
