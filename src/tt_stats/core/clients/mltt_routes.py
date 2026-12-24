"""Route builders for the Major League Table Tennis API (``web.mltt.com``)."""

from __future__ import annotations

import re
from typing import Any

MLTT_WEB_BASE_URL = "https://web.mltt.com"
MLTT_SEASONS_URL = f"{MLTT_WEB_BASE_URL}/api/seasons"
MLTT_SCHEDULES_URL = f"{MLTT_WEB_BASE_URL}/api/schedules"
MLTT_RESULTS_URL = f"{MLTT_WEB_BASE_URL}/api/results"

MAX_MLTT_PAGE_LIMIT = 100

DEFAULT_MLTT_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.ASCII,
)

_MLTT_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "origin": MLTT_WEB_BASE_URL,
    "referer": f"{MLTT_WEB_BASE_URL}/results",
}


def validate_mltt_uuid(value: str, *, name: str) -> str:
    """Validate and canonicalize an MLTT UUID string to lowercase hex."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isascii()
    ):
        raise ValueError(f"Invalid {name}: {value!r}")
    normalized = value.lower()
    if not _UUID_RE.fullmatch(normalized):
        raise ValueError(f"Invalid {name}: {value!r}")
    return normalized


def _validate_positive_int(
    value: int,
    *,
    name: str,
    maximum: int | None = None,
) -> str:
    """Validate a positive integer pagination parameter (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    if maximum is not None and value > maximum:
        raise ValueError(
            f"Invalid {name} query parameter: {value!r}; expected <= {maximum}"
        )
    return str(value)


def _build_headers(user_agent: str) -> dict[str, str]:
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return {
        **_MLTT_JSON_HEADERS,
        "user-agent": user_agent,
    }


def get_mltt_seasons_route(
    *,
    user_agent: str = DEFAULT_MLTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the MLTT seasons catalog."""
    return {
        "method": "GET",
        "url": MLTT_SEASONS_URL,
        "headers": _build_headers(user_agent),
    }


def get_mltt_schedules_route(
    season_id: str | None = None,
    *,
    page: int = 1,
    limit: int = MAX_MLTT_PAGE_LIMIT,
    user_agent: str = DEFAULT_MLTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one page of MLTT weekend schedules."""
    params: dict[str, str] = {
        "page": _validate_positive_int(page, name="page"),
        "limit": _validate_positive_int(
            limit,
            name="limit",
            maximum=MAX_MLTT_PAGE_LIMIT,
        ),
    }
    if season_id is not None:
        params["seasonId"] = validate_mltt_uuid(season_id, name="season_id")
    return {
        "method": "GET",
        "url": MLTT_SCHEDULES_URL,
        "params": params,
        "headers": _build_headers(user_agent),
    }


def get_mltt_schedule_matches_route(
    schedule_id: str,
    *,
    user_agent: str = DEFAULT_MLTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for all team ties in one MLTT weekend schedule."""
    validated_schedule_id = validate_mltt_uuid(schedule_id, name="schedule_id")
    return {
        "method": "GET",
        "url": f"{MLTT_SCHEDULES_URL}/{validated_schedule_id}/matches",
        "headers": _build_headers(user_agent),
    }


def get_mltt_results_route(
    match_id: str,
    team1_id: str,
    team2_id: str,
    *,
    user_agent: str = DEFAULT_MLTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one MLTT team tie box score and roster."""
    validated_match_id = validate_mltt_uuid(match_id, name="match_id")
    validated_team1_id = validate_mltt_uuid(team1_id, name="team1_id")
    validated_team2_id = validate_mltt_uuid(team2_id, name="team2_id")
    if validated_team1_id == validated_team2_id:
        raise ValueError(
            f"team1_id and team2_id must be distinct, got {validated_team1_id!r}"
        )
    return {
        "method": "GET",
        "url": MLTT_RESULTS_URL,
        "params": {
            "matchId": validated_match_id,
            "team1Id": validated_team1_id,
            "team2Id": validated_team2_id,
        },
        "headers": _build_headers(user_agent),
    }
