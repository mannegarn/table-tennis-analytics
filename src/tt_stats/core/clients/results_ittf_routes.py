"""Route builders for the ITTF Bornan static web-results site (``results.ittf.com``)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

RESULTS_ITTF_BASE_URL = "https://results.ittf.com/ittf-web-results/html"

DEFAULT_RESULTS_ITTF_USER_AGENT = (
    "PingPongStats/1.0 (non-commercial table tennis research)"
)

_CHAMP_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
}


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
        **_JSON_HEADERS,
        "user-agent": user_agent,
    }


def validate_results_ittf_year(year: int) -> int:
    """Validate a calendar year for ``champs_d{year}.json``."""
    if (
        isinstance(year, bool)
        or not isinstance(year, int)
        or not (2018 <= year <= 2100)
    ):
        raise ValueError(f"Invalid results.ittf.com year: {year!r}")
    return year


def validate_champ_code(champ_code: str) -> str:
    """Validate a Bornan championship folder key (e.g. ``TTE3471``)."""
    if (
        not isinstance(champ_code, str)
        or not champ_code
        or champ_code != champ_code.strip()
        or not _CHAMP_CODE_RE.fullmatch(champ_code)
    ):
        raise ValueError(f"Invalid results.ittf.com champ_code: {champ_code!r}")
    return champ_code


def validate_match_date(match_date: date | str) -> str:
    """Validate and format a match date as ``YYYY-MM-DD``."""
    if isinstance(match_date, datetime):
        raise ValueError(
            f"match_date must be a date or YYYY-MM-DD string, got {match_date!r}"
        )
    if isinstance(match_date, date):
        return match_date.isoformat()
    if (
        not isinstance(match_date, str)
        or match_date != match_date.strip()
        or not _ISO_DATE_RE.fullmatch(match_date)
    ):
        raise ValueError(f"Invalid match_date: {match_date!r}")
    try:
        date.fromisoformat(match_date)
    except ValueError as error:
        raise ValueError(f"Invalid match_date: {match_date!r}") from error
    return match_date


def get_results_ittf_year_index_route(
    year: int,
    *,
    user_agent: str = DEFAULT_RESULTS_ITTF_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one year's Bornan championship catalog."""
    validated_year = validate_results_ittf_year(year)
    return {
        "method": "GET",
        "url": f"{RESULTS_ITTF_BASE_URL}/champs_d{validated_year}.json",
        "headers": _build_headers(user_agent),
    }


def get_results_ittf_champ_route(
    champ_code: str,
    *,
    user_agent: str = DEFAULT_RESULTS_ITTF_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one championship's ``champ.json`` metadata."""
    validated_code = validate_champ_code(champ_code)
    return {
        "method": "GET",
        "url": f"{RESULTS_ITTF_BASE_URL}/{validated_code}/champ.json",
        "headers": _build_headers(user_agent),
    }


def get_results_ittf_day_matches_route(
    champ_code: str,
    match_date: date | str,
    *,
    user_agent: str = DEFAULT_RESULTS_ITTF_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one championship day's ``match/d{date}.json``."""
    validated_code = validate_champ_code(champ_code)
    validated_date = validate_match_date(match_date)
    return {
        "method": "GET",
        "url": f"{RESULTS_ITTF_BASE_URL}/{validated_code}/match/d{validated_date}.json",
        "headers": _build_headers(user_agent),
    }
