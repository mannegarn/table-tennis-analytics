"""Unit tests for JTTA All-Japan Championships HTML parsers."""

from __future__ import annotations

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.jtta.parse import (
    parse_archive_index,
    parse_edition_index,
    parse_matches_page,
    parse_timetable_page,
)

# --- parse_archive_index ----------------------------------------------------


def test_parse_archive_index_parses_sorts_and_ignores_bad_or_blank_links() -> None:
    html = """<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01//EN">
    <html><body>
      <ul>
        <li><a href="http://[bad">malformed url ignored</a>
        <li><a href="result2025/"></a>
        <li><a href="result2025/">2026 年 (令和7年度)</a>
        <li><a href="result2020/">2021 年 (令和2年度)</a>
        <li><a href="https://other.example/result2026/">Ignore external</a>
        <li><a href="result1999/">Ignore out of range</a>
        <li><a href="result2020/">2021 年 (令和2年度)</a>
      </ul>
    </body></html>
    """
    editions = parse_archive_index(html)
    assert editions == [
        {
            "fiscal_year": 2020,
            "event_year": 2021,
            "edition_label": "2021 年 (令和2年度)",
        },
        {
            "fiscal_year": 2025,
            "event_year": 2026,
            "edition_label": "2026 年 (令和7年度)",
        },
    ]


def test_parse_archive_index_rejects_missing_or_conflicting_editions() -> None:
    with pytest.raises(ApiPayloadError, match="Empty HTML"):
        parse_archive_index("   ")

    with pytest.raises(ApiPayloadError, match="No result"):
        parse_archive_index("<html><body><p>maintenance</p></body></html>")

    conflict_html = """
    <html><body>
      <a href="result2025/">2026 年 A</a>
      <a href="result2025/">2026 年 B</a>
    </body></html>
    """
    with pytest.raises(ApiPayloadError, match="Conflicting archive labels"):
        parse_archive_index(conflict_html)


# --- parse_edition_index ----------------------------------------------------


def test_parse_edition_index_groups_dual_day_timetables_and_blocks_traversal() -> None:
    # Mirrors result2025/ where Day 5 and Day 6 share timetable5.shtml,
    # timetable6.shtml is commented out, and ../ or / paths must be ignored.
    html = """<!doctype html>
    <html>
      <head><title>天皇杯・皇后杯 2023 年 (copy-paste typo)</title></head>
      <body>
        <nav id="navigation">
          <ul>
            <li><a href="http://[bad">bad href</a></li>
            <li><a href="../timetable1.shtml">parent traversal 1/19</a></li>
            <li><a href="/timetable2.shtml">root path 1/19</a></li>
            <li><a href="./timetable1.shtml">第1日 - 1/20 &#x322b;</a></li>
            <li><a href="timetable5.shtml">第5日 - 1/24 &#x322f;</a></li>
            <li><a href="timetable5.shtml">第6日 - 1/25 &#x3230;</a></li>
            <!-- <li><a href="timetable6.shtml">第6日 - 1/28</a></li> -->
            <li><a href="timetable9.shtml">第3日 - 1/31 &#x322f;</a></li>
            <li><a href="timetable9.shtml">第4日 - 2/ 1 &#x3230;</a></li>
          </ul>
        </nav>
      </body>
    </html>
    """
    parsed = parse_edition_index(html, fiscal_year=2025)
    assert parsed["fiscal_year"] == 2025
    assert parsed["event_year"] == 2026
    assert parsed["start_date"] == "2026-01-20"
    assert parsed["end_date"] == "2026-02-01"
    assert parsed["timetables"] == [
        {
            "timetable_file": "timetable1.shtml",
            "day_label": "第1日 - 1/20 ㈫",
            "first_date": "2026-01-20",
            "last_date": "2026-01-20",
        },
        {
            "timetable_file": "timetable5.shtml",
            "day_label": "第5日 - 1/24 ㈯ / 第6日 - 1/25 ㈰",
            "first_date": "2026-01-24",
            "last_date": "2026-01-25",
        },
        {
            "timetable_file": "timetable9.shtml",
            "day_label": "第3日 - 1/31 ㈯ / 第4日 - 2/ 1 ㈰",
            "first_date": "2026-01-31",
            "last_date": "2026-02-01",
        },
    ]


def test_parse_edition_index_rejects_missing_timetables_or_bad_dates() -> None:
    with pytest.raises(ApiPayloadError, match="No linked timetable"):
        parse_edition_index(
            "<html><nav id='navigation'></nav></html>", fiscal_year=2025
        )

    no_date = (
        "<html><nav id='navigation'><a href='timetable1.shtml'>第1日</a></nav></html>"
    )
    with pytest.raises(ApiPayloadError, match="no M/D date"):
        parse_edition_index(no_date, fiscal_year=2025)

    bad_date = (
        "<html><nav id='navigation'>"
        "<a href='timetable1.shtml'>第1日 - 2/30</a>"
        "</nav></html>"
    )
    with pytest.raises(ApiPayloadError, match="Invalid calendar date"):
        parse_edition_index(bad_date, fiscal_year=2025)


# --- parse_timetable_page ---------------------------------------------------


def test_parse_timetable_page_handles_dual_day_nested_tables_and_list_ranges() -> None:
    # Mirrors result2024/timetable5.shtml (Day 5 QF via <ul> range links) +
    # Day 6 finals with nested mini-score tables and omitted </td> before <tr>.
    html = """<html><body><div id="content">
      <h3>タイムテーブル</h3>
      <h4>第5日 - 1月25日&#x322f;</h4>
      <table class="timetable">
        <thead><tr><th></th><td>11:00</td><td>14:00</td></tr></thead>
        <tr><th>1</th><td>WS準々決勝①</td><td>MS準々決勝①</td></tr>
      </table>
      <ul>
        <li>男子シングルス準々決勝: <a href="show.cgi?MS1701-MS1702">1701-1702</a>
        <li>女子シングルス準々決勝: <a href="show.cgi?WS2701-WS2702">2701-2702</a>
      </ul>

      <h4>第6日 - 1月26日&#x3230;</h4>
      <table class="timetable">
        <thead><tr><th><td>10:00<td>13:00<td>14:00
        <tr>
          <th>1
          <td class="WS"><a href="show.cgi?WS2801">2801</a>
          <td class="WS">WS決勝<br><a href="show.cgi?WS2901">2901</a>
            <center><table>
              <tr><td>早田</td><td>4-0</td><td>張本</td><tr>
            </table></center>
          <td class="MS">MS決勝<br><a href="show.cgi?MS1901">1901</a>
            <center><table>
              <tr><td>松島</td><td>4-1</td><td>篠塚</td><tr>
            </table></center>
        <tr>
          <th>2
          <td class="WS"><a href="show.cgi?WS2802">2802</a>
          <td class="JG"><a href="show.cgi?JG7101">7101</a>
          <td class="MD"><a href="show.cgi?MD3101">3101</a>
      </table>
      <ul>
        <li><a href="show.cgi?WS2801">2801</a></li>
      </ul>
    </div></body></html>
    """
    parsed = parse_timetable_page(
        html,
        fiscal_year=2024,
        timetable_file="timetable5.shtml",
    )
    assert parsed["fiscal_year"] == 2024
    assert parsed["event_year"] == 2025
    assert len(parsed["day_headings"]) == 2

    by_code = {s["match_code"]: s for s in parsed["slots"]}
    # Junior (JG7101) and doubles (MD3101) are excluded; omitted </td> row 2
    # (WS2802) is preserved.
    assert set(by_code) == {
        "MS1701",
        "MS1702",
        "WS2701",
        "WS2702",
        "WS2801",
        "WS2802",
        "WS2901",
        "MS1901",
    }
    assert by_code["MS1701"] == {
        "match_code": "MS1701",
        "category": "MS",
        "match_date": "2025-01-25",
        "start_time_jst": None,
        "table_number": None,
        "day_heading": "第5日 - 1月25日㈯",
        "source": "list_range",
    }
    assert by_code["WS2802"]["start_time_jst"] == "10:00"
    assert by_code["WS2802"]["table_number"] == "2"
    assert by_code["WS2901"]["start_time_jst"] == "13:00"
    assert by_code["MS1901"]["start_time_jst"] == "14:00"
    assert by_code["WS2801"]["source"] == "table"


def test_parse_timetable_page_handles_colspan_rowspan_and_zero_singles_page() -> None:
    junior_only = """<html><body><div id="content">
      <h4>第1日 - 1月11日</h4>
      <table class="timetable">
        <thead><tr><th></th><td>10:00</td><td>11:00</td></tr></thead>
        <tr><th>1</th><td><a href="show.cgi?JG7101">7101</a></td><td></td></tr>
      </table>
    </div></body></html>"""
    parsed_empty = parse_timetable_page(
        junior_only, fiscal_year=2020, timetable_file="timetable1.shtml"
    )
    assert parsed_empty["slots"] == []

    # Rowspan + colspan placement resolves court and start time, including
    # cross-category href ignored cleanly and header rowspan not re-parsed.
    spanned = """<html><body><div id="content">
      <h4>第5日 - 1月25日</h4>
      <table class="timetable">
        <thead><tr><th></th><td>11:00</td><td>12:00</td><td>14:00</td></tr></thead>
        <tr>
          <th rowspan="2">1</th>
          <td colspan="2"><a href="show.cgi?WS2701">2701</a></td>
          <td rowspan="2"><a href="show.cgi?MS1701">1701</a></td>
        </tr>
        <tr>
          <td><a href="show.cgi?WS2702">2702</a></td>
          <td><a href="show.cgi?WS+MS1709">bad-prefix</a></td>
        </tr>
      </table>
    </div></body></html>"""
    parsed_span = parse_timetable_page(
        spanned, fiscal_year=2024, timetable_file="timetable5.shtml"
    )
    by_code = {s["match_code"]: s for s in parsed_span["slots"]}
    assert set(by_code) == {"WS2701", "WS2702", "MS1701"}
    assert by_code["WS2701"]["start_time_jst"] == "11:00"
    assert by_code["MS1701"]["start_time_jst"] == "14:00"
    assert by_code["WS2702"]["table_number"] == "1"


def test_parse_timetable_page_rejects_missing_markers_conflicts_and_bad_ranges() -> (
    None
):
    with pytest.raises(ApiPayloadError, match="#content"):
        parse_timetable_page(
            "<html><body>no content div</body></html>",
            fiscal_year=2025,
            timetable_file="timetable1.shtml",
        )

    with pytest.raises(ApiPayloadError, match="Missing timetable markers"):
        parse_timetable_page(
            "<html><body><div id='content'><p>blank</p></div></body></html>",
            fiscal_year=2025,
            timetable_file="timetable1.shtml",
        )

    conflict = """<html><body><div id="content">
      <h4>第5日 - 1月24日</h4>
      <table class="timetable">
        <thead><tr><th></th><td>11:00</td><td>12:00</td></tr></thead>
        <tr>
          <th>1</th>
          <td><a href="show.cgi?MS1701">1701</a></td>
          <td><a href="show.cgi?MS1701">1701</a></td>
        </tr>
      </table>
    </div></body></html>"""
    with pytest.raises(ApiPayloadError, match="Conflicting duplicate slot"):
        parse_timetable_page(
            conflict, fiscal_year=2025, timetable_file="timetable5.shtml"
        )

    cross_cat_range = """<html><body><div id="content">
      <h4>第5日 - 1月25日</h4>
      <table class="timetable"><thead><tr><th></th><td>11:00</td></tr></thead></table>
      <ul><li><a href="show.cgi?MS1701-WS1704">bad</a></li></ul>
    </div></body></html>"""
    with pytest.raises(ApiPayloadError, match="Cross-category match range"):
        parse_timetable_page(
            cross_cat_range, fiscal_year=2024, timetable_file="timetable5.shtml"
        )

    date_conflict = """<html><body><div id="content">
      <h4>第5日 - 1月24日</h4>
      <table class="timetable">
        <thead><tr><th></th><td>11:00</td></tr></thead>
        <tr><th>1</th><td><a href="show.cgi?MS1701">1701</a></td></tr>
      </table>
      <h4>第6日 - 1月25日</h4>
      <table class="timetable"><thead><tr><th></th><td>11:00</td></tr></thead></table>
      <ul><li><a href="show.cgi?MS1701">1701</a></li></ul>
    </div></body></html>"""
    with pytest.raises(ApiPayloadError, match="Conflicting dates"):
        parse_timetable_page(
            date_conflict, fiscal_year=2025, timetable_file="timetable5.shtml"
        )


# --- parse_matches_page -----------------------------------------------------


def test_parse_matches_page_parses_played_wo_double_wo_bye_and_empty_day1() -> None:
    # Empty Day-1 search form (no matches yet) parses as 0 matches cleanly.
    day1_html = (
        '<html><body><form action="search.cgi" method="get">'
        '<input name="string"></form></body></html>'
    )
    empty_parsed = parse_matches_page(day1_html, fiscal_year=2025, category="MS")
    assert empty_parsed["matches"] == []

    # Full match sheet covering Bo5 played, multi-paren club, <dt> plain text +
    # <dd><a> link, double walkover L-L, cascade blank-opponent bye, and script tag.
    html = """<html><body>
      <form action="search.cgi" method="get"><input name="string"></form>
      <table class="game">
        <tr><td colspan="5">男子シングルス \uff11回戦:
          <a href="show.cgi?MS+MS1101">試合番号 1101</a></td></tr>
        <tr>
          <td rowspan="2">3</td>
          <td rowspan="2"><dl><dt>
            <a href="show.cgi?MS+3">黒木 大誠</a>
            <dd>クラブ(A)(宮崎)<script>var x=1;</script></dl></td>
          <th>1-3</th>
          <td rowspan="2"><dl><dt>出雲 卓斗
            <dd><a href="club.html">ケアリッツ(東京)</a></dl></td>
          <td rowspan="2">4</td>
        </tr>
        <tr><td>11-6<br>6-11<br>10-12<br>10-12</td></tr>
        <tr><td colspan="5">勝者: 出雲 卓斗</td></tr>
      </table>

      <table class="game">
        <tr><td colspan="5">男子シングルス \uff12回戦:
          <a href="show.cgi?MS+MS1252">試合番号 1252</a></td></tr>
        <tr>
          <td rowspan="2">165</td>
          <td rowspan="2"><dl><dt>
            <a href="show.cgi?MS+165">佐藤 桂輔</a><dd>朝日大(北海道)</dl></td>
          <th>L-L</th>
          <td rowspan="2"><dl><dt>
            <a href="show.cgi?MS+166">鈴木 笙</a><dd>静岡学園高(静岡)</dl></td>
          <td rowspan="2">166</td>
        </tr>
        <tr><td>--</td></tr>
        <tr><td colspan="5">勝者: </td></tr>
      </table>

      <table class="game">
        <tr><td colspan="5">男子シングルス \uff13回戦:
          <a href="show.cgi?MS+MS1326">試合番号 1326</a></td></tr>
        <tr>
          <td rowspan="2">162</td>
          <td rowspan="2"><dl><dt>
            <a href="show.cgi?MS+162">硴塚 将人</a><dd>協和キリン(東京)</dl></td>
          <th>W-L</th>
          <td rowspan="2"><dl></dl></td>
          <td rowspan="2"></td>
        </tr>
        <tr><td>w / o</td></tr>
        <tr><td colspan="5">勝者: 硴塚 将人</td></tr>
      </table>
    </body></html>
    """
    parsed = parse_matches_page(html, fiscal_year=2021, category="MS")
    assert parsed["fiscal_year"] == 2021
    assert parsed["event_year"] == 2022
    assert parsed["category"] == "MS"
    assert len(parsed["matches"]) == 3

    m1, m2, m3 = parsed["matches"]
    assert m1 == {
        "match_code": "MS1101",
        "match_number": 1101,
        "category": "MS",
        "round_label_ja": "1回戦",
        "p1_draw_number": 3,
        "p1_name_ja": "黒木 大誠",
        "p1_affiliation_raw": "クラブ(A)(宮崎)",
        "p1_club_ja": "クラブ(A)",
        "p1_prefecture_ja": "宮崎",
        "p2_draw_number": 4,
        "p2_name_ja": "出雲 卓斗",
        "p2_affiliation_raw": "ケアリッツ(東京)",
        "p2_club_ja": "ケアリッツ",
        "p2_prefecture_ja": "東京",
        "overall_score_raw": "1-3",
        "game_scores_raw": ["11-6", "6-11", "10-12", "10-12"],
        "winner_name_ja": "出雲 卓斗",
    }

    assert m2["match_code"] == "MS1252"
    assert m2["round_label_ja"] == "2回戦"
    assert m2["overall_score_raw"] == "L-L"
    assert m2["game_scores_raw"] == ["--"]
    assert m2["winner_name_ja"] is None

    assert m3["match_code"] == "MS1326"
    assert m3["round_label_ja"] == "3回戦"
    assert m3["p2_draw_number"] is None
    assert m3["p2_name_ja"] is None
    assert m3["winner_name_ja"] == "硴塚 将人"


def test_parse_matches_page_rejects_malformed_and_invalid_cards() -> None:
    with pytest.raises(ApiPayloadError, match=r"Missing show\.cgi page markers"):
        parse_matches_page(
            "<html><body><p>404 page</p></body></html>",
            fiscal_year=2025,
            category="MS",
        )

    ws_table = """<html><body>
      <table class="game">
        <tr><td colspan="5">女子シングルス 決勝:
          <a href="show.cgi?WS+WS2901">試合番号 2901</a></td></tr>
        <tr>
          <td>1</td>
          <td><dl><dt><a href="show.cgi?WS+1">早田 ひな</a>
            <dd>日本生命(福岡)</dl></td>
          <th>3-4</th>
          <td><dl><dt><a href="show.cgi?WS+2">張本 美和</a>
            <dd>木下グループ(神奈川)</dl></td>
          <td>2</td>
        </tr>
        <tr><td>11-7<br>2-11</td></tr>
        <tr><td colspan="5">勝者: 張本 美和</td></tr>
      </table>
    </body></html>"""
    with pytest.raises(ApiPayloadError, match="Category mismatch"):
        parse_matches_page(ws_table, fiscal_year=2025, category="MS")

    dup_html = ws_table.replace("</body>", ws_table[ws_table.find("<table") :])
    with pytest.raises(ApiPayloadError, match="Duplicate match_code"):
        parse_matches_page(dup_html, fiscal_year=2025, category="WS")

    bad_anchor = ws_table.replace("show.cgi?WS+WS2901", "show.cgi?WS+WS2999")
    with pytest.raises(ApiPayloadError, match="Header anchor"):
        parse_matches_page(bad_anchor, fiscal_year=2025, category="WS")

    both_blank = """<html><body>
      <table class="game">
        <tr><td colspan="5">女子シングルス 決勝:
          <a href="show.cgi?WS+WS2901">試合番号 2901</a></td></tr>
        <tr><td></td><td><dl></dl></td><th>W-L</th><td><dl></dl></td><td></td></tr>
        <tr><td>w / o</td></tr>
        <tr><td colspan="5">勝者: </td></tr>
      </table>
    </body></html>"""
    with pytest.raises(ApiPayloadError, match="Both player slots are blank"):
        parse_matches_page(both_blank, fiscal_year=2025, category="WS")

    empty_games = ws_table.replace("11-7<br>2-11", "")
    with pytest.raises(ApiPayloadError, match="Empty game scores"):
        parse_matches_page(empty_games, fiscal_year=2025, category="WS")
