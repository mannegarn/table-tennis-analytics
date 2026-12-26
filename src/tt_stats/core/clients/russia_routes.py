"""Route builders and validators for Russian table tennis (PLNT and FNTR)."""

from __future__ import annotations

from typing import Any, Literal

PLNT_BASE_URL = "https://plnt.ttfr.ru"
FNTR_BASE_URL = "https://ttfr.ru"

PLNT_CALENDAR_FILTERS_URL = f"{PLNT_BASE_URL}/api/v2/calendar/filters"
PLNT_RESULTS_GET_URL = f"{PLNT_BASE_URL}/api/results/get"

FNTR_API_BASE = f"{FNTR_BASE_URL}/api/fntr"
FNTR_CHAMPIONSHIPS_URL = f"{FNTR_API_BASE}/championship"
FNTR_GAME_PAGE_BASE = f"{FNTR_API_BASE}/v2/game-page"
FNTR_PLAYER_BASE = f"{FNTR_API_BASE}/player"

MIN_RUSSIA_YEAR = 2018
MAX_RUSSIA_YEAR = 2100
MAX_RUSSIA_INT_ID = 999_999_999
DEFAULT_FNTR_MEETINGS_LIMIT = 50
MAX_FNTR_MEETINGS_LIMIT = 50

DEFAULT_RUSSIA_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

FntrStageType = Literal["group", "final"]

_PLNT_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": f"{PLNT_BASE_URL}/",
}

_FNTR_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": f"{FNTR_BASE_URL}/",
}


def validate_russia_year(year: int, *, name: str = "year") -> int:
    """Validate a 4-digit calendar year for Russian competitions (rejecting bools)."""
    if (
        isinstance(year, bool)
        or not isinstance(year, int)
        or not (MIN_RUSSIA_YEAR <= year <= MAX_RUSSIA_YEAR)
    ):
        raise ValueError(f"Invalid Russia {name}: {year!r}")
    return year


def validate_russia_positive_id(value: int, *, name: str = "id") -> int:
    """Validate a positive 32-bit-safe integer identifier (rejecting bools)."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not (1 <= value <= MAX_RUSSIA_INT_ID)
    ):
        raise ValueError(f"Invalid Russia {name}: {value!r}")
    return value


def validate_plnt_sex_id(sex_id: int) -> int:
    """Validate a PLNT sexId (1=Men, 2=Women)."""
    if isinstance(sex_id, bool) or not isinstance(sex_id, int) or sex_id not in (1, 2):
        raise ValueError(f"Invalid PLNT sex_id (expected 1 or 2): {sex_id!r}")
    return sex_id


def parse_plnt_league_ids(raw: str) -> tuple[int, ...]:
    """Parse comma-separated positive PLNT league IDs (e.g. ``'1,2'``)."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Invalid PLNT league_ids setting: {raw!r}")
    parsed: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token or not token.isascii() or not token.isdigit():
            raise ValueError(f"Invalid PLNT league_id token in {raw!r}: {token!r}")
        league_id = validate_russia_positive_id(int(token), name="league_id")
        if league_id not in seen:
            seen.add(league_id)
            parsed.append(league_id)
    if not parsed:
        raise ValueError(f"PLNT league_ids cannot be empty: {raw!r}")
    return tuple(parsed)


def _build_headers(
    user_agent: str,
    *,
    base_headers: dict[str, str] = _FNTR_JSON_HEADERS,
) -> dict[str, str]:
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return {
        **base_headers,
        "user-agent": user_agent,
    }


def get_plnt_calendar_filters_route(
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``plnt.ttfr.ru/api/v2/calendar/filters``."""
    return {
        "method": "GET",
        "url": PLNT_CALENDAR_FILTERS_URL,
        "headers": _build_headers(user_agent, base_headers=_PLNT_JSON_HEADERS),
    }


def get_plnt_results_route(
    season_id: int,
    league_id: int,
    sex_id: int,
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``plnt.ttfr.ru/api/results/get``.

    Uses exact camelCase query parameters ``seasonId``, ``leagueId``, ``sexId``.
    """
    validated_season = validate_russia_positive_id(season_id, name="season_id")
    validated_league = validate_russia_positive_id(league_id, name="league_id")
    validated_sex = validate_plnt_sex_id(sex_id)
    return {
        "method": "GET",
        "url": PLNT_RESULTS_GET_URL,
        "params": {
            "seasonId": str(validated_season),
            "leagueId": str(validated_league),
            "sexId": str(validated_sex),
        },
        "headers": _build_headers(user_agent, base_headers=_PLNT_JSON_HEADERS),
    }


def get_fntr_championships_route(
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``ttfr.ru/api/fntr/championship``."""
    return {
        "method": "GET",
        "url": FNTR_CHAMPIONSHIPS_URL,
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }


def get_fntr_championship_detail_route(
    championship_id: int,
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``ttfr.ru/api/fntr/championship/{id}``."""
    validated_id = validate_russia_positive_id(championship_id, name="championship_id")
    return {
        "method": "GET",
        "url": f"{FNTR_CHAMPIONSHIPS_URL}/{validated_id}",
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }


def get_fntr_participants_route(
    championship_id: int,
    discipline_id: int,
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/championship/{id}/participants?discipline={d}``."""
    validated_champ = validate_russia_positive_id(
        championship_id, name="championship_id"
    )
    validated_disc = validate_russia_positive_id(discipline_id, name="discipline_id")
    return {
        "method": "GET",
        "url": f"{FNTR_CHAMPIONSHIPS_URL}/{validated_champ}/participants",
        "params": {"discipline": str(validated_disc)},
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }


def get_fntr_schedule_route(
    championship_id: int,
    discipline_id: int,
    stage_type: FntrStageType,
    stage_id: int = 0,
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/championship/{id}/schedule``.

    Group stages omit ``stage_id`` (requiring ``stage_id == 0``); final stages
    pass ``stage=final`` and a positive ``stage_id``.
    """
    validated_champ = validate_russia_positive_id(
        championship_id, name="championship_id"
    )
    validated_disc = validate_russia_positive_id(discipline_id, name="discipline_id")
    if stage_type == "group":
        if isinstance(stage_id, bool) or stage_id != 0:
            raise ValueError(
                f"Group stage schedule requires stage_id=0, got {stage_id!r}"
            )
        params = {"discipline": str(validated_disc), "stage": "group"}
    elif stage_type == "final":
        validated_stage = validate_russia_positive_id(stage_id, name="stage_id")
        params = {
            "discipline": str(validated_disc),
            "stage": "final",
            "stage_id": str(validated_stage),
        }
    else:
        raise ValueError(f"Unsupported FNTR stage_type: {stage_type!r}")

    return {
        "method": "GET",
        "url": f"{FNTR_CHAMPIONSHIPS_URL}/{validated_champ}/schedule",
        "params": params,
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }


def get_fntr_game_page_route(
    game_id: int,
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``ttfr.ru/api/fntr/v2/game-page/{game_id}``."""
    validated_id = validate_russia_positive_id(game_id, name="game_id")
    return {
        "method": "GET",
        "url": f"{FNTR_GAME_PAGE_BASE}/{validated_id}",
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }


def get_fntr_player_meetings_route(
    player_id: int,
    year: int,
    *,
    limit: int = DEFAULT_FNTR_MEETINGS_LIMIT,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build GET request for ``/api/fntr/player/{id}/meetings?year=Y&limit=N``."""
    validated_player = validate_russia_positive_id(player_id, name="player_id")
    validated_year = validate_russia_year(year, name="year")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not (1 <= limit <= MAX_FNTR_MEETINGS_LIMIT)
    ):
        raise ValueError(f"Invalid FNTR meetings limit: {limit!r}")
    return {
        "method": "GET",
        "url": f"{FNTR_PLAYER_BASE}/{validated_player}/meetings",
        "params": {"year": str(validated_year), "limit": str(limit)},
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }


def get_fntr_player_route(
    player_id: int,
    *,
    user_agent: str = DEFAULT_RUSSIA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``ttfr.ru/api/fntr/player/{id}``."""
    validated_player = validate_russia_positive_id(player_id, name="player_id")
    return {
        "method": "GET",
        "url": f"{FNTR_PLAYER_BASE}/{validated_player}",
        "headers": _build_headers(user_agent, base_headers=_FNTR_JSON_HEADERS),
    }
