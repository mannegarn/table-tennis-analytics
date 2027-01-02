"""Unit tests for Chinese domestic upstream parsers."""

from __future__ import annotations

import pytest

from tt_stats.china.parse_ttmedia import parse_ttmedia_event
from tt_stats.china.parse_ttmedia_player import (
    map_nationality_to_ioc,
    parse_ttmedia_player_profile,
)
from tt_stats.china.parse_zhwiki import parse_zhwiki_national_games, to_simplified

_LP = "\uff08"
_RP = "\uff09"
_ND = "\u2013"


def test_parse_zhwiki_national_games_extracts_ms_ws_and_normalizes_chinese() -> None:
    wikitext = f"""
==男單籤表==
===決賽階段===
{{{{4TeamBracket|sets=7
| RD1=四強
| RD2=決賽
| RD2b=銅牌戰
| RD1-team01={{{{ font color | blue |王楚欽}}}}<br>{_LP}北京{_RP}
| RD1-score01-1='''11'''
| RD1-score01-2=9
| RD1-score01-3=5
| RD1-score01-4=7
| RD1-score01-5=8
| RD1-team02='''{{{{font color | blue |樊振東}}}}<br>{_LP}上海{_RP}'''
| RD1-score02-1=7
| RD1-score02-2='''11'''
| RD1-score02-3='''11'''
| RD1-score02-4='''11'''
| RD1-score02-5='''11'''
| RD2-team01='''{{{{font color | blue |樊振东}}}}<br>{_LP}上海{_RP}'''{{{{gold1}}}}
| RD2-score01-1='''11'''
| RD2-score01-2=8
| RD2-score01-3='''11'''
| RD2-score01-4='''11'''
| RD2-score01-5='''11'''
| RD2-team02={{{{ font color | blue | 黃鎮廷}}}}<br>{_LP}香港{_RP}{{{{silver2}}}}
| RD2-score02-1=9
| RD2-score02-2='''11'''
| RD2-score02-3=5
| RD2-score02-4=3
| RD2-score02-5=4
}}}}

==女單籤表==
{{{{4TeamBracket|sets=7
| RD1=四強
| RD2=決賽
| RD1-team01={{{{ font color | blue |孫穎莎}}}}<br>{_LP}河北{_RP}
| RD1-score01-1='''11'''
| RD1-score01-2='''11'''
| RD1-score01-3='''11'''
| RD1-score01-4='''11'''
| RD1-team02={{{{ font color | blue |杜凱琹}}}}<br>{_LP}香港{_RP}
| RD1-score02-1=6
| RD1-score02-2=7
| RD1-score02-3=8
| RD1-score02-4=9
| RD2-team01=輪空
| RD2-team02=孫穎莎
}}}}

== 混合双打 ==
ignored
"""
    parsed = parse_zhwiki_national_games(
        {"parse": {"title": "Test", "revid": 42, "wikitext": {"*": wikitext}}},
        event_key="2025_national_games_adult",
    )
    assert parsed["page_revid"] == 42
    assert len(parsed["matches"]) == 3
    m_ids = {
        p["source_player_id"] for p in parsed["players"] if p["gender_category"] == "M"
    }
    assert m_ids == {
        "zhw:2025_national_games_adult:M:王楚钦",
        "zhw:2025_national_games_adult:M:樊振东",
        "zhw:2025_national_games_adult:M:黄镇廷",
    }
    hkg = next(
        p
        for p in parsed["players"]
        if p["source_player_id"] == "zhw:2025_national_games_adult:M:黄镇廷"
    )
    assert hkg["country_code"] == "HKG"
    f_hkg = next(
        p
        for p in parsed["players"]
        if p["source_player_id"] == "zhw:2025_national_games_adult:F:杜凯琹"
    )
    assert f_hkg["country_code"] == "HKG"
    assert parsed["matches"][0]["round_code"] == "SF"
    assert parsed["matches"][1]["round_code"] == "F"
    assert len(parsed["matches"][1]["games"]) == 5


def test_parse_zhwiki_handles_semifinal_label_and_disambiguation_wikilinks() -> None:
    wikitext = f"""
==男单签表==
{{{{4TeamBracket|sets=7
| RD1=半决赛
| RD2=决赛
| RD1-team1=[[黃鎮廷 (乒乓球運動員)|黃鎮廷]]<br>{_LP}香港{_RP}
| RD1-score1-1=11
| RD1-score1-2=11
| RD1-score1-3=11
| RD1-score1-4=11
| RD1-team2=閻安<br>{_LP}北京{_RP}
| RD1-score2-1=8
| RD1-score2-2=7
| RD1-score2-3=6
| RD1-score2-4=5
| RD2-team1=黃鎮廷<br>{_LP}香港{_RP}
| RD2-score1-1=11
| RD2-score1-2=11
| RD2-score1-3=11
| RD2-score1-4=11
| RD2-team2=高鈞<br>{_LP}河北{_RP}
| RD2-score2-1=9
| RD2-score2-2=8
| RD2-score2-3=7
| RD2-score2-4=6
}}}}
"""
    parsed = parse_zhwiki_national_games(
        {"parse": {"title": "Test", "revid": 7, "wikitext": {"*": wikitext}}},
        event_key="2025_national_games_adult",
    )
    assert [m["round_code"] for m in parsed["matches"]] == ["SF", "F"]
    assert len({m["source_match_id"] for m in parsed["matches"]}) == 2
    by_id = {p["source_player_id"]: p for p in parsed["players"]}
    assert by_id["zhw:2025_national_games_adult:M:黄镇廷"]["country_code"] == "HKG"
    assert "zhw:2025_national_games_adult:M:阎安" in by_id
    assert "zhw:2025_national_games_adult:M:高钧" in by_id


def test_parse_ttmedia_cttsl_inline_and_img_set_layouts() -> None:
    p_base = "https://tabletennis.media/players"
    html_2025 = (
        '<div class="entry-content"><p>'
        "<strong>1/2 FINAL</strong><br/>"
        '<img data-image-title="Set-3-W"/> <img data-image-title="China"/>'
        ' Huangshi TTC <img data-image-title="Playoff"/><br/>'
        f'2 {_ND} <img data-image-title="China"/>'
        ' Shantou Mingrun <img data-image-title="Bronze Medal"/><br/>'
        '<img data-image-title="Set-3-W"/>'
        '<img data-image-title="Points-11-W"/>'
        '<img data-image-title="Points-7-L"/>'
        '<img data-image-title="Points-11-W"/>'
        '<img data-image-title="Points-11-W"/>'
        f'<img data-image-title="China"/>'
        f' <a href="{p_base}/xiang-peng/">Xiang Peng</a><br/>'
        '<img data-image-title="Set-1-L"/>'
        '<img data-image-title="Points-6-L"/>'
        '<img data-image-title="Points-11-W"/>'
        '<img data-image-title="Points-6-L"/>'
        '<img data-image-title="Points-8-L"/>'
        f'<img data-image-title="China"/>'
        f' <a href="{p_base}/chen-yuanyu/">Chen Yuanyu</a>'
        "</p><p>"
        "<strong>ROUND 1</strong><br/>"
        f'3 {_ND} <img data-image-title="China"/> Shandong Weiqiao TTC<br/>'
        f'0 {_ND} <img data-image-title="China"/> Sichuan TTC<br/>'
        '<img data-image-title="Chinese Taipei"/> '
        f'<a href="{p_base}/lin-yun-ju/">Lin Yun-ju</a> {_ND} '
        '<img data-image-title="Japan"/> '
        f'<a href="{p_base}/sora-matsushima/">Sora Matsushima</a> '
        "3-1 (11-5, 8-11, 11-8, 13 -11)<br/>"
        '<img data-image-title="China"/> '
        f'<a href="{p_base}/liang-jingkun/">Liang Jingkun</a> {_ND} '
        '<img data-image-title="China"/> Yuan Licen 0-3 (INJ)'
        "</p></div>"
    )
    parsed = parse_ttmedia_event(
        html_2025,
        event_key="2025_cttsl_men",
        competition_type="cttsl",
        gender_category="M",
        is_first_to_8_games=False,
    )
    assert len(parsed["ties"]) == 2
    assert parsed["ties"][0]["team_a_name"] == "Huangshi TTC"
    assert parsed["ties"][0]["team_b_name"] == "Shantou Mingrun"
    assert parsed["ties"][0]["team_a_score"] == 3
    assert parsed["ties"][0]["team_b_score"] == 2

    singles = [m for m in parsed["matches"] if m["discipline"] == "singles"]
    assert len(singles) == 3
    assert len(singles[0]["games"]) == 4
    assert singles[0]["games"][1] == {
        "game_number": 2,
        "p1_points": 7,
        "p2_points": 11,
    }
    assert len(singles[1]["games"]) == 4
    assert singles[1]["games"][3] == {
        "game_number": 4,
        "p1_points": 13,
        "p2_points": 11,
    }
    assert singles[1]["p1_country_code"] == "TPE"
    assert singles[1]["p2_country_code"] == "JPN"
    assert singles[2]["result_suffix"] == "INJ"
    assert singles[2]["overall_score_raw"] == "0-3 INJ"
    assert singles[2]["games"] == []


def test_parse_ttmedia_2026_cttsl_ignores_stray_icon_player_link() -> None:
    p_base = "https://tabletennis.media/players"
    html_2026 = (
        '<div class="entry-content"><p>'
        "<strong>ROUND 11</strong><br/>"
        '<img data-image-title="Set-8-W"/> <img data-image-title="China"/>'
        f' Shandong Weiqiao <a href="{p_base}/xue-fei/">'
        '<img data-image-title="Playoff"/></a><br/>'
        '<img data-image-title="Set-5-L"/> <img data-image-title="China"/>'
        " Shanghai Zhongxing<br/>"
        '<img data-image-title="Set-1-W"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/wang-chuqin/">Wang Chuqin</a><br/>'
        '<img data-image-title="Set-0-L"/> <img data-image-title="China"/>'
        f' Li Mingxu <a href="{p_base}/xue-fei/"> </a>'
        "</p></div>"
    )
    parsed = parse_ttmedia_event(
        html_2026,
        event_key="2026_cttsl_men",
        competition_type="cttsl",
        gender_category="M",
        is_first_to_8_games=True,
    )
    assert len(parsed["ties"]) == 1
    assert parsed["ties"][0]["team_a_score"] == 8
    assert parsed["ties"][0]["is_first_to_8_games"] is True
    assert len(parsed["matches"]) == 1
    m = parsed["matches"][0]
    assert m["match_format"] == "fixed_3_games"
    assert m["scheduled_games"] == 3
    assert m["best_of"] is None
    assert m["p1_source_player_id"] == "ttm:wang-chuqin"
    assert m["p2_source_player_id"] == "ttm_name:2026_cttsl_men:M:li-mingxu"
    assert m["p2_player_slug"] is None
    assert "xue-fei" not in parsed["linked_player_slugs"]


def test_parse_ttmedia_2026_cttsl_preserves_1_1_draw_and_mixed_ret_suffix() -> None:
    p_base = "https://tabletennis.media/players"
    html_2026 = (
        '<div class="entry-content"><p>'
        "<strong>ROUND 2</strong><br/>"
        '<img data-image-title="Set-8-W"/> <img data-image-title="China"/>'
        " Shandong Weiqiao<br/>"
        '<img data-image-title="Set-6-L"/> <img data-image-title="China"/>'
        " Shanghai Zhongxing<br/>"
        '<img data-image-title="Set-1-D"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/wang-chuqin/">Wang Chuqin</a><br/>'
        '<img data-image-title="Set-1-D"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/fan-zhendong/">Fan Zhendong</a>'
        "</p></div>"
    )
    parsed = parse_ttmedia_event(
        html_2026,
        event_key="2026_cttsl_men",
        competition_type="cttsl",
        gender_category="M",
        is_first_to_8_games=True,
    )
    assert len(parsed["matches"]) == 1
    assert parsed["matches"][0]["games_won_p1"] == 1
    assert parsed["matches"][0]["games_won_p2"] == 1
    assert parsed["matches"][0]["overall_score_raw"] == "1-1"


def test_parse_ttmedia_2026_all_china_playoff_bo5_and_bo7() -> None:
    html_nat = (
        '<div class="entry-content">'
        "<p><strong>SINGLES EVENT</strong></p>"
        '<div class="tt-playoff">'
        '<h2 class="playoff-title"><span>FINAL</span></h2>'
        '<div class="bracket"><div class="entrants">'
        '<div class="entrant"><div class="player-line">'
        '<span class="score win">4</span><img alt="CHN" class="flag"/>'
        '<span class="name"><a href="/players/wen-ruibo/">Wen Ruibo</a></span>'
        '</div><div class="set-scores">(12, 11, 11, 11)</div></div>'
        '<div class="entrant"><div class="player-line">'
        '<span class="score">0</span><img alt="CHN" class="flag"/>'
        '<span class="name"><a href="/players/lin-gaoyuan/">Lin Gaoyuan</a></span>'
        '</div><div class="set-scores">(10, 5, 5, 8)</div></div>'
        "</div></div></div>"
        '<div class="tt-playoff">'
        '<h2 class="playoff-title"><span>ROUND OF 32</span></h2>'
        '<div class="bracket"><div class="entrants">'
        '<div class="entrant"><div class="player-line">'
        '<span class="score win">3</span><img alt="CHN" class="flag"/>'
        '<span class="name">Xie Yunxi</span></div></div>'
        '<div class="entrant"><div class="player-line">'
        '<span class="score">0</span><img alt="CHN" class="flag"/>'
        '<span class="name"><a href="/players/chen-yuanyu/">Chen Yuanyu</a></span>'
        "</div></div>"
        "</div></div></div>"
        "<p><strong>DOUBLES EVENT</strong></p>"
        '<div class="tt-playoff">'
        '<h2 class="playoff-title"><span>FINAL</span></h2>'
        "</div></div>"
    )
    parsed = parse_ttmedia_event(
        html_nat,
        event_key="2026_all_china_men",
        competition_type="national_championships",
        gender_category="M",
    )
    assert len(parsed["matches"]) == 2
    final_m, r32_m = parsed["matches"]
    assert final_m["round_code"] == "F"
    assert final_m["match_format"] == "best_of_7"
    assert len(final_m["games"]) == 4
    assert final_m["games"][0] == {
        "game_number": 1,
        "p1_points": 12,
        "p2_points": 10,
    }
    assert r32_m["round_code"] == "R32"
    assert r32_m["match_format"] == "best_of_5"
    assert r32_m["games"] == []


def test_parse_ttmedia_2026_cttsl_finals_tt_team_game_blocks() -> None:
    html_finals = """
    <div class="entry-content">
      <div class="tt-playoff"><h2 class="playoff-title">FINAL</h2></div>
      <div class="tt-team-game">
        <div class="tt-game-row tt-teams">
          <div class="tt-side-left">
            <span class="tt-game-name">SHANDONG WEIQIAO</span>
          </div>
          <span class="tt-game-score win">8</span>
          <span class="tt-game-score">5</span>
          <div class="tt-side-right">
            <span class="tt-game-name">SHANGHAI ZHONGXING</span>
          </div>
        </div>
        <div class="tt-game-row tt-player-row tt-doubles-row">
          <div class="tt-side-left tt-doubles-names">
            <span class="tt-game-name">
              <a href="/players/zhou-qihao/">Zhou Qihao</a>
            </span>
            <span class="tt-game-name">
              <a href="/players/li-hechen/">Li Hechen</a>
            </span>
          </div>
          <span class="tt-game-score">0</span>
          <span class="tt-game-score win">3</span>
          <div class="tt-side-right tt-doubles-names">
            <span class="tt-game-name">
              <a href="/players/zhou-kai/">Zhou Kai</a>
            </span>
            <span class="tt-game-name">
              <a href="/players/yuan-licen/">Yuan Licen</a>
            </span>
          </div>
        </div>
        <div class="tt-set-row">
          <span class="tt-set-scores tt-set-left">(8, 5, 5)</span>
          <span class="tt-set-scores tt-set-right">(11, 11, 11)</span>
        </div>
        <div class="tt-game-row tt-player-row">
          <div class="tt-side-left">
            <span class="tt-game-name">
              <a href="/players/wang-chuqin">Wang Chuqin</a>
            </span>
          </div>
          <span class="tt-game-score win">2</span>
          <span class="tt-game-score">1</span>
          <div class="tt-side-right">
            <span class="tt-game-name"><a href="/players/">Zhou Guanhong</a></span>
          </div>
        </div>
        <div class="tt-set-row">
          <span class="tt-set-scores tt-set-left">(11, 6, 11)</span>
          <span class="tt-set-scores tt-set-right">(9, 11, 6)</span>
        </div>
      </div>
      <div class="tt-playoff"><h2 class="playoff-title">1/2 FINALS</h2></div>
      <div class="tt-team-game">
        <div class="tt-game-row tt-teams">
          <div class="tt-side-left">
            <span class="tt-game-name">SHANDONG WEIQIAO</span>
          </div>
          <span class="tt-game-score win">8</span>
          <span class="tt-game-score">4</span>
          <div class="tt-side-right">
            <span class="tt-game-name">HUANGSHI TTC</span>
          </div>
        </div>
        <div class="tt-game-row tt-player-row">
          <div class="tt-side-left">
            <span class="tt-game-name">
              <a href="/players/liang-jingkun/">Liang Jingkun</a>
            </span>
          </div>
          <span class="tt-game-score">1</span>
          <span class="tt-game-score win">2</span>
          <div class="tt-side-right">
            <span class="tt-game-name">
              <a href="/players/wen-ruibo/">Wen Ruibo</a>
            </span>
          </div>
        </div>
        <div class="tt-set-row">
          <span class="tt-set-scores tt-set-left">(12, 9, 9)</span>
          <span class="tt-set-scores tt-set-right">(10, 11, 11)</span>
        </div>
      </div>
    </div>
    """
    parsed = parse_ttmedia_event(
        html_finals,
        event_key="2026_cttsl_men",
        competition_type="cttsl",
        gender_category="M",
        is_first_to_8_games=True,
    )
    assert len(parsed["ties"]) == 2
    assert [t["round_code"] for t in parsed["ties"]] == ["F", "SF"]
    assert len(parsed["matches"]) == 3

    doubles_m, singles_f, singles_sf = parsed["matches"]
    assert doubles_m["discipline"] == "doubles"
    assert doubles_m["p1_partner_name"] == "Li Hechen"
    assert len(doubles_m["games"]) == 3

    assert singles_f["round_code"] == "F"
    assert singles_f["p1_source_player_id"] == "ttm:wang-chuqin"
    # Empty /players/ href must fall back to ttm_name (never empty slug).
    assert singles_f["p2_source_player_id"] == "ttm_name:2026_cttsl_men:M:zhou-guanhong"
    assert singles_f["p2_player_slug"] is None
    assert singles_f["games"][1] == {"game_number": 2, "p1_points": 6, "p2_points": 11}

    assert singles_sf["round_code"] == "SF"
    assert singles_sf["match_format"] == "fixed_3_games"
    assert singles_sf["p2_source_player_id"] == "ttm:wen-ruibo"


def test_parse_ttmedia_player_profile_extracts_dob_and_simplified_zh() -> None:
    html_prof = """
    <html><body>
      <h1 class="entry-title">Wong\u00a0Chun-Ting</h1>
      <div class="entry-content">
        Born: 07/09/1991 Height: 170 cm Nationality: Hong Kong
        Style: Right-handed, Penhold Best WR: 6 (March 2018)
        Wong Chun-Ting (Chinese: 黃鎮廷) was born 7 September, 1991.
      </div>
    </body></html>
    """
    prof = parse_ttmedia_player_profile(html_prof, player_slug="wong-chun-ting")
    assert prof["player_name"] == "Wong Chun-Ting"
    assert prof["dob"] == "1991-09-07"
    assert prof["height_cm"] == 170
    assert prof["country_code"] == "HKG"
    assert prof["hand"] == "Right"
    assert prof["grip"] == "Penhold"
    assert prof["player_name_zh"] == "黄镇廷"
    assert map_nationality_to_ioc("Chinese Taipei") == "TPE"
    assert map_nationality_to_ioc("Honk Kong") == "HKG"
    assert map_nationality_to_ioc("Slovakia") == "SVK"
    assert map_nationality_to_ioc("Turkey") == "TUR"
    assert map_nationality_to_ioc("Turkish/Chinese") == "TUR"
    assert map_nationality_to_ioc("Chinese/Slovak") == "SVK"
    assert map_nationality_to_ioc("Chinese/Croatian") == "CRO"
    assert map_nationality_to_ioc("Win") is None
    assert map_nationality_to_ioc("乒乓球") is None
    assert map_nationality_to_ioc("DEU") is None
    assert to_simplified("王楚欽") == "王楚钦"

    with pytest.raises(ValueError, match=r"\.entry-content"):
        parse_ttmedia_player_profile(
            "<html><body><h1>404 Not Found</h1></body></html>",
            player_slug="missing-player",
        )
    with pytest.raises(ValueError, match="No structured bio"):
        parse_ttmedia_player_profile(
            "<html><body><h1>Some Player</h1>"
            '<div class="entry-content">Empty</div></body></html>',
            player_slug="empty-player",
        )

    # Invalid calendar dates and out-of-range years are rejected cleanly.
    bad_dob = parse_ttmedia_player_profile(
        '<html><body><h1 class="entry-title">Test Player</h1>'
        '<div class="entry-content">Born: 2000-02-30 Height: 175 cm</div>'
        "</body></html>",
        player_slug="test-player",
    )
    assert bad_dob["dob"] is None
    assert bad_dob["height_cm"] == 175


def test_parse_ttmedia_4_rubber_bo5_tie_doubles_and_mixed_ret() -> None:
    p_base = "https://tabletennis.media/players"
    html = (
        '<div class="entry-content"><p>'
        "<strong>FINAL</strong><br/>"
        '<img data-image-title="Set-3-W"/> <img data-image-title="China"/>'
        ' Shandong Weiqiao <img data-image-title="Gold Medal"/><br/>'
        '<img data-image-title="Set-1-L"/> <img data-image-title="China"/>'
        " Huangshi Base<br/>"
        '<img data-image-title="Set-3-W"/> <img data-image-title="China"/>'
        " Lin Yun-ju / Liang Jingkun<br/>"
        '<img data-image-title="Set-0-L"/> <img data-image-title="China"/>'
        " Xiang Peng / Xue Fei<br/>"
        '<img data-image-title="Set-3-W"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/wang-chuqin/">Wang Chuqin</a><br/>'
        '<img data-image-title="Set-1-L"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/lin-shidong/">Lin Shidong</a><br/>'
        '<img data-image-title="Set-2-L"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/liang-jingkun/">Liang Jingkun</a><br/>'
        '<img data-image-title="Set-3-W"/> <img data-image-title="China"/>'
        f' <a href="{p_base}/xiang-peng/">Xiang Peng</a><br/>'
        '<img data-image-title="Set-3-W"/> <img data-image-title="China"/>'
        " Zhou Qihao<br/>"
        '<img data-image-title="Set-1-L"/> <img data-image-title="China"/>'
        " Wei Shihao"
        "</p><p>"
        "<strong>W/L</strong><br/>"
        "19-3<br/>13-0<br/>9-2<br/>8-2<br/>3-0<br/>3-1"
        "</p><p>"
        "<strong>ROUND 2</strong><br/>"
        f'3 {_ND} <img data-image-title="China"/> Shandong Weiqiao<br/>'
        f'0 {_ND} <img data-image-title="China"/> Sichuan TTC<br/>'
        '<img data-image-title="China"/> '
        f'<a href="{p_base}/wang-chuqin/">Wang Chuqin</a> {_ND} '
        '<img data-image-title="China"/> Zhou Kai 3-0 (11-8, 5-3 RET)'
        "</p></div>"
    )
    parsed = parse_ttmedia_event(
        html,
        event_key="2025_cttsl_men",
        competition_type="cttsl",
        gender_category="M",
        is_first_to_8_games=False,
    )
    # 4th unlinked rubber in a 3-1 tie stays a rubber, NOT a new club tie.
    assert len(parsed["ties"]) == 2
    final_rubbers = [m for m in parsed["matches"] if m["round_code"] == "F"]
    assert len(final_rubbers) == 4
    assert final_rubbers[0]["discipline"] == "doubles"
    assert final_rubbers[3]["discipline"] == "singles"
    assert (
        final_rubbers[3]["p1_source_player_id"]
        == "ttm_name:2025_cttsl_men:M:zhou-qihao"
    )
    assert (
        final_rubbers[3]["p2_source_player_id"]
        == "ttm_name:2025_cttsl_men:M:wei-shihao"
    )
    # Doubles-only players are NOT registered in singles players list.
    player_ids = {p["source_player_id"] for p in parsed["players"]}
    assert "ttm_name:2025_cttsl_men:M:xue-fei" not in player_ids

    # Mixed RET suffix with partial game scores is classified as RET (not played).
    ret_match = next(m for m in parsed["matches"] if m["round_code"] == "RR")
    assert ret_match["result_suffix"] == "RET"
    assert ret_match["overall_score_raw"] == "3-0 RET"
    assert ret_match["games"] == []


def test_parse_event_and_zhwiki_error_guards() -> None:
    with pytest.raises(ValueError, match="Error page title"):
        parse_ttmedia_event(
            "<html><head><title>Page not found - tabletennis.media</title></head>"
            '<body><div class="entry-content">Oops</div></body></html>',
            event_key="2025_cttsl_men",
            competition_type="cttsl",
            gender_category="M",
        )
    with pytest.raises(ValueError, match=r"\.entry-content"):
        parse_ttmedia_event(
            "<html><body><div>No entry content</div></body></html>",
            event_key="2025_cttsl_men",
            competition_type="cttsl",
            gender_category="M",
        )
    with pytest.raises(ValueError, match="Missing 'parse'"):
        parse_zhwiki_national_games(
            {"error": {"code": "missingtitle"}},
            event_key="2025_national_games_adult",
        )
    with pytest.raises(ValueError, match="Empty wikitext"):
        parse_zhwiki_national_games(
            {"parse": {"title": "Empty", "revid": 1, "wikitext": {"*": "   "}}},
            event_key="2025_national_games_adult",
        )
