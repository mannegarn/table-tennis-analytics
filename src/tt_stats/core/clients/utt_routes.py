"""Route builders for India Ultimate Table Tennis (``ultimatetabletennis.in``)."""

from __future__ import annotations

import re
from typing import Any

UTT_BASE_URL = "https://ultimatetabletennis.in"
UTT_SEASONS_URL = f"{UTT_BASE_URL}/api/seasons"
UTT_FIXTURES_URL = f"{UTT_BASE_URL}/api/fixtures"
UTT_MATCH_CENTER_URL = f"{UTT_BASE_URL}/api/utt/match-center"

MAX_UTT_SEASON_NUMBER = 32_767
MAX_UTT_SLUG_LENGTH = 256
MAX_UTT_DOCUMENT_ID_LENGTH = 128

DEFAULT_UTT_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$", re.ASCII)
_DOCUMENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$", re.ASCII)

_UTT_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "origin": UTT_BASE_URL,
    "referer": f"{UTT_BASE_URL}/schedule-results",
}


def validate_utt_season_number(season_number: int) -> int:
    """Validate a positive 16-bit integer UTT season number (rejecting bools)."""
    if (
        isinstance(season_number, bool)
        or not isinstance(season_number, int)
        or not (1 <= season_number <= MAX_UTT_SEASON_NUMBER)
    ):
        raise ValueError(f"Invalid UTT season_number: {season_number!r}")
    return season_number


def validate_utt_slug(slug: str) -> str:
    """Validate a trimmed ASCII UTT tie slug (alphanumerics, hyphens, underscores)."""
    if (
        not isinstance(slug, str)
        or not slug
        or len(slug) > MAX_UTT_SLUG_LENGTH
        or slug != slug.strip()
        or not _SLUG_RE.fullmatch(slug)
    ):
        raise ValueError(f"Invalid UTT tie slug: {slug!r}")
    return slug


def validate_utt_document_id(
    value: str,
    *,
    name: str = "season_document_id",
) -> str:
    """Validate a non-blank trimmed ASCII Strapi ``documentId``."""
    if (
        not isinstance(value, str)
        or not value
        or len(value) > MAX_UTT_DOCUMENT_ID_LENGTH
        or value != value.strip()
        or not _DOCUMENT_ID_RE.fullmatch(value)
    ):
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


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
        **_UTT_JSON_HEADERS,
        "user-agent": user_agent,
    }


def get_utt_seasons_route(
    *,
    user_agent: str = DEFAULT_UTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the UTT seasons catalog (``/api/seasons``)."""
    return {
        "method": "GET",
        "url": UTT_SEASONS_URL,
        "headers": _build_headers(user_agent),
    }


def get_utt_fixtures_route(
    season_number: int,
    *,
    user_agent: str = DEFAULT_UTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one UTT season's fixtures (``/api/fixtures``)."""
    validated_season = validate_utt_season_number(season_number)
    return {
        "method": "GET",
        "url": UTT_FIXTURES_URL,
        "params": {"season": str(validated_season)},
        "headers": _build_headers(user_agent),
    }


def get_utt_match_center_route(
    slug: str,
    *,
    user_agent: str = DEFAULT_UTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one UTT tie match-center payload."""
    validated_slug = validate_utt_slug(slug)
    return {
        "method": "GET",
        "url": UTT_MATCH_CENTER_URL,
        "params": {"slug": validated_slug},
        "headers": _build_headers(user_agent),
    }
