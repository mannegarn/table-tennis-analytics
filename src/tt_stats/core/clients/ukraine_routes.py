"""Route builders and validators for Ukrainian table tennis (``ua-tabletennis.com``)."""

from __future__ import annotations

import re
from typing import Any

UKRAINE_BASE_URL = "https://www.ua-tabletennis.com"
UKRAINE_TOURNAMENTS_SITEMAP_URL = f"{UKRAINE_BASE_URL}/sitemap/tournaments.xml"
UKRAINE_SERIES_SITEMAP_URL = f"{UKRAINE_BASE_URL}/sitemap/series.xml"
UKRAINE_TOURNAMENT_API_BASE = f"{UKRAINE_BASE_URL}/en/api/tournaments"
UKRAINE_PLAYER_API_BASE = f"{UKRAINE_BASE_URL}/en/api/players"

MIN_UKRAINE_START_YEAR = 2000
MAX_UKRAINE_START_YEAR = 2100
MAX_UKRAINE_SLUG_LENGTH = 200
MAX_UKRAINE_PLAYER_ID_LENGTH = 128

DEFAULT_UKRAINE_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$", re.ASCII)
_PLAYER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$", re.ASCII)

_UKRAINE_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "referer": f"{UKRAINE_BASE_URL}/en",
}

_UKRAINE_XML_HEADERS = {
    "accept": "application/xml, text/xml, */*",
    "accept-language": "en-US,en;q=0.9",
}


def validate_ukraine_start_year(year: int) -> int:
    """Validate a 4-digit calendar start year (rejecting bools)."""
    if (
        isinstance(year, bool)
        or not isinstance(year, int)
        or not (MIN_UKRAINE_START_YEAR <= year <= MAX_UKRAINE_START_YEAR)
    ):
        raise ValueError(f"Invalid Ukraine start_year: {year!r}")
    return year


def validate_ukraine_slug(
    slug: str,
    *,
    name: str = "slug",
) -> str:
    """Validate a trimmed ASCII ``ua-tabletennis.com`` tournament or player slug."""
    if (
        not isinstance(slug, str)
        or not slug
        or len(slug) > MAX_UKRAINE_SLUG_LENGTH
        or slug != slug.strip()
        or not _SLUG_RE.fullmatch(slug)
    ):
        raise ValueError(f"Invalid Ukraine {name}: {slug!r}")
    return slug


def validate_ukraine_player_id(player_id: str) -> str:
    """Validate a trimmed ASCII ``ua-tabletennis.com`` player UUID/identifier."""
    if (
        not isinstance(player_id, str)
        or not player_id
        or len(player_id) > MAX_UKRAINE_PLAYER_ID_LENGTH
        or player_id != player_id.strip()
        or not _PLAYER_ID_RE.fullmatch(player_id)
    ):
        raise ValueError(f"Invalid Ukraine player_id: {player_id!r}")
    return player_id


def _build_headers(
    user_agent: str,
    *,
    base_headers: dict[str, str] = _UKRAINE_JSON_HEADERS,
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


def get_ukraine_tournaments_sitemap_route(
    *,
    user_agent: str = DEFAULT_UKRAINE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/sitemap/tournaments.xml``."""
    return {
        "method": "GET",
        "url": UKRAINE_TOURNAMENTS_SITEMAP_URL,
        "headers": _build_headers(user_agent, base_headers=_UKRAINE_XML_HEADERS),
    }


def get_ukraine_series_sitemap_route(
    *,
    user_agent: str = DEFAULT_UKRAINE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/sitemap/series.xml``."""
    return {
        "method": "GET",
        "url": UKRAINE_SERIES_SITEMAP_URL,
        "headers": _build_headers(user_agent, base_headers=_UKRAINE_XML_HEADERS),
    }


def get_ukraine_tournament_route(
    slug: str,
    *,
    user_agent: str = DEFAULT_UKRAINE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/en/api/tournaments/{slug}``."""
    validated_slug = validate_ukraine_slug(slug, name="tournament_slug")
    return {
        "method": "GET",
        "url": f"{UKRAINE_TOURNAMENT_API_BASE}/{validated_slug}",
        "headers": _build_headers(user_agent, base_headers=_UKRAINE_JSON_HEADERS),
    }


def get_ukraine_player_overview_route(
    slug: str,
    *,
    user_agent: str = DEFAULT_UKRAINE_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``/en/api/players/{slug}/overview``."""
    validated_slug = validate_ukraine_slug(slug, name="player_slug")
    return {
        "method": "GET",
        "url": f"{UKRAINE_PLAYER_API_BASE}/{validated_slug}/overview",
        "headers": _build_headers(user_agent, base_headers=_UKRAINE_JSON_HEADERS),
    }
