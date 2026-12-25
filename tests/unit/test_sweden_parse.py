"""Unit tests for pure-stdlib ``ttstat.se`` HTML parsers."""

from __future__ import annotations

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.sweden.parse_ttstat import (
    parse_ttstat_medalists_season_ids,
    parse_ttstat_player_html,
    parse_ttstat_season_page_html,
    parse_ttstat_standings_expected_ties,
    parse_ttstat_team_seasons_html,
)

_TEAM_SEASONS_HTML = """
<html><body>
<table>
  <tr>
    <td>2025/2026</td>
    <td>
      <div class="season-links">
        <div class="season-link-item">
          <a href="/seasons/192/team-matches">Pingisligan by STIGA herrar / Slutspel</a>
        </div>
        <div class="season-link-item">
          <a href="/seasons/187/team-matches">
            Pingisligan by STIGA herrar / Grundserien
          </a>
        </div>
      </div>
    </td>
  </tr>
</table>
</body></html>
"""

_SEASON_PAGE_HTML = """
<html><body>
<input class="mud-input-slot" value="2025/2026" />
<input class="mud-input-slot" value="Pingisligan by STIGA herrar" />
<input class="mud-input-slot" value="Grundserien" />
<input class="mud-input-slot" value="all" />
<table>
  <thead>
    <tr class="round-card-header-row">
      <th class="col-date">Omgång 14</th>
      <th class="col-home">Hemmalag</th>
      <th class="col-hth"></th>
      <th class="col-away">Bortalag</th>
      <th class="col-score">Poäng</th>
    </tr>
  </thead>
  <tbody>
    <tr id="team-match-row-7607" class="expanded-row">
      <td class="col-date">2026-03-17 18:30</td>
      <td class="col-home">Halmstad BTK</td>
      <td class="col-hth"></td>
      <td class="col-away">Söderhamns UIF</td>
      <td class="col-score">5-4</td>
    </tr>
    <tr class="expanded-row">
      <td colspan="5">
        <table class="detail-card-table">
          <thead>
            <tr class="detail-card-header-row">
              <th>#</th><th>H</th><th></th><th>A</th><th>Resultat</th><th>Ställning</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="detail-col-num"><span>1</span></td>
              <td class="detail-col-home">
                <style>.x{color:red}</style>
                <a href="/players/3021/teams">Yannick&nbsp;Vostes</a>
              </td>
              <td class="detail-col-hth"></td>
              <td class="detail-col-away">
                <a href="/players/221/teams">Viktor Brodd</a>
              </td>
              <td class="detail-col-result">
                <div>2-3</div>
                <div>11-13, 8-11, 11-5, 11-7, 7-11</div>
              </td>
              <td class="detail-col-score">0-1</td>
            </tr>
            <tr>
              <td class="detail-col-num"><span>9</span></td>
              <td class="detail-col-home">
                <a href="/players/3021/teams">Yannick Vostes</a>
                <a href="/players/45922/teams">Gabrielius Camara</a>
              </td>
              <td class="detail-col-hth"></td>
              <td class="detail-col-away">
                <a href="/players/1468/teams">Anders Eriksson</a>
                <a href="/players/221/teams">Viktor Brodd</a>
              </td>
              <td class="detail-col-result">
                <div>2-1</div><div>15-17, 11-4, 11-1</div>
              </td>
              <td class="detail-col-score">5-4</td>
            </tr>
          </tbody>
        </table>
      </td>
    </tr>
    <tr id="team-match-row-7608" class="">
      <td class="col-date">2026-03-25 18:30</td>
      <td class="col-home">Kosta SK</td>
      <td class="col-hth"></td>
      <td class="col-away">Falkenbergs BTK</td>
      <td class="col-score"></td>
    </tr>
  </tbody>
</table>
<div class="mobile-view">
  <div id="team-match-row-7607">duplicate mobile card</div>
</div>
<p class="mud-typography mud-typography-body2">Sida 1 av 3</p>
</body></html>
"""

_STANDINGS_HTML = """
<html><body>
<table>
  <tr><th>Pl</th><th>Lag</th><th>S</th><th>V</th></tr>
  <tr><td>1</td><td>Eslövs AI BTK</td><td>14</td><td>10</td></tr>
  <tr><td>2</td><td>Söderhamns UIF</td><td>14</td><td>10</td></tr>
  <tr><td>3</td><td>BTK Rekord</td><td>14</td><td>9</td></tr>
  <tr><td>4</td><td>Halmstad BTK</td><td>14</td><td>7</td></tr>
</table>
</body></html>
"""

_PLAYER_HTML = """
<html><body>
<h4 class="mud-typography mud-typography-h4 mud-typography-gutterbottom">
  Nomin&nbsp;Baasan
</h4>
<p class="mud-typography"><strong>Land:</strong> SWE</p>
<p class="mud-typography"><strong>F&#xF6;dd:</strong> 2004-07-27</p>
<p class="mud-typography"><strong>K&#xF6;n:</strong> Kvinna</p>
<p class="mud-typography"><strong>F&#xF6;rsta klubb:</strong> Esl&#xF6;vs PK</p>
<p class="player-career-summary">Nomin Baasan har spelat 8 s&#xE4;songer.</p>
</body></html>
"""

_SOFT_404_PLAYER_HTML = """
<html><body>
<h4 class="mud-typography mud-typography-h4">Spelare</h4>
</body></html>
"""


def test_parse_ttstat_team_seasons_and_medalists() -> None:
    seasons = parse_ttstat_team_seasons_html(_TEAM_SEASONS_HTML)
    assert [
        (s.season_id, s.season_label, s.event_label, s.part_label) for s in seasons
    ] == [
        (187, "2025/2026", "Pingisligan by STIGA herrar", "Grundserien"),
        (192, "2025/2026", "Pingisligan by STIGA herrar", "Slutspel"),
    ]
    assert parse_ttstat_medalists_season_ids(_TEAM_SEASONS_HTML) == [187, 192]


def test_parse_ttstat_season_page_with_expanded_rubbers() -> None:
    page = parse_ttstat_season_page_html(_SEASON_PAGE_HTML, expected_tie_id=7607)
    assert page.season_label == "2025/2026"
    assert page.event_label == "Pingisligan by STIGA herrar"
    assert page.part_label == "Grundserien"
    assert (page.current_page, page.total_pages) == (1, 3)
    assert len(page.ties) == 2

    t0, t1 = page.ties
    assert t0.tie_id == 7607
    assert t0.round_label == "Omgång 14"
    assert t0.match_date_local == "2026-03-17"
    assert t0.match_time_local == "18:30"
    assert (t0.home_score, t0.away_score, t0.tie_state) == (5, 4, "Finished")
    assert t1.tie_id == 7608
    assert (t1.home_score, t1.away_score, t1.tie_state) == (None, None, "Scheduled")

    assert page.expanded_tie_id == 7607
    assert len(page.expanded_rubbers) == 2
    r1, r9 = page.expanded_rubbers
    assert r1.rubber_number == 1
    assert r1.discipline == "singles"
    assert r1.home_players == ({"player_id": 3021, "name": "Yannick Vostes"},)
    assert r1.away_players == ({"player_id": 221, "name": "Viktor Brodd"},)
    assert (r1.home_games_won, r1.away_games_won) == (2, 3)
    assert len(r1.games) == 5
    assert r1.games[0] == {"game_number": 1, "home_points": 11, "away_points": 13}
    assert r1.is_walkover is False

    assert r9.rubber_number == 9
    assert r9.discipline == "doubles"
    assert len(r9.home_players) == 2
    assert len(r9.away_players) == 2
    assert (r9.home_games_won, r9.away_games_won) == (2, 1)


def test_parse_ttstat_season_page_rejects_soft_404_and_mismatch() -> None:
    with pytest.raises(ApiPayloadError, match="soft-404"):
        parse_ttstat_season_page_html("<html><body>Sidan hittades inte</body></html>")
    with pytest.raises(ApiPayloadError, match="Expected expanded tie_id=9999"):
        parse_ttstat_season_page_html(_SEASON_PAGE_HTML, expected_tie_id=9999)


def test_parse_ttstat_standings_expected_ties() -> None:
    assert parse_ttstat_standings_expected_ties(_STANDINGS_HTML) == 28
    assert (
        parse_ttstat_standings_expected_ties("<html><body>No table</body></html>")
        is None
    )


def test_parse_ttstat_team_level_walkover_tie() -> None:
    html = """
    <html><body>
      <div class="mud-select"><input value="2021/2022" /></div>
      <div class="mud-select"><input value="Pingisligan damer" /></div>
      <div class="mud-select"><input value="Grundserien" /></div>
      <table><tbody>
        <tr class="round-card-header-row"><th class="col-date">Omgång 8</th></tr>
        <tr id="team-match-row-4203">
          <td class="col-date">2022-02-20 11:00</td>
          <td class="col-home">IK Juno</td>
          <td class="col-away">Eslövs PK</td>
          <td class="col-score">0-0 (w.o.)</td>
        </tr>
      </tbody></table>
    </body></html>
    """
    page = parse_ttstat_season_page_html(html)
    assert len(page.ties) == 1
    tie = page.ties[0]
    assert tie.tie_id == 4203
    assert tie.tie_state == "Walkover"
    assert (tie.home_score, tie.away_score) == (0, 0)
    assert tie.tie_score_raw == "0-0 (w.o.)"


def test_parse_ttstat_player_html_and_soft_404() -> None:
    profile = parse_ttstat_player_html(_PLAYER_HTML, player_id=24790)
    assert profile.full_name == "Nomin Baasan"
    assert profile.gender == "F"
    assert profile.country_raw == "SWE"
    assert profile.dob == "2004-07-27"
    assert profile.first_club == "Eslövs PK"

    with pytest.raises(ApiPayloadError, match="soft-404"):
        parse_ttstat_player_html(_SOFT_404_PLAYER_HTML, player_id=99999999)


def test_parse_ttstat_ignores_impossible_calendar_dates() -> None:
    """Impossible dates like 2000-02-30 yield None instead of raising ValueError."""
    bad_tie_html = """
    <html><body>
      <input class="mud-input-slot" value="2025/2026"/>
      <input class="mud-input-slot" value="Pingisligan by STIGA herrar"/>
      <input class="mud-input-slot" value="Grundserien"/>
      <table><tbody>
        <tr id="team-match-row-9001">
          <td class="col-date">2026-02-30 18:30</td>
          <td class="col-home">Eslöv</td>
          <td class="col-hth"></td>
          <td class="col-away">SUIF</td>
          <td class="col-score">4-2</td>
        </tr>
      </tbody></table>
    </body></html>
    """
    page = parse_ttstat_season_page_html(bad_tie_html)
    assert len(page.ties) == 1
    assert page.ties[0].match_date_local is None
    assert page.ties[0].match_time_local is None

    bad_dob_html = """
    <html><body>
      <h4 class="mud-typography-h4">Test Player</h4>
      <p><strong>Kön:</strong> Man</p>
      <p><strong>Land:</strong> SWE</p>
      <p><strong>Född:</strong> 2000-02-30</p>
    </body></html>
    """
    profile = parse_ttstat_player_html(bad_dob_html, player_id=123)
    assert profile.dob is None
