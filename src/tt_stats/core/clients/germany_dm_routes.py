"""Route builders and strict validators for German National Championships (MKTT).

Allowlists only HTTPS requests to ``www.tischtennis.de`` under
``/fileadmin/mktt/``. Never builds URLs for ``mktt-online.de`` or any other
host.
"""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import Any, Literal

GermanyDmCategory = Literal["MS", "WS"]
GermanyDmDrawStage = Literal["group", "ko"]

GERMANY_DM_SINGLES_CATEGORIES: tuple[GermanyDmCategory, ...] = ("MS", "WS")
GERMANY_DM_TYPE_FOR_CATEGORY: MappingProxyType[GermanyDmCategory, int] = (
    MappingProxyType({"MS": 1, "WS": 2})
)

GERMANY_DM_HOST = "www.tischtennis.de"
ALLOWED_GERMANY_DM_HOSTS: frozenset[str] = frozenset({GERMANY_DM_HOST})
GERMANY_DM_PATH_PREFIX = "/fileadmin/mktt/"
GERMANY_DM_BASE_URL = f"https://{GERMANY_DM_HOST}{GERMANY_DM_PATH_PREFIX}"
GERMANY_DM_INDEX_URL = f"{GERMANY_DM_BASE_URL}index.php"
GERMANY_DM_GET_SUBDIR_URL = f"{GERMANY_DM_BASE_URL}getSubdir.php"

MIN_GERMANY_DM_YEAR = 2000
MAX_GERMANY_DM_YEAR = 2100

DEFAULT_GERMANY_DM_USER_AGENT = (
    "PingPongStats/1.0 (non-commercial table tennis research)"
)
DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS = 1
DEFAULT_GERMANY_DM_MIN_REQUEST_INTERVAL_SECONDS = 0.5
DEFAULT_GERMANY_DM_START_YEAR = 2021

_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": GERMANY_DM_INDEX_URL,
}
_XML_HEADERS = {
    "accept": "application/xml,text/xml;q=0.9,*/*;q=0.8",
    "accept-language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": GERMANY_DM_INDEX_URL,
}

_YEAR_STR_RE = re.compile(r"^[1-9][0-9]{3}$", re.ASCII)
_MKTT_ID_RE = re.compile(r"^[0-9A-Za-z_-]{4,32}$", re.ASCII)
_SUBDIR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$", re.ASCII)
_DRAW_FILE_RE = re.compile(
    r"^(ko_type_[12]_[0-9]+_[0-9]+|group_[0-9A-Za-z_-]+)\.html$",
    re.ASCII,
)


def validate_germany_dm_year(value: int | str) -> int:
    """Validate a German National Championships calendar year (2000..2100)."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid event_year parameter: {value!r}")
    if isinstance(value, int):
        year = value
    elif isinstance(value, str) and _YEAR_STR_RE.fullmatch(value):
        year = int(value)
    else:
        raise ValueError(f"Invalid event_year parameter: {value!r}")
    if not (MIN_GERMANY_DM_YEAR <= year <= MAX_GERMANY_DM_YEAR):
        raise ValueError(
            f"event_year must be between {MIN_GERMANY_DM_YEAR} and "
            f"{MAX_GERMANY_DM_YEAR}, got {year!r}"
        )
    return year


def validate_germany_dm_category(value: str) -> GermanyDmCategory:
    """Validate a senior singles category code (``'MS'`` or ``'WS'``)."""
    if value == "MS":
        return "MS"
    if value == "WS":
        return "WS"
    raise ValueError(
        f"Invalid Germany DM category: {value!r} "
        f"(expected one of {GERMANY_DM_SINGLES_CATEGORIES})"
    )


def validate_germany_dm_stage(value: str) -> GermanyDmDrawStage:
    """Validate a draw stage (``'group'`` or ``'ko'``)."""
    if value == "group":
        return "group"
    if value == "ko":
        return "ko"
    raise ValueError(
        f"Invalid Germany DM draw stage: {value!r} (expected 'group' or 'ko')"
    )


def validate_germany_dm_mktt_id(value: str) -> str:
    """Validate an MKTT tournament identifier from ``index.php``."""
    if not isinstance(value, str) or not _MKTT_ID_RE.fullmatch(value):
        raise ValueError(f"Invalid Germany DM mktt_id parameter: {value!r}")
    return value


def validate_germany_dm_subdir(value: str) -> str:
    """Validate a single-segment MKTT tournament subdirectory name."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid Germany DM subdir parameter: {value!r}")
    cleaned = value.strip()
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if cleaned.endswith("/index.html"):
        cleaned = cleaned[: -len("/index.html")]
    cleaned = cleaned.rstrip("/")
    if not cleaned or ".." in cleaned or not _SUBDIR_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid Germany DM subdir parameter: {value!r}")
    return cleaned


def validate_germany_dm_draw_file(value: str) -> str:
    """Validate an MKTT senior singles draw filename (KO or group HTML)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid Germany DM draw_file parameter: {value!r}")
    cleaned = value.strip()
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if ".." in cleaned or not _DRAW_FILE_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid Germany DM draw_file parameter: {value!r}")
    return cleaned


def validate_germany_dm_user_agent(user_agent: str) -> str:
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


def build_germany_dm_headers(
    user_agent: str,
    *,
    xml: bool = False,
) -> dict[str, str]:
    """Validate ``user_agent`` upfront and build MKTT request headers."""
    validated_ua = validate_germany_dm_user_agent(user_agent)
    base = _XML_HEADERS if xml else _HTML_HEADERS
    return {**base, "user-agent": validated_ua}


def get_germany_dm_index_route(
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the MKTT tournament overview page."""
    return {
        "method": "GET",
        "url": GERMANY_DM_INDEX_URL,
        "headers": build_germany_dm_headers(user_agent),
    }


def get_germany_dm_subdir_route(
    mktt_id: str,
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``getSubdir.php?id=<mktt_id>``."""
    validated_id = validate_germany_dm_mktt_id(mktt_id)
    return {
        "method": "GET",
        "url": GERMANY_DM_GET_SUBDIR_URL,
        "params": {"id": validated_id},
        "headers": build_germany_dm_headers(user_agent),
    }


def get_germany_dm_turnierinfo_route(
    subdir: str,
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one tournament's ``turnierinfo.xml``."""
    validated_subdir = validate_germany_dm_subdir(subdir)
    return {
        "method": "GET",
        "url": f"{GERMANY_DM_BASE_URL}{validated_subdir}/turnierinfo.xml",
        "headers": build_germany_dm_headers(user_agent, xml=True),
    }


def get_germany_dm_type_page_route(
    subdir: str,
    category: str,
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for ``type_1.html`` (MS) or ``type_2.html`` (WS)."""
    validated_subdir = validate_germany_dm_subdir(subdir)
    validated_category = validate_germany_dm_category(category)
    type_num = GERMANY_DM_TYPE_FOR_CATEGORY[validated_category]
    return {
        "method": "GET",
        "url": f"{GERMANY_DM_BASE_URL}{validated_subdir}/type_{type_num}.html",
        "headers": build_germany_dm_headers(user_agent),
    }


def get_germany_dm_starters_route(
    subdir: str,
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one tournament's ``starters.html``."""
    validated_subdir = validate_germany_dm_subdir(subdir)
    return {
        "method": "GET",
        "url": f"{GERMANY_DM_BASE_URL}{validated_subdir}/starters.html",
        "headers": build_germany_dm_headers(user_agent),
    }


def get_germany_dm_schedule_route(
    subdir: str,
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one tournament's ``zeitplan.html``."""
    validated_subdir = validate_germany_dm_subdir(subdir)
    return {
        "method": "GET",
        "url": f"{GERMANY_DM_BASE_URL}{validated_subdir}/zeitplan.html",
        "headers": build_germany_dm_headers(user_agent),
    }


def get_germany_dm_draw_route(
    subdir: str,
    draw_file: str,
    *,
    user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one KO bracket or group HTML file."""
    validated_subdir = validate_germany_dm_subdir(subdir)
    validated_file = validate_germany_dm_draw_file(draw_file)
    return {
        "method": "GET",
        "url": f"{GERMANY_DM_BASE_URL}{validated_subdir}/{validated_file}",
        "headers": build_germany_dm_headers(user_agent),
    }
