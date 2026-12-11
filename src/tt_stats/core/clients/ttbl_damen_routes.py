"""Route builders for DTTB click-TT discovery and mytischtennis.de endpoints."""

from typing import Any
from urllib.parse import quote

CLICK_TT_BASE_URL = "https://dttb.click-tt.de"
MYTISCHTENNIS_BASE_URL = "https://www.mytischtennis.de"

CLICK_TT_HOME_URL = f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/home"
CLICK_TT_ARCHIVE_URL = (
    f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/championshipArchive"
)
CLICK_TT_LEAGUE_PAGE_URL = (
    f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage"
)

# Full Chrome User-Agent required by mytischtennis.de to avoid HTTP 403.
DEFAULT_TTBL_DAMEN_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)

VALID_COMPETITION_TYPES = frozenset({"ligen", "pokalspiele"})

REMIX_SCHEDULE_ROUTE_ID = (
    "routes/click-tt+/$association+/$season+/$type+/$groupname.gruppe.$urlid+"
    "/spielplan.$filter"
)
REMIX_MATCH_ROUTE_ID = (
    "routes/click-tt+/$association+/$season+/$type+/$groupname.gruppe.$urlid+"
    "/spielbericht.$meeting_id.$meeting_name"
)

_CLICK_TT_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
}

_MYTISCHTENNIS_HTML_HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "accept-language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": f"{MYTISCHTENNIS_BASE_URL}/",
}

_MYTISCHTENNIS_JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": f"{MYTISCHTENNIS_BASE_URL}/",
}

_FORBIDDEN_SEGMENT_CHARS = frozenset({"/", "\\", "?", "#"})


def _encode_path_segment(value: str, *, name: str) -> str:
    """Validate and percent-encode one URL path segment."""
    if (
        not value
        or value != value.strip()
        or any(ch.isspace() for ch in value)
        or value in {".", ".."}
        or any(ch in _FORBIDDEN_SEGMENT_CHARS for ch in value)
    ):
        raise ValueError(f"Invalid {name} path segment: {value!r}")
    return quote(value, safe="")


def _validate_competition_type(competition_type: str) -> str:
    """Ensure ``competition_type`` is one of the supported Click-TT types."""
    if competition_type not in VALID_COMPETITION_TYPES:
        raise ValueError(
            f"Invalid competition_type {competition_type!r}; "
            f"expected one of {sorted(VALID_COMPETITION_TYPES)}"
        )
    return competition_type


def _validate_query_param(value: str, *, name: str, allow_spaces: bool = False) -> str:
    """Validate a non-empty query parameter string."""
    if not value or value != value.strip() or any(ord(ch) < 32 for ch in value):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    if not allow_spaces and any(ch.isspace() for ch in value):
        raise ValueError(f"Invalid {name} query parameter: {value!r}")
    return value


def _build_remix_route(
    url: str,
    *,
    route_id: str,
    remix_data: bool,
    user_agent: str,
) -> dict[str, Any]:
    """Build a mytischtennis.de route for either Remix ``_data`` JSON or HTML."""
    if remix_data:
        return {
            "method": "GET",
            "url": url,
            "params": {"_data": route_id},
            "headers": {
                **_MYTISCHTENNIS_JSON_HEADERS,
                "user-agent": user_agent,
            },
        }
    return {
        "method": "GET",
        "url": url,
        "headers": {
            **_MYTISCHTENNIS_HTML_HEADERS,
            "user-agent": user_agent,
        },
    }


def _build_click_tt_headers(user_agent: str | None) -> dict[str, str]:
    headers = dict(_CLICK_TT_HTML_HEADERS)
    if user_agent is not None:
        headers["user-agent"] = user_agent
    return headers


def get_click_tt_home_route(
    *,
    user_agent: str | None = DEFAULT_TTBL_DAMEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the DTTB click-TT home HTML page."""
    return {
        "method": "GET",
        "url": CLICK_TT_HOME_URL,
        "headers": _build_click_tt_headers(user_agent),
    }


def get_click_tt_archive_route(
    *,
    federation: str = "DTTB",
    user_agent: str | None = DEFAULT_TTBL_DAMEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for the DTTB click-TT championship archive page."""
    validated_federation = _validate_query_param(federation, name="federation")
    return {
        "method": "GET",
        "url": CLICK_TT_ARCHIVE_URL,
        "params": {"federation": validated_federation},
        "headers": _build_click_tt_headers(user_agent),
    }


def get_click_tt_league_page_route(
    championship: str,
    *,
    user_agent: str | None = DEFAULT_TTBL_DAMEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for one DTTB click-TT championship ``leaguePage``."""
    validated_championship = _validate_query_param(
        championship, name="championship", allow_spaces=True
    )
    return {
        "method": "GET",
        "url": CLICK_TT_LEAGUE_PAGE_URL,
        "params": {"championship": validated_championship},
        "headers": _build_click_tt_headers(user_agent),
    }


def get_ttbl_damen_schedule_route(
    season_slug: str,
    competition_type: str,
    group_slug: str,
    group_id: str,
    *,
    filter_name: str = "gesamt",
    remix_data: bool = True,
    user_agent: str = DEFAULT_TTBL_DAMEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for a mytischtennis.de group schedule."""
    enc_season = _encode_path_segment(season_slug, name="season_slug")
    comp = _validate_competition_type(competition_type)
    enc_group_slug = _encode_path_segment(group_slug, name="group_slug")
    enc_group_id = _encode_path_segment(group_id, name="group_id")
    enc_filter = _encode_path_segment(filter_name, name="filter_name")
    url = (
        f"{MYTISCHTENNIS_BASE_URL}/click-tt/DTTB/{enc_season}/{comp}"
        f"/{enc_group_slug}/gruppe/{enc_group_id}/spielplan/{enc_filter}"
    )
    return _build_remix_route(
        url,
        route_id=REMIX_SCHEDULE_ROUTE_ID,
        remix_data=remix_data,
        user_agent=user_agent,
    )


def get_ttbl_damen_match_route(
    season_slug: str,
    competition_type: str,
    group_slug: str,
    group_id: str,
    meeting_id: str,
    *,
    meeting_name: str = "match",
    remix_data: bool = True,
    user_agent: str = DEFAULT_TTBL_DAMEN_USER_AGENT,
) -> dict[str, Any]:
    """Build the GET request for a mytischtennis.de tie match report."""
    enc_season = _encode_path_segment(season_slug, name="season_slug")
    comp = _validate_competition_type(competition_type)
    enc_group_slug = _encode_path_segment(group_slug, name="group_slug")
    enc_group_id = _encode_path_segment(group_id, name="group_id")
    enc_meeting_id = _encode_path_segment(meeting_id, name="meeting_id")
    enc_meeting_name = _encode_path_segment(meeting_name, name="meeting_name")
    url = (
        f"{MYTISCHTENNIS_BASE_URL}/click-tt/DTTB/{enc_season}/{comp}"
        f"/{enc_group_slug}/gruppe/{enc_group_id}"
        f"/spielbericht/{enc_meeting_id}/{enc_meeting_name}"
    )
    return _build_remix_route(
        url,
        route_id=REMIX_MATCH_ROUTE_ID,
        remix_data=remix_data,
        user_agent=user_agent,
    )
