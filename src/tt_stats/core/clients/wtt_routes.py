"""Route builders for the WTT website API.

The API expects a JSON body whose ``custom_filter`` value is itself a JSON
string. That quirk is preserved here and covered by a unit test, because
guessing it would produce an empty or rejected response.
"""

import json
from typing import Any

#: Shared Frontdoor host serving WTT calendar, live-results, sponsors, and commentary.
_VM_FRONTDOOR_BASE_URL = (
    "https://wtt-website-api-vm-frontdoor-hhaec5epbhdyfugz.a01.azurefd.net"
)
WTT_CALENDAR_URL = f"{_VM_FRONTDOOR_BASE_URL}/primary/api/eventcalendar"
WTT_MATCH_ENTRIES_URL = (
    f"{_VM_FRONTDOOR_BASE_URL}/liveeventsapi/api/cms/GetOfficialResult"
)
WTT_EVENT_SPONSORS_URL_PREFIX = (
    f"{_VM_FRONTDOOR_BASE_URL}/liveeventsapi/api/cms/GetEventEquipmentwithLogo"
)
WTT_MATCH_COMMENTARY_URL_PREFIX = (
    f"{_VM_FRONTDOOR_BASE_URL}/primary/api/match/commentary"
)

#: Web frontdoor host serving the matchcentre matchdata and archived results JSON.
_WEB_FRONTDOOR_BASE_URL = "https://wtt-web-frontdoor-cthahjeqhbh6aqe3.a01.azurefd.net"
WTT_MATCH_DETAILS_URL_PREFIX = f"{_WEB_FRONTDOOR_BASE_URL}/matchdata/matchcentre"
WTT_ARCHIVED_RESULTS_URL_PREFIX = f"{_WEB_FRONTDOOR_BASE_URL}/websitearchivedresults"

#: Uncached web frontdoor host serving minimal official-result lists.
_WEB_FRONTDOOR_UNCACHED_BASE_URL = (
    "https://wtt-web-frontdoor-withoutcache-cqakg0andqf5hchn.a01.azurefd.net"
)
WTT_MATCH_ENTRIES_MINIMAL_URL_PREFIX = (
    f"{_WEB_FRONTDOOR_UNCACHED_BASE_URL}/websitecacheddata"
)

#: TTU Connect host serving player profile details.
_TTU_CONNECT_BASE_URL = (
    "https://wtt-ttu-connect-frontdoor-g6gwg6e2bgc6gdfm.a01.azurefd.net"
)
WTT_PLAYER_DETAILS_URL = f"{_TTU_CONNECT_BASE_URL}/Players/GetPlayers"
DEFAULT_WTT_TTU_API_KEY = "2bf8b222-532c-4c60-8ebe-eb6fdfebe84a"
DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE = 1000

#: Every match-list request uses the same document code. Measured against a
#: 2025 event (306 rows) and late-2021 events (215-368 rows): one code covers
#: men's, women's, doubles and mixed draws.
MATCH_ENTRIES_DOCUMENT_CODE = "TTE"

DEFAULT_WTT_API_KEY = "S_WTT_882jjh7basdj91834783mds8j2jsd81"
DEFAULT_WTT_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 11.0; Surface Duo) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Mobile Safari/537.36"
)

_COMMON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "origin": "https://www.worldtabletennis.com",
    "referer": "https://www.worldtabletennis.com/",
    "accept-language": "en-GB,en;q=0.9",
    "cache-control": "no-cache",
    "content-type": "application/json",
    "dnt": "1",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "sec-ch-ua": '"Chromium";v="140", "Not=A?Brand";v="24", "Google Chrome";v="140"',
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "cross-site",
}


def get_events_year_route(
    year: int,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the POST request for one year of the WTT event calendar.

    Args:
        year: Calendar year to request.
        api_key: Value for the ``secapimkey`` header.
        user_agent: User agent advertised to the site.

    Returns:
        A mapping with ``method``, ``url``, ``json_payload`` and ``headers``.
    """
    inner_filter: list[dict[str, str]] = [
        {
            "name": "StartDateTime",
            "value": str(year),
            "custom_handling": "multimatch_year_or_filter",
            "condition": "or_start",
        },
        {
            "name": "FromStartDate",
            "value": str(year),
            "custom_handling": "multimatch_year_or_filter",
            "condition": "or_end",
        },
    ]

    return {
        "method": "POST",
        "url": WTT_CALENDAR_URL,
        "json_payload": {"custom_filter": json.dumps(inner_filter)},
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_match_entries_route(
    event_id: int,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one event's match list.

    Unlike the calendar, this endpoint takes query parameters, and its response
    is a bare JSON array of match rows rather than a ``rows`` envelope.

    Args:
        event_id: WTT EventId to fetch the match list for.
        api_key: Value for the ``secapimkey`` header.
        user_agent: User agent advertised to the site.

    Returns:
        A mapping with ``method``, ``url``, ``params`` and ``headers``.
    """
    return {
        "method": "GET",
        "url": WTT_MATCH_ENTRIES_URL,
        "params": {
            "EventId": str(event_id),
            "DocumentCode": MATCH_ENTRIES_DOCUMENT_CODE,
        },
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_match_entries_minimal_route(
    event_id: int,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one event's cached minimal match list.

    Fallback when ``GetOfficialResult`` returns HTTP 500 on archived events.
    """
    return {
        "method": "GET",
        "url": (
            f"{WTT_MATCH_ENTRIES_MINIMAL_URL_PREFIX}/{event_id}"
            "/officialresult/officialresult_minimal.json"
        ),
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_archived_results_route(
    event_id: int,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one event's archived officialresult JSON."""
    return {
        "method": "GET",
        "url": (
            f"{WTT_ARCHIVED_RESULTS_URL_PREFIX}/{event_id}"
            "/officialresult/officialresult.json"
        ),
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_event_sponsors_route(
    event_id: int,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one event's sponsor and equipment list.

    The event id is part of the URL path rather than a query parameter, and the
    response is a bare JSON array of sponsor objects.

    Args:
        event_id: WTT EventId to fetch sponsors for.
        api_key: Value for the ``secapimkey`` header.
        user_agent: User agent advertised to the site.

    Returns:
        A mapping with ``method``, ``url`` and ``headers``.
    """
    return {
        "method": "GET",
        "url": f"{WTT_EVENT_SPONSORS_URL_PREFIX}/{event_id}",
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_match_details_route(
    event_id: int,
    document_code: str,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one match's matchcentre JSON document.

    Args:
        event_id: WTT EventId the match belongs to.
        document_code: Match document code within the event.
        api_key: Value for the ``secapimkey`` header.
        user_agent: User agent advertised to the site.

    Returns:
        A mapping with ``method``, ``url`` and ``headers``.
    """
    return {
        "method": "GET",
        "url": f"{WTT_MATCH_DETAILS_URL_PREFIX}/{event_id}/{document_code}.json",
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_match_commentary_route(
    event_id: int,
    document_code: str,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one match's commentary stream."""
    return {
        "method": "GET",
        "url": f"{WTT_MATCH_COMMENTARY_URL_PREFIX}/{event_id}/{document_code}",
        "headers": {
            **_COMMON_HEADERS,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_player_details_route(
    player_id: int,
    *,
    api_key: str = DEFAULT_WTT_API_KEY,
    ttu_api_key: str = DEFAULT_WTT_TTU_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one player's details by ITTF ID."""
    return {
        "method": "GET",
        "url": WTT_PLAYER_DETAILS_URL,
        "params": {"IttfId": str(player_id)},
        "headers": {
            **_COMMON_HEADERS,
            "apikey": ttu_api_key,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }


def get_player_directory_page_route(
    page: int,
    *,
    page_size: int = DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE,
    api_key: str = DEFAULT_WTT_API_KEY,
    ttu_api_key: str = DEFAULT_WTT_TTU_API_KEY,
    user_agent: str = DEFAULT_WTT_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one page of the full WTT player directory."""
    return {
        "method": "GET",
        "url": WTT_PLAYER_DETAILS_URL,
        "params": {"limit": str(page_size), "page": str(page)},
        "headers": {
            **_COMMON_HEADERS,
            "apikey": ttu_api_key,
            "secapimkey": api_key,
            "user-agent": user_agent,
        },
    }
