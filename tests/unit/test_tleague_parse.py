"""Unit tests for pure-stdlib Japan T.League HTML parsers."""

from __future__ import annotations

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.tleague.parse import (
    is_player_not_found_html,
    parse_match_detail_html,
    parse_player_profile_html,
    parse_schedule_html,
)

_C = "\uff1a"  # fullwidth colon
_S = "\uff0f"  # fullwidth slash
_LP = "\uff08"  # fullwidth left paren
_RP = "\uff09"  # fullwidth right paren

_SAMPLE_SCHEDULE_HTML = f"""
<!DOCTYPE html>
<html lang="ja">
<head><title>Ｔリーグ 2025-2026 シーズン 日程・結果</title></head>
<body>
<table><tbody>
  <tr>
    <td>2025年 07月26日(土) 14:00試合開始</td>
    <td>男子</td>
    <td><a href="/team/tt-saitama/">TT彩たま</a></td>
    <td><b>1 - 3</b><a href="/schedule/detail.php?id=1124">詳細</a></td>
    <td><a href="/team/ryukyu/"><img alt="琉球" src="/x.png"/></a></td>
    <td>代々木第二体育館{_LP}渋谷区{_RP}</td>
    <td>チケット</td>
    <td>配信</td>
  </tr>
  <tr>
    <td>2025年 07月26日(土) 14:00試合開始</td>
    <td>男子</td>
    <td><a href="/team/tt-saitama/">TT彩たま</a></td>
    <td><b>1 - 3</b><a href="/schedule/detail.php?id=1124">詳細</a></td>
    <td><a href="/team/ryukyu/">琉球</a></td>
    <td>Duplicate row</td>
    <td></td><td></td>
  </tr>
  <tr>
    <td>2026年 03月21日(土) 12:00試合開始</td>
    <td>女子</td>
    <td>RS2位 <a href="/team/ka-kanagawa/">KA神奈川</a></td>
    <td><b>3 - 0</b><a href="/schedule/detail.php?id=1274">詳細</a></td>
    <td>RS3位 <a href="/team/np-mallets/">ニッペM</a></td>
    <td>HELSPO</td>
    <td></td><td></td>
  </tr>
  <tr>
    <td>2026年 03月27日(金) 19:00試合開始</td>
    <td>男子</td>
    <td>RS1位 <a href="/team/km-tokyo/">KM東京</a></td>
    <td><b>3 - 0</b><a href="/schedule/detail.php?id=1276">詳細</a></td>
    <td>RS2位 <a href="/team/kanazawa/">金沢</a></td>
    <td>代々木第二体育館</td>
    <td></td><td></td>
  </tr>
  <tr>
    <td>2026年 03月28日(土) 14:00試合開始</td>
    <td>女子</td>
    <td>RS1位 <a href="/team/red-elf/">日本生命</a></td>
    <td><a href="/schedule/detail.php?id=1277">詳細</a></td>
    <td>SF勝者 <a href="/team/ka-kanagawa/">KA神奈川</a></td>
    <td>代々木第二体育館</td>
    <td></td><td></td>
  </tr>
  <tr>
    <td>2026年 03月29日(日) 14:00試合開始</td>
    <td>男子</td>
    <td><a href="/team/km-tokyo/">KM東京</a></td>
    <td><b>0 - 0</b><a href="/schedule/detail.php?id=1301">詳細</a></td>
    <td><a href="/team/ryukyu/">琉球</a></td>
    <td>代々木</td>
    <td></td><td></td>
  </tr>
  <tr>
    <td>2026年 03月29日(日) 16:00試合開始</td>
    <td>男子</td>
    <td><a href="/team/km-tokyo/">KM東京</a></td>
    <td><b>2 - 1</b><a href="/schedule/detail.php?id=1302">詳細</a></td>
    <td><a href="/team/ryukyu/">琉球</a></td>
    <td>代々木</td>
    <td></td><td></td>
  </tr>
  <tr>
    <td>2026年 03月29日(日) 18:00試合開始</td>
    <td>男子</td>
    <td><a href="/team/km-tokyo/">KM東京</a></td>
    <td><b>3 - 0</b><a href="/schedule/detail.php?id=1303">詳細</a></td>
    <td><a href="/team/ryukyu/">琉球</a></td>
    <td>代々木</td>
    <td></td><td></td>
  </tr>
</tbody></table>
</body></html>
"""

_SAMPLE_MATCH_HTML = f"""
<!DOCTYPE html>
<html lang="ja">
<head><title>試合結果{_LP}2026年8月1日{_RP} | 2026-2027シーズン</title></head>
<body>
<div class="container">
  <div class="row no-gutters">
    <div class="col-12 col-lg-6"><div>2026年08月01日(土)</div></div>
    <div class="col-12 col-lg-6">
      <div class="text-lg-right">HOS住吉スポーツセンター</div>
    </div>
  </div>
  <div class="row no-gutters">
    <div class="col-6 col-lg-4 col-xl-3">
      <a href="/team/np-mallets/"><img alt="ニッペM" src="/logo.png"/></a>
      <a href="/team/np-mallets/">日本ペイントマレッツ</a>
      <div class="display-4"><div>3</div></div>
    </div>
    <div class="col-6 col-lg-4 col-xl-3">
      <a href="/team/red-elf/">日本生命レッドエルフ</a>
      <div class="display-4"><div>2</div></div>
    </div>
  </div>
  <div>開始時間{_C}13:39 終了時間{_C}16:10 入場者数{_C}1,250人</div>
</div>
<div class="container pb-50">
  <h2>第1マッチ</h2>
  <div class="row">
    <div class="col-5">
      <a href="/player/detail.php?player=30078&amp;year=2026">横井 咲桜</a>
      <a href="/player/detail.php?player=30075&amp;year=2026">大藤 沙月</a>
      <div class="display-4">2</div>
    </div>
    <div class="col-2"><div>11 - 8</div></div>
    <div class="col-5">
      <a href="/player/detail.php?player=30093&amp;year=2026">上澤 杏音</a>
      <a href="/player/detail.php?player=30043&amp;year=2026">笹尾 明日香</a>
      <div class="display-4">1</div>
    </div>
    <table class="table game-data-table">
      <tbody>
        <tr>
          <th>横井 大藤</th><td>11</td><td> </td>
          <td class="serve">7</td><td></td><td>8</td>
        </tr>
        <tr>
          <th>上澤 笹尾</th><td>8</td><td> </td>
          <td>6</td><td>T</td><td class="serve"></td>
        </tr>
      </tbody>
    </table>
  </div>
  <h2>第2マッチ</h2>
  <div class="row">
    <div class="col-5">
      <a href="/player/detail.php?player=30076&amp;year=2026">佐藤 瞳</a>
      <a href="/player/detail.php?player=&amp;year=2026"></a>
      <div class="display-4">3</div>
    </div>
    <div class="col-5">
      <a href="/player/detail.php?player=30055&amp;year=2026">赤江 夏星</a>
      <a href="/player/detail.php?player=&amp;year=2026"></a>
      <div class="display-4">2</div>
    </div>
    <table class="table game-data-table">
      <tbody>
        <tr><th>佐藤</th><td>11</td><td class="serve">1</td><td></td></tr>
        <tr><th>赤江</th><td>3</td><td></td><td class="serve">1</td></tr>
      </tbody>
    </table>
    <table class="table game-data-table">
      <tbody>
        <tr><th>佐藤</th><td>12</td><td>6</td><td>T</td><td class="serve">7</td></tr>
        <tr><th>赤江</th><td>10</td><td class="serve">7</td><td></td><td></td></tr>
      </tbody>
    </table>
  </div>
  <h2>第4マッチ</h2>
  <div class="row">
    <div class="col-5">
      <a href="/player/detail.php?player=30123&amp;year=2026">青木 咲智</a>
      <div class="display-4"></div>
    </div>
    <div class="col-5">
      <a href="/player/detail.php?player=30043&amp;year=2026">笹尾 明日香</a>
      <div class="display-4"></div>
    </div>
  </div>
  <h2>第5マッチ</h2>
  <div class="row">
    <div class="col-5">
      <a href="/player/detail.php?player=30078&amp;year=2026">横井 咲桜</a>
      <div class="display-4">1</div>
    </div>
    <div class="col-5">
      <a href="/player/detail.php?player=30099&amp;year=2026">面手 凛</a>
      <div class="display-4">0</div>
    </div>
    <table class="table game-data-table">
      <tbody>
        <tr><th>横井</th><td>11</td><td class="serve">1</td></tr>
        <tr><th>面手</th><td>6</td><td></td></tr>
      </tbody>
    </table>
  </div>
  <h2>ベンチ入り選手</h2>
  <div>
    <div class="col-12 col-lg-6">
      <a href="/player/detail.php?player=30076&amp;year=2026">佐藤 瞳</a>
    </div>
    <div class="col-12 col-lg-6">
      <a href="/player/detail.php?player=30055&amp;year=2026">赤江 夏星</a>
    </div>
  </div>
</div>
</body></html>
"""

_SAMPLE_PLAYER_HTML = f"""
<!DOCTYPE html>
<html lang="ja">
<head><title>吉村 真晴 | 2026-2027シーズン 選手</title></head>
<body>
  <div class="player-detail-name">吉村 真晴</div>
  <div class="player-detail-roma">Maharu YOSHIMURA</div>
  <img src="../common/img/player/10002_2026.jpg" alt="吉村 真晴"/>
  <table class="table table-borderless table-striped">
    <tbody>
      <tr><td>背番号{_C}1</td></tr>
      <tr><td>背ネーム{_C}M.YOSHIMURA</td></tr>
      <tr><td>戦型{_C}右シェークドライブ型</td></tr>
      <tr><td>生年月日{_C}1993年8月3日</td></tr>
      <tr><td>身長{_C}177cm</td></tr>
      <tr><td>国籍{_S}出身地{_C}日本 / 茨城県</td></tr>
      <tr><td>経歴{_LP}過去の所属チーム{_RP}{_C}T.T彩たま(2018-2019)→琉球(2019-)</td></tr>
      <tr><td>世界ランキング{_C}48位</td></tr>
      <tr><td>過去最高世界ランク{_C}15位{_LP}2016年5月{_RP}</td></tr>
    </tbody>
  </table>
  <a href="/team/ryukyu/player/">琉球アスティーダ 所属選手一覧はこちら</a>
</body></html>
"""


def test_parse_schedule_html_regular_playoff_live_and_upcoming() -> None:
    parsed = parse_schedule_html(
        _SAMPLE_SCHEDULE_HTML, season="2025-2026", season_start_year=2025
    )
    assert parsed["season"] == "2025-2026"
    assert parsed["season_start_year"] == 2025
    ties = parsed["ties"]
    assert len(ties) == 7

    assert ties[0] == {
        "tie_id": "1124",
        "gender": "M",
        "date_local": "2025-07-26",
        "start_time_local": "14:00",
        "stage": "RegularSeason",
        "round_label": None,
        "home_team_slug": "tt-saitama",
        "home_team_name": "TT彩たま",
        "home_seed_label": None,
        "away_team_slug": "ryukyu",
        "away_team_name": "琉球",
        "away_seed_label": None,
        "home_score": 1,
        "away_score": 3,
        "is_finished": True,
        "venue": f"代々木第二体育館{_LP}渋谷区{_RP}",
    }
    # PlayOff 3-0 IS finished.
    assert (ties[1]["stage"], ties[1]["round_label"], ties[1]["is_finished"]) == (
        "PlayOff",
        "SF",
        True,
    )
    assert (ties[2]["stage"], ties[2]["round_label"], ties[2]["is_finished"]) == (
        "PlayOff",
        "F",
        True,
    )
    # Upcoming (no score), 0-0, live 2-1, and RegularSeason 3-0 are NOT finished.
    assert ties[3]["is_finished"] is False
    assert ties[3]["home_score"] is None
    assert (ties[4]["tie_id"], ties[4]["home_score"], ties[4]["is_finished"]) == (
        "1301",
        0,
        False,
    )
    assert (ties[5]["tie_id"], ties[5]["home_score"], ties[5]["is_finished"]) == (
        "1302",
        2,
        False,
    )
    assert (ties[6]["tie_id"], ties[6]["home_score"], ties[6]["is_finished"]) == (
        "1303",
        3,
        False,
    )


def test_parse_schedule_html_handles_unclosed_html5_td_tr_tags() -> None:
    unclosed_html = """
    <html>
    <head><title>Ｔリーグ 2025-2026 シーズン 日程・結果</title></head>
    <body><table>
      <tr>
        <td>2025年08月01日 14:00試合開始
        <td>男子
        <td><a href="/team/km-tokyo/">KM東京</a>
        <td><b>4 - 0</b><a href="/schedule/detail.php?id=1400">詳細</a>
        <td><a href="/team/ryukyu/">琉球</a>
        <td>東京
      <tr>
        <td>2025年08月02日 14:00試合開始
        <td>女子
        <td><a href="/team/red-elf/">日本生命</a>
        <td><b>3 - 1</b><a href="/schedule/detail.php?id=1401">詳細</a>
        <td><a href="/team/ka-kanagawa/">KA神奈川</a>
        <td>大阪
    </table></body></html>
    """
    parsed = parse_schedule_html(
        unclosed_html, season="2025-2026", season_start_year=2025
    )
    assert [t["tie_id"] for t in parsed["ties"]] == ["1400", "1401"]
    assert all(t["is_finished"] for t in parsed["ties"])


@pytest.mark.parametrize(
    ("html", "match"),
    [
        ("", "Empty HTML"),
        ("<html><title>T.LEAGUE TOP</title><body>redirect</body></html>", "markers"),
        (
            "<html><title>Ｔリーグ 2024-2025 日程</title>"
            "<body><table></table></body></html>",
            "season mismatch",
        ),
        (
            "<html><title>2025-2026 日程</title><body><table></table></body></html>",
            "No tie rows",
        ),
        (
            "<html><title>2025-2026 日程</title><body><table><tr>"
            "<td>2025年07月26日</td><td>混合</td><td>A</td>"
            '<td><a href="/schedule/detail.php?id=1">詳細</a></td>'
            "<td>B</td><td>V</td></tr></table></body></html>",
            "Unexpected gender",
        ),
    ],
)
def test_parse_schedule_html_rejects_broken_pages(html: str, match: str) -> None:
    with pytest.raises(ApiPayloadError, match=match):
        parse_schedule_html(html, season="2025-2026", season_start_year=2025)


def test_parse_match_detail_html_rubbers_6_6_vm_unplayed_and_bench() -> None:
    parsed = parse_match_detail_html(
        _SAMPLE_MATCH_HTML,
        tie_id="1280",
        season="2026-2027",
        season_start_year=2026,
        gender="W",
        stage="RegularSeason",
    )
    assert parsed["tie_id"] == "1280"
    assert parsed["date_local"] == "2026-08-01"
    assert parsed["start_time_local"] == "13:39"
    assert parsed["end_time_local"] == "16:10"
    assert parsed["attendance"] == 1250
    assert parsed["venue"] == "HOS住吉スポーツセンター"
    # Visible anchor text wins over earlier <img alt="ニッペM">.
    assert (
        parsed["home_team_slug"],
        parsed["home_team_name"],
        parsed["home_score"],
    ) == ("np-mallets", "日本ペイントマレッツ", 3)
    assert (parsed["away_team_slug"], parsed["away_score"]) == ("red-elf", 2)

    rubbers = {r["rubber_number"]: r for r in parsed["rubbers"]}
    assert sorted(rubbers) == [1, 2, 4, 5]

    # Doubles with leading blank column + 6-6 decider + away timeout
    r1 = rubbers[1]
    assert r1["is_doubles"] is True
    assert r1["is_played"] is True
    assert r1["games"][0]["starts_at_6_6"] is True
    assert r1["games"][0]["away_timeout"] is True
    assert r1["games"][0]["rallies"][0] == {
        "seq": 1,
        "type": "point",
        "server_side": 1,
        "winner_side": 1,
        "home_score": 7,
        "away_score": 6,
    }
    assert r1["games"][0]["rallies"][1] == {
        "seq": 2,
        "type": "timeout",
        "team_side": 2,
    }

    # Singles ignoring blank player= link, game 1 normal + game 2 6-6
    r2 = rubbers[2]
    assert r2["is_doubles"] is False
    assert [p["player_id"] for p in r2["home_players"]] == ["30076"]
    assert [p["player_id"] for p in r2["away_players"]] == ["30055"]
    assert r2["games"][0]["starts_at_6_6"] is False
    assert r2["games"][1]["starts_at_6_6"] is True
    assert r2["games"][1]["home_timeout"] is True
    assert r2["games"][1]["rallies"][0]["winner_side"] == 2
    assert r2["games"][1]["rallies"][0]["server_side"] == 2

    # Unplayed rubber with players pre-filled
    r4 = rubbers[4]
    assert r4["is_played"] is False
    assert r4["home_games_won"] is None
    assert r4["games"] == []
    assert [p["player_id"] for p in r4["home_players"]] == ["30123"]

    # Victory Match
    r5 = rubbers[5]
    assert r5["is_victory_match"] is True
    assert r5["is_played"] is True
    assert (r5["home_games_won"], r5["away_games_won"]) == (1, 0)

    assert parsed["bench_players"] == [
        {"team_side": "home", "player_id": "30076", "name_ja": "佐藤 瞳"},
        {"team_side": "away", "player_id": "30055", "name_ja": "赤江 夏星"},
    ]


def test_parse_match_detail_edge_cases_unclosed_p_r1_wo_dedup_and_col2() -> None:
    edge_html = f"""
    <html><head><title>試合結果 | 2026-2027シーズン</title></head><body>
    <div class="container">
      <div>2026年08月02日(日)</div>
      <div>開始時間{_C}14:00</div>
    </div>
    <div class="container">
      <p>Intro paragraph without closing tag
      <h2>第1マッチ</h2>
      <div class="row">
        <div class="col-5">
          <a href="/player/detail.php?player=10002&amp;year=2026">吉村 真晴</a>
          <a href="/player/detail.php?player=&amp;year=2026"></a>
          <div class="display-4">2</div>
        </div>
        <div class="col-2">
          <div><div>11 - 7</div><div>11 - 9</div></div>
        </div>
        <div class="col-5">
          <a href="/player/detail.php?player=10057&amp;year=2026">リン ユンジュ</a>
          <div class="display-4">0</div>
        </div>
      </div>
      <h2>第2マッチ</h2>
      <div class="row">
        <div class="col-5">
          <a href="/player/detail.php?player=10002&amp;year=2026">吉村 真晴</a>
          <div class="display-4">3</div>
        </div>
        <div class="col-5">
          <a href="/player/detail.php?player=10057&amp;year=2026">リン ユンジュ</a>
          <div class="display-4">0</div>
        </div>
        <div>不戦勝</div>
      </div>
      <h2>第3マッチ</h2>
      <table class="table game-data-table">
        <tr><th>A</th><td>11</td><td>6</td><td class="serve">7</td></tr>
        <tr><th>B</th><td>8</td><td>6</td><td></td></tr>
      </table>
      <h2>第3マッチ</h2>
      <table class="table game-data-table">
        <tr><th>A</th><td>11</td><td>1</td></tr>
        <tr><th>B</th><td>5</td><td></td></tr>
      </table>
    </div>
    </body></html>
    """
    parsed = parse_match_detail_html(
        edge_html,
        tie_id="1290",
        season="2026-2027",
        season_start_year=2026,
        gender="M",
        stage="RegularSeason",
    )
    rubbers = {r["rubber_number"]: r for r in parsed["rubbers"]}
    assert sorted(rubbers) == [1, 2, 3]
    # Rubber 1 stays doubles even when partner link is blank; leaf col-2 fallback works.
    assert rubbers[1]["is_doubles"] is True
    assert [(g["home_points"], g["away_points"]) for g in rubbers[1]["games"]] == [
        (11, 7),
        (11, 9),
    ]
    # Walkover rubber marked played with has_walkover_marker=True.
    assert rubbers[2]["has_walkover_marker"] is True
    assert rubbers[2]["is_played"] is True
    # Direct sibling game-data-table parsed with (6, 6) start and deduplicated.
    assert len(rubbers[3]["games"]) == 1
    assert rubbers[3]["games"][0]["starts_at_6_6"] is True
    assert rubbers[3]["games"][0]["rallies"] == [
        {
            "seq": 1,
            "type": "point",
            "server_side": 1,
            "winner_side": 1,
            "home_score": 7,
            "away_score": 6,
        }
    ]


def test_parse_match_detail_html_rejects_redirect_and_bad_game_table() -> None:
    with pytest.raises(ApiPayloadError, match="missing scoreboard header"):
        parse_match_detail_html(
            "<html><title>日程</title><body>redirected</body></html>",
            tie_id="99999",
            season="2026-2027",
            season_start_year=2026,
            gender="M",
            stage="RegularSeason",
        )

    broken_table_html = _SAMPLE_MATCH_HTML.replace("<td>11</td>", "<td>bad</td>", 1)
    with pytest.raises(ApiPayloadError, match="Non-numeric final score"):
        parse_match_detail_html(
            broken_table_html,
            tie_id="1280",
            season="2026-2027",
            season_start_year=2026,
            gender="W",
            stage="RegularSeason",
        )

    with pytest.raises(ApiPayloadError, match="season mismatch"):
        parse_match_detail_html(
            _SAMPLE_MATCH_HTML,
            tie_id="1280",
            season="2025-2026",
            season_start_year=2025,
            gender="W",
            stage="RegularSeason",
        )


def test_parse_player_profile_html_japanese_foreign_and_error() -> None:
    parsed = parse_player_profile_html(
        _SAMPLE_PLAYER_HTML,
        player_id="10002",
        season="2026-2027",
        season_start_year=2026,
    )
    assert parsed == {
        "player_id": "10002",
        "season": "2026-2027",
        "season_start_year": 2026,
        "name_ja": "吉村 真晴",
        "name_en": "Maharu YOSHIMURA",
        "jersey_number": "1",
        "back_name": "M.YOSHIMURA",
        "play_style_ja": "右シェークドライブ型",
        "dob_raw": "1993年8月3日",
        "dob": "1993-08-03",
        "height_cm": 177,
        "nationality_ja": "日本",
        "birthplace_ja": "茨城県",
        "team_slug": "ryukyu",
        "team_name_ja": "琉球アスティーダ",
        "career_history_ja": "T.T彩たま(2018-2019)→琉球(2019-)",
        "world_ranking": 48,
        "best_world_ranking": 15,
        "head_shot_url": "https://tleague.jp/common/img/player/10002_2026.jpg",
    }

    foreign_html = f"""
    <html>
    <head><title>オ ジュンソン | 2026-2027シーズン 選手</title></head>
    <body>
      <select onchange="location.href='./detail.php?player=10159&year='+this.value">
        <option value="2026" selected>2026-2027</option>
      </select>
      <div class="player-detail-name">オ ジュンソン</div>
      <div class="player-detail-roma">OH Junsung</div>
      <table class="table table-borderless table-striped">
        <tr><td>生年月日{_C}2026年2月31日</td></tr>
        <tr><td>国籍{_S}出身地{_C}韓国{_S}ソウル</td></tr>
      </table>
      <a href="/team/tt-saitama/player/">T.T彩たま 所属選手一覧</a>
    </body></html>
    """
    foreign = parse_player_profile_html(
        foreign_html,
        player_id="10159",
        season="2026-2027",
        season_start_year=2026,
    )
    assert foreign["nationality_ja"] == "韓国"
    assert foreign["birthplace_ja"] == "ソウル"
    assert foreign["dob"] is None  # invalid calendar date rejected
    assert foreign["team_name_ja"] == "T.T彩たま"
    assert foreign["world_ranking"] is None

    with pytest.raises(ApiPayloadError, match=r"missing \.player-detail-name"):
        parse_player_profile_html(
            "<html><title>404</title><body>Not found</body></html>",
            player_id="99999",
            season="2026-2027",
            season_start_year=2026,
        )

    with pytest.raises(ApiPayloadError, match="season mismatch"):
        parse_player_profile_html(
            _SAMPLE_PLAYER_HTML,
            player_id="10002",
            season="2025-2026",
            season_start_year=2025,
        )

    # Mismatched player_id in <select onchange>
    with pytest.raises(ApiPayloadError, match="player_id mismatch"):
        parse_player_profile_html(
            foreign_html,
            player_id="10002",
            season="2026-2027",
            season_start_year=2026,
        )

    # Relative ranking link alone satisfies the player_id identity check.
    rel_rank_html = """
    <html>
    <head><title>佐藤 瞳 | 2026-2027シーズン 選手</title></head>
    <body>
      <div class="player-detail-name">佐藤 瞳</div>
      <a href="../ranking/player.php?player=30076&year=2026">stats</a>
    </body></html>
    """
    rel_parsed = parse_player_profile_html(
        rel_rank_html,
        player_id="30076",
        season="2026-2027",
        season_start_year=2026,
    )
    assert rel_parsed["player_id"] == "30076"

    # Mismatched player_id in /ranking/player.php link
    rank_mismatch_html = """
    <html>
    <head><title>佐藤 瞳 | 2026-2027シーズン 選手</title></head>
    <body>
      <div class="player-detail-name">佐藤 瞳</div>
      <a href="/ranking/player.php?player=30076&year=2026">stats</a>
    </body></html>
    """
    with pytest.raises(ApiPayloadError, match="player_id mismatch"):
        parse_player_profile_html(
            rank_mismatch_html,
            player_id="30055",
            season="2026-2027",
            season_start_year=2026,
        )

    # Missing player_id identity marker (no select, no ranking link, no headshot)
    no_id_html = """
    <html>
    <head><title>佐藤 瞳 | 2026-2027シーズン 選手</title></head>
    <body><div class="player-detail-name">佐藤 瞳</div></body></html>
    """
    with pytest.raises(ApiPayloadError, match="missing player_id identity marker"):
        parse_player_profile_html(
            no_id_html,
            player_id="30076",
            season="2026-2027",
            season_start_year=2026,
        )


def test_is_player_not_found_html_distinguishes_missing_shells_from_real_pages() -> (
    None
):
    assert is_player_not_found_html("選手が見つかりません。") is True

    empty_shell = """
    <html>
      <head>
        <title>| 2024-2025シーズン 選手 | 卓球Tリーグ公式サイト</title>
      </head>
      <body><div class="player-detail-name"></div></body>
    </html>
    """
    assert is_player_not_found_html(empty_shell) is True

    assert is_player_not_found_html("") is False
    assert is_player_not_found_html("   \n\t ") is False
    assert (
        is_player_not_found_html("<html><title>TOP</title><body>ホーム</body></html>")
        is False
    )

    real_profile = """
    <html>
      <head><title>佐藤 瞳 | 2026-2027シーズン 選手</title></head>
      <body><div class="player-detail-name">佐藤 瞳</div></body>
    </html>
    """
    assert is_player_not_found_html(real_profile) is False

    empty_title_with_name = """
    <html>
      <head><title>| 2024-2025シーズン 選手</title></head>
      <body><div class="player-detail-name">高橋 航太郎</div></body>
    </html>
    """
    assert is_player_not_found_html(empty_title_with_name) is False
