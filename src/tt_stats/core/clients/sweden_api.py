"""Async HTTP client and scope classifiers for Swedish table tennis upstreams."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from typing import Any, Literal

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.sweden_routes import (
    MAX_SBTF_PAGE_LIMIT,
    get_sbtf_event_categories_route,
    get_sbtf_event_participants_route,
    get_sbtf_events_route,
    get_sbtf_matches_route,
    get_ttstat_medalists_route,
    get_ttstat_player_route,
    get_ttstat_season_matches_route,
    get_ttstat_season_standings_route,
    get_ttstat_team_match_route,
    get_ttstat_team_seasons_route,
    validate_user_agent,
)
from tt_stats.core.config import Settings, get_settings

SwedenPingisliganPhase = Literal[
    "regular",
    "championship_group",
    "relegation_group",
    "playoffs",
    "relegation_playoffs",
]
SwedenGenderScope = Literal["M", "F"]

SBTF_EVENT_STATUS_ONGOING = 13
SBTF_EVENT_STATUS_COMPLETED = 15

_ALLOWED_SWEDEN_HOSTS = frozenset(
    {
        "www.ttstat.se",
        "ttstat.se",
        "api-eu.stupaevents.com",
    }
)
_DISALLOWED_TTSTAT_PREFIXES = ("/admin", "/test", "/icon-preview", "/error")

_SEASON_SPAN_RE = re.compile(r"^(\d{4})/(\d{4})$")
_PINGISLIGAN_EVENT_RE = re.compile(
    r"^pingisligan(?:\s+by\s+stiga)?\s+(herrar|damer)$",
    re.IGNORECASE,
)
_SBTF_SM_EVENT_RE = re.compile(
    r"^bordtennis[-\s]+sm\s+(20\d{2})$",
    re.IGNORECASE,
)
_SBTF_DISALLOWED_EVENT_RE = re.compile(
    r"\b(?:para|ungdom|veteran|mini|parkinson|alzheimer|lag|mixed|distrikt|kval|test)\b",
    re.IGNORECASE,
)
_PART_PHASE_MAP: dict[str, SwedenPingisliganPhase] = {
    "grundserien": "regular",
    "all": "regular",
    "alla": "regular",
    "": "regular",
    "mästerskapsserien": "championship_group",
    "allsvenskan": "relegation_group",
    "slutspel": "playoffs",
    "kval": "relegation_playoffs",
    "kvalspel": "relegation_playoffs",
}


def parse_ttstat_pingisligan_season(
    season_label: str | None,
    event_label: str | None,
    part_label: str | None = None,
    *,
    start_season: int = 2021,
) -> tuple[str, int, SwedenGenderScope, SwedenPingisliganPhase] | None:
    """Classify one ``ttstat.se`` season/event/part triple for Pingisligan scope.

    Returns ``(season, season_start_year, gender_scope, phase)`` when the row
    belongs to senior Pingisligan Herrar or Damer on or after ``start_season``,
    otherwise ``None``.
    """
    if not isinstance(season_label, str) or not isinstance(event_label, str):
        return None

    clean_season = " ".join(season_label.split())
    span_match = _SEASON_SPAN_RE.fullmatch(clean_season)
    if span_match is None:
        return None
    start_year = int(span_match.group(1))
    end_year = int(span_match.group(2))
    if end_year != start_year + 1 or start_year < start_season:
        return None

    clean_event = " ".join(event_label.split())
    event_match = _PINGISLIGAN_EVENT_RE.fullmatch(clean_event)
    if event_match is None:
        return None
    gender_scope: SwedenGenderScope = (
        "M" if event_match.group(1).lower() == "herrar" else "F"
    )

    clean_part = (
        " ".join(part_label.split()).lower() if isinstance(part_label, str) else ""
    )
    phase = _PART_PHASE_MAP.get(clean_part)
    if phase is None:
        return None
    # ``Allsvenskan`` as a sub-phase exists only as the bottom split group of
    # Pingisligan Damer (2025/2026+); reject any unexpected men's Allsvenskan.
    if phase == "relegation_group" and gender_scope != "F":
        return None

    return (f"{start_year}-{end_year}", start_year, gender_scope, phase)


def classify_sbtf_sm_event(
    event: dict[str, Any],
    *,
    min_year: int = 2021,
) -> tuple[int, str] | None:
    """Return ``(event_year, clean_name)`` if ``event`` is a senior Bordtennis-SM.

    Fails closed on deleted/non-boolean ``is_deleted``, youth/para/veteran/team
    championships, test shells, and years before ``min_year``.
    """
    if not isinstance(event, dict):
        return None
    is_deleted = event.get("is_deleted")
    if is_deleted is not False and is_deleted is not None:
        return None

    raw_name = event.get("name")
    if not isinstance(raw_name, str):
        return None
    clean_name = " ".join(raw_name.split())
    if not clean_name:
        return None
    normalized_name = (
        clean_name.replace("\u2013", "-").replace("\u2014", "-").replace("\u2012", "-")
    )
    if _SBTF_DISALLOWED_EVENT_RE.search(normalized_name):
        return None

    match = _SBTF_SM_EVENT_RE.fullmatch(normalized_name)
    if match is None:
        return None
    year = int(match.group(1))
    if year < min_year:
        return None
    return (year, f"Bordtennis-SM {year}")


def classify_sbtf_sm_category(
    category: dict[str, Any],
) -> tuple[Literal["men", "women"], str, str] | None:
    """Return ``(gender_category, display_label, abbr)`` for senior SM singles only.

    Accepts only Senior Men's Singles (``HS`` / ``Herrar Singel``) and Senior
    Women's Singles (``DS`` / ``Damer Singel``) with ``participant_type_id == 1``.
    Rejects U20 (``H20``/``D20``), doubles, mixed doubles, and team categories.
    """
    if not isinstance(category, dict):
        return None
    is_active = category.get("is_active")
    if is_active is False:
        return None

    ptype = category.get("participant_type_id")
    if isinstance(ptype, bool) or ptype != 1:
        return None

    raw_label = category.get("category_display_label") or category.get("name") or ""
    raw_abbr = category.get("abbr") or ""
    if not isinstance(raw_label, str) or not isinstance(raw_abbr, str):
        return None

    label = " ".join(raw_label.split())
    abbr = " ".join(raw_abbr.split()).upper()
    label_low = label.lower()

    # Explicitly reject youth/age-restricted/doubles/para categories.
    if re.search(r"\b(?:h20|d20|u\d+|20|dubbel|double|mixed|lag|para)\b", label_low):
        return None
    if re.search(r"(?:20|D$|MX|HD|DD)", abbr) and abbr not in {"HS", "DS"}:
        return None

    gender_id = category.get("gender_id")
    if (abbr == "HS" or label_low in {"herrar singel", "herrsingel"}) and (
        gender_id in (None, 3) and not isinstance(gender_id, bool)
    ):
        return ("men", label or "Herrar Singel", abbr or "HS")
    if (abbr == "DS" or label_low in {"damer singel", "damsingel"}) and (
        gender_id in (None, 2) and not isinstance(gender_id, bool)
    ):
        return ("women", label or "Damer Singel", abbr or "DS")
    return None


def _validate_stupa_envelope(
    response: ApiResponse,
    *,
    endpoint: str,
) -> Any:
    """Verify Stupa JSON response returns a strict integer ``code == 200`` envelope."""
    payload = response.data
    if isinstance(payload, dict):
        code = payload.get("code")
        if isinstance(code, bool) or not isinstance(code, int) or code != 200:
            raise ApiPayloadError(
                f"Unexpected Stupa SBTF {endpoint} envelope code: {code!r}",
                status_code=response.status_code,
            )
        if "data" not in payload:
            raise ApiPayloadError(
                f"Missing 'data' field in Stupa SBTF {endpoint} envelope",
                status_code=response.status_code,
            )
        return payload["data"]
    raise ApiPayloadError(
        f"Expected JSON object envelope from Stupa SBTF {endpoint}, "
        f"got {type(payload).__name__}",
        status_code=response.status_code,
    )


async def _guard_outgoing_sweden_request(request: httpx.Request) -> None:
    """Block redirects or requests to disallowed hosts, HTTP, or robots paths."""
    url = request.url
    host = (url.host or "").lower()
    path = url.path.lower()

    if url.scheme != "https" or host not in _ALLOWED_SWEDEN_HOSTS:
        raise ApiRequestError(f"Blocked disallowed Sweden upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(
            f"Blocked non-standard port on Sweden upstream URL: {url}"
        )
    if host in {"www.ttstat.se", "ttstat.se"} and any(
        path == prefix or path.startswith(prefix + "/")
        for prefix in _DISALLOWED_TTSTAT_PREFIXES
    ):
        raise ApiRequestError(f"Blocked robots-disallowed ttstat URL: {url}")


class SwedenClient(RetryingHttpClient):
    """Bounded, paced async client for ``ttstat.se`` and Stupa SBTF OTT API."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
        min_request_interval_seconds: float | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        limit = (
            max_concurrent_requests
            if max_concurrent_requests is not None
            else resolved_settings.sweden_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        interval = (
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.sweden_min_request_interval_seconds
        )
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
            or interval < 0
        ):
            raise ValueError(
                "min_request_interval_seconds must be a non-negative finite number"
            )

        user_agent = resolved_settings.user_agent or resolved_settings.sweden_user_agent
        validate_user_agent(user_agent)

        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=True,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = user_agent
        self._min_request_interval_seconds = float(interval)
        self._pace_lock = asyncio.Lock()
        self._next_request_at = 0.0
        self._http.event_hooks["request"].append(_guard_outgoing_sweden_request)

    async def _wait_for_pacing_slot(self) -> None:
        """Space request starts across concurrent workers to stay polite."""
        if self._min_request_interval_seconds <= 0:
            return
        async with self._pace_lock:
            now = time.monotonic()
            if now < self._next_request_at:
                await asyncio.sleep(self._next_request_at - now)
                now = time.monotonic()
            self._next_request_at = now + self._min_request_interval_seconds

    async def _paced_get_text(self, route: dict[str, Any]) -> ApiResponse:
        await self._wait_for_pacing_slot()
        return await self.get_text(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    async def _paced_get_json(self, route: dict[str, Any]) -> ApiResponse:
        await self._wait_for_pacing_slot()
        return await self.get_json(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    # --- ttstat.se methods --------------------------------------------------

    async def fetch_ttstat_team_seasons(self, team_id: int | str) -> ApiResponse:
        """Fetch ``/teams/{team_id}/seasons`` HTML from ``ttstat.se``."""
        route = get_ttstat_team_seasons_route(team_id, user_agent=self._user_agent)
        return await self._paced_get_text(route)

    async def fetch_ttstat_medalists(self) -> ApiResponse:
        """Fetch ``/seasons/medalists`` HTML from ``ttstat.se``."""
        route = get_ttstat_medalists_route(user_agent=self._user_agent)
        return await self._paced_get_text(route)

    async def fetch_ttstat_season_matches(self, season_id: int | str) -> ApiResponse:
        """Fetch ``/seasons/{season_id}/team-matches`` HTML from ``ttstat.se``."""
        route = get_ttstat_season_matches_route(season_id, user_agent=self._user_agent)
        return await self._paced_get_text(route)

    async def fetch_ttstat_season_standings(self, season_id: int | str) -> ApiResponse:
        """Fetch ``/seasons/{season_id}/standings`` HTML from ``ttstat.se``."""
        route = get_ttstat_season_standings_route(
            season_id, user_agent=self._user_agent
        )
        return await self._paced_get_text(route)

    async def fetch_ttstat_team_match(self, tie_id: int | str) -> ApiResponse:
        """Fetch expanded ``/team-matches/{tie_id}`` HTML from ``ttstat.se``."""
        route = get_ttstat_team_match_route(tie_id, user_agent=self._user_agent)
        return await self._paced_get_text(route)

    async def fetch_ttstat_player(self, player_id: int | str) -> ApiResponse:
        """Fetch ``/players/{player_id}`` profile HTML from ``ttstat.se``."""
        route = get_ttstat_player_route(player_id, user_agent=self._user_agent)
        return await self._paced_get_text(route)

    # --- Stupa SBTF methods -------------------------------------------------

    async def fetch_sbtf_events(
        self,
        *,
        page: int = 1,
        limit: int = 200,
    ) -> ApiResponse:
        """Fetch one page of SBTF Stupa events."""
        route = get_sbtf_events_route(
            page=page, limit=limit, user_agent=self._user_agent
        )
        return await self._paced_get_json(route)

    async def fetch_all_sbtf_events(
        self,
        *,
        limit: int = 200,
        max_pages: int = 20,
    ) -> list[dict[str, Any]]:
        """Paginate through all SBTF Stupa events, failing loudly on truncation."""
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
        ):
            raise ValueError("max_pages must be a positive integer")

        events: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        expected_total: int | None = None
        for page in range(1, max_pages + 1):
            route = get_sbtf_events_route(
                page=page, limit=limit, user_agent=self._user_agent
            )
            response = await self._paced_get_json(route)
            data = _validate_stupa_envelope(response, endpoint="get_events")
            if not isinstance(data, list):
                raise ApiPayloadError(
                    "Expected list in Stupa SBTF get_events data, "
                    f"got {type(data).__name__}",
                    status_code=response.status_code,
                )
            raw_total = response.data.get("total")
            page_total: int | None = None
            if raw_total is not None:
                if (
                    isinstance(raw_total, bool)
                    or not isinstance(raw_total, int)
                    or raw_total < 0
                ):
                    raise ApiPayloadError(
                        f"Invalid total in Stupa SBTF get_events: {raw_total!r}",
                        status_code=response.status_code,
                    )
                page_total = raw_total
                if page == 1:
                    expected_total = page_total

            added = 0
            for idx, item in enumerate(data):
                if not isinstance(item, dict):
                    raise ApiPayloadError(
                        f"Expected object at index {idx} in Stupa SBTF get_events",
                        status_code=response.status_code,
                    )
                item_id = item.get("id")
                dedupe_key = (
                    f"id:{item_id}"
                    if item_id is not None and not isinstance(item_id, bool)
                    else json.dumps(item, sort_keys=True, ensure_ascii=False)
                )
                if dedupe_key not in seen_keys:
                    seen_keys.add(dedupe_key)
                    events.append(item)
                    added += 1

            target_total = page_total if page_total is not None else expected_total
            if target_total is not None:
                if len(events) >= target_total:
                    return events
                if not data or added == 0:
                    raise ApiPayloadError(
                        "Stalled pagination in Stupa SBTF get_events with "
                        f"{len(events)}/{target_total} events after page {page}",
                        status_code=response.status_code,
                    )
            else:
                if not data or len(data) < limit:
                    return events
                if added == 0:
                    raise ApiPayloadError(
                        f"Stalled pagination in Stupa SBTF get_events on page {page}",
                        status_code=response.status_code,
                    )

        raise ApiPayloadError(
            f"Stupa SBTF get_events exceeded max_pages={max_pages}",
            status_code=200,
        )

    async def fetch_sbtf_event_categories(
        self,
        event_id: int | str,
    ) -> list[dict[str, Any]]:
        """Fetch all categories for one SBTF Stupa event."""
        route = get_sbtf_event_categories_route(event_id, user_agent=self._user_agent)
        response = await self._paced_get_json(route)
        data = _validate_stupa_envelope(response, endpoint="get_events_categories")
        if not isinstance(data, list):
            raise ApiPayloadError(
                f"Expected list in Stupa SBTF get_events_categories data, "
                f"got {type(data).__name__}",
                status_code=response.status_code,
            )
        for idx, item in enumerate(data):
            if not isinstance(item, dict):
                raise ApiPayloadError(
                    f"Expected object at index {idx} in Stupa SBTF "
                    "get_events_categories",
                    status_code=response.status_code,
                )
        return data

    async def fetch_sbtf_category_matches(
        self,
        event_category_id: int | str,
    ) -> ApiResponse:
        """Fetch all matches for one SBTF Stupa category and return normalized JSON."""
        route = get_sbtf_matches_route(event_category_id, user_agent=self._user_agent)
        response = await self._paced_get_json(route)
        payload = response.data
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            data = _validate_stupa_envelope(response, endpoint="matches")
            if not isinstance(data, list):
                raise ApiPayloadError(
                    "Expected list in Stupa SBTF matches data, "
                    f"got {type(data).__name__}",
                    status_code=response.status_code,
                )
            items = data
        else:
            raise ApiPayloadError(
                f"Expected JSON list or envelope from Stupa SBTF matches, "
                f"got {type(payload).__name__}",
                status_code=response.status_code,
            )

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise ApiPayloadError(
                    f"Expected object at index {idx} in Stupa SBTF matches",
                    status_code=response.status_code,
                )

        serialized = json.dumps(items, sort_keys=True, ensure_ascii=False).encode(
            "utf-8"
        )
        return ApiResponse(
            status_code=response.status_code,
            content=serialized,
            data=items,
        )

    async def fetch_all_sbtf_event_participants(
        self,
        event_id: int | str,
        *,
        limit: int = MAX_SBTF_PAGE_LIMIT,
        max_pages: int = 20,
    ) -> ApiResponse:
        """Fetch all registered participant pages for one SBTF Stupa event."""
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
        ):
            raise ValueError("max_pages must be a positive integer")

        participants: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        expected_total: int | None = None
        last_status = 200

        for page in range(1, max_pages + 1):
            route = get_sbtf_event_participants_route(
                event_id,
                page=page,
                limit=limit,
                user_agent=self._user_agent,
            )
            response = await self._paced_get_json(route)
            last_status = response.status_code
            data = _validate_stupa_envelope(response, endpoint="get_event_participants")
            if not isinstance(data, dict):
                raise ApiPayloadError(
                    f"Expected object in Stupa SBTF get_event_participants data, "
                    f"got {type(data).__name__}",
                    status_code=response.status_code,
                )

            raw_count = data.get("count")
            if raw_count is not None:
                if (
                    isinstance(raw_count, bool)
                    or not isinstance(raw_count, int)
                    or raw_count < 0
                ):
                    raise ApiPayloadError(
                        f"Invalid participant count from Stupa SBTF: {raw_count!r}",
                        status_code=response.status_code,
                    )
                expected_total = raw_count

            page_rows = data.get("participants")
            if not isinstance(page_rows, list):
                raise ApiPayloadError(
                    f"Expected participants list in Stupa SBTF get_event_participants, "
                    f"got {type(page_rows).__name__}",
                    status_code=response.status_code,
                )

            if not page_rows:
                if expected_total is not None and len(participants) < expected_total:
                    raise ApiPayloadError(
                        f"Truncated Stupa SBTF participants for event {event_id}: "
                        f"got {len(participants)} of {expected_total}",
                        status_code=response.status_code,
                    )
                break

            added = 0
            for idx, item in enumerate(page_rows):
                if not isinstance(item, dict):
                    raise ApiPayloadError(
                        f"Expected object at index {idx} in Stupa SBTF participants",
                        status_code=response.status_code,
                    )
                item_id = item.get("id")
                dedupe_key = (
                    f"id:{item_id}"
                    if item_id is not None and not isinstance(item_id, bool)
                    else json.dumps(item, sort_keys=True, ensure_ascii=False)
                )
                if dedupe_key not in seen_keys:
                    seen_keys.add(dedupe_key)
                    participants.append(item)
                    added += 1

            if expected_total is not None and len(participants) >= expected_total:
                break
            if len(page_rows) < limit:
                if expected_total is not None and len(participants) < expected_total:
                    raise ApiPayloadError(
                        f"Short Stupa SBTF participants page for event {event_id}: "
                        f"got {len(participants)} of {expected_total}",
                        status_code=response.status_code,
                    )
                break
            if added == 0:
                raise ApiPayloadError(
                    "Stalled pagination in Stupa SBTF participants "
                    f"for event {event_id}",
                    status_code=response.status_code,
                )
        else:
            raise ApiPayloadError(
                f"Stupa SBTF participants exceeded max_pages={max_pages} "
                f"for event {event_id}",
                status_code=last_status,
            )

        total_count = (
            expected_total if expected_total is not None else len(participants)
        )
        combined = {
            "count": total_count,
            "participants": participants,
        }
        serialized = json.dumps(combined, sort_keys=True, ensure_ascii=False).encode(
            "utf-8"
        )
        return ApiResponse(
            status_code=last_status,
            content=serialized,
            data=combined,
        )
