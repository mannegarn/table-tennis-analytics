"""Route builders and validators for USA Omnipong (``www.omnipong.com``)."""

from __future__ import annotations

import re
from typing import Any, Literal

UsaCategory = Literal["MS", "WS"]
UsaEventFamily = Literal["us_nationals", "us_open"]

USA_SINGLES_CATEGORIES: tuple[UsaCategory, ...] = ("MS", "WS")
USA_EVENT_FAMILIES: tuple[UsaEventFamily, ...] = ("us_nationals", "us_open")

USA_HOST = "www.omnipong.com"
USA_BASE_URL = f"https://{USA_HOST}"
ALLOWED_USA_HOSTS = frozenset({USA_HOST})
USA_TOURNEY_PATH = "/T-tourney.asp"
USA_TOURNEY_URL = f"{USA_BASE_URL}{USA_TOURNEY_PATH}"

DEFAULT_USA_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"
DEFAULT_USA_MAX_CONCURRENT_REQUESTS = 2
DEFAULT_USA_MIN_REQUEST_INTERVAL_SECONDS = 0.5
DEFAULT_USA_START_YEAR = 2021

MIN_USA_YEAR = 2011
MAX_USA_YEAR = 2100
_MAX_ID = 999_999_999

# Verified 2021-2026 US National Championships and US Open tournament r= IDs.
# Discovery still queries T-tourney.asp to capture date ranges, locations, and
# future 2027+ editions.
KNOWN_USA_TOURNAMENTS: dict[int, tuple[UsaEventFamily, int]] = {
    1861: ("us_nationals", 2021),
    2357: ("us_nationals", 2022),
    3066: ("us_nationals", 2023),
    3834: ("us_nationals", 2024),
    4625: ("us_nationals", 2025),
    5549: ("us_nationals", 2026),
    2058: ("us_open", 2021),
    2687: ("us_open", 2022),
    3404: ("us_open", 2023),
    4088: ("us_open", 2024),
    3912: ("us_open", 2025),
    5943: ("us_open", 2026),
}

_USA_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "en-US,en;q=0.9",
    "referer": f"{USA_TOURNEY_URL}?e=0",
}

_YEAR_STR_RE = re.compile(r"^[1-9][0-9]{3}$", re.ASCII)
_POS_INT_STR_RE = re.compile(r"^[1-9][0-9]{0,8}$", re.ASCII)
_NONNEG_INT_STR_RE = re.compile(r"^(?:0|[1-9][0-9]{0,8})$", re.ASCII)


def validate_user_agent(user_agent: str) -> str:
    """Validate an ASCII, control-character-free HTTP User-Agent string."""
    if (
        not isinstance(user_agent, str)
        or not user_agent
        or user_agent != user_agent.strip()
        or not user_agent.isascii()
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in user_agent)
    ):
        raise ValueError(f"Invalid user_agent: {user_agent!r}")
    return user_agent


def validate_usa_year(value: int | str) -> int:
    """Validate an Omnipong calendar year (2011 to 2100)."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid year parameter: {value!r}")
    if isinstance(value, int):
        year = value
    elif isinstance(value, str) and _YEAR_STR_RE.fullmatch(value.strip()):
        year = int(value.strip())
    else:
        raise ValueError(f"Invalid year parameter: {value!r}")
    if not (MIN_USA_YEAR <= year <= MAX_USA_YEAR):
        raise ValueError(
            f"year must be between {MIN_USA_YEAR} and {MAX_USA_YEAR}, got {year!r}"
        )
    return year


def _validate_positive_id(value: int | str, *, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name} parameter: {value!r}")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and _POS_INT_STR_RE.fullmatch(value.strip()):
        parsed = int(value.strip())
    else:
        raise ValueError(f"Invalid {name} parameter: {value!r}")
    if not (1 <= parsed <= _MAX_ID):
        raise ValueError(f"{name} must be between 1 and {_MAX_ID}, got {parsed!r}")
    return parsed


def _validate_nonneg_id(value: int | str, *, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name} parameter: {value!r}")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and _NONNEG_INT_STR_RE.fullmatch(value.strip()):
        parsed = int(value.strip())
    else:
        raise ValueError(f"Invalid {name} parameter: {value!r}")
    if not (0 <= parsed <= _MAX_ID):
        raise ValueError(f"{name} must be between 0 and {_MAX_ID}, got {parsed!r}")
    return parsed


def validate_usa_tournament_id(value: int | str) -> int:
    """Validate an Omnipong tournament ``r=`` identifier."""
    return _validate_positive_id(value, name="tournament_id")


def validate_usa_event_id(value: int | str) -> int:
    """Validate an Omnipong event ``ev=`` identifier."""
    return _validate_positive_id(value, name="ev")


def validate_usa_stage_id(value: int | str) -> int:
    """Validate an Omnipong stage ``st=`` identifier."""
    return _validate_positive_id(value, name="st")


def validate_usa_division_id(value: int | str) -> int:
    """Validate an Omnipong division ``dv=`` identifier (0 for primary draw)."""
    return _validate_nonneg_id(value, name="dv")


def validate_usa_player_id(value: int | str) -> int:
    """Validate an Omnipong persistent player ``p=`` identifier."""
    return _validate_positive_id(value, name="player_id")


def validate_usa_category(value: str) -> UsaCategory:
    """Validate a senior singles category code (``'MS'`` or ``'WS'``)."""
    if value == "MS":
        return "MS"
    if value == "WS":
        return "WS"
    raise ValueError(
        f"Invalid USA category: {value!r} (expected one of {USA_SINGLES_CATEGORIES})"
    )


def validate_usa_event_family(value: str) -> UsaEventFamily:
    """Validate an event family (``'us_nationals'`` or ``'us_open'``)."""
    if value == "us_nationals":
        return "us_nationals"
    if value == "us_open":
        return "us_open"
    raise ValueError(
        f"Invalid USA event_family: {value!r} (expected one of {USA_EVENT_FAMILIES})"
    )


def _build_headers(user_agent: str) -> dict[str, str]:
    """Validate ``user_agent`` and return standard Omnipong HTML request headers."""
    validated_ua = validate_user_agent(user_agent)
    return {
        **_USA_HTML_HEADERS,
        "user-agent": validated_ua,
    }


def get_usa_listing_index_route(
    *,
    user_agent: str = DEFAULT_USA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the Omnipong tournament search page."""
    return {
        "method": "GET",
        "url": USA_TOURNEY_URL,
        "params": {"e": "0"},
        "headers": _build_headers(user_agent),
    }


def get_usa_year_listing_route(
    year: int | str,
    *,
    user_agent: str = DEFAULT_USA_USER_AGENT,
) -> dict[str, Any]:
    """Build the POST request for one calendar year's Omnipong tournament listing."""
    validated_year = validate_usa_year(year)
    return {
        "method": "POST",
        "url": USA_TOURNEY_URL,
        "params": {"t": "9", "e": "0"},
        "data": {"Year": str(validated_year), "Keyword": ""},
        "headers": _build_headers(user_agent),
    }


def get_usa_summary_route(
    tournament_id: int | str,
    *,
    user_agent: str = DEFAULT_USA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one tournament's ``t=103`` event summary page."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    return {
        "method": "GET",
        "url": USA_TOURNEY_URL,
        "params": {"t": "103", "r": str(validated_tid)},
        "headers": _build_headers(user_agent),
    }


def get_usa_roster_route(
    tournament_id: int | str,
    *,
    user_agent: str = DEFAULT_USA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one tournament's ``t=100`` players-by-name roster."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    return {
        "method": "GET",
        "url": USA_TOURNEY_URL,
        "params": {"t": "100", "r": str(validated_tid)},
        "headers": _build_headers(user_agent),
    }


def get_usa_draw_route(
    tournament_id: int | str,
    ev: int | str,
    st: int | str,
    *,
    dv: int | str = 0,
    user_agent: str = DEFAULT_USA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``t=112`` event stage draw page."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    validated_ev = validate_usa_event_id(ev)
    validated_st = validate_usa_stage_id(st)
    validated_dv = validate_usa_division_id(dv)
    return {
        "method": "GET",
        "url": USA_TOURNEY_URL,
        "params": {
            "t": "112",
            "r": str(validated_tid),
            "ev": str(validated_ev),
            "st": str(validated_st),
            "dv": str(validated_dv),
        },
        "headers": _build_headers(user_agent),
    }


def get_usa_player_log_route(
    tournament_id: int | str,
    player_id: int | str,
    *,
    user_agent: str = DEFAULT_USA_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ``t=109`` player match log page."""
    validated_tid = validate_usa_tournament_id(tournament_id)
    validated_pid = validate_usa_player_id(player_id)
    return {
        "method": "GET",
        "url": USA_TOURNEY_URL,
        "params": {
            "t": "109",
            "r": str(validated_tid),
            "p": str(validated_pid),
        },
        "headers": _build_headers(user_agent),
    }
