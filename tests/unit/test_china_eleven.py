"""Unit tests for ``eleventabletennis.com`` Chinese domestic parsers."""

from __future__ import annotations

import pytest

from tt_stats.china.parse_eleven import (
    parse_eleven_cttsl_finals,
    parse_eleven_event,
)

_EN = "\u2013"


def test_parse_eleven_event_singles_filters_gender_and_skips_non_done() -> None:
    html_text = """
    <html><head><title>Chinese National Championships 2026</title></head><body>
    <ul>
      <li class="mc-row done" data-g="w" data-key="k1">
        <span class="mc-time">
          <time datetime="2026-12-23T06:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's singles, final</span>
          <span class="mc-p won"><span class="nm">Kuai Man</span></span>
          <span class="mc-p"><span class="nm">Shi Xunyao</span></span>
        </span>
        <span class="mc-sets"><b class="won">4</b><b>3</b></span>
        <span class="mc-games">
          <span><i>6</i><i class="w">11</i></span>
          <span><i>4</i><i class="w">11</i></span>
          <span><i class="w">11</i><i>8</i></span>
          <span><i class="w">11</i><i>2</i></span>
          <span><i>9</i><i class="w">11</i></span>
          <span><i class="w">11</i><i>7</i></span>
          <span><i class="w">11</i><i>2</i></span>
        </span>
      </li>
      <li class="mc-row done" data-g="w" data-key="k2">
        <span class="mc-time">
          <time datetime="2026-12-21T02:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's singles, main draw, round 1</span>
          <span class="mc-p won"><span class="nm">Du Hanjing</span></span>
          <span class="mc-p"><span class="nm">Feng Shuo</span></span>
        </span>
        <span class="mc-sets"><b class="won">3</b><b>1</b></span>
        <span class="mc-games"></span>
      </li>
      <li class="mc-row" data-g="w" data-key="k3">
        <span class="mc-time">
          <time datetime="2026-12-22T03:30:00Z">03:30</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's singles, last 16</span>
          <span class="mc-p"><span class="nm">Guo Ruichen</span></span>
          <span class="mc-p"><span class="nm">Du Hanjing</span></span>
        </span>
        <span class="mc-sets"><b></b><b></b></span>
      </li>
      <li class="mc-row done" data-g="m" data-key="k4">
        <span class="mc-time">
          <time datetime="2026-12-23T05:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Men's singles, final</span>
          <span class="mc-p won"><span class="nm">Wen Ruibo</span></span>
          <span class="mc-p"><span class="nm">Lin Gaoyuan</span></span>
        </span>
        <span class="mc-sets"><b class="won">4</b><b>0</b></span>
      </li>
    </ul>
    </body></html>
    """
    parsed = parse_eleven_event(
        html_text,
        event_key="2026_all_china_women",
        mode="singles",
        gender_scope="F",
    )
    assert parsed["upstream_source"] == "eleven"
    assert parsed["ties"] == []
    assert parsed["linked_player_slugs"] == []
    assert len(parsed["matches"]) == 2

    final_m, r1_m = parsed["matches"]
    assert (
        final_m["source_match_id"] == "2026_all_china_women:F:F:kuai-man_vs_shi-xunyao"
    )
    assert final_m["round_code"] == "F"
    assert final_m["best_of"] == 7
    assert final_m["match_format"] == "best_of_7"
    assert final_m["match_date"] == "2026-12-23"
    assert final_m["p1_source_player_id"] == "elv:2026_all_china_women:F:kuai-man"
    assert final_m["p1_country_code"] == "CHN"
    assert len(final_m["games"]) == 7
    assert final_m["games"][0] == {"game_number": 1, "p1_points": 6, "p2_points": 11}

    assert (
        r1_m["source_match_id"] == "2026_all_china_women:F:R128:du-hanjing_vs_feng-shuo"
    )
    assert r1_m["round_code"] == "R128"
    assert r1_m["best_of"] == 5
    assert r1_m["match_date"] == "2026-12-21"
    assert r1_m["games"] == []


def test_parse_eleven_event_team_guards_corrupted_wrappers_and_parses_valid() -> None:
    html_text = """
    <html><head><title>Chinese National Championships 2026</title></head><body>
    <ul>
      <li class="mc-row done mc-team" data-g="men-s-team" data-key="t1">
        <span class="mc-time">
          <time datetime="2026-12-20T09:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Men's team, final</span>
          <span class="mc-p won"><span class="nm">Zhejiang</span></span>
          <span class="mc-p"><span class="nm">Guangdong</span></span>
        </span>
        <span class="mc-sets"><b class="won">3</b><b>0</b></span>
      </li>
      <li class="mc-rubs-wrap" data-g="men-s-team">
        <details><summary>3 matches</summary><ol>
          <li class="mc-rub">
            <span class="mc-label">Match 1</span>
            <span class="mc-main">
              <span class="mc-p won"><span class="nm">Yu Jining</span></span>
              <span class="mc-p"><span class="nm">Zhou Qihao</span></span>
            </span>
            <span class="mc-sets"><b class="won">3</b><b>0</b></span>
            <span class="mc-games">
              <span><i class="w">12</i><i>10</i></span>
              <span><i class="w">11</i><i>9</i></span>
              <span><i class="w">13</i><i>11</i></span>
            </span>
          </li>
          <li class="mc-rub">
            <span class="mc-label"></span>
            <span class="mc-main">
              <span class="mc-p won"><span class="nm">Xiang Peng</span></span>
              <span class="mc-p"><span class="nm">Lin Gaoyuan</span></span>
            </span>
            <span class="mc-sets"><b class="won">3</b><b>1</b></span>
          </li>
          <li class="mc-rub">
            <span class="mc-label">Match 3</span>
            <span class="mc-main">
              <span class="mc-p won"><span class="nm">Xia Yizheng</span></span>
              <span class="mc-p"><span class="nm">Huang Xunan</span></span>
            </span>
            <span class="mc-sets"><b class="won">3</b><b>1</b></span>
          </li>
        </ol></details>
      </li>

      <!-- Corrupted upstream wrapper: women-s-team tie with men-s-team rubbers -->
      <li class="mc-row done mc-team" data-g="women-s-team" data-key="t2">
        <span class="mc-time">
          <time datetime="2026-12-17T01:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's team, Group A, round 3</span>
          <span class="mc-p won"><span class="nm">Fujian</span></span>
          <span class="mc-p"><span class="nm">Jilin</span></span>
        </span>
        <span class="mc-sets"><b class="won">3</b><b>0</b></span>
      </li>
      <li class="mc-rubs-wrap" data-g="men-s-team">
        <details><summary>2 matches</summary><ol>
          <li class="mc-rub">
            <span class="mc-main">
              <span class="mc-p"><span class="nm">Wan Zheming</span></span>
              <span class="mc-p won"><span class="nm">Liu Yanchen</span></span>
            </span>
            <span class="mc-sets"><b>0</b><b class="won">3</b></span>
          </li>
        </ol></details>
      </li>

      <!-- Partial known tie (valid) -->
      <li class="mc-row done mc-team" data-g="women-s-team" data-key="t3">
        <span class="mc-time">
          <time datetime="2026-12-18T05:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's team, quarter-final</span>
          <span class="mc-p won"><span class="nm">Hubei</span></span>
          <span class="mc-p"><span class="nm">Guangdong</span></span>
        </span>
        <span class="mc-sets"><b class="won">3</b><b>1</b></span>
      </li>
      <li class="mc-rubs-wrap" data-g="women-s-team">
        <details><summary>2 of 4 matches known</summary><ol>
          <li class="mc-rub">
            <span class="mc-main">
              <span class="mc-p won"><span class="nm">Fan Shuhan</span></span>
              <span class="mc-p"><span class="nm">Wei Jingming</span></span>
            </span>
            <span class="mc-sets"><b class="won">3</b><b>0</b></span>
          </li>
          <li class="mc-rub">
            <span class="mc-main">
              <span class="mc-p won"><span class="nm">Fan Shuhan</span></span>
              <span class="mc-p"><span class="nm">Zong Geman</span></span>
            </span>
            <span class="mc-sets"><b class="won">3</b><b>2</b></span>
          </li>
        </ol></details>
      </li>
    </ul>
    </body></html>
    """
    parsed = parse_eleven_event(
        html_text,
        event_key="2026_all_china_team",
        mode="team",
        gender_scope="BOTH",
    )
    assert len(parsed["ties"]) == 2
    assert {t["team_a_name"] for t in parsed["ties"]} == {"Zhejiang", "Hubei"}
    assert len(parsed["matches"]) == 5
    # Corrupted Wan Zheming rubber was rejected.
    assert all(m["p1_player_name"] != "Wan Zheming" for m in parsed["matches"])
    # Empty rubber label still got sequential rubber_number = 2.
    assert parsed["matches"][1]["rubber_number"] == 2
    assert parsed["matches"][0]["games"][0] == {
        "game_number": 1,
        "p1_points": 12,
        "p2_points": 10,
    }


def test_parse_eleven_cttsl_finals_parses_primary_and_more_blocks() -> None:
    day1_html = f"""
    <html><head><title>China Super League finals day one</title></head><body><main>
      <p>By Eleven Team - 25 December 2026, 20:15</p>
      <section class="scoreboard">
        <div class="sb-heads">
          <div class="sb-top h0">
            <div class="sb-meta"><span>Women's semi-final</span></div>
            <div class="sb-main">
              <div class="sb-side left won">
                <span class="sb-name">Shanghai Centre</span>
              </div>
              <div class="sb-score"><b>8</b><i>{_EN}</i><b>3</b></div>
              <div class="sb-side right">
                <span class="sb-name">Shandong Weiqiao</span>
              </div>
            </div>
          </div>
          <div class="sb-detail h0">
            <div class="sb-rubbers">
              <div class="sb-row">
                <span class="sb-row-a">
                  Sun Mingyang / Wang Yuan <small>Shanghai Centre</small>
                </span>
                <span class="sb-row-score">1{_EN}2</span>
                <span class="sb-row-b won">
                  Qian Tianyi / Zhu Qihui <small>Shandong Weiqiao</small>
                </span>
              </div>
              <div class="sb-row">
                <span class="sb-row-a won">
                  Chen Yi <small>Shanghai Centre</small>
                </span>
                <span class="sb-row-score">2{_EN}1</span>
                <span class="sb-row-b">
                  Wang Yidi <small>Shandong Weiqiao</small>
                </span>
                <span class="chips">
                  <span class="chip">12{_EN}10</span>
                  <span class="chip">11{_EN}4</span>
                  <span class="chip">4{_EN}11</span>
                </span>
              </div>
              <div class="sb-row">
                <span class="sb-row-a won">
                  Shi Xunyao <small>Shanghai Centre</small>
                </span>
                <span class="sb-row-score">3{_EN}0</span>
                <span class="sb-row-b">
                  He Zhuojia <small>Shandong Weiqiao</small>
                </span>
              </div>
              <div class="sb-row">
                <span class="sb-row-a won">
                  Chen Yi / Shi Xunyao <small>Shanghai Centre</small>
                </span>
                <span class="sb-row-score">2{_EN}0</span>
                <span class="sb-row-b">
                  Wang Yidi / He Zhuojia <small>Shandong Weiqiao</small>
                </span>
              </div>
            </div>
          </div>
        </div>
        <div class="sb-more">
          <div class="sb-row">
            <span class="sb-row-label">Women's semi-final</span>
            <span class="sb-row-a won">Shandong Luneng <small>CHN</small></span>
            <span class="sb-row-score">8{_EN}3</span>
            <span class="sb-row-b">Huangshi Dongchu <small>CHN</small></span>
          </div>
          <div class="sb-rubbers">
            <div class="sb-row">
              <span class="sb-row-a won">
                Li Rensijia / Hu Yi <small>Shandong Luneng</small>
              </span>
              <span class="sb-row-score">2{_EN}1</span>
              <span class="sb-row-b">
                Yang Huize / Li Yihui <small>Huangshi Dongchu</small>
              </span>
            </div>
            <div class="sb-row">
              <span class="sb-row-a won">
                Kuai Man <small>Shandong Luneng</small>
              </span>
              <span class="sb-row-score">3{_EN}0</span>
              <span class="sb-row-b">
                Han Feier <small>Huangshi Dongchu</small>
              </span>
            </div>
            <div class="sb-row">
              <span class="sb-row-a won">
                Chen Xingtong <small>Shandong Luneng</small>
              </span>
              <span class="sb-row-score">2{_EN}1</span>
              <span class="sb-row-b">
                Fan Shuhan <small>Huangshi Dongchu</small>
              </span>
              <span class="chips">
                <span class="chip">11{_EN}4</span>
                <span class="chip">10{_EN}12</span>
                <span class="chip">11{_EN}4</span>
              </span>
            </div>
            <div class="sb-row">
              <span class="sb-row-a">
                Chen Xingtong / Kuai Man <small>Shandong Luneng</small>
              </span>
              <span class="sb-row-score">1{_EN}1</span>
              <span class="sb-row-b">
                Wang Tianyi / Han Feier <small>Huangshi Dongchu</small>
              </span>
              <span class="chips">
                <span class="chip">5{_EN}11</span>
                <span class="chip">11{_EN}3</span>
              </span>
            </div>
          </div>
        </div>
      </section>
    </main></body></html>
    """
    parsed = parse_eleven_cttsl_finals(
        [day1_html],
        event_key="2026_cttsl_women_finals",  # gitleaks:allow
        gender_scope="F",
        is_first_to_8_games=True,
    )
    assert len(parsed["ties"]) == 2
    assert parsed["ties"][0]["tie_key"] == (
        "2026_cttsl_women_finals:F:SF:shanghai-centre_vs_shandong-weiqiao"
    )
    assert all(t["tie_date"] == "2026-12-25" for t in parsed["ties"])
    assert len(parsed["matches"]) == 8
    singles = [m for m in parsed["matches"] if m["discipline"] == "singles"]
    assert len(singles) == 4
    assert singles[0]["p1_player_name"] == "Chen Yi"
    assert singles[0]["p1_country_code"] is None
    assert singles[0]["match_format"] == "fixed_3_games"
    assert singles[0]["scheduled_games"] == 3
    assert len(singles[0]["games"]) == 3


def test_parse_eleven_converts_utc_to_china_local_date_and_spaced_rounds() -> None:
    html_text = """
    <html><head><title>CNC 2026</title></head><body><ul>
      <li class="mc-row done" data-g="w">
        <span class="mc-time">
          <time datetime="2026-12-20T18:30:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's singles, semi final</span>
          <span class="mc-p won"><span class="nm">Kuai Man</span></span>
          <span class="mc-p"><span class="nm">Guo Ruichen</span></span>
        </span>
        <span class="mc-sets"><b class="won">4</b><b>1</b></span>
      </li>
      <li class="mc-row done" data-g="w">
        <span class="mc-time">
          <time datetime="2026-12-20T05:00:00Z">Result</time>
        </span>
        <span class="mc-main">
          <span class="mc-label">Women's singles, 1/4 final</span>
          <span class="mc-p won"><span class="nm">Shi Xunyao</span></span>
          <span class="mc-p"><span class="nm">Chen Yi</span></span>
        </span>
        <span class="mc-sets"><b class="won">4</b><b>2</b></span>
      </li>
      <li class="mc-row done" data-g="w">
        <span class="mc-main">
          <span class="mc-label">Women's singles, 1/8 final</span>
          <span class="mc-p won"><span class="nm">Han Feier</span></span>
          <span class="mc-p"><span class="nm">Du Hanjing</span></span>
        </span>
        <span class="mc-sets"><b class="won">4</b><b>0</b></span>
      </li>
      <li class="mc-row done" data-g="w">
        <span class="mc-main">
          <span class="mc-label">Women's singles, final</span>
          <span class="mc-p"><span class="nm">Tie A</span></span>
          <span class="mc-p"><span class="nm">Tie B</span></span>
        </span>
        <span class="mc-sets"><b>0</b><b>0</b></span>
      </li>
    </ul></body></html>
    """
    parsed = parse_eleven_event(
        html_text,
        event_key="2026_all_china_women",
        mode="singles",
        gender_scope="F",
    )
    assert len(parsed["matches"]) == 3
    sf, qf, r16 = parsed["matches"]
    # 18:30Z is 02:30 next day in Asia/Shanghai (UTC+8).
    assert sf["match_date"] == "2026-12-21"
    assert sf["round_code"] == "SF"
    assert qf["match_date"] == "2026-12-20"
    assert qf["round_code"] == "QF"
    assert r16["round_code"] == "R16"


def test_parse_eleven_rejects_team_score_mismatch_and_cttsl_guards() -> None:
    bad_team_html = """
    <html><head><title>CNC 2026</title></head><body><ul>
      <li class="mc-row done mc-team" data-g="men-s-team">
        <span class="mc-main">
          <span class="mc-label">Men's team, Group A, round 1</span>
          <span class="mc-p won"><span class="nm">Zhejiang</span></span>
          <span class="mc-p"><span class="nm">Guangdong</span></span>
        </span>
        <span class="mc-sets"><b class="won">3</b><b>0</b></span>
      </li>
      <li class="mc-rubs-wrap" data-g="men-s-team">
        <details><summary>2 matches</summary><ol>
          <li class="mc-rub">
            <span class="mc-main">
              <span class="mc-p"><span class="nm">Player A</span></span>
              <span class="mc-p won"><span class="nm">Player B</span></span>
            </span>
            <span class="mc-sets"><b>0</b><b class="won">3</b></span>
          </li>
        </ol></details>
      </li>
    </ul></body></html>
    """
    parsed = parse_eleven_event(
        bad_team_html,
        event_key="2026_all_china_team",
        mode="team",
        gender_scope="M",
    )
    assert parsed["ties"] == []
    assert parsed["matches"] == []

    bad_sum_cttsl = f"""
    <html><head><title>CTTSL</title></head><body><main>
      <section class="scoreboard"><div class="sb-heads">
        <div class="sb-top h0">
          <div class="sb-meta"><span>Women's 1/2 final</span></div>
          <div class="sb-main">
            <div class="sb-side left won"><span class="sb-name">Team A</span></div>
            <div class="sb-score"><b>8</b><i>{_EN}</i><b>3</b></div>
            <div class="sb-side right"><span class="sb-name">Team B</span></div>
          </div>
        </div>
        <div class="sb-detail h0"><div class="sb-rubbers">
          <div class="sb-row">
            <span class="sb-row-a">Alice <small>Team A</small></span>
            <span class="sb-row-score">2{_EN}1</span>
            <span class="sb-row-b">Bobbi <small>Team B</small></span>
          </div>
        </div></div>
      </div></section>
    </main></body></html>
    """
    with pytest.raises(ValueError, match="do not equal tie score"):
        parse_eleven_cttsl_finals(
            [bad_sum_cttsl],
            event_key="2026_cttsl_women_finals",  # gitleaks:allow
            gender_scope="F",
            is_first_to_8_games=True,
        )

    bad_chips_cttsl = f"""
    <html><head><title>CTTSL</title></head><body><main>
      <section class="scoreboard"><div class="sb-heads">
        <div class="sb-top h0">
          <div class="sb-meta"><span>Women's final</span></div>
          <div class="sb-main">
            <div class="sb-side left won"><span class="sb-name">Team A</span></div>
            <div class="sb-score"><b>2</b><i>{_EN}</i><b>1</b></div>
            <div class="sb-side right"><span class="sb-name">Team B</span></div>
          </div>
        </div>
        <div class="sb-detail h0"><div class="sb-rubbers">
          <div class="sb-row">
            <span class="sb-row-a">Alice <small>Team A</small></span>
            <span class="sb-row-score">2{_EN}1</span>
            <span class="sb-row-b">Bobbi <small>Team B</small></span>
            <span class="chips">
              <span class="chip">11{_EN}4</span>
              <span class="chip">11{_EN}5</span>
              <span class="chip">11{_EN}6</span>
            </span>
          </div>
        </div></div>
      </div></section>
    </main></body></html>
    """
    with pytest.raises(ValueError, match="chip game scores"):
        parse_eleven_cttsl_finals(
            [bad_chips_cttsl],
            event_key="2026_cttsl_women_finals",  # gitleaks:allow
            gender_scope="F",
            is_first_to_8_games=True,
        )

    swapped_team_cttsl = f"""
    <html><head><title>CTTSL</title></head><body><main>
      <section class="scoreboard"><div class="sb-heads">
        <div class="sb-top h0">
          <div class="sb-meta"><span>Women's final</span></div>
          <div class="sb-main">
            <div class="sb-side left won"><span class="sb-name">Team A</span></div>
            <div class="sb-score"><b>2</b><i>{_EN}</i><b>1</b></div>
            <div class="sb-side right"><span class="sb-name">Team B</span></div>
          </div>
        </div>
        <div class="sb-detail h0"><div class="sb-rubbers">
          <div class="sb-row">
            <span class="sb-row-a">Bobbi <small>Team B</small></span>
            <span class="sb-row-score">2{_EN}1</span>
            <span class="sb-row-b">Alice <small>Team A</small></span>
          </div>
        </div></div>
      </div></section>
    </main></body></html>
    """
    with pytest.raises(ValueError, match="inverted relative to tie"):
        parse_eleven_cttsl_finals(
            [swapped_team_cttsl],
            event_key="2026_cttsl_women_finals",  # gitleaks:allow
            gender_scope="F",
            is_first_to_8_games=True,
        )


def test_parse_eleven_rejects_error_pages_and_score_mismatch() -> None:
    with pytest.raises(ValueError, match="Error page returned"):
        parse_eleven_event(
            "<html><head><title>Page not found | Eleven</title></head></html>",
            event_key="2026_all_china_women",
            mode="singles",
        )

    bad_games_html = """
    <html><head><title>CNC 2026</title></head><body><ul>
      <li class="mc-row done" data-g="w">
        <span class="mc-label">Women's singles, final</span>
        <span class="mc-p won"><span class="nm">Kuai Man</span></span>
        <span class="mc-p"><span class="nm">Shi Xunyao</span></span>
        <span class="mc-sets"><b class="won">4</b><b>0</b></span>
        <span class="mc-games"><span><i>5</i><i class="w">11</i></span></span>
      </li>
    </ul></body></html>
    """
    with pytest.raises(ValueError, match="disagree with set score"):
        parse_eleven_event(
            bad_games_html,
            event_key="2026_all_china_women",
            mode="singles",
            gender_scope="F",
        )
