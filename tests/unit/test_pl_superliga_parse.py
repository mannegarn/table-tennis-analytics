"""Unit tests for pure-stdlib Polish Superliga/Ekstraklasa HTML parsers."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.pl_superliga.parse import (
    _extract_pzts_id,
    canonical_json_bytes,
    parse_index_page,
    parse_league_page,
    parse_match_page,
    parse_player_page,
    parse_season_page,
    parse_team_page,
)

# --- Real-HTML-derived fixtures matching verified pzts.pl DOM ---------------

_INDEX_HTML = """
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<header>
  <nav>
    <a href="/rozgrywki-ligowe/sezon/17/">2025/2026</a>
    <a href="/rozgrywki-ligowe/sezon/16/">2024/2025</a>
    <a href="/rozgrywki-ligowe/sezon/13/">2021/2022</a>
    <a href="//www.pzts.pl/rozgrywki-ligowe/sezon/10/">2018/2019</a>
    <a href="/rozgrywki-ligowe/sezon/17/">2025/2026</a>
    <a href="/?blackhole">Trap</a>
    <a href="https://evil.example/rozgrywki-ligowe/sezon/99/">2029/2030</a>
  </nav>
</header>
<div class="td-main-content-wrap">
  <div class="pzts-leagues-navbar">
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>2026/2027</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=80">Ekstraklasa kobiet</a></li>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id=79">Lotto Superliga mężczyzn</a>
          </li>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id=81">1. liga mężczyzn (gr. płn.)</a>
          </li>
          <li><a href="/rozgrywki-ligowe/baraze/?id=18">Baraże</a></li>
        </ul>
      </div>
    </div>
  </div>
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header">
      <h1 class="entry-title td-page-title">
        Rozgrywki ligowe <small>2026/2027</small>
      </h1>
    </div>
  </div>
</div>
</body>
</html>
"""

_SEASON_17_HTML = """
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<div class="td-main-content-wrap">
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header">
      <h1 class="entry-title td-page-title">
        Rozgrywki ligowe <small>2025/2026</small>
      </h1>
    </div>
    <div class="td-page-content">
      <div class="td_module_2 td_module_wrap">
        <div class="td-module-thumb">
          <a href="/rozgrywki-ligowe/liga/73/">
            <img alt="Lotto Superliga mężczyzn" src="/x.png"/>
          </a>
        </div>
        <h3 class="entry-title td-module-title">
          <a href="/rozgrywki-ligowe/liga/73/">Lotto Superliga mężczyzn</a>
        </h3>
      </div>
      <div class="td_module_2 td_module_wrap">
        <div class="td-module-thumb">
          <a href="/rozgrywki-ligowe/liga/74/">
            <img alt="Ekstraklasa kobiet" src="/x.png"/>
          </a>
        </div>
        <h3 class="entry-title td-module-title">
          <a href="/rozgrywki-ligowe/liga/74/">Ekstraklasa kobiet</a>
        </h3>
      </div>
      <div class="td_module_2 td_module_wrap">
        <h3 class="entry-title td-module-title">
          <a href="/rozgrywki-ligowe/liga/75/">
            1. liga mężczyzn (grupa północna)
          </a>
        </h3>
      </div>
    </div>
  </div>
</div>
</body>
</html>
"""


def _league_html_with_sidebar(sidebar_widget_html: str) -> str:
    # Includes the real pzts.pl unclosed <div class="td-block-title-wrap"> quirk
    # inside Tabela plus playoff, regular, future, and live rows.
    return f"""
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<div class="td-main-content-wrap">
  <div class="pzts-leagues-navbar">
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>2025/2026</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=74">Ekstraklasa kobiet</a></li>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id=73">Lotto Superliga mężczyzn</a>
          </li>
        </ul>
      </div>
    </div>
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>Lotto Superliga mężczyzn</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=73">Tabela i terminarz</a></li>
          <li>
            <a href="/rozgrywki-ligowe/statystyki-indywidualne/?id=73">
              Statystyki indywidualne
            </a>
          </li>
        </ul>
      </div>
    </div>
  </div>
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header">
      <h1 class="entry-title td-page-title">
        <span>Lotto Superliga mężczyzn</span>
        <small>2025/2026</small>
      </h1>
    </div>
    <div class="td-page-content">
      <div class="td_block_wrap">
        <div class="td-block-title-wrap">
        <div class="td-block-title-wrap">
          <h4 class="td-block-title"><span>Tabela</span></h4>
        </div>
        <table>
          <tr>
            <th>Poz.</th><th>Drużyna</th><th>Mecze</th>
            <th>Z</th><th>P</th><th>Poj.</th><th>Pkt</th>
          </tr>
          <tr>
            <td><span class="label label--playoff">1.</span></td>
            <td>
              <div class="pzts-leagues-team">
                <div class="pzts-leagues-avatar">
                  <a href="/rozgrywki-ligowe/druzyna/843/">
                    <img src="https://ligi.pzts.pl/gfx/herby/843.png"/>
                  </a>
                </div>
                <div class="pzts-leagues-team__details">
                  <a href="/rozgrywki-ligowe/druzyna/843/">
                    <strong>Orlen Bogoria Grodzisk Mazowiecki</strong>
                  </a>
                </div>
              </div>
            </td>
            <td>22</td><td>20</td><td>2</td>
            <td>62:19 <!-- <span class="small grey">(3.263)</span> --></td>
            <td><strong>57</strong></td>
          </tr>
          <tr>
            <td><span class="label label--relegation">12.</span></td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=852">
                  <strong>TTcup.com Polonia Wąchock</strong>
                </a>
              </div>
            </td>
            <td>22</td><td>3</td><td>19</td>
            <td>21:60 <span class="small grey">(0.350)</span></td>
            <td><strong>10</strong></td>
          </tr>
        </table>
      </div>

      <div class="td_block_wrap">
        <div class="td-block-title-wrap">
          <h4 class="td-block-title"><span>Faza play-off - finał</span></h4>
        </div>
        <table class="pzts-leagues-table--matches">
          <tr>
            <th>Data</th><th>Numer</th><th>Gospodarz</th>
            <th>Gość</th><th>Wynik</th><th>Szczegóły</th>
          </tr>
          <tr>
            <td><span class="nowrap">2026-05-31</span><br/>g. 12:00</td>
            <td>673
              <div>
                <div style="background-color: #16a30b; border-radius: 50%;"></div>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/847/">
                  <strong>The PLUGiN ASTS Olimpia Grudziądz</strong>
                </a>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/843/">
                  <strong>Orlen Bogoria Grodzisk Mazowiecki</strong>
                </a>
              </div>
            </td>
            <td>
              <span class="pzts-leagues-result--medium"><strong>3:1</strong></span>
            </td>
            <td><a href="/rozgrywki-ligowe/mecz/7887/">Szczegóły</a></td>
          </tr>
        </table>
      </div>

      <div class="td_block_wrap">
        <div class="td-block-title-wrap">
          <h4 class="td-block-title"><span>Faza zasadnicza</span></h4>
        </div>
        <table class="pzts-leagues-table--matches">
          <tr>
            <th>Data</th><th>Numer<br/>Kolejka</th><th>Gospodarz</th>
            <th>Gość</th><th>Wynik</th><th>Szczegóły</th>
          </tr>
          <tr>
            <td><span class="nowrap">2025-10-22</span><br/>g. 17:00</td>
            <td>101<br/>1
              <div>
                <div style="background-color: #16a30b;"></div>
                <div class="tippy tippy--green"
                     data-tippy-content="Zmiana terminu."></div>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=852">
                  <strong>TTcup.com Polonia Wąchock</strong>
                </a>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=842">
                  <strong>KS Dekorglass Działdowo</strong>
                </a>
              </div>
            </td>
            <td>
              <span class="pzts-leagues-result--medium"><strong>1:3</strong></span>
            </td>
            <td><a href="/rozgrywki-ligowe/mecz/?id=7331">Szczegóły</a></td>
          </tr>
          <tr>
            <td><span class="nowrap">2026-03-14</span><br/>g. 16:00</td>
            <td>056<br/>14<div></div></td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=843">
                  <strong>Orlen Bogoria Grodzisk Mazowiecki</strong>
                </a>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=842">
                  <strong>KS Dekorglass Działdowo</strong>
                </a>
              </div>
            </td>
            <td><span class="pzts-leagues-result--medium">-:-</span></td>
            <td><a href="/rozgrywki-ligowe/mecz/?id=8193">Szczegóły</a></td>
          </tr>
          <tr>
            <td><span class="nowrap">2026-03-15</span><br/>g. 18:00</td>
            <td>057<br/>14<div></div></td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=847">
                  <strong>The PLUGiN ASTS Olimpia Grudziądz</strong>
                </a>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=852">
                  <strong>TTcup.com Polonia Wąchock</strong>
                </a>
              </div>
            </td>
            <td>
              <span class="pzts-leagues-result--medium"><strong>2:1</strong></span>
            </td>
            <td><a href="/rozgrywki-ligowe/mecz/?id=8194">Szczegóły</a></td>
          </tr>
        </table>
      </div>
      <aside class="td-main-sidebar">{sidebar_widget_html}</aside>
    </div>
  </div>
</div>
</body>
</html>
"""


_MATCH_RICH_HTML = """
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<div class="td-main-content-wrap">
  <div class="pzts-leagues-navbar">
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>2025/2026</h5>
        <ul>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id=73">Lotto Superliga mężczyzn</a>
          </li>
        </ul>
      </div>
    </div>
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>Lotto Superliga mężczyzn</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=73">Tabela i terminarz</a></li>
        </ul>
      </div>
    </div>
  </div>
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header">
      <h1 class="entry-title td-page-title">
        <span>
          The PLUGiN ASTS Olimpia Grudziądz - Orlen Bogoria Grodzisk Mazowiecki
        </span>
        <small>Lotto Superliga mężczyzn 2025/2026</small>
      </h1>
    </div>
    <div class="td-page-content">
      <div class="pzts-leagues-match__information">
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Termin:</div>
          <div class="pzts-leagues-match__information-value">2026-05-31 12:00</div>
        </div>
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Numer i kolejka:</div>
          <div class="pzts-leagues-match__information-value">673 (kolejka F1)</div>
        </div>
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Sędziowie:</div>
          <div class="pzts-leagues-match__information-value">
            <a href="/rozgrywki-ligowe/sedzia/1247/">
              <span class="uppercase">Bor</span> Grzegorz
            </a><br/>
            <a href="/rozgrywki-ligowe/sedzia/1258/">
              <span class="uppercase">Osiński</span> Zbigniew
            </a>
          </div>
        </div>
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Weryfikacja:</div>
          <div class="pzts-leagues-match__information-value">tak</div>
        </div>
      </div>
      <div class="pzts-leagues-match__information">
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Kartki:</div>
          <div class="pzts-leagues-match__information-value">
            ŻK - STAMATOUROS Georgios
          </div>
        </div>
      </div>
      <div class="pzts-leagues-match__information">
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">
            Informacje dodatkowe:
          </div>
          <div class="pzts-leagues-match__information-value">Zmiana godziny.</div>
        </div>
      </div>

      <table class="pzts-leagues-table--match">
        <tr class="match-header">
          <td class="text--right">
            <div class="team-details">
              <a href="/rozgrywki-ligowe/druzyna/847/">
                The PLUGiN ASTS Olimpia Grudziądz
              </a>
            </div>
          </td>
          <td class="text--center">
            <span class="pzts-leagues-result--large"><strong>3:2</strong></span>
          </td>
          <td class="text--left">
            <div class="team-details">
              <a href="/rozgrywki-ligowe/druzyna/843/">
                Orlen Bogoria Grodzisk Mazowiecki
              </a>
            </div>
          </td>
        </tr>
        <!-- R1: 5-set singles with 6-pt sudden death 5th set + (mecz 1, stół 1) -->
        <tr>
          <td class="text--right">
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7213">
                  <strong><span class="uppercase">Stamatouros</span> Georgios</strong>
                </a>
              </div>
              <div class="pzts-leagues-avatar">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7213">
                  <img src="https://ligi.pzts.pl/gfx/zawodnicy/7213.jpg"/>
                </a>
              </div>
            </div>
          </td>
          <td class="text--center">
            <span class="pzts-leagues-result--medium">3:2</span>
            <span class="pzts-leagues-result--small">
              11:4, 6:11, 12:10, 9:11, 6:5 <br/><small>(mecz 1, stół 1)</small>
            </span>
          </td>
          <td class="text--left">
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/7099/">
                  <strong><span class="uppercase">Gionis</span> Panagiotis</strong>
                </a>
              </div>
            </div>
          </td>
        </tr>
        <!-- R2: Silent 0:11 walkover -->
        <tr>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7551">
                  <strong><span class="uppercase">Kolasa</span> Szymon</strong>
                </a>
              </div>
            </div>
          </td>
          <td>
            <span class="pzts-leagues-result--medium">0:3</span>
            <span class="pzts-leagues-result--small">0:11, 0:11, 0:11</span>
          </td>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7097">
                  <strong><span class="uppercase">Badowski</span> Marek</strong>
                </a>
              </div>
            </div>
          </td>
        </tr>
        <!-- R3: Referee typo score (11:10) preserved without altering -->
        <tr>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7172">
                  <strong>
                    <span class="uppercase">Coelho Da Silva</span> Andre
                  </strong>
                </a>
              </div>
            </div>
          </td>
          <td>
            <span class="pzts-leagues-result--medium">3:0</span>
            <span class="pzts-leagues-result--small">11:7, 11:10, 11:8</span>
          </td>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7130">
                  <strong><span class="uppercase">Wang</span> Zeng Yi</strong>
                </a>
              </div>
            </div>
          </td>
        </tr>
        <!-- R4: Bo3 singles -->
        <tr>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7213">
                  <strong><span class="uppercase">Stamatouros</span> Georgios</strong>
                </a>
              </div>
            </div>
          </td>
          <td>
            <span class="pzts-leagues-result--medium">2:0</span>
            <span class="pzts-leagues-result--small">11:6, 11:9</span>
          </td>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7097">
                  <strong><span class="uppercase">Badowski</span> Marek</strong>
                </a>
              </div>
            </div>
          </td>
        </tr>
        <!-- R5: 2v2 doubles -->
        <tr>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=5688">
                  <strong><span class="uppercase">Konishi</span> Kaii</strong>
                </a>
              </div>
              <div class="pzts-leagues-avatar">
                <a href="/rozgrywki-ligowe/zawodnik/?id=5688">
                  <img src="x.jpg"/>
                </a>
              </div>
            </div>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=5685">
                  <strong><span class="uppercase">Dyjas</span> Jakub</strong>
                </a>
              </div>
            </div>
          </td>
          <td>
            <span class="pzts-leagues-result--medium">1:3</span>
            <span class="pzts-leagues-result--small">
              11:13, 11:8, 4:11, 7:11
            </span>
          </td>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=5680">
                  <strong><span class="uppercase">Redzimski</span> Miłosz</strong>
                </a>
              </div>
            </div>
            <!-- AWAY_PARTNER_START -->
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=5678">
                  <strong><span class="uppercase">Jin</span> Takuya</strong>
                </a>
              </div>
            </div>
            <!-- AWAY_PARTNER_END -->
          </td>
        </tr>
      </table>
    </div>
  </div>
</div>
</body>
</html>
"""

_MATCH_FUTURE_HTML = """
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<div class="td-main-content-wrap">
  <div class="pzts-leagues-navbar">
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>2026/2027</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=80">Ekstraklasa kobiet</a></li>
        </ul>
      </div>
    </div>
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>Ekstraklasa kobiet</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=80">Tabela i terminarz</a></li>
        </ul>
      </div>
    </div>
  </div>
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header">
      <h1 class="entry-title td-page-title">
        <span>
          KS Bronowianka Kraków - PGE Fibrain AZS Politechnika Rzeszów
        </span>
        <small>Ekstraklasa kobiet 2026/2027</small>
      </h1>
    </div>
    <div class="td-page-content">
      <div class="pzts-leagues-match__information">
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Termin:</div>
          <div class="pzts-leagues-match__information-value">2027-03-14 16:00</div>
        </div>
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Numer i kolejka:</div>
          <div class="pzts-leagues-match__information-value">056 (kolejka 14)</div>
        </div>
        <div class="pzts-leagues-match__information-item">
          <div class="pzts-leagues-match__information-label">Weryfikacja:</div>
          <div class="pzts-leagues-match__information-value"></div>
        </div>
      </div>
      <table class="pzts-leagues-table--match">
        <tr class="match-header">
          <td>
            <div class="team-details">
              <a href="/rozgrywki-ligowe/druzyna/914/">KS Bronowianka Kraków</a>
            </div>
          </td>
          <td><span class="pzts-leagues-result--large">-:-</span></td>
          <td>
            <div class="team-details">
              <a href="/rozgrywki-ligowe/druzyna/913/">
                PGE Fibrain AZS Politechnika Rzeszów
              </a>
            </div>
          </td>
        </tr>
        <tr><td></td><td>-:-</td><td></td></tr>
      </table>
    </div>
  </div>
</div>
</body>
</html>
"""

_TEAM_843_HTML = """
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<div class="td-main-content-wrap">
  <div class="pzts-leagues-navbar">
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>2025/2026</h5>
        <ul>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id=73">Lotto Superliga mężczyzn</a>
          </li>
        </ul>
      </div>
    </div>
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>Lotto Superliga mężczyzn</h5>
        <ul>
          <li><a href="/rozgrywki-ligowe/liga/?id=73">Tabela i terminarz</a></li>
        </ul>
      </div>
    </div>
  </div>
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header pzts-leagues-header">
      <div class="pzts-leagues-team">
        <div class="pzts-leagues-avatar">
          <img src="https://ligi.pzts.pl/gfx/herby/843.png"/>
        </div>
        <div>
          <h1 class="entry-title td-page-title">
            <span>Orlen Bogoria Grodzisk Mazowiecki</span>
            <small>2025/2026</small>
          </h1>
        </div>
      </div>
    </div>
    <div class="td-page-content">
      <div class="pzts-leagues-team__information">
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">Adres hali:</div>
          <div class="pzts-leagues-team__information-value">
            ul. Sportowa 29, 05-825 Grodzisk Mazowiecki
          </div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">
            Adres hali rezerwowej:
          </div>
          <div class="pzts-leagues-team__information-value">
            ul. Sportowa 29 (d. hala)
          </div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">
            Strona internetowa:
          </div>
          <div class="pzts-leagues-team__information-value">
            https://bogoriagrodzisk.pl/
          </div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">
            Osoba odpowiedzialna:
          </div>
          <div class="pzts-leagues-team__information-value">Jan Kowalski</div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">Numer telefonu:</div>
          <div class="pzts-leagues-team__information-value">600123456</div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">Adres e-mail:</div>
          <div class="pzts-leagues-team__information-value">
            jan.kowalski@example.com
          </div>
        </div>
      </div>
      <div class="pzts-leagues-team__information">
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">Podłoże:</div>
          <div class="pzts-leagues-team__information-value">
            wykładzina do tenisa stołowego
          </div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">Stoły:</div>
          <div class="pzts-leagues-team__information-value">
            Tibhar Smash 28/R
          </div>
        </div>
        <div class="pzts-leagues-team__information-item">
          <div class="pzts-leagues-team__information-label">Piłki:</div>
          <div class="pzts-leagues-team__information-value">
            Tibhar 40+ SYNTT NG
          </div>
        </div>
      </div>

      <h4 class="td-block-title"><span>Skład</span></h4>
      <table>
        <tr>
          <th>Nazwisko i imię</th><th>Nr licencji</th><th>Pojedynki</th>
          <th>Zwycięstwa</th><th>Porażki</th><th>Skuteczność</th>
        </tr>
        <tr>
          <td>
            <div class="pzts-leagues-player">
              <div class="pzts-leagues-avatar">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7099">
                  <img src="https://ligi.pzts.pl/gfx/zawodnicy/7099.jpg"/>
                </a>
              </div>
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7099">
                  <strong><span class="uppercase">Gionis</span> Panagiotis</strong>
                </a> <span class="small">(46 l.)</span>
                <br/>Grecja
              </div>
            </div>
          </td>
          <td>493</td><td>28</td><td><strong>20</strong></td>
          <td><strong>8</strong></td><td>71%</td>
        </tr>
        <tr>
          <td>
            <div class="pzts-leagues-player">
              <div class="player-details">
                <a href="/rozgrywki-ligowe/zawodnik/?id=7097">
                  <strong><span class="uppercase">Badowski</span> Marek</strong>
                </a> <span class="small">(29 l.)</span>
                <br/>Polska
              </div>
            </div>
          </td>
          <td>489</td><td>25</td><td><strong>20</strong></td>
          <td><strong>5</strong></td><td>80%</td>
        </tr>
      </table>

      <h4 class="td-block-title"><span>Terminarz</span></h4>
      <table>
        <tr>
          <th>Data</th><th>Numer<br/>Kolejka</th><th>Gospodarz</th>
          <th>Gość</th><th>Wynik</th><th>Szczegóły</th>
        </tr>
        <tr>
          <td>2025-09-05<br/>g. 18:00</td><td>102<br/>1</td>
          <td><a href="/rozgrywki-ligowe/druzyna/?id=843">Orlen Bogoria</a></td>
          <td><a href="/rozgrywki-ligowe/druzyna/?id=851">Polonia</a></td>
          <td>3:1</td><td><a href="/rozgrywki-ligowe/mecz/?id=7332">Szczegóły</a></td>
        </tr>
      </table>
    </div>
  </div>
</div>
</body>
</html>
"""


def _player_html(
    *,
    player_id: int,
    h1_name_html: str,
    team_id: int,
    team_name: str,
    birthdate_text: str,
    nationality: str,
    league_id: int = 73,
    league_name: str = "Lotto Superliga mężczyzn",
    season: str = "2025/2026",
) -> str:
    return f"""
<!DOCTYPE html>
<html lang="pl-PL">
<body>
<div class="td-main-content-wrap">
  <div class="pzts-leagues-navbar">
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>{season}</h5>
        <ul>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id={league_id}">{league_name}</a>
          </li>
        </ul>
      </div>
    </div>
    <div class="td-pb-row">
      <div class="td-pb-span12">
        <h5>{league_name}</h5>
        <ul>
          <li>
            <a href="/rozgrywki-ligowe/liga/?id={league_id}">Tabela i terminarz</a>
          </li>
        </ul>
      </div>
    </div>
  </div>
  <div class="td-pb-span12 td-main-content" role="main">
    <div class="td-page-header pzts-leagues-header">
      <div class="pzts-leagues-player">
        <div class="pzts-leagues-avatar">
          <img src="http://ligi.pzts.pl/gfx/zawodnicy/{player_id}.jpg"/>
        </div>
      </div>
      <div>
        <h1 class="entry-title td-page-title">
          {h1_name_html}
          <small>
            <a href="/rozgrywki-ligowe/druzyna/{team_id}/">{team_name}</a>
          </small>
        </h1>
        <div class="pzts-leagues-header__birthdate">{birthdate_text}</div>
        <div class="pzts-leagues-header__nationality">{nationality}</div>
      </div>
    </div>
  </div>
</div>
</body>
</html>
"""


# --- URL ID extractor tests -------------------------------------------------


@pytest.mark.parametrize(
    ("href", "kind", "expected"),
    [
        ("/rozgrywki-ligowe/mecz/?id=7331", "mecz", 7331),
        ("/rozgrywki-ligowe/mecz/7887/", "mecz", 7887),
        ("/rozgrywki-ligowe/mecz/7887", "mecz", 7887),
        ("https://www.pzts.pl/rozgrywki-ligowe/druzyna/?id=843", "druzyna", 843),
        ("https://pzts.pl/rozgrywki-ligowe/druzyna/843/", "druzyna", 843),
        ("//www.pzts.pl/rozgrywki-ligowe/sezon/10/", "sezon", 10),
        ("/rozgrywki-ligowe/zawodnik/?id=7082", "zawodnik", 7082),
        ("/rozgrywki-ligowe/sedzia/1269/", "sedzia", 1269),
        # Rejected inputs
        ("/rozgrywki-ligowe/mecz/?id=0", "mecz", None),
        ("/rozgrywki-ligowe/mecz/?id=-5", "mecz", None),
        ("/rozgrywki-ligowe/mecz/?id=7331&id=7332", "mecz", None),
        ("/rozgrywki-ligowe/mecz/?id=7331&id=", "mecz", None),
        ("/rozgrywki-ligowe/mecz/7887/extra/", "mecz", None),
        ("/rozgrywki-ligowe/liga/?id=73", "mecz", None),
        ("/?blackhole&id=1", "mecz", None),
        ("/wp-admin/rozgrywki-ligowe/mecz/?id=1", "mecz", None),
        ("https://evil.example/rozgrywki-ligowe/mecz/?id=7331", "mecz", None),
        ("https://user@www.pzts.pl/rozgrywki-ligowe/mecz/?id=7331", "mecz", None),
        ("https://www.pzts.pl:8443/rozgrywki-ligowe/mecz/?id=7331", "mecz", None),
        ("http://[bad", "mecz", None),
        ("http://www.pzts.pl:notaport/rozgrywki-ligowe/mecz/?id=1", "mecz", None),
        ("javascript:void(0)", "mecz", None),
        ("#section", "mecz", None),
        ("", "mecz", None),
        (None, "mecz", None),
    ],
)
def test_extract_pzts_id(href: Any, kind: str, expected: int | None) -> None:
    assert _extract_pzts_id(href, kind) == expected


# --- Index & Season parsers -------------------------------------------------


def test_parse_index_page_extracts_active_leagues_and_past_seasons() -> None:
    parsed = parse_index_page(_INDEX_HTML)
    assert parsed["current_season"] == "2026-2027"
    assert parsed["current_season_start_year"] == 2026
    assert parsed["current_leagues"] == [
        {
            "league_id": 80,
            "league_name": "Ekstraklasa kobiet",
            "division": "women_ekstraklasa",
        },
        {
            "league_id": 79,
            "league_name": "Lotto Superliga mężczyzn",
            "division": "men_superliga",
        },
        {
            "league_id": 81,
            "league_name": "1. liga mężczyzn (gr. płn.)",
            "division": None,
        },
    ]
    assert parsed["seasons"] == [
        {"season_id": 17, "season": "2025-2026", "season_start_year": 2025},
        {"season_id": 16, "season": "2024-2025", "season_start_year": 2024},
        {"season_id": 13, "season": "2021-2022", "season_start_year": 2021},
        {"season_id": 10, "season": "2018-2019", "season_start_year": 2018},
    ]

    # Malformed URL in page nav and multi-season prose anchor must be ignored
    noisy_index = _INDEX_HTML.replace(
        '<a href="/?blackhole">Trap</a>',
        (
            '<a href="http://[bad">Broken</a>'
            '<a href="/rozgrywki-ligowe/sezon/17/">'
            "Porównanie 2024/2025 i 2025/2026</a>"
        ),
    )
    assert parse_index_page(noisy_index) == parsed

    # Conflicting exact season labels for the same season_id must raise
    conflict_index = _INDEX_HTML.replace(
        '<a href="/rozgrywki-ligowe/sezon/17/">2025/2026</a>',
        '<a href="/rozgrywki-ligowe/sezon/17/">2024/2025</a>',
        1,
    )
    with pytest.raises(ApiPayloadError, match="Conflicting season labels"):
        parse_index_page(conflict_index)


def test_parse_season_page_deduplicates_thumbnail_and_title_links() -> None:
    parsed = parse_season_page(_SEASON_17_HTML, expected_season_id=17)
    assert parsed == {
        "season_id": 17,
        "season": "2025-2026",
        "season_start_year": 2025,
        "leagues": [
            {
                "league_id": 73,
                "league_name": "Lotto Superliga mężczyzn",
                "division": "men_superliga",
            },
            {
                "league_id": 74,
                "league_name": "Ekstraklasa kobiet",
                "division": "women_ekstraklasa",
            },
            {
                "league_id": 75,
                "league_name": "1. liga mężczyzn (grupa północna)",
                "division": None,
            },
        ],
    }


# --- League parser & sidebar-churn invariance -------------------------------


def test_parse_league_page_handles_unclosed_div_playoffs_regular_and_future() -> None:
    parsed = parse_league_page(
        _league_html_with_sidebar("<p>News A</p>"),
        expected_league_id=73,
    )
    assert parsed["league_id"] == 73
    assert parsed["league_name"] == "Lotto Superliga mężczyzn"
    assert parsed["division"] == "men_superliga"
    assert parsed["season"] == "2025-2026"
    assert parsed["season_start_year"] == 2025

    assert parsed["standings"] == [
        {
            "rank": 1,
            "zone_label": "playoff",
            "team_id": 843,
            "team_name": "Orlen Bogoria Grodzisk Mazowiecki",
            "matches_played": 22,
            "wins": 20,
            "losses": 2,
            "rubbers_for": 62,
            "rubbers_against": 19,
            "points": 57,
        },
        {
            "rank": 12,
            "zone_label": "relegation",
            "team_id": 852,
            "team_name": "TTcup.com Polonia Wąchock",
            "matches_played": 22,
            "wins": 3,
            "losses": 19,
            "rubbers_for": 21,
            "rubbers_against": 60,
            "points": 10,
        },
    ]

    matches = parsed["matches"]
    assert len(matches) == 4

    final = matches[0]
    assert final["match_id"] == 7887
    assert final["section_title"] == "Faza play-off - finał"
    assert final["match_date"] == "2026-05-31"
    assert final["match_time"] == "12:00"
    assert final["tie_number"] == "673"
    assert final["round_number"] is None
    assert final["is_verified_badge"] is True
    assert final["schedule_note"] is None
    assert final["home_team_id"] == 847
    assert final["away_team_id"] == 843
    assert final["home_score"] == 3
    assert final["away_score"] == 1
    assert final["is_completed"] is True

    reg = matches[1]
    assert reg["match_id"] == 7331
    assert reg["section_title"] == "Faza zasadnicza"
    assert reg["tie_number"] == "101"
    assert reg["round_number"] == "1"
    assert reg["is_verified_badge"] is True
    assert reg["schedule_note"] == "Zmiana terminu."
    assert reg["home_score"] == 1
    assert reg["away_score"] == 3
    assert reg["is_completed"] is True

    future = matches[2]
    assert future["match_id"] == 8193
    assert future["tie_number"] == "056"
    assert future["round_number"] == "14"
    assert future["score_raw"] == "-:-"
    assert future["home_score"] is None
    assert future["away_score"] is None
    assert future["is_completed"] is False

    live = matches[3]
    assert live["match_id"] == 8194
    assert live["home_score"] == 2
    assert live["away_score"] == 1
    assert live["is_completed"] is False


def test_canonical_json_bytes_hash_is_invariant_to_sidebar_churn() -> None:
    page_a = parse_league_page(
        _league_html_with_sidebar(
            '<table class="pzts-leagues-table--matches"><tr><td>Other</td></tr></table>'
        ),
        expected_league_id=73,
    )
    page_b = parse_league_page(
        _league_html_with_sidebar("<div>Ostatnie wyniki (7 dni): 2026-12-22</div>"),
        expected_league_id=73,
    )
    bytes_a = canonical_json_bytes(page_a)
    bytes_b = canonical_json_bytes(page_b)
    assert bytes_a == bytes_b
    assert hashlib.sha256(bytes_a).hexdigest() == hashlib.sha256(bytes_b).hexdigest()
    # Verify sorted keys and preserved UTF-8 Polish diacritics.
    decoded = bytes_a.decode("utf-8")
    assert "mężczyzn" in decoded
    assert json.loads(decoded) == page_a


# --- Match protocol parser --------------------------------------------------


def test_parse_match_page_rich_rubbers_cards_referees_and_slot_metadata() -> None:
    parsed = parse_match_page(_MATCH_RICH_HTML, expected_match_id=7887)
    assert parsed["match_id"] == 7887
    assert parsed["league_id"] == 73
    assert parsed["league_name"] == "Lotto Superliga mężczyzn"
    assert parsed["division"] == "men_superliga"
    assert parsed["season"] == "2025-2026"
    assert parsed["season_start_year"] == 2025
    assert parsed["home_team_id"] == 847
    assert parsed["away_team_id"] == 843
    assert parsed["home_score"] == 3
    assert parsed["away_score"] == 2
    assert parsed["match_date"] == "2026-05-31"
    assert parsed["match_time"] == "12:00"
    assert parsed["tie_number"] == "673"
    assert parsed["round_label"] == "F1"
    assert parsed["is_verified"] is True
    assert parsed["cards_raw"] == "ŻK - STAMATOUROS Georgios"
    assert parsed["notes"] == "Zmiana godziny."
    assert parsed["referees"] == [
        {
            "referee_id": 1247,
            "surname": "Bor",
            "given_name": "Grzegorz",
            "full_name": "Bor Grzegorz",
        },
        {
            "referee_id": 1258,
            "surname": "Osiński",
            "given_name": "Zbigniew",
            "full_name": "Osiński Zbigniew",
        },
    ]

    rubbers = parsed["rubbers"]
    assert len(rubbers) == 5

    # R1: 6-pt 5th set + stripped (mecz 1, stół 1)
    r1 = rubbers[0]
    assert r1["rubber_number"] == 1
    assert r1["match_type"] == "singles"
    assert r1["home_players"] == [
        {
            "player_id": 7213,
            "surname": "Stamatouros",
            "given_name": "Georgios",
            "full_name": "Stamatouros Georgios",
        }
    ]
    assert r1["away_players"][0]["player_id"] == 7099
    assert r1["home_games_won"] == 3
    assert r1["away_games_won"] == 2
    assert r1["games_raw"] == "11:4, 6:11, 12:10, 9:11, 6:5"
    assert r1["games"][4] == {"game_number": 5, "home_points": 6, "away_points": 5}
    assert r1["has_malformed_game_score"] is False
    assert r1["match_order_number"] == 1
    assert r1["table_number"] == 1
    assert r1["slot_meta_raw"] == "(mecz 1, stół 1)"

    # R2: Silent 0:11 walkover preserved verbatim
    r2 = rubbers[1]
    assert r2["match_type"] == "singles"
    assert r2["games"] == [
        {"game_number": 1, "home_points": 0, "away_points": 11},
        {"game_number": 2, "home_points": 0, "away_points": 11},
        {"game_number": 3, "home_points": 0, "away_points": 11},
    ]

    # R3: Multi-word surname + multi-word given name + referee typo 11:10
    r3 = rubbers[2]
    assert r3["home_players"][0]["surname"] == "Coelho Da Silva"
    assert r3["home_players"][0]["given_name"] == "Andre"
    assert r3["away_players"][0]["surname"] == "Wang"
    assert r3["away_players"][0]["given_name"] == "Zeng Yi"
    assert r3["games"][1] == {"game_number": 2, "home_points": 11, "away_points": 10}

    # R4: Bo3 singles
    r4 = rubbers[3]
    assert r4["match_type"] == "singles"
    assert r4["home_games_won"] == 2
    assert r4["away_games_won"] == 0
    assert len(r4["games"]) == 2

    # R5: 2v2 doubles
    r5 = rubbers[4]
    assert r5["match_type"] == "doubles"
    assert [p["player_id"] for p in r5["home_players"]] == [5688, 5685]
    assert [p["player_id"] for p in r5["away_players"]] == [5680, 5678]


def test_parse_match_page_future_tie_and_malformed_game_score_flags() -> None:
    future = parse_match_page(_MATCH_FUTURE_HTML, expected_match_id=8193)
    assert future["league_id"] == 80
    assert future["division"] == "women_ekstraklasa"
    assert future["tie_score_raw"] == "-:-"
    assert future["home_score"] is None
    assert future["away_score"] is None
    assert future["is_verified"] is None
    assert future["rubbers"] == []

    # Malformed token sets flag without coercing junk to 0 or shifting game_number.
    bad_game_html = _MATCH_RICH_HTML.replace(
        "11:6, 11:9",
        "11:6, bad, 11:9",
    )
    parsed = parse_match_page(bad_game_html, expected_match_id=7887)
    r4 = parsed["rubbers"][3]
    assert r4["has_malformed_game_score"] is True
    assert r4["games"] == [
        {"game_number": 1, "home_points": 11, "away_points": 6},
        {"game_number": 3, "home_points": 11, "away_points": 9},
    ]

    # Asymmetric 2v1 rubber must fail closed with match_type=None (never "singles").
    start_marker = "<!-- AWAY_PARTNER_START -->"
    end_marker = "<!-- AWAY_PARTNER_END -->"
    asym_html = (
        _MATCH_RICH_HTML.split(start_marker, 1)[0]
        + _MATCH_RICH_HTML.split(end_marker, 1)[1]
    )
    parsed_asym = parse_match_page(asym_html, expected_match_id=7887)
    assert parsed_asym["rubbers"][4]["match_type"] is None

    # Doubles without .pzts-leagues-player wrappers must still keep both partners
    no_wrapper_doubles = _MATCH_RICH_HTML.replace(
        'class="pzts-leagues-player"', 'class="plain-box"'
    )
    parsed_no_wrap = parse_match_page(no_wrapper_doubles, expected_match_id=7887)
    r5 = parsed_no_wrap["rubbers"][4]
    assert r5["match_type"] == "doubles"
    assert [p["player_id"] for p in r5["home_players"]] == [5688, 5685]
    assert [p["player_id"] for p in r5["away_players"]] == [5680, 5678]

    # Weryfikacja: nie, spaced placeholder rubber, and invalid date/time
    edge_match = (
        _MATCH_FUTURE_HTML.replace(
            '<div class="pzts-leagues-match__information-value"></div>',
            '<div class="pzts-leagues-match__information-value">nie</div>',
        )
        .replace("2027-03-14 16:00", "2026-02-30 25:99")
        .replace(
            "<tr><td></td><td>-:-</td><td></td></tr>",
            "<tr><td></td><td>\u2013 : \u2013</td><td></td></tr>",
        )
    )
    parsed_edge = parse_match_page(edge_match, expected_match_id=8193)
    assert parsed_edge["is_verified"] is False
    assert parsed_edge["match_date"] is None
    assert parsed_edge["match_time"] is None
    assert parsed_edge["rubbers"] == []


# --- Team parser & PII exclusion --------------------------------------------


def test_parse_team_page_extracts_equipment_roster_and_drops_pii() -> None:
    parsed = parse_team_page(_TEAM_843_HTML, expected_team_id=843)
    assert parsed["team_id"] == 843
    assert parsed["team_name"] == "Orlen Bogoria Grodzisk Mazowiecki"
    assert parsed["league_id"] == 73
    assert parsed["division"] == "men_superliga"
    assert parsed["season"] == "2025-2026"
    assert parsed["venue_address"] == "ul. Sportowa 29, 05-825 Grodzisk Mazowiecki"
    assert parsed["reserve_venue_address"] == "ul. Sportowa 29 (d. hala)"
    assert parsed["website_url"] == "https://bogoriagrodzisk.pl/"
    assert parsed["flooring"] == "wykładzina do tenisa stołowego"
    assert parsed["table_model"] == "Tibhar Smash 28/R"
    assert parsed["ball_model"] == "Tibhar 40+ SYNTT NG"

    # Personal contact PII must never appear anywhere in serialized output.
    serialized = canonical_json_bytes(parsed).decode("utf-8")
    for forbidden in ("Jan Kowalski", "600123456", "jan.kowalski@example.com"):
        assert forbidden not in serialized

    # Roster parses Skład only (ignoring Terminarz table).
    assert parsed["roster"] == [
        {
            "player_id": 7099,
            "surname": "Gionis",
            "given_name": "Panagiotis",
            "full_name": "Gionis Panagiotis",
            "age_displayed": 46,
            "country_name_pl": "Grecja",
            "license_number": "493",
            "matches_played": 28,
            "wins": 20,
            "losses": 8,
            "win_rate_pct": 71,
        },
        {
            "player_id": 7097,
            "surname": "Badowski",
            "given_name": "Marek",
            "full_name": "Badowski Marek",
            "age_displayed": 29,
            "country_name_pl": "Polska",
            "license_number": "489",
            "matches_played": 25,
            "wins": 20,
            "losses": 5,
            "win_rate_pct": 80,
        },
    ]


# --- Player parser ----------------------------------------------------------


@pytest.mark.parametrize(
    ("pid", "h1_html", "expected_surname", "expected_given", "expected_full"),
    [
        (
            7172,
            '<span class="uppercase">Coelho Da Silva</span> <span>Andre</span>',
            "Coelho Da Silva",
            "Andre",
            "Coelho Da Silva Andre",
        ),
        (
            7130,
            '<span class="uppercase">Wang</span> <span>Zeng Yi</span>',
            "Wang",
            "Zeng Yi",
            "Wang Zeng Yi",
        ),
        (
            7068,
            '<span class="uppercase">Grzybowska-Franc</span> <span>Katarzyna</span>',
            "Grzybowska-Franc",
            "Katarzyna",
            "Grzybowska-Franc Katarzyna",
        ),
        (
            7999,
            '<span class="uppercase">Kim</span> <span>Kim</span>',
            "Kim",
            "Kim",
            "Kim Kim",
        ),
    ],
)
def test_parse_player_page_handles_multiword_hyphenated_and_repeated_names(
    pid: int,
    h1_html: str,
    expected_surname: str,
    expected_given: str,
    expected_full: str,
) -> None:
    html = _player_html(
        player_id=pid,
        h1_name_html=h1_html,
        team_id=849,
        team_name="TTS Polonia Bytom",
        birthdate_text="ur. 1989 (37 l.)",
        nationality="Portugalia",
    )
    parsed = parse_player_page(html, expected_player_id=pid)
    assert parsed["player_id"] == pid
    assert parsed["surname"] == expected_surname
    assert parsed["given_name"] == expected_given
    assert parsed["full_name"] == expected_full
    assert parsed["team_id"] == 849
    assert parsed["team_name"] == "TTS Polonia Bytom"
    assert parsed["league_id"] == 73
    assert parsed["division"] == "men_superliga"
    assert parsed["season"] == "2025-2026"
    assert parsed["birth_year"] == 1989
    assert parsed["age_displayed"] == 37
    assert parsed["country_name_pl"] == "Portugalia"
    # Avatar URL must never be stored.
    assert "ligi.pzts.pl" not in canonical_json_bytes(parsed).decode("utf-8")


def test_parse_player_page_ignores_out_of_range_birth_year() -> None:
    html = _player_html(
        player_id=7082,
        h1_name_html='<span class="uppercase">Dyjas</span> <span>Jakub</span>',
        team_id=842,
        team_name="KS Dekorglass Działdowo",
        birthdate_text="ur. 1899 (127 l.)",
        nationality="Polska",
    )
    parsed = parse_player_page(html, expected_player_id=7082)
    assert parsed["birth_year"] is None
    assert parsed["birth_year_raw"] == "ur. 1899 (127 l.)"


def test_parsers_reject_cross_page_html_and_nested_table_pollution() -> None:
    # Cross-page inputs must never silently succeed as team or player pages.
    for wrong_html in (
        _INDEX_HTML,
        _SEASON_17_HTML,
        _league_html_with_sidebar(""),
        _MATCH_RICH_HTML,
    ):
        with pytest.raises(ApiPayloadError):
            parse_team_page(wrong_html, expected_team_id=843)
        with pytest.raises(ApiPayloadError):
            parse_player_page(wrong_html, expected_player_id=7082)

    with pytest.raises(ApiPayloadError, match="pzts-leagues-player"):
        parse_player_page(_TEAM_843_HTML, expected_player_id=7082)

    # Placeholder h1="-" on team and player shells must be rejected.
    placeholder_team = (
        '<div class="td-main-content"><div class="pzts-leagues-header">'
        '<div class="pzts-leagues-team">'
        '<h1 class="entry-title"><span>-</span><small>2025/2026</small></h1>'
        "</div></div></div>"
    )
    with pytest.raises(ApiPayloadError, match="placeholder"):
        parse_team_page(placeholder_team, expected_team_id=843)

    placeholder_player = (
        '<div class="td-main-content"><div class="pzts-leagues-header">'
        '<div class="pzts-leagues-player">'
        '<h1 class="entry-title">-</h1>'
        "</div></div></div>"
    )
    with pytest.raises(ApiPayloadError, match="placeholder"):
        parse_player_page(placeholder_player, expected_player_id=7082)

    # Nested <table> inside a match cell must not create phantom rows or errors.
    nested_tbl_league = _league_html_with_sidebar("").replace(
        "<strong>Orlen Bogoria Grodzisk Mazowiecki</strong>",
        "<table><tr><td>nested</td></tr></table>"
        "<strong>Orlen Bogoria Grodzisk Mazowiecki</strong>",
        1,
    )
    parsed = parse_league_page(nested_tbl_league, expected_league_id=73)
    assert len(parsed["standings"]) == 2
    assert len(parsed["matches"]) == 4

    # Score badge in league table cell must not corrupt home_score/away_score,
    # and verified 2:1 counts as completed while unverified 0:0 stays incomplete.
    badge_league = (
        _league_html_with_sidebar("")
        .replace(
            '<span class="pzts-leagues-result--medium"><strong>2:1</strong></span>',
            '<span class="pzts-leagues-result--medium"><strong>0:0</strong></span>'
            '<span class="badge">LIVE</span>',
        )
        .replace(
            '<span class="pzts-leagues-result--medium"><strong>3:1</strong></span>',
            '<span class="pzts-leagues-result--medium"><strong>2:1</strong></span>'
            '<span class="badge">VERIFIED</span>',
        )
    )
    parsed_badge = parse_league_page(badge_league, expected_league_id=73)
    assert parsed_badge["matches"][0]["home_score"] == 2
    assert parsed_badge["matches"][0]["away_score"] == 1
    assert parsed_badge["matches"][0]["is_completed"] is True  # verified badge
    assert parsed_badge["matches"][3]["home_score"] == 0
    assert parsed_badge["matches"][3]["away_score"] == 0
    assert parsed_badge["matches"][3]["is_completed"] is False  # unverified 0:0


def test_parsers_enforce_duplicate_and_mismatch_guards() -> None:
    # Duplicate match_id on league page (same section)
    dup_match_league = _league_html_with_sidebar("").replace(
        "/rozgrywki-ligowe/mecz/?id=8194",
        "/rozgrywki-ligowe/mecz/?id=8193",
    )
    with pytest.raises(ApiPayloadError, match="Duplicate match_id=8193"):
        parse_league_page(dup_match_league, expected_league_id=73)

    # Identical cross-section copy (like PZTS 2023/24 Faza o utrzymanie repeated
    # inside Faza zasadnicza) deduplicates cleanly and keeps the first section.
    repeated_tie_row = """
          <tr>
            <td><span class="nowrap">2026-05-31</span><br/>g. 12:00</td>
            <td>673
              <div>
                <div style="background-color: #16a30b; border-radius: 50%;"></div>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=847">
                  <strong>The PLUGiN ASTS Olimpia Grudziądz</strong>
                </a>
              </div>
            </td>
            <td>
              <div class="pzts-leagues-team__details">
                <a href="/rozgrywki-ligowe/druzyna/?id=843">
                  <strong>Orlen Bogoria Grodzisk Mazowiecki</strong>
                </a>
              </div>
            </td>
            <td>
              <span class="pzts-leagues-result--medium"><strong>3:1</strong></span>
            </td>
            <td><a href="/rozgrywki-ligowe/mecz/?id=7887">Szczegóły</a></td>
          </tr>
    """
    anchor_row = (
        '<td><a href="/rozgrywki-ligowe/mecz/?id=7331">Szczegóły</a></td>\n'
        "          </tr>"
    )
    cross_section_dup_html = _league_html_with_sidebar("").replace(
        anchor_row,
        anchor_row + repeated_tie_row,
    )
    parsed_dedup = parse_league_page(cross_section_dup_html, expected_league_id=73)
    matches_7887 = [m for m in parsed_dedup["matches"] if m["match_id"] == 7887]
    assert len(matches_7887) == 1
    assert matches_7887[0]["section_title"] == "Faza play-off - finał"

    # Conflicting cross-section duplicate (different score) still raises.
    conflicting_cross_section_html = cross_section_dup_html.replace(
        repeated_tie_row,
        repeated_tie_row.replace("<strong>3:1</strong>", "<strong>3:2</strong>"),
    )
    with pytest.raises(ApiPayloadError, match="Duplicate match_id=7887"):
        parse_league_page(conflicting_cross_section_html, expected_league_id=73)

    # Missing /mecz/ link in league matches table
    missing_link_league = _league_html_with_sidebar("").replace(
        '<a href="/rozgrywki-ligowe/mecz/?id=8194">Szczegóły</a>',
        "<span>Brak</span>",
    )
    with pytest.raises(ApiPayloadError, match="missing valid /mecz/ link"):
        parse_league_page(missing_link_league, expected_league_id=73)

    # Missing navbar identity marker on league page
    no_nav_league = _league_html_with_sidebar("").replace(
        "pzts-leagues-navbar", "other-nav"
    )
    with pytest.raises(ApiPayloadError, match="navbar identity marker"):
        parse_league_page(no_nav_league, expected_league_id=73)

    # Season mismatch between h1 and navbar
    bad_season_league = _league_html_with_sidebar("").replace(
        "<h5>2025/2026</h5>", "<h5>2024/2025</h5>"
    )
    with pytest.raises(ApiPayloadError, match="season mismatch"):
        parse_league_page(bad_season_league, expected_league_id=73)

    bad_season_match = _MATCH_RICH_HTML.replace(
        "<h5>2025/2026</h5>", "<h5>2024/2025</h5>"
    )
    with pytest.raises(ApiPayloadError, match="season mismatch"):
        parse_match_page(bad_season_match, expected_match_id=7887)

    # Duplicate player_id in Skład roster
    dup_roster_team = _TEAM_843_HTML.replace("?id=7097", "?id=7099")
    with pytest.raises(ApiPayloadError, match="Duplicate player_id=7099"):
        parse_team_page(dup_roster_team, expected_team_id=843)

    # Navbar wrapped in .td-container still resolves active_league_id
    wrapped_nav = (
        _league_html_with_sidebar("")
        .replace(
            '<div class="pzts-leagues-navbar">',
            '<div class="pzts-leagues-navbar"><div class="td-container">',
        )
        .replace(
            '  <div class="td-pb-span12 td-main-content"',
            '  </div>\n  <div class="td-pb-span12 td-main-content"',
        )
    )
    assert parse_league_page(wrapped_nav, expected_league_id=73)["league_id"] == 73

    # canonical_json_bytes rejects NaN for Postgres JSONB safety
    with pytest.raises(ValueError, match="not JSON compliant"):
        canonical_json_bytes({"bad": float("nan")})


# --- HTTP 200 empty shells & mismatch negative tests ------------------------


def test_parsers_reject_http_200_empty_shells_and_mismatches() -> None:
    # Empty/blank HTML
    for fn in (
        parse_index_page,
        parse_season_page,
        parse_league_page,
        parse_match_page,
        parse_team_page,
        parse_player_page,
    ):
        with pytest.raises(ApiPayloadError):
            fn("")
        with pytest.raises(ApiPayloadError):
            fn("   ")

    # sezon/999/ returns HTTP 200 with h1='Rozgrywki ligowe' and no <small>
    shell_sezon_999 = (
        '<div class="td-main-content">'
        '<h1 class="entry-title">Rozgrywki ligowe</h1></div>'
    )
    with pytest.raises(ApiPayloadError, match="season"):
        parse_season_page(shell_sezon_999, expected_season_id=999)

    # liga/?id=999999 returns HTTP 200 with empty h1
    shell_liga_999 = '<div class="td-main-content"><h1 class="entry-title"></h1></div>'
    with pytest.raises(ApiPayloadError, match="empty"):
        parse_league_page(shell_liga_999, expected_league_id=999999)

    # liga/?id=73 fetched as expected_league_id=74 must fail loudly
    with pytest.raises(ApiPayloadError, match="league_id mismatch"):
        parse_league_page(_league_html_with_sidebar(""), expected_league_id=74)

    # mecz/?id=999999 returns HTTP 200 with h1='-' AND table.pzts-leagues-table--match!
    shell_mecz_999 = """
    <div class="td-main-content">
      <h1 class="entry-title">-</h1>
      <div class="td-page-content">
        <table class="pzts-leagues-table--match">
          <tr class="match-header"><td></td><td>-:-</td><td></td></tr>
        </table>
      </div>
    </div>
    """
    with pytest.raises(ApiPayloadError, match="placeholder"):
        parse_match_page(shell_mecz_999, expected_match_id=999999)

    # Match with valid h1 but missing home/away team links in tr.match-header
    no_teams_match = """
    <div class="td-main-content">
      <h1 class="entry-title">
        <span>A - B</span>
        <small>Lotto Superliga mężczyzn 2025/2026</small>
      </h1>
      <div class="td-page-content">
        <table class="pzts-leagues-table--match">
          <tr class="match-header"><td>A</td><td>-:-</td><td>B</td></tr>
        </table>
      </div>
    </div>
    """
    with pytest.raises(ApiPayloadError, match="home/away team links"):
        parse_match_page(no_teams_match, expected_match_id=1)

    # druzyna/?id=999999 returns HTTP 200 with empty h1
    shell_team_999 = (
        '<div class="td-main-content"><div class="pzts-leagues-header">'
        '<div class="pzts-leagues-team">'
        '<h1 class="entry-title"></h1></div></div></div>'
    )
    with pytest.raises(ApiPayloadError, match="empty"):
        parse_team_page(shell_team_999, expected_team_id=999999)

    # Team avatar ID mismatch
    with pytest.raises(ApiPayloadError, match="team_id mismatch"):
        parse_team_page(_TEAM_843_HTML, expected_team_id=844)

    # zawodnik/?id=999999 returns HTTP 200 with empty h1
    shell_player_999 = (
        '<div class="td-main-content"><div class="pzts-leagues-header">'
        '<div class="pzts-leagues-player">'
        '<h1 class="entry-title"></h1></div></div></div>'
    )
    with pytest.raises(ApiPayloadError, match="empty"):
        parse_player_page(shell_player_999, expected_player_id=999999)

    # Player avatar ID mismatch
    with pytest.raises(ApiPayloadError, match="player_id mismatch"):
        parse_player_page(
            _player_html(
                player_id=7082,
                h1_name_html='<span class="uppercase">Dyjas</span> <span>Jakub</span>',
                team_id=842,
                team_name="KS Dekorglass Działdowo",
                birthdate_text="ur. 1995 (31 l.)",
                nationality="Polska",
            ),
            expected_player_id=7083,
        )


@pytest.mark.parametrize("bad_expected_id", [0, -1, True, False, 1.5, "73"])
def test_parsers_validate_expected_id_type(bad_expected_id: Any) -> None:
    with pytest.raises(ValueError, match="expected_season_id"):
        parse_season_page(_SEASON_17_HTML, expected_season_id=bad_expected_id)
    with pytest.raises(ValueError, match="expected_league_id"):
        parse_league_page(
            _league_html_with_sidebar(""),
            expected_league_id=bad_expected_id,
        )
    with pytest.raises(ValueError, match="expected_match_id"):
        parse_match_page(_MATCH_RICH_HTML, expected_match_id=bad_expected_id)
    with pytest.raises(ValueError, match="expected_team_id"):
        parse_team_page(_TEAM_843_HTML, expected_team_id=bad_expected_id)
    with pytest.raises(ValueError, match="expected_player_id"):
        parse_player_page(
            _player_html(
                player_id=7082,
                h1_name_html='<span class="uppercase">Dyjas</span> <span>Jakub</span>',
                team_id=842,
                team_name="Club",
                birthdate_text="ur. 1995",
                nationality="Polska",
            ),
            expected_player_id=bad_expected_id,
        )
