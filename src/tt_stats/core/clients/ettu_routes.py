"""Route builders for the ETTU Stupa OTT API (``ettu.tv``)."""

from typing import Any

ETTU_WEB_BASE_URL = "https://www.ettu.tv"
ETTU_API_BASE_URL = "https://api-eu.stupaevents.com"
ETTU_TENANT = "ettu"

ETTU_EVENTS_URL = f"{ETTU_API_BASE_URL}/ott/v1/get_events"
ETTU_EVENT_CATEGORIES_URL = f"{ETTU_API_BASE_URL}/ott/v1/get_events_categories"
ETTU_STAGES_URL = f"{ETTU_API_BASE_URL}/ott/v1/get_stages"
ETTU_MATCHES_URL = f"{ETTU_API_BASE_URL}/ott/v1/matches"
ETTU_EVENT_PARTICIPANTS_URL = f"{ETTU_API_BASE_URL}/ott/v1/get_event_participants"

MAX_ETTU_PAGE_LIMIT = 1000

DEFAULT_ETTU_USER_AGENT = "PingPongStats/1.0 (non-commercial table tennis research)"

_ETTU_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9",
    "origin": ETTU_WEB_BASE_URL,
    "referer": f"{ETTU_WEB_BASE_URL}/",
    "tenant": ETTU_TENANT,
}


def _validate_positive_int_id(value: int | str, *, name: str) -> str:
    """Validate a positive integer ID (e.g. ``event_id`` or ``event_category_id``)."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"Invalid {name} query parameter: {value!r}")
        return str(value)
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or not value.isascii()
        or not value.isdigit()
        or int(value) <= 0
    ):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    return str(int(value))


def _validate_positive_int(
    value: int,
    *,
    name: str,
    maximum: int | None = None,
) -> str:
    """Validate a positive integer pagination parameter (rejecting bools)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    if maximum is not None and value > maximum:
        raise ValueError(
            f"Invalid {name} query parameter: {value!r}; expected <= {maximum}"
        )
    return str(value)


def _validate_bool_param(value: bool, *, name: str) -> str:
    """Serialize a strict boolean query parameter to ``'true'`` or ``'false'``."""
    if not isinstance(value, bool):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    return "true" if value else "false"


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
        **_ETTU_JSON_HEADERS,
        "user-agent": user_agent,
    }


def get_ettu_events_route(
    *,
    page: int = 1,
    limit: int = 100,
    published: bool | None = True,
    user_agent: str = DEFAULT_ETTU_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the ETTU event catalog."""
    params: dict[str, str] = {
        "page": _validate_positive_int(page, name="page"),
        "limit": _validate_positive_int(
            limit,
            name="limit",
            maximum=MAX_ETTU_PAGE_LIMIT,
        ),
    }
    if published is not None:
        params["published"] = _validate_bool_param(published, name="published")
    return {
        "method": "GET",
        "url": ETTU_EVENTS_URL,
        "params": params,
        "headers": _build_headers(user_agent),
    }


def get_ettu_event_categories_route(
    event_id: int | str,
    *,
    include_subcategories: bool = True,
    sort_by_id: bool = True,
    user_agent: str = DEFAULT_ETTU_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ETTU event's category list."""
    validated_event_id = _validate_positive_int_id(event_id, name="event_id")
    return {
        "method": "GET",
        "url": ETTU_EVENT_CATEGORIES_URL,
        "params": {
            "event_id": validated_event_id,
            "include_subcategories": _validate_bool_param(
                include_subcategories,
                name="include_subcategories",
            ),
            "sort_by_id": _validate_bool_param(sort_by_id, name="sort_by_id"),
        },
        "headers": _build_headers(user_agent),
    }


def get_ettu_stages_route(
    event_id: int | str,
    event_category_id: int | str,
    *,
    fetch_rule_settings: bool = True,
    user_agent: str = DEFAULT_ETTU_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one ETTU category's stages and rule metadata."""
    validated_event_id = _validate_positive_int_id(event_id, name="event_id")
    validated_category_id = _validate_positive_int_id(
        event_category_id,
        name="event_category_id",
    )
    return {
        "method": "GET",
        "url": ETTU_STAGES_URL,
        "params": {
            "event_id": validated_event_id,
            "event_category_id": validated_category_id,
            "fetch_rule_settings": _validate_bool_param(
                fetch_rule_settings,
                name="fetch_rule_settings",
            ),
        },
        "headers": _build_headers(user_agent),
    }


def get_ettu_matches_route(
    event_category_id: int | str,
    *,
    load_sub_matches: bool = True,
    is_golden_match: bool | None = None,
    user_agent: str = DEFAULT_ETTU_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for all matches (and nested team rubbers) in a category."""
    validated_category_id = _validate_positive_int_id(
        event_category_id,
        name="event_category_id",
    )
    params: dict[str, str] = {
        "event_category_id": validated_category_id,
        "load_sub_matches": _validate_bool_param(
            load_sub_matches,
            name="load_sub_matches",
        ),
    }
    if is_golden_match is not None:
        params["is_golden_match"] = _validate_bool_param(
            is_golden_match,
            name="is_golden_match",
        )
    return {
        "method": "GET",
        "url": ETTU_MATCHES_URL,
        "params": params,
        "headers": _build_headers(user_agent),
    }


def get_ettu_event_participants_route(
    event_id: int | str,
    *,
    page: int = 1,
    limit: int = MAX_ETTU_PAGE_LIMIT,
    user_agent: str = DEFAULT_ETTU_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for an ETTU event's registered participant roster."""
    validated_event_id = _validate_positive_int_id(event_id, name="event_id")
    return {
        "method": "GET",
        "url": ETTU_EVENT_PARTICIPANTS_URL,
        "params": {
            "event_id": validated_event_id,
            "page": _validate_positive_int(page, name="page"),
            "limit": _validate_positive_int(
                limit,
                name="limit",
                maximum=MAX_ETTU_PAGE_LIMIT,
            ),
        },
        "headers": _build_headers(user_agent),
    }
