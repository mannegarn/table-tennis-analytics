"""Route builders for DTTB click-TT discovery and mytischtennis.de endpoints."""

import re
from typing import Any
from urllib.parse import quote, urlencode

CLICK_TT_BASE_URL = "https://dttb.click-tt.de"
MYTISCHTENNIS_BASE_URL = "https://www.mytischtennis.de"

CLICK_TT_HOME_URL = f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/home"
CLICK_TT_ARCHIVE_URL = (
    f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/championshipArchive"
)
CLICK_TT_LEAGUE_PAGE_URL = (
    f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/leaguePage"
)
CLICK_TT_GROUP_PAGE_URL = (
    f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/groupPage"
)
CLICK_TT_MEETING_REPORT_URL = (
    f"{CLICK_TT_BASE_URL}/cgi-bin/WebObjects/nuLigaTTDE.woa/wa/groupMeetingReport"
)

# Full Chrome User-Agent required by mytischtennis.de to avoid HTTP 403.
DEFAULT_TTBL_DAMEN_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)

VALID_COMPETITION_TYPES = frozenset({"ligen", "pokalspiele"})
VALID_CLICK_TT_DISPLAY_TYPES = frozenset({"gesamt", "vorrunde", "rueckrunde"})
VALID_CLICK_TT_DISPLAY_DETAILS = frozenset({"meetings", "table"})

_SEASON_RE = re.compile(r"^(\d{4})-(\d{4})$")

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


def clicktt_championship_name(season: str, competition_type: str) -> str:
    """Derive the DTTB click-TT ``championship`` parameter for a season and type.

    Maps ``("2026-2027", "ligen")`` -> ``"DTTB 26/27"`` and
    ``("2025-2026", "pokalspiele")`` -> ``"DTTB Pokal 25/26"``.
    """
    comp = _validate_competition_type(competition_type)
    if not isinstance(season, str):
        raise ValueError(f"Invalid season: {season!r}")
    match = _SEASON_RE.match(season)
    if match is None:
        raise ValueError(f"Invalid season format {season!r}; expected 'YYYY-YYYY'")
    start_year = int(match.group(1))
    end_year = int(match.group(2))
    if end_year != start_year + 1:
        raise ValueError(
            f"Invalid season span {season!r}; end year must be start year + 1"
        )
    span = f"{start_year % 100:02d}/{end_year % 100:02d}"
    if comp == "ligen":
        return f"DTTB {span}"
    return f"DTTB Pokal {span}"


def _build_click_tt_group_page_params(
    championship: str,
    group_id: str,
    *,
    display_typ: str | None = "gesamt",
    display_detail: str | None = None,
) -> dict[str, str]:
    validated_championship = _validate_query_param(
        championship, name="championship", allow_spaces=True
    )
    validated_group = _validate_query_param(group_id, name="group_id")
    params: dict[str, str] = {}
    if display_typ is not None:
        if display_typ not in VALID_CLICK_TT_DISPLAY_TYPES:
            raise ValueError(
                f"Invalid display_typ {display_typ!r}; "
                f"expected one of {sorted(VALID_CLICK_TT_DISPLAY_TYPES)}"
            )
        params["displayTyp"] = display_typ
    if display_detail is not None:
        if display_detail not in VALID_CLICK_TT_DISPLAY_DETAILS:
            raise ValueError(
                f"Invalid display_detail {display_detail!r}; "
                f"expected one of {sorted(VALID_CLICK_TT_DISPLAY_DETAILS)}"
            )
        params["displayDetail"] = display_detail
    params["championship"] = validated_championship
    params["group"] = validated_group
    return params


def clicktt_group_page_url(
    championship: str,
    group_id: str,
    *,
    display_typ: str | None = "gesamt",
    display_detail: str | None = None,
) -> str:
    """Build the full ``dttb.click-tt.de`` ``groupPage`` URL."""
    params = _build_click_tt_group_page_params(
        championship,
        group_id,
        display_typ=display_typ,
        display_detail=display_detail,
    )
    return f"{CLICK_TT_GROUP_PAGE_URL}?{urlencode(params)}"


def get_click_tt_group_page_route(
    championship: str,
    group_id: str,
    *,
    display_typ: str | None = "gesamt",
    display_detail: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    """Build the GET request for one DTTB click-TT ``groupPage`` HTML page."""
    params = _build_click_tt_group_page_params(
        championship,
        group_id,
        display_typ=display_typ,
        display_detail=display_detail,
    )
    return {
        "method": "GET",
        "url": CLICK_TT_GROUP_PAGE_URL,
        "params": params,
        "headers": _build_click_tt_headers(user_agent),
    }


def _build_click_tt_meeting_report_params(
    championship: str,
    group_id: str,
    meeting_id: str,
) -> dict[str, str]:
    validated_meeting = _validate_query_param(meeting_id, name="meeting_id")
    validated_championship = _validate_query_param(
        championship, name="championship", allow_spaces=True
    )
    validated_group = _validate_query_param(group_id, name="group_id")
    return {
        "meeting": validated_meeting,
        "championship": validated_championship,
        "group": validated_group,
    }


def clicktt_meeting_report_url(
    championship: str,
    group_id: str,
    meeting_id: str,
) -> str:
    """Build the full ``dttb.click-tt.de`` ``groupMeetingReport`` URL."""
    params = _build_click_tt_meeting_report_params(championship, group_id, meeting_id)
    return f"{CLICK_TT_MEETING_REPORT_URL}?{urlencode(params)}"


def get_click_tt_meeting_report_route(
    championship: str,
    group_id: str,
    meeting_id: str,
    *,
    user_agent: str | None = None,
) -> dict[str, Any]:
    """Build the GET request for one DTTB click-TT ``groupMeetingReport`` page."""
    params = _build_click_tt_meeting_report_params(championship, group_id, meeting_id)
    return {
        "method": "GET",
        "url": CLICK_TT_MEETING_REPORT_URL,
        "params": params,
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
