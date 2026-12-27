"""Route builders and strict validators for Spain RFETM (``resultados.rfetm.es``)."""

from __future__ import annotations

import base64
import binascii
import re
from datetime import date, datetime
from typing import Any, Literal

SPAIN_HOST = "resultados.rfetm.es"
SPAIN_BASE_URL = f"https://{SPAIN_HOST}"
SPAIN_ROOT_URL = f"{SPAIN_BASE_URL}/"

MIN_SPAIN_SEASON_YEAR = 2021
MAX_SPAIN_SEASON_YEAR = 2100
MAX_SPAIN_TEAM_ID = 999_999_999

SPAIN_SUPERDIVISION_LIGA_IDS: frozenset[int] = frozenset({1, 11, 12})

DEFAULT_SPAIN_USER_AGENT = (
    "PingPongStats/1.0 (+https://github.com/mdannegarn/table-tennis-analytics)"
)

SpainSexo = Literal["M", "F"]
SpainCollectionMode = Literal["jornada", "player_reconstruct"]

_SEASON_RE = re.compile(r"^(20[0-9]{2}|2100)-(20[0-9]{2}|210[01])$", re.ASCII)
_B64_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/=]{1,24}$", re.ASCII)
_SUBGRUPO_RE = re.compile(r"^[A-Za-z0-9]{1,8}$", re.ASCII)
_LIC_RE = re.compile(r"^[0-9]{1,12}$", re.ASCII)
_ISO_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$", re.ASCII)

_SPAIN_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "es-ES,es;q=0.9,en-US;q=0.8,en;q=0.7",
}


def validate_spain_season(season: str) -> tuple[str, int]:
    """Validate a ``YYYY-YYYY`` RFETM season and return ``(season, start_year)``."""
    if not isinstance(season, str):
        raise ValueError(f"Invalid Spain season: {season!r}")
    cleaned = season.strip()
    match = _SEASON_RE.fullmatch(cleaned)
    if match is None:
        raise ValueError(f"Invalid Spain season (expected YYYY-YYYY): {season!r}")
    start_year = int(match.group(1))
    end_year = int(match.group(2))
    if end_year != start_year + 1 or not (
        MIN_SPAIN_SEASON_YEAR <= start_year <= MAX_SPAIN_SEASON_YEAR
    ):
        raise ValueError(f"Invalid Spain season range: {season!r}")
    return (cleaned, start_year)


def validate_spain_start_year(year: int) -> int:
    """Validate a Spain season start year (rejecting booleans)."""
    if (
        isinstance(year, bool)
        or not isinstance(year, int)
        or not (MIN_SPAIN_SEASON_YEAR <= year <= MAX_SPAIN_SEASON_YEAR)
    ):
        raise ValueError(f"Invalid Spain start year: {year!r}")
    return year


def decode_spain_liga_code(liga_code: str) -> int | None:
    """Decode an RFETM base64 ``liga=`` token (``'MQ=='`` -> ``1``), or ``None``."""
    if not isinstance(liga_code, str):
        return None
    cleaned = liga_code.strip()
    if _B64_TOKEN_RE.fullmatch(cleaned) is None:
        return None
    padded = cleaned + ("=" * ((4 - len(cleaned) % 4) % 4))
    try:
        decoded_bytes = base64.b64decode(padded, validate=True)
        decoded_str = decoded_bytes.decode("ascii").strip()
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if not decoded_str.isdigit():
        return None
    value = int(decoded_str)
    return value if value > 0 else None


def encode_spain_liga_id(liga_id: int) -> str:
    """Encode an integer ``liga_id`` into RFETM's base64 ``liga=`` query token."""
    validated = validate_spain_liga_id(liga_id)
    return base64.b64encode(str(validated).encode("ascii")).decode("ascii")


def validate_spain_liga_id(liga_id: int) -> int:
    """Validate an in-scope RFETM Superdivision ``liga_id`` (``1``, ``11``, ``12``)."""
    if (
        isinstance(liga_id, bool)
        or not isinstance(liga_id, int)
        or liga_id not in SPAIN_SUPERDIVISION_LIGA_IDS
    ):
        raise ValueError(f"Invalid Spain Superdivision liga_id: {liga_id!r}")
    return liga_id


def validate_spain_liga_code(liga_code: str, *, require_in_scope: bool = True) -> str:
    """Validate an RFETM base64 ``liga_code`` parameter."""
    if not isinstance(liga_code, str):
        raise ValueError(f"Invalid Spain liga_code: {liga_code!r}")
    cleaned = liga_code.strip()
    decoded = decode_spain_liga_code(cleaned)
    if decoded is None:
        raise ValueError(f"Invalid Spain base64 liga_code: {liga_code!r}")
    if require_in_scope and decoded not in SPAIN_SUPERDIVISION_LIGA_IDS:
        raise ValueError(
            f"Out-of-scope Spain liga_code {liga_code!r} (liga_id={decoded})"
        )
    return cleaned


def validate_spain_grupo(grupo: int) -> int:
    """Validate an RFETM ``grupo`` integer (``0..99``, rejecting booleans)."""
    if isinstance(grupo, bool) or not isinstance(grupo, int) or not (0 <= grupo <= 99):
        raise ValueError(f"Invalid Spain grupo: {grupo!r}")
    return grupo


def validate_spain_subgrupo(subgrupo: str) -> str:
    """Validate an RFETM ``subgrupo`` token (empty string or short ASCII token)."""
    if not isinstance(subgrupo, str):
        raise ValueError(f"Invalid Spain subgrupo: {subgrupo!r}")
    cleaned = subgrupo.strip()
    if not cleaned:
        return ""
    if _SUBGRUPO_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid Spain subgrupo: {subgrupo!r}")
    return cleaned


def validate_spain_sexo(sexo: str) -> SpainSexo:
    """Validate an RFETM ``sexo`` code (``'M'`` or ``'F'``)."""
    if not isinstance(sexo, str):
        raise ValueError(f"Invalid Spain sexo: {sexo!r}")
    cleaned = sexo.strip().upper()
    if cleaned == "M":
        return "M"
    if cleaned == "F":
        return "F"
    raise ValueError(f"Invalid Spain sexo (expected 'M' or 'F'): {sexo!r}")


def validate_spain_jornada(jornada: int, *, allow_zero: bool = False) -> int:
    """Validate an RFETM ``jornada`` (``1..99``, or ``0..99`` if ``allow_zero``)."""
    lower = 0 if allow_zero else 1
    if (
        isinstance(jornada, bool)
        or not isinstance(jornada, int)
        or not (lower <= jornada <= 99)
    ):
        raise ValueError(f"Invalid Spain jornada: {jornada!r}")
    return jornada


def validate_spain_team_id(team_id: int) -> int:
    """Validate a positive 32-bit-safe RFETM club ``team_id`` (``eqdat``/``equipo``)."""
    if (
        isinstance(team_id, bool)
        or not isinstance(team_id, int)
        or not (1 <= team_id <= MAX_SPAIN_TEAM_ID)
    ):
        raise ValueError(f"Invalid Spain team_id: {team_id!r}")
    return team_id


def validate_spain_tempo_b64(tempo_b64: str) -> str:
    """Validate an RFETM base64 ``tempo=`` parameter."""
    if not isinstance(tempo_b64, str):
        raise ValueError(f"Invalid Spain tempo_b64: {tempo_b64!r}")
    cleaned = tempo_b64.strip()
    if _B64_TOKEN_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid Spain tempo_b64: {tempo_b64!r}")
    return cleaned


def validate_spain_lic(lic: str) -> str:
    """Validate an RFETM numeric player license ID (1-12 ASCII digits)."""
    if not isinstance(lic, str):
        raise ValueError(f"Invalid Spain lic: {lic!r}")
    cleaned = lic.strip()
    if _LIC_RE.fullmatch(cleaned) is None:
        raise ValueError(f"Invalid Spain lic: {lic!r}")
    return cleaned


def validate_spain_lunes_semana(value: date | str) -> str:
    """Validate an RFETM ``lunes_semana`` date and return ISO ``YYYY-MM-DD``."""
    if isinstance(value, datetime):
        raise ValueError(
            f"Invalid Spain lunes_semana (expected date, got datetime): {value!r}"
        )
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        raise ValueError(f"Invalid Spain lunes_semana: {value!r}")
    cleaned = value.strip()
    match = _ISO_DATE_RE.fullmatch(cleaned)
    if match is None:
        raise ValueError(f"Invalid Spain lunes_semana (expected YYYY-MM-DD): {value!r}")
    parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return parsed.isoformat()


def validate_spain_collection_mode(value: str) -> SpainCollectionMode:
    """Validate ``division_targets.collection_mode``."""
    if value == "jornada":
        return "jornada"
    if value == "player_reconstruct":
        return "player_reconstruct"
    raise ValueError(f"Invalid Spain collection_mode: {value!r}")


def _validate_user_agent(user_agent: str) -> str:
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return user_agent


def _build_spain_headers(
    user_agent: str,
    *,
    referer: str | None = None,
) -> dict[str, str]:
    ua = _validate_user_agent(user_agent)
    headers = {**_SPAIN_HTML_HEADERS, "user-agent": ua}
    if referer is not None:
        headers["referer"] = referer
    return headers


def get_spain_root_route(
    *,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET https://resultados.rfetm.es/`` (current-season 302 redirect)."""
    return {
        "method": "GET",
        "url": SPAIN_ROOT_URL,
        "headers": _build_spain_headers(user_agent),
    }


def get_spain_season_landing_route(
    season: str,
    *,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET https://resultados.rfetm.es/{season}/``."""
    validated_season, _ = validate_spain_season(season)
    return {
        "method": "GET",
        "url": f"{SPAIN_BASE_URL}/{validated_season}/",
        "headers": _build_spain_headers(user_agent, referer=SPAIN_ROOT_URL),
    }


def get_spain_division_jornada_route(
    *,
    season: str,
    liga_code: str,
    grupo: int,
    subgrupo: str,
    jornada: int,
    sexo: str,
    allow_zero: bool = False,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /{season}/view.php?liga=...&grupo=...&jornada=...&sexo=...``."""
    validated_season, _ = validate_spain_season(season)
    validated_liga = validate_spain_liga_code(liga_code)
    validated_grupo = validate_spain_grupo(grupo)
    validated_subgrupo = validate_spain_subgrupo(subgrupo)
    validated_jornada = validate_spain_jornada(jornada, allow_zero=allow_zero)
    validated_sexo = validate_spain_sexo(sexo)

    params: dict[str, str] = {
        "liga": validated_liga,
        "grupo": str(validated_grupo),
    }
    if validated_subgrupo:
        params["subgrupo"] = validated_subgrupo
    params["jornada"] = str(validated_jornada)
    params["sexo"] = validated_sexo

    return {
        "method": "GET",
        "url": f"{SPAIN_BASE_URL}/{validated_season}/view.php",
        "params": params,
        "headers": _build_spain_headers(
            user_agent,
            referer=f"{SPAIN_BASE_URL}/{validated_season}/",
        ),
    }


def get_spain_team_route(
    *,
    season: str,
    team_id: int,
    tempo_b64: str,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /{season}/view.php?eqdat={team_id}&tempo={tempo_b64}``."""
    validated_season, _ = validate_spain_season(season)
    validated_team = validate_spain_team_id(team_id)
    validated_tempo = validate_spain_tempo_b64(tempo_b64)
    return {
        "method": "GET",
        "url": f"{SPAIN_BASE_URL}/{validated_season}/view.php",
        "params": {
            "eqdat": str(validated_team),
            "tempo": validated_tempo,
        },
        "headers": _build_spain_headers(
            user_agent,
            referer=f"{SPAIN_BASE_URL}/{validated_season}/",
        ),
    }


def get_spain_rankings_route(
    *,
    season: str,
    liga_code: str,
    grupo: int,
    subgrupo: str,
    sexo: str,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /{season}/view.php?op=rk&liga=...&jornada=0&sexo=...``."""
    validated_season, _ = validate_spain_season(season)
    validated_liga = validate_spain_liga_code(liga_code)
    validated_grupo = validate_spain_grupo(grupo)
    validated_subgrupo = validate_spain_subgrupo(subgrupo)
    validated_sexo = validate_spain_sexo(sexo)

    params: dict[str, str] = {
        "op": "rk",
        "liga": validated_liga,
        "grupo": str(validated_grupo),
    }
    if validated_subgrupo:
        params["subgrupo"] = validated_subgrupo
    params["jornada"] = "0"
    params["sexo"] = validated_sexo

    return {
        "method": "GET",
        "url": f"{SPAIN_BASE_URL}/{validated_season}/view.php",
        "params": params,
        "headers": _build_spain_headers(
            user_agent,
            referer=f"{SPAIN_BASE_URL}/{validated_season}/",
        ),
    }


def get_spain_listapar_init_route(
    *,
    season: str,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /{season}/view.php?listapar=par`` to discover season weeks."""
    validated_season, _ = validate_spain_season(season)
    return {
        "method": "GET",
        "url": f"{SPAIN_BASE_URL}/{validated_season}/view.php",
        "params": {"listapar": "par"},
        "headers": _build_spain_headers(
            user_agent,
            referer=f"{SPAIN_BASE_URL}/{validated_season}/",
        ),
    }


def get_spain_listapar_week_route(
    *,
    season: str,
    lunes_semana: date | str,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``POST /{season}/view.php?listapar=par`` with ``lunes_semana``."""
    validated_season, _ = validate_spain_season(season)
    validated_week = validate_spain_lunes_semana(lunes_semana)
    url = f"{SPAIN_BASE_URL}/{validated_season}/view.php"
    return {
        "method": "POST",
        "url": url,
        "params": {"listapar": "par"},
        "data": {"lunes_semana": validated_week},
        "headers": _build_spain_headers(
            user_agent,
            referer=f"{url}?listapar=par",
        ),
    }


def get_spain_player_history_route(
    *,
    season: str,
    lic: str,
    tempo_b64: str,
    user_agent: str = DEFAULT_SPAIN_USER_AGENT,
) -> dict[str, Any]:
    """Build ``GET /{season}/view.php?jugador={lic}&tempo={tempo_b64}``."""
    validated_season, _ = validate_spain_season(season)
    validated_lic = validate_spain_lic(lic)
    validated_tempo = validate_spain_tempo_b64(tempo_b64)
    return {
        "method": "GET",
        "url": f"{SPAIN_BASE_URL}/{validated_season}/view.php",
        "params": {
            "jugador": validated_lic,
            "tempo": validated_tempo,
        },
        "headers": _build_spain_headers(
            user_agent,
            referer=f"{SPAIN_BASE_URL}/{validated_season}/",
        ),
    }
