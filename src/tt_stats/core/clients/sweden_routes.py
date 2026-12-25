"""Route builders for Swedish table tennis upstreams (``ttstat.se`` and SBTF Stupa)."""

from __future__ import annotations

from typing import Any

TTSTAT_BASE_URL = "https://www.ttstat.se"
SBTF_WEB_BASE_URL = "https://sbtfeventsott.stupaevents.com"
SBTF_API_BASE_URL = "https://api-eu.stupaevents.com"
SBTF_TENANT = "sbtf"

SBTF_EVENTS_URL = f"{SBTF_API_BASE_URL}/ott/v1/get_events"
SBTF_EVENT_CATEGORIES_URL = f"{SBTF_API_BASE_URL}/ott/v1/get_events_categories"
SBTF_MATCHES_URL = f"{SBTF_API_BASE_URL}/ott/v1/matches"
SBTF_EVENT_PARTICIPANTS_URL = f"{SBTF_API_BASE_URL}/ott/v1/get_event_participants"

MAX_SBTF_PAGE_LIMIT = 1000
_MAX_INT_DIGITS = 18

DEFAULT_SWEDEN_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

# ``ttstat.se`` runs behind a Kestrel/reverse-proxy setup where reused HTTP/1.1
# keep-alive sockets occasionally stall on Blazor SSR responses; sending
# ``connection: close`` keeps responses consistently fast (<0.6s).
_TTSTAT_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "sv-SE,sv;q=0.9,en;q=0.8",
    "connection": "close",
}

_SBTF_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "sv-SE,sv;q=0.9,en;q=0.8",
    "origin": SBTF_WEB_BASE_URL,
    "referer": f"{SBTF_WEB_BASE_URL}/",
    "tenant": SBTF_TENANT,
}


def validate_sweden_positive_id(value: int | str, *, name: str) -> int:
    """Validate and canonicalize a positive integer upstream ID."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name}: {value!r}")
    if isinstance(value, int):
        if value < 1 or len(str(value)) > _MAX_INT_DIGITS:
            raise ValueError(f"Invalid {name}: {value!r}")
        return value
    if isinstance(value, str):
        if (
            not value
            or value != value.strip()
            or not value.isascii()
            or not value.isdigit()
            or value.startswith("0")
            or len(value) > _MAX_INT_DIGITS
        ):
            raise ValueError(f"Invalid {name}: {value!r}")
        return int(value)
    raise ValueError(f"Invalid {name}: {value!r}")


def _validate_positive_int(
    value: int,
    *,
    name: str,
    maximum: int | None = None,
) -> str:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    if maximum is not None and value > maximum:
        raise ValueError(
            f"Invalid {name} query parameter: {value!r}; expected <= {maximum}"
        )
    return str(value)


def _validate_bool_param(value: bool, *, name: str) -> str:
    if not isinstance(value, bool):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    return "true" if value else "false"


def validate_user_agent(user_agent: str) -> str:
    """Reject blank, non-ASCII, or control-character User-Agent strings."""
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return user_agent


def _build_ttstat_headers(user_agent: str) -> dict[str, str]:
    return {
        **_TTSTAT_HTML_HEADERS,
        "user-agent": validate_user_agent(user_agent),
    }


def _build_sbtf_headers(user_agent: str) -> dict[str, str]:
    return {
        **_SBTF_JSON_HEADERS,
        "user-agent": validate_user_agent(user_agent),
    }


# --- ttstat.se (Pingisligan Herrar & Damer) ---------------------------------


def get_ttstat_team_seasons_route(
    team_id: int | str,
    *,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one club's seasons list on ``ttstat.se``."""
    validated_id = validate_sweden_positive_id(team_id, name="team_id")
    return {
        "method": "GET",
        "url": f"{TTSTAT_BASE_URL}/teams/{validated_id}/seasons",
        "headers": _build_ttstat_headers(user_agent),
    }


def get_ttstat_medalists_route(
    *,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the top-division medalists/playoff index."""
    return {
        "method": "GET",
        "url": f"{TTSTAT_BASE_URL}/seasons/medalists",
        "headers": _build_ttstat_headers(user_agent),
    }


def get_ttstat_season_matches_route(
    season_id: int | str,
    *,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for page 1 of a season's team-matches table."""
    validated_id = validate_sweden_positive_id(season_id, name="season_id")
    return {
        "method": "GET",
        "url": f"{TTSTAT_BASE_URL}/seasons/{validated_id}/team-matches",
        "headers": _build_ttstat_headers(user_agent),
    }


def get_ttstat_season_standings_route(
    season_id: int | str,
    *,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for a season's league standings table."""
    validated_id = validate_sweden_positive_id(season_id, name="season_id")
    return {
        "method": "GET",
        "url": f"{TTSTAT_BASE_URL}/seasons/{validated_id}/standings",
        "headers": _build_ttstat_headers(user_agent),
    }


def get_ttstat_team_match_route(
    tie_id: int | str,
    *,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one expanded Pingisligan team tie."""
    validated_id = validate_sweden_positive_id(tie_id, name="tie_id")
    return {
        "method": "GET",
        "url": f"{TTSTAT_BASE_URL}/team-matches/{validated_id}",
        "headers": _build_ttstat_headers(user_agent),
    }


def get_ttstat_player_route(
    player_id: int | str,
    *,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``ttstat.se`` player overview profile."""
    validated_id = validate_sweden_positive_id(player_id, name="player_id")
    return {
        "method": "GET",
        "url": f"{TTSTAT_BASE_URL}/players/{validated_id}",
        "headers": _build_ttstat_headers(user_agent),
    }


# --- SBTF Stupa OTT API (Bordtennis-SM 2025+) -------------------------------


def get_sbtf_events_route(
    *,
    page: int = 1,
    limit: int = 200,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the SBTF Stupa event catalog."""
    return {
        "method": "GET",
        "url": SBTF_EVENTS_URL,
        "params": {
            "page": _validate_positive_int(page, name="page"),
            "limit": _validate_positive_int(
                limit, name="limit", maximum=MAX_SBTF_PAGE_LIMIT
            ),
        },
        "headers": _build_sbtf_headers(user_agent),
    }


def get_sbtf_event_categories_route(
    event_id: int | str,
    *,
    include_subcategories: bool = True,
    sort_by_id: bool = True,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one SBTF Stupa event's categories."""
    validated_id = validate_sweden_positive_id(event_id, name="event_id")
    return {
        "method": "GET",
        "url": SBTF_EVENT_CATEGORIES_URL,
        "params": {
            "event_id": str(validated_id),
            "include_subcategories": _validate_bool_param(
                include_subcategories, name="include_subcategories"
            ),
            "sort_by_id": _validate_bool_param(sort_by_id, name="sort_by_id"),
        },
        "headers": _build_sbtf_headers(user_agent),
    }


def get_sbtf_matches_route(
    event_category_id: int | str,
    *,
    load_sub_matches: bool = True,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for all matches in one SBTF Stupa category."""
    validated_id = validate_sweden_positive_id(
        event_category_id, name="event_category_id"
    )
    return {
        "method": "GET",
        "url": SBTF_MATCHES_URL,
        "params": {
            "event_category_id": str(validated_id),
            "load_sub_matches": _validate_bool_param(
                load_sub_matches, name="load_sub_matches"
            ),
        },
        "headers": _build_sbtf_headers(user_agent),
    }


def get_sbtf_event_participants_route(
    event_id: int | str,
    *,
    page: int = 1,
    limit: int = MAX_SBTF_PAGE_LIMIT,
    user_agent: str = DEFAULT_SWEDEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one SBTF Stupa event's registered participants."""
    validated_id = validate_sweden_positive_id(event_id, name="event_id")
    return {
        "method": "GET",
        "url": SBTF_EVENT_PARTICIPANTS_URL,
        "params": {
            "event_id": str(validated_id),
            "page": _validate_positive_int(page, name="page"),
            "limit": _validate_positive_int(
                limit, name="limit", maximum=MAX_SBTF_PAGE_LIMIT
            ),
        },
        "headers": _build_sbtf_headers(user_agent),
    }
