# ruff: noqa: E501, RUF001
"""Unit tests for Wave 2 Japanese China-archive parsers (takkyu-topic & xaviru)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from tt_stats.china.events import _fetch_takkyu_topic_event, _fetch_xaviru_event
from tt_stats.china.land import EventKey
from tt_stats.china.parse_jp_names import (
    clean_jp_player_name,
    extract_flag_ioc,
    jp_to_simplified,
    normalize_club,
    split_doubles_side,
)
from tt_stats.china.parse_takkyu_topic import parse_takkyu_topic_cttsl
from tt_stats.china.parse_xaviru import parse_xaviru_cttsl
from tt_stats.core.clients.china_api import ChinaClient
from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.config import Settings

_TAKKYU_STAGE1_HTML = """
<html>
<head><title>卓球 中国超級リーグ 2024 第1ステージ 試合結果</title></head>
<body><article>
<h2>男子試合結果＆アーカイブ動画</h2>
<h3>第1試合</h3>
<p>・<strong>上海地産集団</strong> 3-0 深圳宝安明金海</p>
<ol>
  <li>樊振東 3-0 侯英超（11-4,11-7,11-6）</li>
</ol>
<h2>女子試合結果＆アーカイブ動画</h2>
<h3>第1試合</h3>
<p>・<strong>山東魯能</strong> 3-1 深圳大学</p>
<ol>
  <li><strong>陳幸同／銭天一</strong> 3-0 孫穎莎／蒯曼（11-8,11-6,11-9）</li>
  <li><strong>王曼昱</strong> 3-1 孫穎莎（10-12,11-8,11-9,11-7）→アーカイブ動画</li>
  <li>李雅可 0-3 覃予萱（李雅可は負傷のため棄権）</li>
  <li><strong>陳幸同</strong> 3-0 蒯曼</li>
</ol>
</article></body></html>
"""

_TAKKYU_FINALS_HTML = """
<html>
<head><title>卓球 中国超級リーグ 2024 第2ステージ 試合結果</title></head>
<body><article>
<h2>卓球 中国超級リーグ 2024 第2ステージの試合結果＆アーカイブ動画</h2>
<h3>男子</h3>
<p>【決勝】</p>
<p>・山東魏橋 3-0 黄石基地</p>
<ol><li>王楚欽 3-0 林詩棟（11-8,11-6,11-7）</li></ol>
<h3>女子</h3>
<p>【決勝】</p>
<p>・深圳大学 2-3 山東魯能</p>
<ol>
  <li>孫穎莎 3-2 王曼昱（9-11,4-11,11-9,11-7,11-5）</li>
</ol>
<p>【準決勝】</p>
<p>・深圳大学 3-0 上海龍騰</p>
<ol>
  <li>蒯曼 3-1 陳熠（11-7,9-11,11-6,11-8）</li>
</ol>
</article></body></html>
"""

_XAVIRU_STAGE1_HTML = """
<html>
<head><title>中国･卓球 超級リーグ2025（第1ラウンド）</title></head>
<body><article>
<h2>男子【試合結果】</h2>
<h3>6月9日(月)12:00〜</h3>
<table>
  <thead><tr><th>/</th><th>山東魏橋</th><th>⭕️3-0⚫︎</th><th>広東陳静</th></tr></thead>
  <tbody>
    <tr><td>第1ﾏｯﾁ</td><td>🇨🇳王楚欽</td><td>3 – 0</td><td>🇨🇳林高遠</td></tr>
  </tbody>
</table>
<h2>女子【試合結果】</h2>
<h3>6月9日(月)12:00〜</h3>
<table>
  <thead><tr><th>/</th><th>深圳大学</th><th>⭕️ 3 -0 ⚫︎</th><th>上海龍騰</th></tr></thead>
  <tbody>
    <tr><td>第1ﾏｯﾁ</td><td>🇨🇳蒯曼/🇯🇵平野美宇</td><td>3 – 1</td><td>🇨🇳劉煒珊/🇨🇳何卓佳</td></tr>
    <tr><td>第2ﾏｯﾁ</td><td>🇨🇳孫穎莎</td><td>3 – 0</td><td>🇨🇳楊屹韵</td></tr>
    <tr><td>第3ﾏｯﾁ</td><td>🇯🇵平野美宇</td><td>3 – 2</td><td>🇨🇳何卓佳</td></tr>
    <tr><td>第4ﾏｯﾁ</td><td>🇨🇳孫穎莎</td><td>–</td><td>🇨🇳劉煒珊</td></tr>
  </tbody>
</table>
<table>
  <thead><tr><th>第1ﾏｯﾁ</th><th>🇨🇳蒯曼/🇯🇵平野美宇</th><th>3 – 1</th><th>🇨🇳劉煒珊/🇨🇳何卓佳</th></tr></thead>
  <tbody>
    <tr><td>①</td><td>12</td><td>–</td><td>10</td></tr>
  </tbody>
</table>
</article></body></html>
"""

_XAVIRU_FINALS_2026_EMPTY = """
<html>
<head><title>中国･卓球 超級リーグ2026 決勝ラウンド</title></head>
<body><article>
<h2>女子【試合結果】</h2>
<h3>12月25日(金)</h3>
<table>
  <thead><tr><th>/</th><th>–</th><th>vs</th><th>–</th></tr></thead>
  <tbody>
    <tr><td>第1ﾏｯﾁ</td><td>–</td><td>–</td><td>–</td></tr>
  </tbody>
</table>
</article></body></html>
"""

_XAVIRU_2026_STAGE1_HTML = """
<html>
<head><title>中国･卓球 超級リーグ2026（第1ラウンド）</title></head>
<body><article>
<h2>女子【試合結果】</h2>
<h3>7月23日(木) 12:00〜</h3>
<table>
  <thead><tr><th>①</th><th>華東理工大学</th><th>⚫︎5-8⭕️</th><th>天津729</th></tr></thead>
  <tbody>
    <tr><td>第1ﾏｯﾁ</td><td>🇨🇳馬小恵/李雅可</td><td>2 – 1</td><td>🇨🇳姜依依/斉菲</td></tr>
    <tr><td>第2ﾏｯﾁ</td><td>🇨🇳朱思冰</td><td>2 – 1</td><td>🇨🇳劉煒珊</td></tr>
    <tr><td>第5ﾏｯﾁ</td><td>🇨🇳李雅可</td><td>0 – 1</td><td>🇨🇳斉菲</td></tr>
  </tbody>
</table>
</article></body></html>
"""


def test_jp_name_and_club_helpers() -> None:
    assert jp_to_simplified("王芸迪") == "王艺迪"
    assert jp_to_simplified("孫穎莎") == "孙颖莎"
    assert jp_to_simplified("縦歌曼") == "纵歌曼"
    assert jp_to_simplified("銭天一") == "钱天一"
    assert jp_to_simplified("蕭") == "肖"
    assert extract_flag_ioc("🇯🇵平野美宇") == "JPN"
    assert extract_flag_ioc("🇨🇳孫穎莎") == "CHN"
    assert clean_jp_player_name("🇯🇵張本美和（日本）") == "张本美和"
    assert split_doubles_side("🇨🇳蒯曼/🇯🇵平野美宇") == ("蒯曼", "平野美宇", "CHN")
    assert normalize_club("山東魯能") == ("Shandong Luneng", "shandong-luneng")
    assert normalize_club("華東理工大学") == ("ECUST", "ecust")
    assert normalize_club("天津７２９") == ("Tianjin 729", "tianjin-729")
    _, slug_bj = normalize_club("北京729俱乐部")
    _, slug_tj = normalize_club("天津729俱乐部")
    assert slug_bj.startswith("club-")
    assert slug_tj.startswith("club-")
    assert slug_bj != slug_tj


def test_parse_takkyu_topic_cttsl_filters_gender_handles_inj_and_finals() -> None:
    parsed = parse_takkyu_topic_cttsl(
        [_TAKKYU_STAGE1_HTML, _TAKKYU_FINALS_HTML],
        event_key="2024_cttsl_women",  # gitleaks:allow
        gender_category="F",
    )
    assert parsed["upstream_source"] == "takkyu_topic"
    assert parsed["linked_player_slugs"] == []
    assert len(parsed["ties"]) == 3
    assert [t["round_code"] for t in parsed["ties"]] == ["RR", "F", "SF"]

    matches = parsed["matches"]
    assert len(matches) == 6
    # Men's matches must be completely excluded.
    assert all(m["gender_category"] == "F" for m in matches)
    assert all("樊振东" not in m["p1_player_name"] for m in matches)

    # Rubber 1: doubles with 3 games
    r1 = matches[0]
    assert r1["discipline"] == "doubles"
    assert r1["p1_player_name"] == "陈幸同"
    assert r1["p1_partner_name"] == "钱天一"
    assert len(r1["games"]) == 3

    # Rubber 2: singles Tier A with 4 games
    r2 = matches[1]
    assert r2["discipline"] == "singles"
    assert r2["p1_source_player_id"] == "tkt:2024_cttsl_women:F:王曼昱"
    assert r2["overall_score_raw"] == "3-1"
    assert len(r2["games"]) == 4

    # Rubber 3: injury withdrawal flagged as INJ with empty games
    r3 = matches[2]
    assert r3["result_suffix"] == "INJ"
    assert r3["overall_score_raw"] == "0-3 INJ"
    assert r3["games"] == []

    # Finals tie precedes Semifinal tie on page, both get exact round codes.
    final_m = matches[4]
    sf_m = matches[5]
    assert final_m["round_code"] == "F"
    assert sf_m["round_code"] == "SF"

    with pytest.raises(ValueError, match="error page"):
        parse_takkyu_topic_cttsl(
            ["<html><head><title>404 Not Found</title></head></html>"],
            event_key="2024_cttsl_women",  # gitleaks:allow
            gender_category="F",
        )


def test_parse_xaviru_cttsl_skips_subtables_and_unplayed_finals() -> None:
    parsed_2025 = parse_xaviru_cttsl(
        [_XAVIRU_STAGE1_HTML],
        event_key="2025_cttsl_women",  # gitleaks:allow
        gender_category="F",
        is_first_to_8_games=False,
    )
    assert parsed_2025["upstream_source"] == "xaviru"
    assert len(parsed_2025["ties"]) == 1
    assert parsed_2025["ties"][0]["round_code"] == "RR"
    assert parsed_2025["ties"][0]["round_number"] == 1
    assert len(parsed_2025["matches"]) == 3  # R4 unplayed skipped; subtable skipped

    r3 = parsed_2025["matches"][2]
    assert r3["discipline"] == "singles"
    assert r3["p1_player_name"] == "平野美宇"
    assert r3["p1_country_code"] == "JPN"
    assert r3["p2_country_code"] == "CHN"
    assert r3["match_format"] == "best_of_5"
    assert r3["best_of"] == 5

    # 2026 fixed_3_games with an unplayed Finals page appended.
    parsed_2026 = parse_xaviru_cttsl(
        [_XAVIRU_2026_STAGE1_HTML, _XAVIRU_FINALS_2026_EMPTY],
        event_key="2026_cttsl_women",  # gitleaks:allow
        gender_category="F",
        is_first_to_8_games=True,
    )
    assert len(parsed_2026["ties"]) == 1
    assert len(parsed_2026["matches"]) == 3
    assert parsed_2026["matches"][1]["match_format"] == "fixed_3_games"
    assert parsed_2026["matches"][1]["best_of"] is None
    assert parsed_2026["matches"][1]["scheduled_games"] == 3
    assert parsed_2026["matches"][2]["overall_score_raw"] == "0-1"


def test_fetch_helpers_combine_multi_page_slugs_and_surface_parse_errors() -> None:
    settings = Settings(
        _env_file=None,
        postgres_password="test_password",  # noqa: S106
        max_retry_attempts=1,
        request_jitter_seconds=0.0,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "2024-first-stage-result" in path:
            return httpx.Response(200, text=_TAKKYU_STAGE1_HTML)
        if "2024-second-stage-result" in path:
            return httpx.Response(200, text=_TAKKYU_FINALS_HTML)
        if "chinasuper2026-result1" in path:
            return httpx.Response(200, text=_XAVIRU_2026_STAGE1_HTML)
        if "chinafinal2026-result" in path:
            return httpx.Response(200, text=_XAVIRU_FINALS_2026_EMPTY)
        if "broken-page" in path:
            return httpx.Response(200, text="<html><title>404 Not Found</title></html>")
        if "missing-503-page" in path:
            return httpx.Response(503, text="upstream busy")
        return httpx.Response(404)

    async def _run() -> None:
        async with ChinaClient(
            settings=settings,
            transport=httpx.MockTransport(handler),
        ) as client:
            k1 = EventKey(
                event_key="2024_cttsl_women",  # gitleaks:allow
                upstream_source="takkyu_topic",
                competition_type="cttsl",
                gender_scope="F",
                source_identifier="2024-first-stage-result|2024-second-stage-result",
                is_first_to_8_games=False,
            )
            r1 = await _fetch_takkyu_topic_event(client, k1)
            assert len(r1.data["matches"]) == 6

            k2 = EventKey(
                event_key="2026_cttsl_women",  # gitleaks:allow
                upstream_source="xaviru",
                competition_type="cttsl",
                gender_scope="F",
                source_identifier="chinasuper2026-result1|chinafinal2026-result",
                is_first_to_8_games=True,
            )
            r2 = await _fetch_xaviru_event(client, k2)
            assert len(r2.data["matches"]) == 3

            k_bad = EventKey(
                event_key="2024_cttsl_women",  # gitleaks:allow
                upstream_source="takkyu_topic",
                competition_type="cttsl",
                gender_scope="F",
                source_identifier="broken-page",
                is_first_to_8_games=False,
            )
            with pytest.raises(ApiPayloadError):
                await _fetch_takkyu_topic_event(client, k_bad)

            k_partial_fail = EventKey(
                event_key="2026_cttsl_women",  # gitleaks:allow
                upstream_source="xaviru",
                competition_type="cttsl",
                gender_scope="F",
                source_identifier="chinasuper2026-result1|missing-503-page",
                is_first_to_8_games=True,
            )
            with pytest.raises(ApiRequestError):
                await _fetch_xaviru_event(client, k_partial_fail)

    asyncio.run(_run())


def test_takkyu_topic_edge_cases_and_error_guards() -> None:
    single_gender_html = """
    <html>
    <head><title>卓球 中国超級リーグ 2023 女子 第1ステージ</title></head>
    <body><article>
    <h2>試合結果</h2>
    <h3>第1試合</h3>
    <p>上位4チームが12月の決勝ステージに進出します。</p>
    <p>・山東魯能 ３－１ 深圳大学</p>
    <ol>
      <li>王曼昱 2－1 孫穎莎（11-8,9-11,11-9）（途中棄権）</li>
      <li>陳幸同 3－0 蒯曼 負傷棄権</li>
    </ol>
    <p>・山東魯能 3-0 深圳大学</p>
    <ol>
      <li>王曼昱 3-0 孫穎莎（11-7,11-8,11-9）</li>
    </ol>
    <h3>決勝</h3>
    <p>・深圳大学 3-1 山東魯能</p>
    <ol>
      <li>孫穎莎 3-1 王曼昱（11-9,9-11,11-7,11-8）</li>
    </ol>
    </article></body></html>
    """
    parsed = parse_takkyu_topic_cttsl(
        [single_gender_html],
        event_key="2023_cttsl_women",  # gitleaks:allow
        gender_category="F",
    )
    assert [t["round_code"] for t in parsed["ties"]] == ["RR", "RR", "F"]
    assert parsed["ties"][1]["tie_key"].endswith(":G2")

    m0, m1, m2, m3 = parsed["matches"]
    assert m0["result_suffix"] == "INJ"
    assert m0["games"] == []
    assert m1["result_suffix"] == "INJ"
    assert m1["p2_player_name"] == "蒯曼"
    assert m2["round_code"] == "RR"
    assert len(m2["games"]) == 3
    assert m3["round_code"] == "F"

    with pytest.raises(ValueError, match="error page"):
        parse_takkyu_topic_cttsl(
            ["<html><head><title>ページが見つかりません</title></head></html>"],
            event_key="2023_cttsl_women",  # gitleaks:allow
            gender_category="F",
        )

    with pytest.raises(ValueError, match="yielded 0 matches"):
        parse_takkyu_topic_cttsl(
            [
                "<html><head><title>女子</title></head><body><h2>試合結果</h2></body></html>"
            ],
            event_key="2023_cttsl_women",  # gitleaks:allow
            gender_category="F",
        )


def test_xaviru_edge_cases_finals_draws_defaults_and_error_guards() -> None:
    stage_html = """
    <html>
    <head><title>中国･卓球 超級リーグ2026（第1ラウンド）</title></head>
    <body><article>
    <h2>男子・女子【試合結果】</h2>
    <h3>7月23日(木)</h3>
    <table>
      <thead><tr><th>/</th><th>山東魏橋</th><th>3-0</th><th>上海地産</th></tr></thead>
      <tbody><tr><td>第1ﾏｯﾁ</td><td>🇨🇳王楚欽</td><td>3-0</td><td>🇨🇳樊振東</td></tr></tbody>
    </table>
    <h2>女子【試合結果】</h2>
    <h3>注目ポイント</h3>
    <h3>7月23日(木) 12:00〜</h3>
    <table>
      <thead><tr><th>①</th><th>華東理工大学</th><th>8－5</th><th>天津７２９</th></tr></thead>
      <tbody>
        <tr><td>第0ﾏｯﾁ</td><td>🇨🇳朱思冰</td><td>3-0</td><td>🇨🇳斉菲</td></tr>
        <tr><td>第1ﾏｯﾁ</td><td>🇨🇳朱思冰</td><td>13-11</td><td>🇨🇳斉菲</td></tr>
        <tr><td>第2ﾏｯﾁ</td><td>🇨🇳朱思冰</td><td>1－1</td><td>🇨🇳斉菲</td></tr>
        <tr><td>第3ﾏｯﾁ</td><td>🇨🇳李雅可</td><td>0-3 棄権</td><td>🇨🇳劉煒珊</td></tr>
      </tbody>
    </table>
    </article></body></html>
    """
    finals_played_html = """
    <html>
    <head><title>中国･卓球 超級リーグ2026 決勝ラウンド</title></head>
    <body><article>
    <h2>女子【試合結果】</h2>
    <h3>12月25日(金)</h3>
    <table>
      <thead><tr><th>/</th><th>深圳大学</th><th>8-4</th><th>上海龍騰</th></tr></thead>
      <tbody>
        <tr><td>第2ﾏｯﾁ</td><td>🇨🇳孫穎莎</td><td>3-0</td><td>🇨🇳陳熠</td></tr>
      </tbody>
    </table>
    <h3>12月27日(日)</h3>
    <table>
      <thead><tr><th>/</th><th>深圳大学</th><th>8-5</th><th>山東魯能</th></tr></thead>
      <tbody>
        <tr><td>第2ﾏｯﾁ</td><td>🇨🇳孫穎莎</td><td>2-1</td><td>🇨🇳王曼昱</td></tr>
      </tbody>
    </table>
    </article></body></html>
    """
    parsed = parse_xaviru_cttsl(
        [stage_html, finals_played_html],
        event_key="2026_cttsl_women",  # gitleaks:allow
        gender_category="F",
        is_first_to_8_games=True,
    )
    assert [t["round_code"] for t in parsed["ties"]] == ["RR", "SF", "F"]
    assert parsed["ties"][0]["round_number"] == 1  # editorial h3 did not bump RR
    assert parsed["ties"][0]["team_b_name"] == "Tianjin 729"
    # Combined Men+Women h2 excluded, 第0ﾏｯﾁ skipped, 13-11 skipped
    assert len(parsed["matches"]) == 4
    m_draw, m_wo, m_sf, m_final = parsed["matches"]
    assert m_draw["overall_score_raw"] == "1-1"
    assert m_draw["games_won_p1"] == 1
    assert m_draw["games_won_p2"] == 1
    assert m_wo["result_suffix"] == "WO"
    assert m_wo["overall_score_raw"] == "0-3 WO"
    assert m_sf["round_code"] == "SF"
    assert m_final["round_code"] == "F"

    with pytest.raises(ValueError, match="empty xaviru HTML"):
        parse_xaviru_cttsl(
            ["   "],
            event_key="2026_cttsl_women",  # gitleaks:allow
            gender_category="F",
        )

    with pytest.raises(ValueError, match="error page"):
        parse_xaviru_cttsl(
            ["<html><head><title>メンテナンス中</title></head></html>"],
            event_key="2026_cttsl_women",  # gitleaks:allow
            gender_category="F",
        )

    with pytest.raises(ValueError, match="yielded 0 matches"):
        parse_xaviru_cttsl(
            [
                "<html><head><title>超級リーグ2026（第1ラウンド）</title></head>"
                "<body><h2>女子【試合結果】</h2></body></html>"
            ],
            event_key="2026_cttsl_women",  # gitleaks:allow
            gender_category="F",
        )
