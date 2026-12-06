"""Route builders for the TTBL website and Next.js data endpoints."""

from typing import Any
from urllib.parse import quote

TTBL_BASE_URL = "https://www.ttbl.de"
TTBL_COMPETITIONS: tuple[str, ...] = ("bundesliga", "pokal")
_VALID_COMPETITIONS = frozenset(TTBL_COMPETITIONS)
TTBL_SCHEDULE_CURRENT_URL = (
    f"{TTBL_BASE_URL}/en/bundesliga/gameschedule/current/current/all"
)

DEFAULT_TTBL_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)

_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "en-US,en;q=0.9",
}

_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "referer": f"{TTBL_BASE_URL}/",
}

_FORBIDDEN_SEGMENT_CHARS = frozenset({"/", "\\", "?", "#"})


def _encode_path_segment(value: str, *, name: str) -> str:
    """Validate and percent-encode one URL path segment."""
    if (
        not value
        or value != value.strip()
        or any(ch.isspace() for ch in value)
        or value in {".", ".."}
        or any(ch in _FORBIDDEN_SEGMENT_CHARS for ch in value)
    ):
        raise ValueError(f"Invalid {name} path segment: {value!r}")
    return quote(value, safe="")


def _validate_gameday(gameday: int) -> int:
    """Ensure ``gameday`` is a positive integer (and not a bool)."""
    if isinstance(gameday, bool) or not isinstance(gameday, int) or gameday < 1:
        raise ValueError(f"gameday must be a positive integer, got {gameday!r}")
    return gameday


def validate_ttbl_competition(competition: str) -> str:
    """Ensure ``competition`` is one of the supported TTBL competitions."""
    if competition not in _VALID_COMPETITIONS:
        raise ValueError(
            f"Invalid TTBL competition: {competition!r}; "
            f"expected one of {sorted(_VALID_COMPETITIONS)}"
        )
    return competition


def get_ttbl_season_url(season: str, *, competition: str = "bundesliga") -> str:
    """Return the HTML schedule page URL for a TTBL season slug (e.g. ``2025-2026``)."""
    validated_comp = validate_ttbl_competition(competition)
    encoded_season = _encode_path_segment(season, name="season")
    return (
        f"{TTBL_BASE_URL}/en/{validated_comp}/gameschedule/{encoded_season}/current/all"
    )


def get_ttbl_schedule_route(
    season: str | None = None,
    *,
    competition: str = "bundesliga",
    user_agent: str = DEFAULT_TTBL_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the current or per-season TTBL schedule HTML page."""
    validated_comp = validate_ttbl_competition(competition)
    if season is None:
        url = f"{TTBL_BASE_URL}/en/{validated_comp}/gameschedule/current/current/all"
    else:
        url = get_ttbl_season_url(season, competition=validated_comp)
    return {
        "method": "GET",
        "url": url,
        "headers": {
            **_HTML_HEADERS,
            "user-agent": user_agent,
        },
    }


def get_ttbl_gameday_route(
    build_id: str,
    season: str,
    gameday: int,
    team: str = "all",
    *,
    competition: str = "bundesliga",
    user_agent: str = DEFAULT_TTBL_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one gameday's Next.js ``_next/data`` JSON payload."""
    validated_comp = validate_ttbl_competition(competition)
    encoded_build_id = _encode_path_segment(build_id, name="build_id")
    encoded_season = _encode_path_segment(season, name="season")
    validated_gameday = _validate_gameday(gameday)
    encoded_team = _encode_path_segment(team, name="team")
    url = (
        f"{TTBL_BASE_URL}/_next/data/{encoded_build_id}"
        f"/en/{validated_comp}/gameschedule/{encoded_season}/{validated_gameday}"
        f"/{encoded_team}.json"
    )
    return {
        "method": "GET",
        "url": url,
        "headers": {
            **_JSON_HEADERS,
            "user-agent": user_agent,
        },
    }


def get_ttbl_match_route(
    match_id: str,
    *,
    user_agent: str = DEFAULT_TTBL_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one TTBL match's internal JSON payload."""
    encoded_match_id = _encode_path_segment(match_id, name="match_id")
    return {
        "method": "GET",
        "url": f"{TTBL_BASE_URL}/api/internal/match/{encoded_match_id}",
        "headers": {
            **_JSON_HEADERS,
            "user-agent": user_agent,
        },
    }


def get_ttbl_player_route(
    build_id: str,
    league_player_id: str,
    *,
    user_agent: str = DEFAULT_TTBL_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one TTBL player's ``_next/data`` JSON payload."""
    encoded_build_id = _encode_path_segment(build_id, name="build_id")
    encoded_player_id = _encode_path_segment(league_player_id, name="league_player_id")
    url = (
        f"{TTBL_BASE_URL}/_next/data/{encoded_build_id}"
        f"/en/bundesliga/players/{encoded_player_id}.json"
    )
    return {
        "method": "GET",
        "url": url,
        "headers": {
            **_JSON_HEADERS,
            "user-agent": user_agent,
        },
    }
