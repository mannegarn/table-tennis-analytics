"""Route builders for the British Clubs League API (``british.ttleagues.com``)."""

from __future__ import annotations

from typing import Any

UK_WEB_BASE_URL = "https://british.ttleagues.com"
UK_API_BASE_URL = "https://ttleagues-f6f7g9gccqd4dyhr.z01.azurefd.net/api"
UK_TENANT_HOST = "british.ttleagues.com"

DEFAULT_UK_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_MAX_INT_DIGITS = 18

_UK_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-GB,en;q=0.9",
    "origin": UK_WEB_BASE_URL,
    "referer": f"{UK_WEB_BASE_URL}/",
    "Tenant": UK_TENANT_HOST,
}


def validate_uk_positive_id(value: int | str, *, name: str) -> int:
    """Validate and canonicalize a positive integer TTLeagues ID."""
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
        **_UK_JSON_HEADERS,
        "user-agent": user_agent,
    }


def get_uk_competitions_route(
    *,
    archived: bool = False,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for active or archived British League competitions."""
    if not isinstance(archived, bool):
        raise ValueError(f"Invalid archived flag: {archived!r}")
    suffix = "/competitions/archives" if archived else "/competitions"
    return {
        "method": "GET",
        "url": f"{UK_API_BASE_URL}{suffix}",
        "headers": _build_headers(user_agent),
    }


def get_uk_competition_divisions_route(
    competition_id: int | str,
    *,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for all divisions inside one competition."""
    validated_id = validate_uk_positive_id(competition_id, name="competition_id")
    return {
        "method": "GET",
        "url": f"{UK_API_BASE_URL}/competitions/{validated_id}/divisions",
        "headers": _build_headers(user_agent),
    }


def get_uk_division_route(
    division_id: int | str,
    *,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for metadata of one division."""
    validated_id = validate_uk_positive_id(division_id, name="division_id")
    return {
        "method": "GET",
        "url": f"{UK_API_BASE_URL}/divisions/{validated_id}",
        "headers": _build_headers(user_agent),
    }


def get_uk_division_matches_route(
    division_id: int | str,
    *,
    upcoming: bool = False,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for finished results or upcoming ties in a division."""
    if not isinstance(upcoming, bool):
        raise ValueError(f"Invalid upcoming flag: {upcoming!r}")
    validated_id = validate_uk_positive_id(division_id, name="division_id")
    bucket = "upcoming" if upcoming else "results"
    return {
        "method": "GET",
        "url": f"{UK_API_BASE_URL}/divisions/{validated_id}/matches/{bucket}",
        "headers": _build_headers(user_agent),
    }


def get_uk_match_card_route(
    match_id: int | str,
    *,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one British League team tie match card."""
    validated_id = validate_uk_positive_id(match_id, name="match_id")
    return {
        "method": "GET",
        "url": f"{UK_API_BASE_URL}/matches/{validated_id}/card",
        "headers": _build_headers(user_agent),
    }
