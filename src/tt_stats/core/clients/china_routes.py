"""Route builders for Chinese domestic table tennis upstreams.

Supports open upstream websites behind one ``china`` ingestion slice:
- ``zh.wikipedia.org`` MediaWiki Parse API (15th National Games Adult Singles)
- ``tabletennis.media`` WordPress HTML pages (Men's CTTSL 2021-2026,
  2026 All-China Men's Singles, and linked player profiles)
- ``takkyu-topic.com`` WordPress HTML pages (Women's CTTSL 2023-2024, Tier A)
- ``xaviru.com`` WordPress HTML pages (Women's CTTSL 2025-2026, Tier B)
"""

from __future__ import annotations

import re
from typing import Any

ZHWIKI_API_URL = "https://zh.wikipedia.org/w/api.php"
TTMEDIA_BASE_URL = "https://tabletennis.media"
TAKKYU_TOPIC_BASE_URL = "https://takkyu-topic.com"
XAVIRU_BASE_URL = "https://www.xaviru.com"

# MediaWiki API requires a descriptive User-Agent (generic browser UAs can be
# throttled or rejected). This UA is accepted cleanly by zh.wikipedia.org,
# tabletennis.media, takkyu-topic.com, and xaviru.com.
DEFAULT_CHINA_USER_AGENT = (
    "PingPongStats/1.0 (non-commercial table tennis research; python httpx)"
)

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", re.ASCII)

_ZHWIKI_JSON_HEADERS = {
    "accept": "application/json",
}
_TTMEDIA_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "en-US,en;q=0.9",
}


def validate_user_agent(user_agent: str) -> str:
    """Validate an ASCII single-line HTTP User-Agent string."""
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return user_agent


def validate_ttmedia_slug(value: str, *, name: str) -> str:
    """Validate a lowercase ASCII URL slug for China HTML archive pages."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not _SLUG_RE.fullmatch(value)
    ):
        raise ValueError(f"Invalid {name}: {value!r}")
    return value


def validate_zhwiki_title(title: str) -> str:
    """Validate a non-empty MediaWiki page title."""
    if (
        not isinstance(title, str)
        or not title.strip()
        or title != title.strip()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in title)
    ):
        raise ValueError(f"Invalid zh.wikipedia page title: {title!r}")
    return title


def _build_zhwiki_headers(user_agent: str) -> dict[str, str]:
    return {
        **_ZHWIKI_JSON_HEADERS,
        "user-agent": validate_user_agent(user_agent),
    }


def _build_ttmedia_headers(user_agent: str) -> dict[str, str]:
    return {
        **_TTMEDIA_HTML_HEADERS,
        "user-agent": validate_user_agent(user_agent),
    }


def get_china_zhwiki_parse_route(
    page_title: str,
    *,
    user_agent: str = DEFAULT_CHINA_USER_AGENT,
) -> dict[str, Any]:
    """Build the MediaWiki Parse API GET request for one ``zh.wikipedia.org`` page."""
    validated_title = validate_zhwiki_title(page_title)
    return {
        "method": "GET",
        "url": ZHWIKI_API_URL,
        "params": {
            "action": "parse",
            "format": "json",
            "page": validated_title,
            "prop": "wikitext|revid",
        },
        "headers": _build_zhwiki_headers(user_agent),
    }


def get_china_ttmedia_event_route(
    event_slug: str,
    *,
    user_agent: str = DEFAULT_CHINA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``tabletennis.media`` tournament page."""
    slug = validate_ttmedia_slug(event_slug, name="event_slug")
    return {
        "method": "GET",
        "url": f"{TTMEDIA_BASE_URL}/tournaments/{slug}/",
        "headers": _build_ttmedia_headers(user_agent),
    }


def get_china_ttmedia_player_route(
    player_slug: str,
    *,
    user_agent: str = DEFAULT_CHINA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``tabletennis.media`` player profile page."""
    slug = validate_ttmedia_slug(player_slug, name="player_slug")
    return {
        "method": "GET",
        "url": f"{TTMEDIA_BASE_URL}/players/{slug}/",
        "headers": _build_ttmedia_headers(user_agent),
    }


def parse_china_slug_list(source_identifier: str, *, name: str) -> tuple[str, ...]:
    """Split and validate a ``|``-separated list of lowercase ASCII URL slugs."""
    if not isinstance(source_identifier, str) or not source_identifier.strip():
        raise ValueError(f"Invalid {name}: {source_identifier!r}")
    parts = [part.strip() for part in source_identifier.split("|")]
    slugs = tuple(validate_ttmedia_slug(part, name=name) for part in parts)
    if not slugs or len(set(slugs)) != len(slugs):
        raise ValueError(
            f"Duplicate or empty slug list in {name}: {source_identifier!r}"
        )
    return slugs


def get_china_takkyu_topic_cttsl_route(
    page_slug: str,
    *,
    user_agent: str = DEFAULT_CHINA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``takkyu-topic.com`` CTTSL results page."""
    slug = validate_ttmedia_slug(page_slug, name="takkyu_topic_slug")
    return {
        "method": "GET",
        "url": f"{TAKKYU_TOPIC_BASE_URL}/tournament/china-super-league/{slug}/",
        "headers": _build_ttmedia_headers(user_agent),
    }


def get_china_xaviru_event_route(
    page_slug: str,
    *,
    user_agent: str = DEFAULT_CHINA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``xaviru.com`` CTTSL results page."""
    slug = validate_ttmedia_slug(page_slug, name="xaviru_slug")
    return {
        "method": "GET",
        "url": f"{XAVIRU_BASE_URL}/{slug}/",
        "headers": _build_ttmedia_headers(user_agent),
    }
