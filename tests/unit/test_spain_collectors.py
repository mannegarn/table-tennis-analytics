"""Unit tests for Spain discovery, collectors, payload checks, and stats helpers."""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.spain_api import SpainClient
from tt_stats.core.clients.spain_routes import DEFAULT_SPAIN_USER_AGENT
from tt_stats.core.collector import PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.spain.discover import (
    _candidate_fallback_seasons,
    discover_spain,
)
from tt_stats.spain.jornadas import check_payload as check_jornada_payload
from tt_stats.spain.land import (
    SpainJornadaKey,
    SpainListaparKey,
    SpainPlayerHistoryKey,
    SpainRankingsKey,
    SpainTeamKey,
    compute_jornada_stats,
    has_nonzero_score,
)
from tt_stats.spain.listapar import check_payload as check_listapar_payload
from tt_stats.spain.player_histories import (
    check_payload as check_player_history_payload,
)
from tt_stats.spain.rankings import check_payload as check_rankings_payload
from tt_stats.spain.teams import check_payload as check_team_payload


def _test_settings() -> Settings:
    return Settings(
        _env_file=None,
        postgres_password="test",  # noqa: S106
        max_retry_attempts=1,
        request_jitter_seconds=0.0,
        spain_max_concurrent_requests=3,
        spain_min_request_interval_seconds=0.0,
        spain_start_season=2021,
        spain_user_agent=DEFAULT_SPAIN_USER_AGENT,
        user_agent=None,
        verify_ssl=True,
        log_to_file=False,
    )


async def test_discover_spain_modes_and_first_jornada_probe() -> None:
    """Discovery probes ``jornada_numbers[0]`` (e.g. J11) and detects modes."""
    seen_jornada_probes: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        headers = {"Content-Type": "text/html; charset=utf-8"}

        if path == "/":
            return httpx.Response(302, headers={"Location": "/2025-2026/"})

        if path == "/2025-2026/":
            html = (
                "<html><body>"
                '<nav class="navbar">'
                '<a class="dropdown-item" href="../2021-2022">2021-2022</a>'
                "</nav>"
                '<div class="col-12 col-md-9"><div class="container principal">'
                '<a href="view.php?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
                '&amp;jornada=0&amp;sexo=M">SUPERDIVISIÓN MASCULINA</a>'
                "</div></div></body></html>"
            )
            return httpx.Response(200, text=html, headers=headers)

        if path == "/2021-2022/":
            html = (
                '<html><body><div class="col-12 col-md-9">'
                '<div class="container principal">'
                '<a href="view.php?liga=MTE=&amp;grupo=0&amp;subgrupo=S'
                '&amp;jornada=0&amp;sexo=M">PLAY-OFF TÍTULO</a>'
                "</div></div></body></html>"
            )
            return httpx.Response(200, text=html, headers=headers)

        if path == "/2025-2026/view.php" and params.get("listapar") == "par":
            html = """
            <html><body>
              <select name="lunes_semana">
                <option value="2026-12-21">Elegir semana</option>
                <option value="2025-09-22">22/09/2025 a 28/09/2025</option>
                <option value="2025-09-29">29/09/2025 a 05/10/2025</option>
              </select>
            </body></html>
            """
            return httpx.Response(200, text=html, headers=headers)

        if path == "/2025-2026/view.php" and params.get("jornada") == "0":
            # 2025-2026 has played_ties > 0 in standings, but J1 probe is empty.
            html = (
                '<html><body><div class="col-12 col-md-9">'
                "<h3>SUPERDIVISIÓN MASCULINA - Temporada 2025-2026</h3>"
                '<table class="table table-striped">'
                "<tr><th></th><th>EQUIPO</th><th>EJ</th></tr>"
                '<tr><td>1</td><td><a href="view.php?eqdat=24&amp;tempo=MTE=">'
                "PRIEGO</a></td><td>22</td></tr></table>"
                '<table class="table table-sm">'
                '<tr><td>JORNADAS</td><td><a href="#">1</a></td>'
                '<td><a href="?liga=MQ==&amp;jornada=2&amp;sexo=M">2</a></td>'
                "</tr></table></div></body></html>"
            )
            return httpx.Response(200, text=html, headers=headers)

        if path == "/2025-2026/view.php" and params.get("jornada") == "1":
            seen_jornada_probes.append(("2025-2026", str(params.get("liga")), "1"))
            return httpx.Response(
                200,
                text=(
                    '<html><body><div class="col-12 col-md-9">'
                    "<h3>SUPERDIVISIÓN MASCULINA - Temporada 2025-2026</h3>"
                    '<table class="table table-sm"><tr><td>JORNADAS</td></tr></table>'
                    "</div></body></html>"
                ),
                headers=headers,
            )

        if path == "/2021-2022/view.php" and params.get("jornada") == "0":
            html = (
                '<html><body><div class="col-12 col-md-9">'
                "<h3>PLAY-OFF TÍTULO - Temporada 2021-2022</h3>"
                '<table class="table table-sm"><tr><td>'
                '<a href="?liga=MTE=&amp;grupo=0&amp;subgrupo=S'
                '&amp;jornada=11&amp;sexo=M">Jornada 11</a></td></tr></table>'
                '<table class="table table-sm"><tr>'
                '<td><a href="?eqdat=24">PRIEGO</a></td>'
                '<td><a href="view.php?jugador=17121&amp;tempo=Nw==">P1</a></td>'
                "</tr></table></div></body></html>"
            )
            return httpx.Response(200, text=html, headers=headers)

        if path == "/2021-2022/view.php" and params.get("jornada") == "11":
            seen_jornada_probes.append(("2021-2022", str(params.get("liga")), "11"))
            html = """
            <html><body><div class="col-12 col-md-9">
              <table class="table table-sm">
                <tr>
                  <td colspan="2">25/02/2022<br/>17:30</td>
                  <td><a href="?eqdat=1348">SANSE</a></td><td>0</td><td>4</td>
                  <td><a href="?eqdat=24">PRIEGO</a></td>
                </tr>
              </table>
            </div></body></html>
            """
            return httpx.Response(200, text=html, headers=headers)

        return httpx.Response(404, text=f"Not Found: {request.url}")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        res = await discover_spain(client, start_season=2021)

    assert res.current_season == "2025-2026"
    # Verify MTE= probed jornada=11 (NOT hardcoded jornada=1!).
    assert ("2021-2022", "MTE=", "11") in seen_jornada_probes
    assert ("2025-2026", "MQ==", "1") in seen_jornada_probes

    by_season = {d.season: d for d in res.divisions}
    assert by_season["2021-2022"].collection_mode == "jornada"
    assert by_season["2021-2022"].jornada_numbers == (11,)
    assert by_season["2021-2022"].is_current_season is False
    assert by_season["2025-2026"].collection_mode == "player_reconstruct"
    assert by_season["2025-2026"].jornada_numbers == (1, 2)
    assert by_season["2025-2026"].is_current_season is True
    assert [w.lunes_semana for w in res.listapar_weeks] == [
        date(2025, 9, 22),
        date(2025, 9, 29),
    ]


async def test_discover_spain_fails_loudly_on_empty_completed_season() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if path == "/":
            return httpx.Response(302, headers={"Location": "/2026-2027/"})
        if path in {"/2026-2027/", "/2024-2025/"}:
            return httpx.Response(
                200,
                text=(
                    "<html><body>"
                    '<nav class="navbar">'
                    '<a class="dropdown-item" href="../2024-2025">2024-2025</a>'
                    "</nav>"
                    '<div class="col-12 col-md-9">'
                    '<div class="container principal">'
                    '<a href="view.php?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
                    '&amp;jornada=0&amp;sexo=M">SUM</a>'
                    "</div></div></body></html>"
                ),
                headers=headers,
            )
        if path == "/2024-2025/view.php" and request.url.params.get("jornada") == "0":
            return httpx.Response(
                200,
                text=(
                    '<html><body><div class="col-12 col-md-9">'
                    '<table class="table table-striped">'
                    "<tr><th></th><th>EQUIPO</th><th>EJ</th></tr>"
                    '<tr><td>1</td><td><a href="view.php?eqdat=24&amp;tempo=MTA=">'
                    "PRIEGO</a></td><td>0</td></tr></table>"
                    '<table class="table table-sm"><tr><td>JORNADAS</td>'
                    '<td><a href="#">1</a></td></tr></table>'
                    "</div></body></html>"
                ),
                headers=headers,
            )
        if path == "/2024-2025/view.php" and request.url.params.get("jornada") == "1":
            return httpx.Response(
                200,
                text=(
                    '<html><body><div class="col-12 col-md-9">'
                    "<h3>SUPERDIVISIÓN MASCULINA - Temporada 2024-2025</h3>"
                    '<table class="table table-sm"><tr><td>JORNADAS</td></tr></table>'
                    "</div></body></html>"
                ),
                headers=headers,
            )
        return httpx.Response(404, text="Not Found")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValueError, match="non-empty"):
            await discover_spain(client, seasons=[])
        with pytest.raises(
            ApiPayloadError, match="0 standings played_ties and 0 match sheets"
        ):
            await discover_spain(client, seasons=["2024-2025"])


def test_compute_jornada_stats_and_nonzero_score_helpers() -> None:
    payload = {
        "ties": [
            {
                "tie_state": "Finished",
                "tie_date_local": "2026-10-02",
                "rubbers": [
                    {
                        "rubber_number": 1,
                        "home_sets_won": 3,
                        "away_sets_won": 1,
                        "games": [[11, 7], [9, 11], [11, 5], [11, 8]],
                    },
                    {
                        "rubber_number": 2,
                        "home_sets_won": 0,
                        "away_sets_won": 3,
                        "games": [[5, 11], [6, 11], [7, 11]],
                    },
                    # Unscored lineup stub MUST NOT count as a played rubber!
                    {
                        "rubber_number": 3,
                        "home_sets_won": 0,
                        "away_sets_won": "0",
                        "games": [],
                    },
                ],
            },
            {
                "tie_state": "Cancelled",
                "tie_date_local": "2026-10-01",
                "rubbers": [],
            },
            {
                "tie_state": "Walkover",
                "tie_date_local": "2026-10-03",
                "rubbers": [],
            },
            {
                "tie_state": "Scheduled",
                "tie_date_local": "2026-10-20",
                "rubbers": [],
            },
            {
                "tie_state": "Scheduled",
                "tie_date_local": "2026-10-15",
                "rubbers": [],
            },
        ]
    }
    received, rubbers, unplayed, min_unplayed, max_tie = compute_jornada_stats(payload)
    assert received == 5
    assert rubbers == 2
    # ONLY 'Scheduled' counts as unplayed (NEVER 'Cancelled' or 'Walkover')!
    assert unplayed == 2
    assert min_unplayed == date(2026, 10, 15)
    assert max_tie == date(2026, 10, 20)

    for unscored in (None, "", " ", "-", "0", "00", "0" * 5000, 0, False, True):
        assert has_nonzero_score(unscored) is False
    for scored in (1, 4, "3", "11", "0001"):
        assert has_nonzero_score(scored) is True


def test_collector_check_payload_validators() -> None:
    jkey = SpainJornadaKey("2026-2027", 1, "MQ==", 0, "S", "M", 1, 2026, "MTI=", True)
    jchk = check_jornada_payload(
        jkey,
        {
            "season": "2026-2027",
            "liga_id": 1,
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "jornada": 1,
            "ties": [
                {
                    "home_team_id": 24,
                    "away_team_id": 9,
                    "tie_state": "Scheduled",
                    "rubbers": [],
                }
            ],
        },
    )
    assert jchk.error is None
    assert jchk.received_count == 1
    with pytest.raises(PayloadShapeError):
        check_jornada_payload(jkey, {"season": "2025-2026"})

    tkey = SpainTeamKey("2025-2026", 24, "MTE=")
    assert (
        check_team_payload(
            tkey, {"season": "2025-2026", "team_id": 24, "roster": []}
        ).error
        is None
    )
    bad_team_chk = check_team_payload(
        tkey,
        {
            "season": "2025-2026",
            "team_id": 24,
            "roster": [{"lic": "²", "raw_name": "X"}],
        },
    )
    assert bad_team_chk.error is not None
    assert "invalid lic" in bad_team_chk.error

    rkey = SpainRankingsKey("2025-2026", 1, "MQ==", 0, "S", "M", expect_non_empty=True)
    rchk = check_rankings_payload(
        rkey,
        {
            "season": "2025-2026",
            "liga_id": 1,
            "grupo": 0,
            "subgrupo": "S",
            "sexo": "M",
            "players": [],
        },
    )
    assert rchk.error is not None
    assert "rankings empty" in rchk.error

    lkey = SpainListaparKey("2025-2026", date(2025, 9, 29))
    assert (
        check_listapar_payload(
            lkey,
            {"season": "2025-2026", "lunes_semana": "2025-09-29", "ties": []},
        ).error
        is None
    )

    pkey = SpainPlayerHistoryKey("2025-2026", "35449", 2025, "MTE=")
    pchk = check_player_history_payload(
        pkey,
        {
            "season": "2025-2026",
            "lic": "35449",
            "tempo_b64": "MTE=",
            "rubbers": [
                {
                    "slot_abc": "A",
                    "slot_xyz": "Y",
                    "abc_lic": "35449",
                    "xyz_lic": "2856",
                    "games": [[11, 7], [11, 8], [11, 9]],
                }
            ],
        },
    )
    assert pchk.error is None
    assert pchk.received_count == 1


def _spain_season_html(
    *,
    dropdown_seasons: list[str],
    has_divisions: bool = True,
) -> str:
    links = "".join(
        f'<a class="dropdown-item" href="../{s}">{s}</a>' for s in dropdown_seasons
    )
    div_link = (
        '<a href="view.php?liga=MQ==&amp;grupo=0&amp;subgrupo=S'
        '&amp;jornada=0&amp;sexo=M">SUPERDIVISIÓN MASCULINA</a>'
        if has_divisions
        else ""
    )
    return (
        f'<html><body><nav class="navbar">{links}</nav>'
        '<div class="col-12 col-md-9"><div class="container principal">'
        f"{div_link}</div></div></body></html>"
    )


def _spain_overview_html(season: str, *, tempo_b64: str = "MTI=") -> str:
    return (
        '<html><body><div class="col-12 col-md-9">'
        f"<h3>SUPERDIVISIÓN MASCULINA - Temporada {season}</h3>"
        '<table class="table table-striped">'
        "<tr><th></th><th>EQUIPO</th><th>EJ</th></tr>"
        f'<tr><td>1</td><td><a href="view.php?eqdat=24&amp;tempo={tempo_b64}">'
        "PRIEGO</a></td><td>10</td></tr></table>"
        '<table class="table table-sm">'
        '<tr><td>JORNADAS</td><td><a href="#">1</a></td></tr></table>'
        "</div></body></html>"
    )


def _spain_jornada_with_tie_html() -> str:
    return (
        '<html><body><div class="col-12 col-md-9">'
        '<table class="table table-sm"><tr>'
        '<td colspan="2">25/02/2026<br/>17:30</td>'
        '<td><a href="?eqdat=1348">SANSE</a></td><td>0</td><td>4</td>'
        '<td><a href="?eqdat=24">PRIEGO</a></td>'
        "</tr></table></div></body></html>"
    )


def test_candidate_fallback_seasons_orders_known_and_calendar() -> None:
    """Fallback seed ordering puts known_current first and never regresses below it."""
    assert _candidate_fallback_seasons(
        start_season=2021,
        known_current_season="2026-2027",
        today=date(2027, 1, 2),
    ) == ["2026-2027", "2027-2028"]
    assert _candidate_fallback_seasons(
        start_season=2021,
        known_current_season=None,
        today=date(2026, 9, 15),
    ) == ["2026-2027", "2025-2026", "2024-2025"]
    assert _candidate_fallback_seasons(
        start_season=2026,
        known_current_season="2025-2026",
        today=date(2027, 1, 2),
    ) == ["2026-2027", "2027-2028"]


@pytest.mark.parametrize("root_mode", ["503", "timeout", "200_error_html"])
async def test_discover_spain_root_fallback_and_rollover_promotion(
    root_mode: str,
) -> None:
    """When root ``/`` fails with 503, timeout, or 200 HTML, probe and promote newer."""
    headers = {"Content-Type": "text/html; charset=utf-8"}
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        seen_paths.append(path)

        if path == "/":
            if root_mode == "timeout":
                raise httpx.ReadTimeout("timed out", request=request)
            if root_mode == "200_error_html":
                return httpx.Response(
                    200, text="<html><body>Maintenance</body></html>", headers=headers
                )
            return httpx.Response(
                503, text="Backend fetch failed", headers={"Retry-After": "0"}
            )
        if path == "/2025-2026/":
            # Seed landing page shows 2026-2027 is now live in the dropdown.
            return httpx.Response(
                200,
                text=_spain_season_html(
                    dropdown_seasons=["2024-2025", "2025-2026", "2026-2027"]
                ),
                headers=headers,
            )
        if path == "/2026-2027/":
            return httpx.Response(
                200,
                text=_spain_season_html(
                    dropdown_seasons=["2024-2025", "2025-2026", "2026-2027"]
                ),
                headers=headers,
            )
        if path == "/2025-2026/view.php" and params.get("jornada") == "0":
            return httpx.Response(
                200, text=_spain_overview_html("2025-2026"), headers=headers
            )
        if path == "/2026-2027/view.php" and params.get("jornada") == "0":
            return httpx.Response(
                200, text=_spain_overview_html("2026-2027"), headers=headers
            )
        if path.endswith("/view.php") and params.get("jornada") == "1":
            return httpx.Response(
                200, text=_spain_jornada_with_tie_html(), headers=headers
            )
        return httpx.Response(404, text=f"Not Found: {request.url}")

    progress_lines: list[str] = []
    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        res = await discover_spain(
            client,
            start_season=2024,
            known_current_season="2025-2026",
            skip_seasons={"2024-2025"},
            today=date(2026, 9, 10),
            on_progress=progress_lines.append,
        )

    assert res.current_season == "2026-2027"
    assert res.discovered_seasons == ("2025-2026", "2026-2027")
    assert res.skipped_seasons == ("2024-2025",)
    assert "/2024-2025/" not in seen_paths
    assert any("Root redirect unavailable" in line for line in progress_lines)
    assert any("discovering 2 seasons" in line for line in progress_lines)
    assert seen_paths.count("/") == 1
    by_season = {d.season: d for d in res.divisions}
    assert by_season["2025-2026"].is_current_season is False
    assert by_season["2026-2027"].is_current_season is True


async def test_discover_spain_skip_never_skips_current_or_explicit_seasons() -> None:
    """Current season and explicit ``--seasons`` are never skipped."""
    headers = {"Content-Type": "text/html; charset=utf-8"}
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = request.url.params
        seen_paths.append(path)
        if path == "/":
            return httpx.Response(302, headers={"Location": "/2026-2027/"})
        if path in {"/2024-2025/", "/2025-2026/", "/2026-2027/"}:
            return httpx.Response(
                200,
                text=_spain_season_html(
                    dropdown_seasons=["2024-2025", "2025-2026", "2026-2027"]
                ),
                headers=headers,
            )
        if path.endswith("/view.php") and params.get("jornada") == "0":
            season = path.strip("/").split("/")[0]
            return httpx.Response(
                200, text=_spain_overview_html(season), headers=headers
            )
        if path.endswith("/view.php") and params.get("jornada") == "1":
            return httpx.Response(
                200, text=_spain_jornada_with_tie_html(), headers=headers
            )
        return httpx.Response(404, text="Not Found")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        # Even if 2026-2027 is in skip_seasons, current_season is still fetched.
        res_all = await discover_spain(
            client,
            start_season=2024,
            skip_seasons={"2024-2025", "2025-2026", "2026-2027"},
        )
        assert res_all.discovered_seasons == ("2026-2027",)
        assert res_all.skipped_seasons == ("2024-2025", "2025-2026")
        assert "/2024-2025/" not in seen_paths
        assert "/2025-2026/" not in seen_paths

        # Explicit --seasons ignores skip_seasons.
        res_explicit = await discover_spain(
            client,
            seasons=["2024-2025"],
            start_season=2024,
            skip_seasons={"2024-2025"},
        )
        assert res_explicit.discovered_seasons == ("2024-2025",)
        assert res_explicit.skipped_seasons == ()
        assert "/2024-2025/" in seen_paths


async def test_discover_spain_root_fallback_errors_and_unready_newest() -> None:
    """4xx root errors are not swallowed; unready newest season keeps seed."""
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def handler_403(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Forbidden")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_403),
    ) as client:
        with pytest.raises(ApiRequestError) as caught:
            await discover_spain(client, known_current_season="2026-2027")
        assert caught.value.status_code == 403

    def handler_all_503(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Down", headers={"Retry-After": "0"})

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_all_503),
    ) as client:
        with pytest.raises(ApiRequestError) as caught_503:
            await discover_spain(
                client,
                known_current_season="2026-2027",
                today=date(2027, 1, 2),
            )
        assert caught_503.value.status_code == 503

    # Healthy root 302 followed by landing 503 must NOT fall back to older season.
    seen_after_302: list[str] = []

    def handler_302_then_503(request: httpx.Request) -> httpx.Response:
        seen_after_302.append(request.url.path)
        if request.url.path == "/":
            return httpx.Response(302, headers={"Location": "/2027-2028/"})
        return httpx.Response(503, text="Down", headers={"Retry-After": "0"})

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_302_then_503),
    ) as client:
        with pytest.raises(ApiRequestError) as caught_landing:
            await discover_spain(
                client,
                known_current_season="2026-2027",
                today=date(2027, 9, 10),
            )
        assert caught_landing.value.status_code == 503
    assert "/2026-2027/" not in seen_after_302

    # Root 503 + known_current 503 must NOT regress backwards to 2025-2026.
    seen_no_regress: list[str] = []

    def handler_no_regress(request: httpx.Request) -> httpx.Response:
        seen_no_regress.append(request.url.path)
        if request.url.path == "/2025-2026/":
            return httpx.Response(
                200,
                text=_spain_season_html(dropdown_seasons=["2025-2026", "2026-2027"]),
                headers=headers,
            )
        return httpx.Response(503, text="Down", headers={"Retry-After": "0"})

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_no_regress),
    ) as client:
        with pytest.raises(ApiRequestError) as caught_no_reg:
            await discover_spain(
                client,
                known_current_season="2026-2027",
                today=date(2027, 1, 2),
            )
        assert caught_no_reg.value.status_code == 503
    assert "/2025-2026/" not in seen_no_regress

    # Unfiltered run (seasons=None): newest 2027-2028 returns 404 or 0 divisions
    # -> keep 2026-2027 and drop unready 2027-2028 from all_seasons cleanly.
    for unready_mode in ("404", "empty_divs"):

        def handler_unready_newest(
            request: httpx.Request, *, _mode: str = unready_mode
        ) -> httpx.Response:
            path = request.url.path
            params = request.url.params
            if path == "/":
                return httpx.Response(503, text="Down", headers={"Retry-After": "0"})
            if path == "/2026-2027/":
                return httpx.Response(
                    200,
                    text=_spain_season_html(
                        dropdown_seasons=["2026-2027", "2027-2028"]
                    ),
                    headers=headers,
                )
            if path == "/2027-2028/":
                if _mode == "empty_divs":
                    return httpx.Response(
                        200,
                        text=_spain_season_html(
                            dropdown_seasons=["2026-2027", "2027-2028"],
                            has_divisions=False,
                        ),
                        headers=headers,
                    )
                return httpx.Response(404, text="Not ready")
            if path == "/2026-2027/view.php" and params.get("jornada") == "0":
                return httpx.Response(
                    200, text=_spain_overview_html("2026-2027"), headers=headers
                )
            if path == "/2026-2027/view.php" and params.get("jornada") == "1":
                return httpx.Response(
                    200, text=_spain_jornada_with_tie_html(), headers=headers
                )
            return httpx.Response(404, text="Not Found")

        async with SpainClient(
            settings=_test_settings(),
            transport=httpx.MockTransport(handler_unready_newest),
        ) as client:
            res = await discover_spain(
                client,
                start_season=2026,
                known_current_season="2026-2027",
                today=date(2027, 1, 2),
            )
        assert res.current_season == "2026-2027"
        assert res.discovered_seasons == ("2026-2027",)

    # Invalid known_current_season / skip_seasons fail fast with ValueError.
    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_403),
    ) as client:
        with pytest.raises(ValueError, match="season"):
            await discover_spain(client, known_current_season="not-a-season")
        with pytest.raises(ValueError, match="season"):
            await discover_spain(client, skip_seasons={"2025-2027"})
