"""Route builders for Polish table tennis leagues (``pzts.pl/rozgrywki-ligowe/``)."""

from typing import Any

PL_SUPERLIGA_BASE_URL = "https://www.pzts.pl"
PL_SUPERLIGA_INDEX_URL = f"{PL_SUPERLIGA_BASE_URL}/rozgrywki-ligowe/"
PL_SUPERLIGA_SEASON_URL_TEMPLATE = (
    f"{PL_SUPERLIGA_BASE_URL}/rozgrywki-ligowe/sezon/{{season_id}}/"
)
PL_SUPERLIGA_LEAGUE_URL = f"{PL_SUPERLIGA_BASE_URL}/rozgrywki-ligowe/liga/"
PL_SUPERLIGA_MATCH_URL = f"{PL_SUPERLIGA_BASE_URL}/rozgrywki-ligowe/mecz/"
PL_SUPERLIGA_TEAM_URL = f"{PL_SUPERLIGA_BASE_URL}/rozgrywki-ligowe/druzyna/"
PL_SUPERLIGA_PLAYER_URL = f"{PL_SUPERLIGA_BASE_URL}/rozgrywki-ligowe/zawodnik/"

MIN_PL_SUPERLIGA_SEASON_YEAR = 2013
MAX_PL_SUPERLIGA_SEASON_YEAR = 2100

DEFAULT_PL_SUPERLIGA_USER_AGENT = (
    "PingPongStats/1.0 (non-commercial table tennis research)"
)

_PL_SUPERLIGA_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "pl,en-US;q=0.9,en;q=0.8",
    "referer": PL_SUPERLIGA_INDEX_URL,
}


def _validate_positive_int_id(value: int | str, *, name: str) -> str:
    """Validate a positive integer ID (rejecting bools, floats, and junk strings)."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name} parameter: {value!r}")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"Invalid {name} parameter: {value!r}")
        return str(value)
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isascii()
        or not value.isdigit()
        or int(value) <= 0
    ):
        raise ValueError(f"Invalid {name} parameter: {value!r}")
    return str(int(value))


def _build_headers(user_agent: str) -> dict[str, str]:
    """Validate ``user_agent`` upfront and build standard PZTS HTML headers."""
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return {
        **_PL_SUPERLIGA_HTML_HEADERS,
        "user-agent": user_agent,
    }


def get_pl_superliga_index_route(
    *,
    user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the PZTS leagues landing page."""
    return {
        "method": "GET",
        "url": PL_SUPERLIGA_INDEX_URL,
        "headers": _build_headers(user_agent),
    }


def get_pl_superliga_season_route(
    season_id: int | str,
    *,
    user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one PZTS season index page."""
    validated_id = _validate_positive_int_id(season_id, name="season_id")
    return {
        "method": "GET",
        "url": PL_SUPERLIGA_SEASON_URL_TEMPLATE.format(season_id=validated_id),
        "headers": _build_headers(user_agent),
    }


def get_pl_superliga_league_route(
    league_id: int | str,
    *,
    user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one PZTS league standings and schedule page."""
    validated_id = _validate_positive_int_id(league_id, name="league_id")
    return {
        "method": "GET",
        "url": PL_SUPERLIGA_LEAGUE_URL,
        "params": {"id": validated_id},
        "headers": _build_headers(user_agent),
    }


def get_pl_superliga_match_route(
    match_id: int | str,
    *,
    user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one PZTS team-tie match protocol page."""
    validated_id = _validate_positive_int_id(match_id, name="match_id")
    return {
        "method": "GET",
        "url": PL_SUPERLIGA_MATCH_URL,
        "params": {"id": validated_id},
        "headers": _build_headers(user_agent),
    }


def get_pl_superliga_team_route(
    team_id: int | str,
    *,
    user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one PZTS club roster and equipment page."""
    validated_id = _validate_positive_int_id(team_id, name="team_id")
    return {
        "method": "GET",
        "url": PL_SUPERLIGA_TEAM_URL,
        "params": {"id": validated_id},
        "headers": _build_headers(user_agent),
    }


def get_pl_superliga_player_route(
    player_id: int | str,
    *,
    user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one PZTS per-season player profile page."""
    validated_id = _validate_positive_int_id(player_id, name="player_id")
    return {
        "method": "GET",
        "url": PL_SUPERLIGA_PLAYER_URL,
        "params": {"id": validated_id},
        "headers": _build_headers(user_agent),
    }
