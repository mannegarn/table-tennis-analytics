"""Route builders for UK table tennis upstreams (TTLeagues and TTE Nationals)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

UK_WEB_BASE_URL = "https://british.ttleagues.com"
UK_API_BASE_URL = "https://ttleagues-f6f7g9gccqd4dyhr.z01.azurefd.net/api"
UK_TENANT_HOST = "british.ttleagues.com"

UK_NATIONALS_HOST = "wttapigateway-new.azure-api.net"
ALLOWED_UK_NATIONALS_HOSTS = frozenset({UK_NATIONALS_HOST})
UK_NATIONALS_PATH_PREFIX = "/licensed-results-api/api/cms"
UK_NATIONALS_BASE_URL = f"https://{UK_NATIONALS_HOST}{UK_NATIONALS_PATH_PREFIX}"
UK_NATIONALS_ORIGIN = "https://wtt-event-results.azurewebsites.net"
UK_NATIONALS_REFERER = "https://wtt-event-results.azurewebsites.net/"
UK_NATIONALS_DOCUMENT_CODE = "TTE"
DEFAULT_UK_NATIONALS_MAX_CONCURRENT_REQUESTS = 5
DEFAULT_UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS = 0.05

DEFAULT_UK_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_MAX_INT_DIGITS = 18
_NATIONALS_DOC_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$", re.ASCII)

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


# --- English Senior National Championships (licensed-results-api) -----------


def validate_uk_nationals_document_code(value: str) -> str:
    """Validate an English Nationals match ``documentCode`` path segment."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or _NATIONALS_DOC_CODE_RE.fullmatch(value) is None
    ):
        raise ValueError(f"Invalid document_code: {value!r}")
    return value


def validate_uk_nationals_header_value(value: str, *, name: str) -> str:
    """Reject blank, non-ASCII, whitespace-padded, or control-char header values."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    ):
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


def validate_uk_nationals_base_url(base_url: str) -> str:
    """Validate that the Nationals base URL stays on the allowlisted HTTPS host."""
    if not isinstance(base_url, str) or not base_url or base_url != base_url.strip():
        raise ValueError(f"Invalid uk_nationals_base_url: {base_url!r}")
    cleaned = base_url.rstrip("/")
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or host not in ALLOWED_UK_NATIONALS_HOSTS
        or parsed.port not in {None, 443}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith(UK_NATIONALS_PATH_PREFIX)
    ):
        raise ValueError(f"Disallowed uk_nationals_base_url: {base_url!r}")
    return cleaned


def _build_nationals_headers(
    *,
    origin: str = UK_NATIONALS_ORIGIN,
    referer: str = UK_NATIONALS_REFERER,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, str]:
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-GB,en;q=0.9",
        "origin": validate_uk_nationals_header_value(origin, name="origin"),
        "referer": validate_uk_nationals_header_value(referer, name="referer"),
        "user-agent": validate_uk_nationals_header_value(user_agent, name="user_agent"),
    }


def get_uk_nationals_event_name_route(
    event_id: int | str,
    *,
    base_url: str = UK_NATIONALS_BASE_URL,
    origin: str = UK_NATIONALS_ORIGIN,
    referer: str = UK_NATIONALS_REFERER,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/GetEventName/{eventId}``."""
    validated_id = validate_uk_positive_id(event_id, name="event_id")
    validated_base = validate_uk_nationals_base_url(base_url)
    return {
        "method": "GET",
        "url": f"{validated_base}/GetEventName/{validated_id}",
        "headers": _build_nationals_headers(
            origin=origin,
            referer=referer,
            user_agent=user_agent,
        ),
    }


def get_uk_nationals_official_result_route(
    event_id: int | str,
    *,
    document_code: str = UK_NATIONALS_DOCUMENT_CODE,
    base_url: str = UK_NATIONALS_BASE_URL,
    origin: str = UK_NATIONALS_ORIGIN,
    referer: str = UK_NATIONALS_REFERER,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/GetOfficialResult?EventId=...&DocumentCode=TTE``."""
    validated_id = validate_uk_positive_id(event_id, name="event_id")
    validated_doc = validate_uk_nationals_document_code(document_code)
    validated_base = validate_uk_nationals_base_url(base_url)
    return {
        "method": "GET",
        "url": f"{validated_base}/GetOfficialResult",
        "params": {
            "EventId": str(validated_id),
            "DocumentCode": validated_doc,
        },
        "headers": _build_nationals_headers(
            origin=origin,
            referer=referer,
            user_agent=user_agent,
        ),
    }


def get_uk_nationals_match_card_route(
    event_id: int | str,
    document_code: str,
    *,
    base_url: str = UK_NATIONALS_BASE_URL,
    origin: str = UK_NATIONALS_ORIGIN,
    referer: str = UK_NATIONALS_REFERER,
    user_agent: str = DEFAULT_UK_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/GetMatchCardDetails/{eventId}/{documentCode}``."""
    validated_id = validate_uk_positive_id(event_id, name="event_id")
    validated_doc = validate_uk_nationals_document_code(document_code)
    validated_base = validate_uk_nationals_base_url(base_url)
    return {
        "method": "GET",
        "url": f"{validated_base}/GetMatchCardDetails/{validated_id}/{validated_doc}",
        "headers": _build_nationals_headers(
            origin=origin,
            referer=referer,
            user_agent=user_agent,
        ),
    }
