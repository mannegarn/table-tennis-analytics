"""Route builders for All-Japan Championships (``japantabletennis.com/AJ/``)."""

from __future__ import annotations

import re
from typing import Any, Literal

JttaCategory = Literal["MS", "WS"]

JTTA_SINGLES_CATEGORIES: tuple[JttaCategory, ...] = ("MS", "WS")

JTTA_BASE_URL = "https://www.japantabletennis.com"
JTTA_ARCHIVE_INDEX_URL = f"{JTTA_BASE_URL}/AJ/"
JTTA_EDITION_URL_TEMPLATE = f"{JTTA_BASE_URL}/AJ/result{{fiscal_year}}/"
JTTA_TIMETABLE_URL_TEMPLATE = (
    f"{JTTA_BASE_URL}/AJ/result{{fiscal_year}}/{{timetable_file}}"
)
JTTA_SHOW_URL_TEMPLATE = f"{JTTA_BASE_URL}/AJ/result{{fiscal_year}}/show.cgi"

MIN_JTTA_FISCAL_YEAR = 2000
MAX_JTTA_FISCAL_YEAR = 2100

DEFAULT_JTTA_MATCH_ID_RANGE = "1-9999"

DEFAULT_JTTA_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_JTTA_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "ja,en-US;q=0.9,en;q=0.8",
    "referer": JTTA_ARCHIVE_INDEX_URL,
}

_FISCAL_YEAR_STR_RE = re.compile(r"^[1-9][0-9]{3}$", re.ASCII)
_TIMETABLE_FILE_RE = re.compile(r"^timetable[0-9A-Za-z_-]+\.shtml$", re.ASCII)
_MATCH_ID_RANGE_RE = re.compile(
    r"^([1-9][0-9]{0,4})(?:-([1-9][0-9]{0,4}))?$",
    re.ASCII,
)


def validate_jtta_fiscal_year(value: int | str) -> int:
    """Validate a JTTA archive fiscal year (``result{YYYY}``, 2000 to 2100)."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid fiscal_year parameter: {value!r}")
    if isinstance(value, int):
        year = value
    elif isinstance(value, str) and _FISCAL_YEAR_STR_RE.fullmatch(value):
        year = int(value)
    else:
        raise ValueError(f"Invalid fiscal_year parameter: {value!r}")
    if not (MIN_JTTA_FISCAL_YEAR <= year <= MAX_JTTA_FISCAL_YEAR):
        raise ValueError(
            f"fiscal_year must be between {MIN_JTTA_FISCAL_YEAR} and "
            f"{MAX_JTTA_FISCAL_YEAR}, got {year!r}"
        )
    return year


def validate_jtta_category(value: str) -> JttaCategory:
    """Validate a JTTA senior singles category code (``'MS'`` or ``'WS'``)."""
    if value == "MS":
        return "MS"
    if value == "WS":
        return "WS"
    raise ValueError(
        f"Invalid JTTA category: {value!r} (expected one of {JTTA_SINGLES_CATEGORIES})"
    )


def validate_jtta_timetable_file(value: str) -> str:
    """Validate a JTTA timetable filename (e.g. ``'timetable1.shtml'``)."""
    if not isinstance(value, str) or not _TIMETABLE_FILE_RE.fullmatch(value):
        raise ValueError(f"Invalid timetable_file parameter: {value!r}")
    return value


def validate_jtta_match_id_range(value: str) -> str:
    """Validate a JTTA ``show.cgi`` ``ID`` value (single int or ``start-end``)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid id_range parameter: {value!r}")
    match = _MATCH_ID_RANGE_RE.fullmatch(value)
    if match is None:
        raise ValueError(f"Invalid id_range parameter: {value!r}")
    start_id = int(match.group(1))
    end_str = match.group(2)
    if end_str is not None and start_id > int(end_str):
        raise ValueError(f"Invalid id_range parameter (start > end): {value!r}")
    return value


def _build_headers(user_agent: str) -> dict[str, str]:
    """Validate ``user_agent`` upfront and build standard JTTA HTML headers."""
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return {
        **_JTTA_HTML_HEADERS,
        "user-agent": user_agent,
    }


def get_jtta_archive_index_route(
    *,
    user_agent: str = DEFAULT_JTTA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the All-Japan archive root page (``/AJ/``)."""
    return {
        "method": "GET",
        "url": JTTA_ARCHIVE_INDEX_URL,
        "headers": _build_headers(user_agent),
    }


def get_jtta_edition_index_route(
    fiscal_year: int | str,
    *,
    user_agent: str = DEFAULT_JTTA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one All-Japan fiscal-year edition index."""
    validated_year = validate_jtta_fiscal_year(fiscal_year)
    return {
        "method": "GET",
        "url": JTTA_EDITION_URL_TEMPLATE.format(fiscal_year=validated_year),
        "headers": _build_headers(user_agent),
    }


def get_jtta_timetable_route(
    fiscal_year: int | str,
    timetable_file: str,
    *,
    user_agent: str = DEFAULT_JTTA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one All-Japan daily timetable page."""
    validated_year = validate_jtta_fiscal_year(fiscal_year)
    validated_file = validate_jtta_timetable_file(timetable_file)
    return {
        "method": "GET",
        "url": JTTA_TIMETABLE_URL_TEMPLATE.format(
            fiscal_year=validated_year,
            timetable_file=validated_file,
        ),
        "headers": _build_headers(user_agent),
    }


def get_jtta_matches_route(
    fiscal_year: int | str,
    category: str,
    *,
    id_range: str = DEFAULT_JTTA_MATCH_ID_RANGE,
    user_agent: str = DEFAULT_JTTA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one category's ``show.cgi`` match sheet."""
    validated_year = validate_jtta_fiscal_year(fiscal_year)
    validated_category = validate_jtta_category(category)
    validated_range = validate_jtta_match_id_range(id_range)
    return {
        "method": "GET",
        "url": JTTA_SHOW_URL_TEMPLATE.format(fiscal_year=validated_year),
        "params": {"kind": validated_category, "ID": validated_range},
        "headers": _build_headers(user_agent),
    }
