"""Unit tests for Spain RFETM route builders, validators, and async HTTP client."""

from __future__ import annotations

from datetime import date, datetime

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.spain_api import (
    SpainClient,
    validate_root_season_redirect,
)
from tt_stats.core.clients.spain_routes import (
    DEFAULT_SPAIN_USER_AGENT,
    SPAIN_BASE_URL,
    decode_spain_liga_code,
    encode_spain_liga_id,
    get_spain_division_jornada_route,
    get_spain_listapar_init_route,
    get_spain_listapar_week_route,
    get_spain_player_history_route,
    get_spain_rankings_route,
    get_spain_root_route,
    get_spain_season_landing_route,
    get_spain_team_route,
    validate_spain_collection_mode,
    validate_spain_grupo,
    validate_spain_jornada,
    validate_spain_lic,
    validate_spain_liga_code,
    validate_spain_liga_id,
    validate_spain_lunes_semana,
    validate_spain_season,
    validate_spain_sexo,
    validate_spain_start_year,
    validate_spain_subgrupo,
    validate_spain_team_id,
    validate_spain_tempo_b64,
)
from tt_stats.core.config import Settings


def _test_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "postgres_password": "test",
        "max_retry_attempts": 1,
        "request_jitter_seconds": 0.0,
        "spain_max_concurrent_requests": 3,
        "spain_min_request_interval_seconds": 0.0,
        "spain_start_season": 2021,
        "spain_user_agent": DEFAULT_SPAIN_USER_AGENT,
        "user_agent": None,
        "verify_ssl": True,
        "log_to_file": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_route_validators_accept_valid_and_reject_bad_inputs() -> None:
    assert validate_spain_season("2025-2026") == ("2025-2026", 2025)
    assert validate_spain_season("2100-2101") == ("2100-2101", 2100)
    assert validate_spain_start_year(2021) == 2021
    assert decode_spain_liga_code("MQ==") == 1
    assert decode_spain_liga_code("MTE=") == 11
    assert decode_spain_liga_code("MTI=") == 12
    assert encode_spain_liga_id(1) == "MQ=="
    assert encode_spain_liga_id(11) == "MTE="
    assert encode_spain_liga_id(12) == "MTI="
    assert validate_spain_liga_id(11) == 11
    assert validate_spain_liga_code("MQ==") == "MQ=="
    assert validate_spain_liga_code("Mg==", require_in_scope=False) == "Mg=="
    assert validate_spain_grupo(0) == 0
    assert validate_spain_subgrupo("S") == "S"
    assert validate_spain_subgrupo("") == ""
    assert validate_spain_sexo("m") == "M"
    assert validate_spain_sexo("F") == "F"
    assert validate_spain_jornada(1) == 1
    assert validate_spain_jornada(0, allow_zero=True) == 0
    assert validate_spain_team_id(10759) == 10759
    assert validate_spain_tempo_b64("MTE=") == "MTE="
    assert validate_spain_lic("17121") == "17121"
    assert validate_spain_lunes_semana(date(2025, 9, 29)) == "2025-09-29"
    assert validate_spain_lunes_semana("2025-09-29") == "2025-09-29"
    assert validate_spain_collection_mode("jornada") == "jornada"
    assert validate_spain_collection_mode("player_reconstruct") == "player_reconstruct"

    for bad_season in ("2020-2021", "2025-2027", "2025/2026", "abc"):
        with pytest.raises(ValueError, match="season"):
            validate_spain_season(bad_season)
    with pytest.raises(ValueError, match="start year"):
        validate_spain_start_year(True)
    with pytest.raises(ValueError, match="liga_id"):
        validate_spain_liga_id(2)
    with pytest.raises(ValueError, match="Out-of-scope"):
        validate_spain_liga_code("Mg==")
    assert decode_spain_liga_code("not-b64!!!") is None
    with pytest.raises(ValueError, match="grupo"):
        validate_spain_grupo(True)
    with pytest.raises(ValueError, match="subgrupo"):
        validate_spain_subgrupo("S&bad=1")
    with pytest.raises(ValueError, match="sexo"):
        validate_spain_sexo("X")
    with pytest.raises(ValueError, match="jornada"):
        validate_spain_jornada(0)
    with pytest.raises(ValueError, match="team_id"):
        validate_spain_team_id(False)
    with pytest.raises(ValueError, match="tempo_b64"):
        validate_spain_tempo_b64("bad tempo!")
    with pytest.raises(ValueError, match="lic"):
        validate_spain_lic("17121abc")
    with pytest.raises(ValueError, match=r"day is out of range|lunes_semana"):
        validate_spain_lunes_semana("2025-02-30")
    with pytest.raises(ValueError, match="expected date, got datetime"):
        validate_spain_lunes_semana(datetime(2025, 9, 29, 10, 0))
    with pytest.raises(ValueError, match="collection_mode"):
        validate_spain_collection_mode("other")


def test_route_builders_construct_expected_rfetm_urls_and_params() -> None:
    assert get_spain_root_route()["url"] == f"{SPAIN_BASE_URL}/"
    assert get_spain_season_landing_route("2026-2027")["url"] == (
        f"{SPAIN_BASE_URL}/2026-2027/"
    )
    jor = get_spain_division_jornada_route(
        season="2021-2022",
        liga_code="MTE=",
        grupo=0,
        subgrupo="S",
        jornada=11,
        sexo="M",
    )
    assert jor["url"] == f"{SPAIN_BASE_URL}/2021-2022/view.php"
    assert jor["params"] == {
        "liga": "MTE=",
        "grupo": "0",
        "subgrupo": "S",
        "jornada": "11",
        "sexo": "M",
    }

    team = get_spain_team_route(season="2025-2026", team_id=24, tempo_b64="MTE=")
    assert team["params"] == {"eqdat": "24", "tempo": "MTE="}

    rk = get_spain_rankings_route(
        season="2025-2026",
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="F",
    )
    assert rk["params"] == {
        "op": "rk",
        "liga": "MQ==",
        "grupo": "0",
        "subgrupo": "S",
        "jornada": "0",
        "sexo": "F",
    }

    lp_init = get_spain_listapar_init_route(season="2025-2026")
    assert lp_init["params"] == {"listapar": "par"}

    lp_wk = get_spain_listapar_week_route(
        season="2025-2026", lunes_semana=date(2025, 9, 29)
    )
    assert lp_wk["method"] == "POST"
    assert lp_wk["params"] == {"listapar": "par"}
    assert lp_wk["data"] == {"lunes_semana": "2025-09-29"}

    ph = get_spain_player_history_route(
        season="2025-2026", lic="17121", tempo_b64="MTE="
    )
    assert ph["params"] == {"jugador": "17121", "tempo": "MTE="}


def test_root_redirect_validator_enforces_same_host_and_season_path() -> None:
    req = httpx.Request("GET", f"{SPAIN_BASE_URL}/")
    ok_abs = httpx.Response(
        302,
        headers={"Location": "https://resultados.rfetm.es/2026-2027/"},
        request=req,
    )
    assert validate_root_season_redirect(ok_abs) == "2026-2027"

    ok_rel = httpx.Response(302, headers={"Location": "/2026-2027/"}, request=req)
    assert validate_root_season_redirect(ok_rel) == "2026-2027"

    bad_host = httpx.Response(
        302,
        headers={"Location": "https://rfetm.es/resultados/2026-2027/"},
        request=req,
    )
    with pytest.raises(ApiPayloadError, match="off-host"):
        validate_root_season_redirect(bad_host)

    bad_scheme = httpx.Response(
        302,
        headers={"Location": "http://resultados.rfetm.es/2026-2027/"},
        request=req,
    )
    with pytest.raises(ApiPayloadError, match="off-host"):
        validate_root_season_redirect(bad_scheme)

    bad_path = httpx.Response(
        302,
        headers={"Location": "https://resultados.rfetm.es/descargardescarga/"},
        request=req,
    )
    with pytest.raises(ApiPayloadError, match="Unexpected Spain root redirect path"):
        validate_root_season_redirect(bad_path)

    non_redirect = httpx.Response(200, text="<html></html>", request=req)
    with pytest.raises(ApiPayloadError, match="Expected redirect"):
        validate_root_season_redirect(non_redirect)

    bad_url = httpx.Response(
        302,
        headers={"Location": "https://resultados.rfetm.es:badport/2026-2027/"},
        request=req,
    )
    with pytest.raises(ApiPayloadError, match="Malformed Spain root redirect"):
        validate_root_season_redirect(bad_url)


async def test_client_host_allowlist_and_strict_utf8_decoding() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/":
            return httpx.Response(302, headers={"Location": "/2026-2027/"})
        if path == "/2026-2027/":
            return httpx.Response(
                200,
                content="<html><body>Superdivisión</body></html>".encode(),
                headers={"Content-Type": "text/html; charset=utf-8"},
            )
        if path == "/2025-2026/":
            return httpx.Response(
                200,
                content=b"%PDF-1.4 fake",
                headers={"Content-Type": "application/pdf"},
            )
        if path == "/2024-2025/":
            return httpx.Response(
                200,
                content=b"<html><body>\xff\xfe bad utf8</body></html>",
                headers={"Content-Type": "text/html; charset=utf-8"},
            )
        if path == "/2023-2024/":
            return httpx.Response(
                200,
                content=b"<html><body>latin1</body></html>",
                headers={"Content-Type": "text/html; charset=iso-8859-1"},
            )
        if path == "/2022-2023/":
            return httpx.Response(302, headers={"Location": "/2026-2027/"})
        if path == "/2021-2022/":
            return httpx.Response(
                200,
                content=b"<html><body>ok</body></html>",
                headers={"Content-Type": "   "},
            )
        return httpx.Response(404, text="Not Found")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert (await client.fetch_current_season()).data == "2026-2027"
        assert "Superdivisión" in str(
            (await client.fetch_season_landing("2026-2027")).data
        )

        with pytest.raises(ApiPayloadError, match="Content-Type"):
            await client.fetch_season_landing("2025-2026")
        with pytest.raises(ApiPayloadError, match="strictly as UTF-8"):
            await client.fetch_season_landing("2024-2025")
        with pytest.raises(ApiPayloadError, match="Unsupported Spain HTML charset"):
            await client.fetch_season_landing("2023-2024")
        with pytest.raises(ApiPayloadError, match="Unexpected redirect"):
            await client.fetch_season_landing("2022-2023")
        with pytest.raises(ApiPayloadError, match="Blank Spain Content-Type"):
            await client.fetch_season_landing("2021-2022")

        # Direct off-host, HTTP, non-443, and /descargardescarga calls are blocked.
        for bad_url in (
            "https://rfetm.es/resultados/2026-2027/",
            "https://clubs.rfetm.es/ligas/partido/1/imprimir/acta",
            "http://resultados.rfetm.es/2026-2027/",
            "https://resultados.rfetm.es:8443/2026-2027/",
            "https://resultados.rfetm.es/descargardescarga/file.pdf",
        ):
            with pytest.raises(ApiRequestError, match="Blocked"):
                await client._get_spain_html(url=bad_url)


async def test_client_config_validation_user_agent_and_rate_limit_hooks() -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        SpainClient(settings=_test_settings(), max_concurrent_requests=0)
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        SpainClient(settings=_test_settings(), max_concurrent_requests=True)
    with pytest.raises(ValueError, match="min_request_interval_seconds"):
        SpainClient(settings=_test_settings(), min_request_interval_seconds=-0.5)

    for bad_ua in (
        "Bad\r\nHeader",
        "Bad\x00Agent",
        " LeadingSpace",
        "NonAscii-España",
    ):
        with pytest.raises(ValueError, match="Invalid user_agent"):
            SpainClient(settings=_test_settings(spain_user_agent=bad_ua))

    def handler_429(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "12"}, text="Slow down")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_429),
        min_request_interval_seconds=0.3,
    ) as client:
        assert client.min_request_interval_seconds == 0.3
        with pytest.raises(ApiRequestError) as exc_info:
            await client.fetch_season_landing("2026-2027")
        assert exc_info.value.status_code == 429
        assert client._next_request_at > 0.0

    def handler_503(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"Retry-After": "7"}, text="Busy")

    async with SpainClient(
        settings=_test_settings(),
        transport=httpx.MockTransport(handler_503),
        min_request_interval_seconds=0.0,
    ) as client_503:
        with pytest.raises(ApiRequestError) as exc_503:
            await client_503.fetch_season_landing("2026-2027")
        assert exc_503.value.status_code == 503
        assert client_503._next_request_at > 0.0
