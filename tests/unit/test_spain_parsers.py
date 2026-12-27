"""Unit tests for Spain RFETM HTML parsers covering all 6 page types and edge cases."""

from __future__ import annotations

import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.spain.parse import (
    parse_division_overview_page,
    parse_jornada_page,
    parse_listapar_page,
    parse_listapar_weeks,
    parse_player_history_page,
    parse_rankings_page,
    parse_season_dropdown,
    parse_season_landing_divisions,
    parse_team_page,
)


def test_parse_season_dropdown_and_landing_ignores_nav_and_sidebar() -> None:
    html = (
        "<html><body>"
        '<nav class="navbar">'
        '<a class="dropdown-item" href="../2025-2026">2025-2026</a>'
        '<a class="dropdown-item" href="../2021-2022/">2021-2022</a>'
        '<a class="dropdown-item" href="../2020-2021">2020-2021</a>'
        '<a href="view.php?liga=MQ==&amp;grupo=9&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">Nav trap</a>'
        "</nav>"
        '<div class="col-12 col-md-9"><div class="container principal">'
        '<a href="view.php?liga=MQ==&amp;grupo=1&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">SUPERDIVISIÓN MASCULINA Grupo 1</a>'
        '<a href="view.php?liga=MTE=&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=F">PLAY-OFF TÍTULO FEMENINA</a>'
        '<a href="view.php?liga=MTI=&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">PLAY-OFF DESCENSO</a>'
        '<a href="view.php?liga=Mg==&amp;grupo=1&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">DIVISIÓN DE HONOR</a>'
        '<a href="view.php?liga=Ng==&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">FASE DE ASCENSO</a>'
        '<a href="https://resultados.rfetm.es/2026-2027/view.php'
        '?liga=MQ==&amp;grupo=0&amp;sexo=M">Absolute trap</a>'
        "</div></div>"
        '<div class="col-12 col-md-3">'
        '<a href="view.php?liga=MQ==&amp;grupo=8&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">Sidebar trap</a>'
        "</div></body></html>"
    )
    seasons = parse_season_dropdown(html, current_season="2026-2027", start_season=2021)
    assert seasons == ["2021-2022", "2025-2026", "2026-2027"]

    divisions = parse_season_landing_divisions(html, season="2021-2022")
    assert [(d["liga_id"], d["grupo"], d["sexo"]) for d in divisions] == [
        (1, 1, "M"),
        (11, 0, "F"),
        (12, 0, "M"),
    ]


def test_parse_division_overview_regular_and_playoffs() -> None:
    regular_html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h3>SUPERDIVISIÓN MASCULINA - Temporada 2026-2027</h3>"
        '<table class="table table-sm table-striped">'
        "<tr><th></th><th>EQUIPO</th><th>EJ</th><th>EG</th><th>EE</th>"
        "<th>EP</th><th>PF</th><th>PC</th><th>PTOS.</th></tr>"
        '<tr><td>1</td><td><a href="view.php?eqdat=24&amp;tempo=MTI=">'
        "REAL CLUB PRIEGO</a></td><td>2</td><td>2</td><td>0</td><td>0</td>"
        "<td>8</td><td>1</td><td>4</td></tr>"
        '<tr><td>2</td><td><a href="view.php?eqdat=999&amp;tempo=MTI=">'
        "CLUB RETIRADO ** Retirado</a></td><td>0</td><td>0</td><td>0</td>"
        "<td>0</td><td>0</td><td>0</td><td>0</td></tr>"
        "</table>"
        '<table class="table table-sm"><tr>'
        '<td><a href="?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">JORNADAS</a></td>'
        '<td><a href="#">1</a></td>'
        '<td><a href="?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=2&amp;sexo=M">2</a></td>'
        '<td><a href="?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=18&amp;sexo=M">18</a></td>'
        "</tr></table></div></body></html>"
    )
    ov = parse_division_overview_page(
        regular_html,
        season="2026-2027",
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
    )
    assert ov["division_name"] == "SUPERDIVISIÓN MASCULINA"
    assert ov["tempo_b64"] == "MTI="
    assert ov["jornada_numbers"] == [1, 2, 18]
    teams = ov["standings_payload"]["teams"]
    assert len(teams) == 2
    assert teams[0]["team_id"] == 24
    assert teams[0]["played_ties"] == 2
    assert teams[0]["is_withdrawn"] is False
    assert teams[1]["team_id"] == 999
    assert teams[1]["team_name"] == "CLUB RETIRADO"
    assert teams[1]["is_withdrawn"] is True

    playoff_html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h3>PLAY-OFF TÍTULO - Temporada 2021-2022</h3>"
        '<table class="table table-sm"><tr><td>'
        '<a href="?liga=MTE=&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=11&amp;sexo=F">Jornada 11</a></td></tr></table>'
        '<table class="table table-sm"><tr>'
        '<td><a href="?eqdat=9">UCAM CARTAGENA</a></td>'
        '<td><a href="view.php?jugador=36084&amp;tempo=Nw==">YAMADA</a></td>'
        "</tr></table>"
        '<table class="table table-sm"><tr><td>Jornada 12</td></tr></table>'
        "</div></body></html>"
    )
    pov = parse_division_overview_page(
        playoff_html,
        season="2021-2022",
        liga_id=11,
        liga_code="MTE=",
        grupo=0,
        subgrupo="S",
        sexo="F",
    )
    assert pov["tempo_b64"] == "Nw=="
    assert pov["jornada_numbers"] == [11, 12]
    assert pov["standings_payload"]["teams"] == []
    assert pov["discovered_teams"] == [{"team_id": 9, "team_name": "UCAM CARTAGENA"}]


def test_parse_jornada_swapped_and_unswapped_orientation() -> None:
    """Verify unswapped and swapped ties orient singles & doubles to (home, away)."""
    html = (
        '<html><body><div class="col-12 col-md-9">'
        '<table class="table table-sm">'
        "<tr>"
        '<td colspan="2">02/10/2026<br/>18:00</td>'
        '<td><b><a href="?liga=MQ==&amp;equipo=24&amp;sexo=F">PRIEGO TM</a></b></td>'
        "<td><b>4</b></td><td><b>1</b></td>"
        '<td><b><a href="?liga=MQ==&amp;equipo=9&amp;sexo=F">'
        "UCAM CARTAGENA</a></b></td>"
        '<td><a href="https://clubs.rfetm.es/ligas/partido/32001/imprimir/acta">'
        "Acta</a></td></tr>"
        '<tr><td colspan="7"><table class="table table-bordered">'
        '<tr><td></td><td class="tdacta">PRIEGO TM</td>'
        '<td></td><td class="tdacta">UCAM CARTAGENA</td>'
        "<td>J1</td><td>J2</td><td>J3</td><td>J4</td><td>J5</td>"
        "<td></td><td></td></tr>"
        "<tr><td><b>A</b></td>"
        '<td class="tdacta"><b>Lic:</b> 999999<br/>'
        '<a href="view.php?jugador=17121&amp;tempo=MTI="><b>HOME ONE</b></a></td>'
        "<td><b>Y</b></td>"
        '<td class="tdacta"><b>Lic:</b> 888888<br/>'
        '<a href="view.php?jugador=31669&amp;tempo=MTI="><b>AWAY ONE</b></a></td>'
        "<td>11-5</td><td>9-11</td><td>11-7</td><td>11-4</td><td></td>"
        "<td><b>3 - 1</b></td><td><b>1 - 0</b></td></tr>"
        "<tr><td><b>D</b></td>"
        '<td class="tdacta">'
        '<a href="view.php?jugador=17121&amp;tempo=MTI="><b>HOME ONE</b></a><br/>'
        '<a href="#37049#"><b>HOME TWO</b></a></td>'
        "<td><b>D</b></td>"
        '<td class="tdacta">'
        '<a href="view.php?jugador=31669&amp;tempo=MTI="><b>AWAY ONE</b></a><br/>'
        '<a href="#9486"><b>AWAY TWO</b></a></td>'
        "<td>11-8</td><td>11-9</td><td>11-6</td><td></td><td></td>"
        "<td><b>3 - 0</b></td><td><b>2 - 0</b></td></tr>"
        '<tr><td colspan="4"></td><td colspan="2">Juegos 6/1</td></tr>'
        "</table></td></tr>"
        '<tr><td colspan="7">'
        '<b><span style="color:green;">Suspendido por alerta meteorológica'
        "</span></b><br/>"
        "<span><b>Lugar: </b>CIUDAD DEPORTIVA - Priego<br/>"
        "<b>Árbitro: </b>REF ONE</span>"
        "</td></tr></table>"
        '<table class="table table-sm">'
        "<tr>"
        '<td colspan="2">25/02/2022<br/>17:30</td>'
        '<td><b><a href="?eqdat=1348">SANSE TM</a></b></td>'
        "<td><b>0</b></td><td><b>4</b></td>"
        '<td><b><a href="?eqdat=24">PRIEGO TM</a></b></td>'
        '<td><a href="https://resultados.rfetm.es/actacomp.php?ref=MTMxNzE1">'
        "Acta</a></td></tr>"
        '<tr><td colspan="7"><table class="table table-borderer">'
        '<tr><td></td><td class="tdacta">PRIEGO TM</td>'
        '<td></td><td class="tdacta">SANSE TM</td>'
        "<td>J1</td><td>J2</td><td>J3</td><td>J4</td><td>J5</td>"
        "<td></td><td></td></tr>"
        "<tr><td><b>A</b></td>"
        '<td class="tdacta"><b>Lic:</b> 17121<br/>'
        '<a href="view.php?jugador=17121&amp;tempo=Nw=="><b>PRIEGO P1</b></a></td>'
        "<td><b>Y</b></td>"
        '<td class="tdacta"><b>Lic:</b> 37159<br/>'
        '<a href="view.php?jugador=37159&amp;tempo=Nw=="><b>SANSE P1</b></a></td>'
        "<td>11-4</td><td>11-6</td><td>11-8</td><td></td><td></td>"
        "<td><b>3 - 0</b></td><td><b>1 - 0</b></td></tr>"
        "<tr><td><b>D</b></td>"
        '<td class="tdacta">'
        '<a href="view.php?jugador=17121&amp;tempo=Nw=="><b>PRIEGO P1</b></a><br/>'
        '<a href="#2054#"><b>PRIEGO P2</b></a></td>'
        "<td><b>D</b></td>"
        '<td class="tdacta">'
        '<a href="view.php?jugador=37159&amp;tempo=Nw=="><b>SANSE P1</b></a><br/>'
        '<a href="#8195"><b>SANSE P2</b></a></td>'
        "<td>11-9</td><td>6-11</td><td>11-5</td><td>11-7</td><td></td>"
        "<td><b>3 - 1</b></td><td><b>2 - 0</b></td></tr>"
        "</table>"
        '<font color="red"><b>Resultado por decisión de la Juez Único.</b>'
        "</font><br/><br/>"
        '<font color="#000000">PABELLON DEHESA BOYAL<br/>'
        "<b>Árbitro: </b>REF TWO</font>"
        "</td></tr></table></div></body></html>"
    )
    parsed = parse_jornada_page(
        html,
        season="2021-2022",
        liga_id=1,
        liga_code="MQ==",
        grupo=1,
        subgrupo="S",
        sexo="F",
        jornada=1,
    )
    assert len(parsed["ties"]) == 2

    t1 = parsed["ties"][0]
    assert t1["tie_state"] == "Finished"
    assert t1["is_admin_override"] is False
    assert t1["inner_sides_swapped"] is False
    assert t1["abc_is_home"] is True
    assert t1["upstream_partido_id"] == 32001
    assert t1["venue_raw"] == "CIUDAD DEPORTIVA - Priego"
    assert t1["umpire_raw"] == "REF ONE"
    assert t1["notes_raw"] == "Suspendido por alerta meteorológica"
    assert len(t1["rubbers"]) == 2

    r1 = t1["rubbers"][0]
    assert r1["rubber_number"] == 1
    assert r1["discipline"] == "singles"
    assert r1["slot_home"] == "A"
    assert r1["slot_away"] == "Y"
    assert r1["home_player_1_id"] == "17121"
    assert r1["away_player_1_id"] == "31669"
    assert r1["home_sets_won"] == 3
    assert r1["away_sets_won"] == 1
    assert r1["games"] == [[11, 5], [9, 11], [11, 7], [11, 4]]

    r2 = t1["rubbers"][1]
    assert r2["rubber_number"] == 2
    assert r2["discipline"] == "doubles"
    assert r2["home_player_1_id"] == "17121"
    assert r2["home_player_2_id"] == "37049"
    assert r2["away_player_1_id"] == "31669"
    assert r2["away_player_2_id"] == "9486"
    assert r2["games"] == [[11, 8], [11, 9], [11, 6]]

    t2 = parsed["ties"][1]
    assert t2["tie_state"] == "Finished"
    assert t2["is_admin_override"] is True
    assert t2["inner_sides_swapped"] is True
    assert t2["abc_is_home"] is False
    assert t2["upstream_acta_ref"] == "MTMxNzE1"
    assert t2["venue_raw"] == "PABELLON DEHESA BOYAL"
    assert t2["umpire_raw"] == "REF TWO"

    sr1 = t2["rubbers"][0]
    assert sr1["rubber_number"] == 1
    assert sr1["slot_home"] == "Y"
    assert sr1["slot_away"] == "A"
    assert sr1["home_player_1_id"] == "37159"
    assert sr1["home_player_1_raw_name"] == "SANSE P1"
    assert sr1["away_player_1_id"] == "17121"
    assert sr1["away_player_1_raw_name"] == "PRIEGO P1"
    assert sr1["home_sets_won"] == 0
    assert sr1["away_sets_won"] == 3
    assert sr1["games"] == [[4, 11], [6, 11], [8, 11]]

    sr2 = t2["rubbers"][1]
    assert sr2["rubber_number"] == 2
    assert sr2["discipline"] == "doubles"
    assert sr2["home_player_1_id"] == "37159"
    assert sr2["home_player_2_id"] == "8195"
    assert sr2["away_player_1_id"] == "17121"
    assert sr2["away_player_2_id"] == "2054"
    assert sr2["home_sets_won"] == 1
    assert sr2["away_sets_won"] == 3
    assert sr2["games"] == [[9, 11], [11, 6], [5, 11], [7, 11]]


def test_parse_jornada_rejects_unmatched_inner_teams() -> None:
    html = (
        '<html><body><div class="col-12 col-md-9">'
        '<table class="table table-sm">'
        '<tr><td colspan="2">02/10/2026<br/>18:00</td>'
        '<td><a href="?equipo=24">PRIEGO TM</a></td><td>4</td><td>0</td>'
        '<td><a href="?equipo=9">UCAM CARTAGENA</a></td></tr>'
        '<tr><td colspan="7"><table class="table table-bordered">'
        '<tr><td></td><td class="tdacta">WRONG TEAM</td>'
        '<td></td><td class="tdacta">UCAM CARTAGENA</td></tr>'
        "</table></td></tr></table></div></body></html>"
    )
    with pytest.raises(ApiPayloadError, match="do not match outer teams"):
        parse_jornada_page(
            html,
            season="2026-2027",
            liga_id=1,
            liga_code="MQ==",
            grupo=0,
            subgrupo="S",
            sexo="M",
            jornada=1,
        )


def test_parse_jornada_walkover_cancelled_and_scheduled_states() -> None:
    html = (
        '<html><body><div class="col-12 col-md-9">'
        '<table class="table table-sm">'
        '<tr><td colspan="2">12/11/2026<br/>18:00</td>'
        '<td><a href="?equipo=9">UCAM CARTAGENA</a></td>'
        "<td><b>0</b></td><td><b>4</b></td>"
        '<td><a href="?equipo=1308">VISIT PONTEVEDRA</a></td></tr>'
        '<tr><td colspan="7"></td></tr>'
        '<tr><td colspan="7"><span><b>Resultado por decisión del Comité.'
        "</b></span></td></tr></table>"
        '<table class="table table-sm table-borderless">'
        '<tr><td colspan="2">19/03/2022 17:00</td>'
        '<td><a href="?eqdat=23">L\'ESCALA</a></td>'
        '<td colspan="2"><b> - </b></td>'
        '<td><a href="?eqdat=10312">HUETOR VEGA</a></td></tr>'
        '<tr><td colspan="7"><font color="red"><b>Eliminado HUETOR VEGA '
        "por resolución de la Juez Único.</b></font></td></tr></table>"
        '<table class="table table-sm table-borderless">'
        '<tr><td colspan="2">28/12/2026 18:00</td>'
        '<td><a href="?equipo=9">UCAM CARTAGENA</a></td>'
        '<td colspan="2"><b> - </b></td>'
        '<td><a href="?equipo=24">PRIEGO TM</a></td></tr>'
        '<tr><td colspan="7"><b>Suspendido por alerta meteorológica</b>'
        "</td></tr></table></div></body></html>"
    )
    parsed = parse_jornada_page(
        html,
        season="2026-2027",
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="F",
        jornada=5,
    )
    states = [(t["tie_state"], t["is_admin_override"]) for t in parsed["ties"]]
    assert states == [
        ("Walkover", True),
        ("Cancelled", True),
        ("Scheduled", False),
    ]


def test_parse_team_page_strips_pii_and_sup_and_allows_zero_licenses() -> None:
    html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h3>LICENCIAS ACTIVAS</h3>"
        '<table class="table table-sm table-striped">'
        "<tr><th>LIC.</th><th>NOMBRE</th><th>TIPO</th><th>CATEGORÍA</th>"
        "<th>RK1º</th><th>RK2º</th><th>NACIONALIDAD</th></tr>"
        "<tr><td><b>36719</b></td>"
        '<td><b><a href="view.php?jugador=36719&amp;tempo=MTE=">'
        "LINARES TORRALBO, JORGE</a></b><sup>\xa0|2ª|</sup></td>"
        "<td>B</td><td>V60-M</td><td>0.0</td><td>1039.7</td>"
        "<td>ESPAÑOLA</td></tr></table>"
        '<table class="table table-sm">'
        '<tr><th colspan="6">ENTRENADORES / DELEGADOS</th></tr>'
        "<tr><td>371</td><td>DELEGATE SECRET</td><td>DEL</td>"
        "<td>99</td><td>COACH SECRET</td><td>ENT</td></tr></table>"
        "<h3>DATOS DEL EQUIPO</h3>"
        '<table class="table table-sm">'
        "<tr><td>EQUIPO:</td><td>REAL CLUB CAJASUR PRIEGO TM</td></tr>"
        "<tr><td>CLUB:</td><td>CLUB PRIEGO TENIS DE MESA</td></tr>"
        "<tr><td>PERSONA DE CONTACTO:</td><td>LUIS CALVO RUESCAS</td></tr>"
        "<tr><td>TELÉFONO DE CONTACTO:</td><td>615415580</td></tr>"
        "<tr><td>EMAIL:</td><td>PRIVATE@EXAMPLE.COM</td></tr>"
        "<tr><td>PELOTA:</td><td>Butterfly R40+*** - Blanca</td></tr>"
        "<tr><td>MESA:</td><td>Butterfly Europa 25 - Azul</td></tr>"
        "<tr><td>LOCAL DE JUEGO:</td><td>CIUDAD DEPORTIVA</td></tr>"
        "<tr><td>DIRECCIÓN LOCAL DE JUEGO:</td><td>avda. juventud, 3</td></tr>"
        "<tr><td>POBLACIÓN:</td><td>Priego de Córdoba</td></tr>"
        "<tr><td>PROVINCIA:</td><td>Córdoba</td></tr>"
        "</table></div></body></html>"
    )
    parsed = parse_team_page(html, season="2025-2026", team_id=24)
    dumped = str(parsed)
    for pii in (
        "615415580",
        "PRIVATE@EXAMPLE.COM",
        "LUIS CALVO",
        "DELEGATE SECRET",
        "|2ª|",
    ):
        assert pii not in dumped
    assert parsed["team_name"] == "REAL CLUB CAJASUR PRIEGO TM"
    assert parsed["table_model"] == "Butterfly Europa 25 - Azul"
    assert parsed["ball_model"] == "Butterfly R40+*** - Blanca"
    assert parsed["venue_city"] == "Priego de Córdoba"
    assert parsed["roster"] == [
        {
            "lic": "36719",
            "raw_name": "LINARES TORRALBO, JORGE",
            "tipo": "B",
            "categoria": "V60-M",
            "nacionalidad_raw": "ESPAÑOLA",
        }
    ]

    withdrawn_html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h3>DATOS DEL EQUIPO</h3>"
        "<table><tr><td>EQUIPO:</td><td>WITHDRAWN CLUB</td></tr></table>"
        "</div></body></html>"
    )
    withdrawn = parse_team_page(withdrawn_html, season="2025-2026", team_id=99)
    assert withdrawn["team_name"] == "WITHDRAWN CLUB"
    assert withdrawn["roster"] == []

    with pytest.raises(ApiPayloadError, match="DATOS DEL EQUIPO"):
        parse_team_page(
            '<html><body><div class="col-12 col-md-9"><p>Error</p></div></body></html>',
            season="2025-2026",
            team_id=99,
        )


def test_parse_rankings_and_listapar_pages() -> None:
    rk_html = (
        '<html><body><div class="col-12 col-md-9"><table id="tblRK">'
        "<tr><th>Nombre</th><th>Equipo</th><th>%</th><th>PJ</th>"
        "<th>PG</th><th>PP</th><th>J</th><th>Pt</th></tr>"
        '<tr><td><a href="view.php?jugador=2856&amp;tempo=MTE=">'
        "<b>DURAN GIRALT, MARC</b></a></td>"
        '<td><a href="view.php?liga=MQ==&amp;sexo=M">ENOLI LES BORGES VALL</a></td>'
        "<td>57%</td><td>35</td><td>20</td><td>15</td><td>139</td><td>2579</td>"
        "</tr></table></div></body></html>"
    )
    rk = parse_rankings_page(
        rk_html,
        season="2025-2026",
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
    )
    assert rk["players"] == [
        {
            "rank": None,
            "lic": "2856",
            "raw_name": "DURAN GIRALT, MARC",
            "team_name": "ENOLI LES BORGES VALL",
            "pj": 35,
            "pg": 20,
            "pp": 15,
        }
    ]

    lp_html = (
        "<html><body>"
        '<select name="lunes_semana">'
        '<option value="2026-12-21">Elegir semana</option>'
        '<option value="2025-09-29">29/09/2025 a 05/10/2025</option>'
        '<option value="2025-09-22">22/09/2025 a 28/09/2025</option>'
        "</select>"
        '<table id="tblRK">'
        "<tr><th>Fecha</th><th>Categoría</th><th>FFAA</th><th>Jor.</th>"
        "<th>LS</th><th>Equipo Local</th><th>RL</th><th>RV</th>"
        "<th>Equipo Visitante</th></tr>"
        '<tr><td><span style="display:none">2025-10-04 18:00:00</span>'
        "04/10/2025 18:00</td>"
        "<td>SUM</td><td>-CAT-</td><td>2</td><td></td>"
        '<td><a href="view.php?eqdat=1348&amp;tempo=MTE=">LES BORGES</a></td>'
        "<td>4</td><td>2</td>"
        '<td><a href="view.php?eqdat=24&amp;tempo=MTE=">PRIEGO</a></td></tr>'
        '<tr><td><span style="display:none">2025-10-04 10:00:00</span>'
        "04/10/2025 10:00</td>"
        "<td>PDM-1</td><td>-GAL-</td><td>2</td><td></td>"
        '<td><a href="view.php?eqdat=1284&amp;tempo=MTE=">OTHER A</a></td>'
        "<td>4</td><td>3</td>"
        '<td><a href="view.php?eqdat=10507&amp;tempo=MTE=">OTHER B</a></td></tr>'
        "</table></body></html>"
    )
    assert parse_listapar_weeks(lp_html, season="2025-2026") == [
        "2025-09-22",
        "2025-09-29",
    ]
    lp = parse_listapar_page(lp_html, season="2025-2026", lunes_semana="2025-09-29")
    assert len(lp["ties"]) == 1
    assert lp["ties"][0] == {
        "cat": "SUM",
        "sexo": "M",
        "liga_id": 1,
        "ffaa": "-CAT-",
        "jornada": 2,
        "tie_datetime_raw": "04/10/2025 18:00",
        "tie_date_local": "2025-10-04",
        "tie_time_local": "18:00:00",
        "home_team_id": 1348,
        "home_team_name": "LES BORGES",
        "away_team_id": 24,
        "away_team_name": "PRIEGO",
        "home_tie_score": 4,
        "away_tie_score": 2,
    }


def test_parse_player_history_rowspan_expansion_and_abc_xyz_canonicalization() -> None:
    html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h1><b>DANEL INCHAUSTI ALVAREZ</b><br/>"
        "<span><b>ATLETICO SAN SEBASTIAN</b></span></h1>"
        "<h2>PARTIDOS INDIVIDUALES DISPUTADOS</h2>"
        '<table class="table table-sm">'
        '<tr><td colspan="13"></td></tr>'
        "<tr><td>Z</td>"
        '<td><a href="view.php?jugador=35449&amp;tempo=MTE=">INCHAUSTI, DANEL</a></td>'
        "<td>C</td>"
        '<td><a href="view.php?jugador=2856&amp;tempo=MTE=">DURAN, MARC</a></td>'
        "<td>6-11</td><td>13-11</td><td>8-11</td><td>7-11</td><td></td>"
        "<td>1 - 3</td>"
        '<td rowspan="1">08/05/2026</td>'
        '<td rowspan="1"><a href="view.php?tempo=MTE=&amp;liga=MQ=='
        '&amp;grupo=0&amp;subgrupo=S&amp;jornada=22&amp;sexo=M">SUM - J22</a></td>'
        "</tr>"
        '<tr><td colspan="13"></td></tr>'
        "<tr><td>B</td>"
        '<td><a href="view.php?jugador=35449&amp;tempo=MTE=">INCHAUSTI, DANEL</a></td>'
        "<td>X</td>"
        '<td><a href="view.php?jugador=47111&amp;tempo=MTE=">PETEK, BORNA</a></td>'
        "<td>5-11</td><td>8-11</td><td>6-11</td><td></td><td></td>"
        "<td>0 - 3</td>"
        '<td rowspan="2">01/05/2026</td>'
        '<td rowspan="2"><a href="view.php?tempo=MTE=&amp;liga=MQ=='
        '&amp;grupo=0&amp;subgrupo=S&amp;jornada=21&amp;sexo=M">SUM - J21</a></td>'
        "</tr>"
        "<tr><td>B</td>"
        '<td><a href="view.php?jugador=35449&amp;tempo=MTE=">INCHAUSTI, DANEL</a></td>'
        "<td>Z</td>"
        '<td><a href="view.php?jugador=2890&amp;tempo=MTE=">BARRIUSO, DAVID</a></td>'
        "<td>11-5</td><td>12-10</td><td>11-7</td><td></td><td></td>"
        "<td>3 - 0</td></tr>"
        "</table></div></body></html>"
    )
    parsed = parse_player_history_page(
        html,
        season="2025-2026",
        lic="35449",
        tempo_b64="MTE=",
    )
    assert parsed["header_name"] == "DANEL INCHAUSTI ALVAREZ"
    assert parsed["club_name"] == "ATLETICO SAN SEBASTIAN"
    assert len(parsed["rubbers"]) == 3

    r0 = parsed["rubbers"][0]
    assert r0["slot_abc"] == "C"
    assert r0["slot_xyz"] == "Z"
    assert r0["abc_lic"] == "2856"
    assert r0["xyz_lic"] == "35449"
    assert r0["abc_sets_won"] == 3
    assert r0["xyz_sets_won"] == 1
    assert r0["games"] == [[11, 6], [11, 13], [11, 8], [11, 7]]
    assert r0["jornada"] == 22
    assert r0["match_date_local"] == "2026-05-08"

    r2 = parsed["rubbers"][2]
    assert r2["slot_abc"] == "B"
    assert r2["slot_xyz"] == "Z"
    assert r2["abc_lic"] == "35449"
    assert r2["xyz_lic"] == "2890"
    assert r2["abc_sets_won"] == 3
    assert r2["xyz_sets_won"] == 0
    assert r2["games"] == [[11, 5], [12, 10], [11, 7]]
    assert r2["jornada"] == 21
    assert r2["match_date_local"] == "2026-05-01"


def test_parse_player_history_fails_loudly_on_short_row_or_missing_div_jor() -> None:
    short_row_html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h1><b>PLAYER</b></h1>"
        "<h2>PARTIDOS INDIVIDUALES DISPUTADOS</h2>"
        '<table class="table table-sm">'
        '<tr><td>A</td><td><a href="view.php?jugador=1">P1</a></td><td>Y</td></tr>'
        "</table></div></body></html>"
    )
    with pytest.raises(ApiPayloadError, match=">= 12 resolved cells"):
        parse_player_history_page(
            short_row_html, season="2025-2026", lic="1", tempo_b64="MTE="
        )

    missing_div_html = (
        '<html><body><div class="col-12 col-md-9">'
        "<h1><b>PLAYER</b></h1>"
        "<h2>PARTIDOS INDIVIDUALES DISPUTADOS</h2>"
        '<table class="table table-sm">'
        '<tr><td>A</td><td><a href="view.php?jugador=1">P1</a></td>'
        '<td>Y</td><td><a href="view.php?jugador=2">P2</a></td>'
        "<td>11-5</td><td>11-6</td><td>11-7</td><td></td><td></td>"
        "<td>3 - 0</td><td>01/05/2026</td><td>SUM - J21</td></tr>"
        "</table></div></body></html>"
    )
    with pytest.raises(ApiPayloadError, match="Missing div_jor link"):
        parse_player_history_page(
            missing_div_html, season="2025-2026", lic="1", tempo_b64="MTE="
        )


def test_parsers_reject_error_shells_unscored_stubs_bad_dates_and_huge_spans() -> None:
    # 1. Error / maintenance shell detection across parsers.
    maint_html = (
        "<html><head><title>En mantenimiento</title></head>"
        '<body><div class="col-12 col-md-9"><h1>Mantenimiento</h1></div></body></html>'
    )
    with pytest.raises(ApiPayloadError, match="error/maintenance"):
        parse_season_dropdown(maint_html, current_season="2026-2027")
    with pytest.raises(ApiPayloadError, match="error/maintenance"):
        parse_player_history_page(
            maint_html, season="2025-2026", lic="1", tempo_b64="MTE="
        )

    php_fatal = (
        '<html><body><div class="col-12 col-md-9">'
        "Fatal error: Uncaught mysqli_sql_exception</div></body></html>"
    )
    with pytest.raises(ApiPayloadError, match="PHP/SQL error"):
        parse_jornada_page(
            php_fatal,
            season="2026-2027",
            liga_id=1,
            liga_code="MQ==",
            grupo=0,
            subgrupo="S",
            sexo="M",
            jornada=1,
        )

    # 2. Missing OTRAS TEMPORADAS dropdown fails loudly instead of returning [current].
    with pytest.raises(ApiPayloadError, match="OTRAS TEMPORADAS"):
        parse_season_dropdown(
            "<html><body><nav></nav></body></html>",
            current_season="2026-2027",
        )

    # 3. Bare empty div without RFETM division shell fails loudly on jornada page.
    with pytest.raises(ApiPayloadError, match="division shell markers"):
        parse_jornada_page(
            '<html><body><div class="col-12 col-md-9"></div></body></html>',
            season="2026-2027",
            liga_id=1,
            liga_code="MQ==",
            grupo=0,
            subgrupo="S",
            sexo="M",
            jornada=1,
        )

    # 4. 0-0 tie with unscored rubber stub MUST stay 'Scheduled', NOT 'Finished'.
    stub_html = (
        '<html><body><div class="col-12 col-md-9">'
        '<table class="table table-sm">'
        '<tr><td colspan="2">02/10/2026<br/>18:00</td>'
        '<td><a href="?equipo=24">PRIEGO</a></td><td>0</td><td>0</td>'
        '<td><a href="?equipo=9">CARTAGENA</a></td></tr>'
        '<tr><td colspan="7"><table class="table table-bordered">'
        '<tr><td></td><td class="tdacta">PRIEGO</td>'
        '<td></td><td class="tdacta">CARTAGENA</td>'
        "<td>J1</td><td>J2</td><td>J3</td><td>J4</td><td>J5</td>"
        "<td></td><td></td></tr>"
        "<tr><td>A</td><td><a href='view.php?jugador=1'>P1</a></td>"
        "<td>Y</td><td><a href='view.php?jugador=2'>P2</a></td>"
        "<td></td><td></td><td></td><td></td><td></td>"
        "<td>0 - 0</td><td>0 - 0</td></tr>"
        "</table></td></tr></table></div></body></html>"
    )
    stub_parsed = parse_jornada_page(
        stub_html,
        season="2026-2027",
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        jornada=1,
    )
    assert stub_parsed["ties"][0]["tie_state"] == "Scheduled"

    # 5. Player page with generic <h1> but no stats/history markers fails loudly.
    with pytest.raises(ApiPayloadError, match="player stats/history marker"):
        parse_player_history_page(
            '<html><body><div class="col-12 col-md-9">'
            "<h1>Notice</h1></div></body></html>",
            season="2025-2026",
            lic="1",
            tempo_b64="MTE=",
        )

    # 6. Invalid listapar ISO date raises ApiPayloadError (not uncaught ValueError).
    bad_date_lp = (
        '<html><body><select name="lunes_semana"></select>'
        '<table id="tblRK">'
        "<tr><th>F</th><th>C</th><th>FF</th><th>J</th><th>L</th>"
        "<th>H</th><th>RL</th><th>RV</th><th>A</th></tr>"
        '<tr><td><span style="display:none">2025-02-30 18:00:00</span>'
        "30/02/2025 18:00</td><td>SUM</td><td>-CAT-</td><td>2</td><td></td>"
        '<td><a href="view.php?eqdat=1348">A</a></td><td>4</td><td>2</td>'
        '<td><a href="view.php?eqdat=24">B</a></td></tr>'
        "</table></body></html>"
    )
    with pytest.raises(ApiPayloadError, match="Invalid ISO date"):
        parse_listapar_page(bad_date_lp, season="2025-2026", lunes_semana="2025-02-24")

    # 7. Huge colspan or non-ASCII superscript span fails loudly (no OOM DoS).
    for bad_span in ('colspan="1000000000"', 'rowspan="²"'):
        bad_span_html = (
            '<html><body><div class="col-12 col-md-9">'
            "<h2>PARTIDOS INDIVIDUALES DISPUTADOS</h2>"
            '<table class="table table-sm">'
            f"<tr><td {bad_span}>X</td></tr>"
            "</table></div></body></html>"
        )
        with pytest.raises(ApiPayloadError, match=r"HTML (?:colspan|rowspan)"):
            parse_player_history_page(
                bad_span_html, season="2025-2026", lic="1", tempo_b64="MTE="
            )
