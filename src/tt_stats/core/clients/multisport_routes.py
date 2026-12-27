"""Route builders for Multisport Games MediaWiki API upstreams.

Strictly allowlists ``en.wikipedia.org`` and ``de.wikipedia.org`` over HTTPS
port 443. No other language wikis or third-party hosts (such as ``ttm.co.at``)
are ever permitted.
"""

from __future__ import annotations

from collections.abc import Sequence
from types import MappingProxyType
from typing import Any, Literal

MultisportLang = Literal["en", "de"]

MULTISPORT_HOSTS: MappingProxyType[str, str] = MappingProxyType(
    {
        "en": "en.wikipedia.org",
        "de": "de.wikipedia.org",
    }
)
ALLOWED_MULTISPORT_HOSTS: frozenset[str] = frozenset(MULTISPORT_HOSTS.values())
MEDIAWIKI_API_PATH = "/w/api.php"
MEDIAWIKI_MAX_TITLES_PER_QUERY = 50

# MediaWiki API requires a descriptive User-Agent identifying the project.
DEFAULT_MULTISPORT_USER_AGENT = (
    "PingPongStats/1.0 "
    "(https://github.com/mdannegarn/table-tennis-analytics; research pipeline)"
)

_MEDIAWIKI_JSON_HEADERS = {
    "accept": "application/json",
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


def validate_multisport_lang(lang: str) -> MultisportLang:
    """Validate a Wikipedia language code against the strict ``en``/``de`` allowlist."""
    if lang == "en":
        return "en"
    if lang == "de":
        return "de"
    raise ValueError(
        f"Unsupported multisport Wikipedia lang {lang!r}; expected 'en' or 'de'"
    )


def validate_wiki_title(title: str) -> str:
    """Validate one non-empty MediaWiki page title."""
    if (
        not isinstance(title, str)
        or not title.strip()
        or title != title.strip()
        or "|" in title
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in title)
    ):
        raise ValueError(f"Invalid MediaWiki page title: {title!r}")
    return title


def get_multisport_api_url(lang: str) -> str:
    """Return the HTTPS MediaWiki API URL for an allowlisted language."""
    validated_lang = validate_multisport_lang(lang)
    host = MULTISPORT_HOSTS[validated_lang]
    return f"https://{host}{MEDIAWIKI_API_PATH}"


def _build_mediawiki_headers(user_agent: str) -> dict[str, str]:
    return {
        **_MEDIAWIKI_JSON_HEADERS,
        "user-agent": validate_user_agent(user_agent),
    }


def get_multisport_parse_route(
    lang: str,
    page_title: str,
    *,
    user_agent: str = DEFAULT_MULTISPORT_USER_AGENT,
) -> dict[str, Any]:
    """Build the MediaWiki ``action=parse`` GET request for one page."""
    url = get_multisport_api_url(lang)
    validated_title = validate_wiki_title(page_title)
    return {
        "method": "GET",
        "url": url,
        "params": {
            "action": "parse",
            "page": validated_title,
            "prop": "wikitext|revid",
            "redirects": "1",
            "format": "json",
        },
        "headers": _build_mediawiki_headers(user_agent),
    }


def get_multisport_query_titles_route(
    lang: str,
    titles: Sequence[str],
    *,
    user_agent: str = DEFAULT_MULTISPORT_USER_AGENT,
) -> dict[str, Any]:
    """Build the MediaWiki ``action=query`` GET request for up to 50 titles."""
    url = get_multisport_api_url(lang)
    if not titles or len(titles) > MEDIAWIKI_MAX_TITLES_PER_QUERY:
        raise ValueError(
            f"titles batch must contain 1..{MEDIAWIKI_MAX_TITLES_PER_QUERY} items, "
            f"got {len(titles)}"
        )
    validated_titles = [validate_wiki_title(title) for title in titles]
    return {
        "method": "GET",
        "url": url,
        "params": {
            "action": "query",
            "titles": "|".join(validated_titles),
            "redirects": "1",
            "prop": "pageprops",
            "ppprop": "disambiguation",
            "format": "json",
        },
        "headers": _build_mediawiki_headers(user_agent),
    }
