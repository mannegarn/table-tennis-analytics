"""Async HTTP client and scope parsers for British Clubs League (TTLeagues)."""

from __future__ import annotations

import asyncio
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
from tt_stats.core.clients.uk_routes import (
    ALLOWED_UK_NATIONALS_HOSTS,
    UK_NATIONALS_DOCUMENT_CODE,
    UK_NATIONALS_PATH_PREFIX,
    _build_headers,
    _build_nationals_headers,
    get_uk_competition_divisions_route,
    get_uk_competitions_route,
    get_uk_division_matches_route,
    get_uk_division_route,
    get_uk_match_card_route,
    get_uk_nationals_event_name_route,
    get_uk_nationals_match_card_route,
    get_uk_nationals_official_result_route,
    validate_uk_nationals_base_url,
    validate_uk_nationals_document_code,
    validate_uk_positive_id,
)
from tt_stats.core.config import Settings, get_settings

UkCompetitionGroup = Literal["senior_premier", "women_premier"]
UkDivisionStage = Literal["regular", "top_half", "bottom_half"]

_SENIOR_COMP_RE = re.compile(
    r"^senior british(?: clubs?)? league (\d{4})[/-](\d{2})$",
    re.IGNORECASE | re.ASCII,
)
_WOMEN_COMP_RE = re.compile(
    r"^women'?s british(?: clubs?)? league (\d{4})[/-](\d{2})$",
    re.IGNORECASE | re.ASCII,
)
_PREMIER_STAGE_MAP: dict[str, UkDivisionStage] = {
    "premier division": "regular",
    "premier division top half": "top_half",
    "premier division bottom half": "bottom_half",
}


def parse_uk_premier_competition(
    competition_name: str | None,
) -> tuple[UkCompetitionGroup, int, str] | None:
    """Parse an in-scope British League competition name into group and season.

    Matches both historical and current naming observed on ``british.ttleagues.com``:
    - ``Senior British League 2021/22`` / ``Senior British Club League 2026-27``
    - ``Womens British League 2021/22`` / ``Women's British Club League 2024/25``

    Rejects Junior, Youth, Veteran(s), Cup, and malformed season spans.
    """
    if not isinstance(competition_name, str):
        return None
    normalized = " ".join(competition_name.split())
    if not normalized:
        return None

    group: UkCompetitionGroup
    match = _SENIOR_COMP_RE.fullmatch(normalized)
    if match is not None:
        group = "senior_premier"
    else:
        match = _WOMEN_COMP_RE.fullmatch(normalized)
        if match is None:
            return None
        group = "women_premier"

    start_year = int(match.group(1))
    end_yy = int(match.group(2))
    if end_yy != (start_year + 1) % 100:
        return None
    season = f"{start_year}-{start_year + 1}"
    return (group, start_year, season)


def parse_uk_premier_division_stage(
    division_name: str | None,
) -> UkDivisionStage | None:
    """Return the stage for an in-scope Premier Division name, or ``None``."""
    if not isinstance(division_name, str):
        return None
    normalized = " ".join(division_name.split()).lower()
    return _PREMIER_STAGE_MAP.get(normalized)


def _validate_dict_list(
    items: Any,
    *,
    endpoint: str,
    status_code: int,
) -> list[dict[str, Any]]:
    """Verify that ``items`` is a JSON array of objects."""
    if not isinstance(items, list):
        raise ApiPayloadError(
            f"Expected JSON array from UK TTLeagues {endpoint}, "
            f"got {type(items).__name__}",
            status_code=status_code,
        )
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Expected JSON object at index {index} in UK TTLeagues {endpoint}, "
                f"got {type(item).__name__}",
                status_code=status_code,
            )
    return items


def _validate_division_payload(
    response: ApiResponse,
    *,
    division_id: int,
) -> dict[str, Any]:
    """Verify ``/divisions/{id}`` returns a JSON object matching ``division_id``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UK TTLeagues division {division_id}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    raw_id = payload.get("id")
    if isinstance(raw_id, bool) or raw_id != division_id:
        raise ApiPayloadError(
            f"Mismatched division id in UK TTLeagues response: "
            f"expected {division_id}, got {raw_id!r}",
            status_code=response.status_code,
        )
    return payload


def _validate_division_matches_payload(
    response: ApiResponse,
    *,
    division_id: int,
    bucket: str,
) -> dict[str, Any]:
    """Verify ``/divisions/{id}/matches/{bucket}`` returns ``{"matches": [...]}``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UK TTLeagues division {division_id} "
            f"{bucket}, got {type(payload).__name__}",
            status_code=response.status_code,
        )
    matches = _validate_dict_list(
        payload.get("matches"),
        endpoint=f"division {division_id} {bucket}.matches",
        status_code=response.status_code,
    )
    for index, item in enumerate(matches):
        raw_div_id = item.get("divisionId")
        if raw_div_id is None:
            continue
        if isinstance(raw_div_id, bool) or raw_div_id != division_id:
            raise ApiPayloadError(
                f"Mismatched divisionId at index {index} in UK TTLeagues "
                f"division {division_id} {bucket}: got {raw_div_id!r}",
                status_code=response.status_code,
            )
    return payload


def _validate_match_card_payload(
    response: ApiResponse,
    *,
    match_id: int,
) -> dict[str, Any]:
    """Verify ``/matches/{id}/card`` returns ``match``, ``sets``, and ``players``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UK TTLeagues match card {match_id}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    match_obj = payload.get("match")
    if not isinstance(match_obj, dict):
        raise ApiPayloadError(
            f"Missing or invalid 'match' object in UK TTLeagues match card {match_id}",
            status_code=response.status_code,
        )
    raw_id = match_obj.get("id")
    if isinstance(raw_id, bool) or raw_id != match_id:
        raise ApiPayloadError(
            f"Mismatched match.id in UK TTLeagues match card {match_id}: "
            f"got {raw_id!r}",
            status_code=response.status_code,
        )
    _validate_dict_list(
        payload.get("sets"),
        endpoint=f"match card {match_id}.sets",
        status_code=response.status_code,
    )
    _validate_dict_list(
        payload.get("players"),
        endpoint=f"match card {match_id}.players",
        status_code=response.status_code,
    )
    return payload


class UkClient(RetryingHttpClient):
    """Bounded, paced, retrying async JSON client for British Clubs League."""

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
            else resolved_settings.uk_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        interval = (
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.uk_min_request_interval_seconds
        )
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
            or interval < 0.0
        ):
            raise ValueError(
                "min_request_interval_seconds must be a finite non-negative number"
            )

        user_agent = resolved_settings.user_agent or resolved_settings.uk_user_agent
        # Validate headers before super().__init__ so invalid config never
        # allocates and leaks an unclosed httpx.AsyncClient.
        _build_headers(user_agent)

        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=False,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = user_agent
        self._min_request_interval_seconds = float(interval)
        self._pace_lock = asyncio.Lock()
        self._last_request_monotonic: float | None = None

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum delay enforced between consecutive request starts."""
        return self._min_request_interval_seconds

    async def _jitter(self) -> None:
        """Pace consecutive requests to stay under TTLeagues' 429 burst limit."""
        if self._min_request_interval_seconds > 0.0:
            async with self._pace_lock:
                now = time.monotonic()
                if self._last_request_monotonic is not None:
                    wait = self._min_request_interval_seconds - (
                        now - self._last_request_monotonic
                    )
                    if wait > 0.0:
                        await asyncio.sleep(wait)
                self._last_request_monotonic = time.monotonic()
        await super()._jitter()

    async def fetch_competitions(self, *, archived: bool = False) -> ApiResponse:
        """Fetch active or archived competitions for ``british.ttleagues.com``."""
        route = get_uk_competitions_route(
            archived=archived,
            user_agent=self._user_agent,
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_dict_list(
            response.data,
            endpoint="competitions/archives" if archived else "competitions",
            status_code=response.status_code,
        )
        return response

    async def fetch_competition_divisions(
        self,
        competition_id: int | str,
    ) -> ApiResponse:
        """Fetch all divisions belonging to one British League competition."""
        validated_id = validate_uk_positive_id(competition_id, name="competition_id")
        route = get_uk_competition_divisions_route(
            validated_id,
            user_agent=self._user_agent,
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_dict_list(
            response.data,
            endpoint=f"competitions/{validated_id}/divisions",
            status_code=response.status_code,
        )
        return response

    async def fetch_division(self, division_id: int | str) -> ApiResponse:
        """Fetch metadata for one British League division."""
        validated_id = validate_uk_positive_id(division_id, name="division_id")
        route = get_uk_division_route(validated_id, user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_division_payload(response, division_id=validated_id)
        return response

    async def fetch_division_matches(
        self,
        division_id: int | str,
        *,
        upcoming: bool = False,
    ) -> ApiResponse:
        """Fetch finished results or upcoming fixtures for one division."""
        validated_id = validate_uk_positive_id(division_id, name="division_id")
        route = get_uk_division_matches_route(
            validated_id,
            upcoming=upcoming,
            user_agent=self._user_agent,
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_division_matches_payload(
            response,
            division_id=validated_id,
            bucket="upcoming" if upcoming else "results",
        )
        return response

    async def fetch_match_card(self, match_id: int | str) -> ApiResponse:
        """Fetch the full match card (tie metadata, rubbers, games, players)."""
        validated_id = validate_uk_positive_id(match_id, name="match_id")
        route = get_uk_match_card_route(validated_id, user_agent=self._user_agent)
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_match_card_payload(response, match_id=validated_id)
        return response


# --- English Senior National Championships (licensed-results-api) -----------


def _matches_event_id(raw: Any, expected: int) -> bool:
    """Return True if ``raw`` represents positive integer ``expected``."""
    if isinstance(raw, bool):
        return False
    if isinstance(raw, int):
        return raw == expected
    if isinstance(raw, str):
        stripped = raw.strip()
        return stripped.isascii() and stripped.isdigit() and int(stripped) == expected
    return False


def _validate_nationals_event_name_payload(
    response: ApiResponse,
    *,
    event_id: int,
) -> list[dict[str, Any]]:
    """Verify ``/GetEventName/{eventId}`` returns a JSON list of matching objects."""
    rows = _validate_dict_list(
        response.data,
        endpoint=f"nationals GetEventName/{event_id}",
        status_code=response.status_code,
    )
    for index, item in enumerate(rows):
        raw_id = item.get("eventId")
        if not _matches_event_id(raw_id, event_id):
            raise ApiPayloadError(
                f"Mismatched eventId at index {index} in UK Nationals "
                f"GetEventName/{event_id}: got {raw_id!r}",
                status_code=response.status_code,
            )
        raw_name = item.get("eventName")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ApiPayloadError(
                f"Missing or blank eventName at index {index} in UK Nationals "
                f"GetEventName/{event_id}",
                status_code=response.status_code,
            )
    return rows


def _validate_nationals_official_results_payload(
    response: ApiResponse,
    *,
    event_id: int,
) -> list[dict[str, Any]]:
    """Verify ``/GetOfficialResult`` returns a JSON list of result entries."""
    rows = _validate_dict_list(
        response.data,
        endpoint=f"nationals GetOfficialResult/{event_id}",
        status_code=response.status_code,
    )
    for index, item in enumerate(rows):
        raw_id = item.get("eventId")
        if raw_id is not None and not _matches_event_id(raw_id, event_id):
            raise ApiPayloadError(
                f"Mismatched eventId at index {index} in UK Nationals "
                f"GetOfficialResult/{event_id}: got {raw_id!r}",
                status_code=response.status_code,
            )
        raw_code = item.get("documentCode")
        if not isinstance(raw_code, str) or not raw_code.strip():
            raise ApiPayloadError(
                f"Missing or blank documentCode at index {index} in UK Nationals "
                f"GetOfficialResult/{event_id}",
                status_code=response.status_code,
            )
    return rows


def _validate_nationals_match_card_payload(
    response: ApiResponse,
    *,
    event_id: int,
    document_code: str,
) -> dict[str, Any]:
    """Verify ``/GetMatchCardDetails/{eventId}/{documentCode}`` shape and keys."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UK Nationals match card "
            f"{event_id}/{document_code}, got {type(payload).__name__}",
            status_code=response.status_code,
        )
    raw_id = payload.get("eventId")
    if not _matches_event_id(raw_id, event_id):
        raise ApiPayloadError(
            f"Mismatched eventId in UK Nationals match card "
            f"{event_id}/{document_code}: got {raw_id!r}",
            status_code=response.status_code,
        )
    raw_code = payload.get("documentCode")
    if not isinstance(raw_code, str) or raw_code.strip() != document_code:
        raise ApiPayloadError(
            f"Mismatched documentCode in UK Nationals match card "
            f"{event_id}/{document_code}: got {raw_code!r}",
            status_code=response.status_code,
        )
    # Upstream API spells the key ``competitiors`` (typo preserved in raw JSONB).
    competitors = payload.get("competitiors")
    if competitors is not None:
        _validate_dict_list(
            competitors,
            endpoint=f"nationals match card {event_id}/{document_code}.competitiors",
            status_code=response.status_code,
        )
    return payload


async def _guard_outgoing_uk_nationals_request(request: httpx.Request) -> None:
    """Block requests outside HTTPS port 443 on the allowlisted Nationals gateway."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host not in ALLOWED_UK_NATIONALS_HOSTS:
        raise ApiRequestError(f"Blocked disallowed UK Nationals upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(
            f"Blocked non-standard port on UK Nationals upstream URL: {url}"
        )
    if not url.path.startswith(f"{UK_NATIONALS_PATH_PREFIX}/"):
        raise ApiRequestError(
            f"Blocked unexpected path on UK Nationals upstream URL: {url}"
        )


class UkNationalsClient(RetryingHttpClient):
    """Bounded, paced, allowlisted async JSON client for English Nationals API."""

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
            else resolved_settings.uk_nationals_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        interval = (
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.uk_nationals_min_request_interval_seconds
        )
        if (
            isinstance(interval, bool)
            or not isinstance(interval, (int, float))
            or not math.isfinite(interval)
            or interval < 0.0
        ):
            raise ValueError(
                "min_request_interval_seconds must be a finite non-negative number"
            )

        base_url = validate_uk_nationals_base_url(
            resolved_settings.uk_nationals_base_url
        )
        origin = resolved_settings.uk_nationals_origin
        referer = resolved_settings.uk_nationals_referer
        user_agent = resolved_settings.user_agent or resolved_settings.uk_user_agent
        # Validate headers before super().__init__ so bad settings never leak a client.
        _build_nationals_headers(
            origin=origin,
            referer=referer,
            user_agent=user_agent,
        )

        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=False,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._base_url = base_url
        self._origin = origin
        self._referer = referer
        self._user_agent = user_agent
        self._min_request_interval_seconds = float(interval)
        self._pace_lock = asyncio.Lock()
        self._last_request_monotonic: float | None = None
        self._http.event_hooks["request"].append(_guard_outgoing_uk_nationals_request)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum delay enforced between consecutive request starts."""
        return self._min_request_interval_seconds

    async def _jitter(self) -> None:
        """Pace request starts politely across concurrent workers."""
        if self._min_request_interval_seconds > 0.0:
            async with self._pace_lock:
                now = time.monotonic()
                if self._last_request_monotonic is not None:
                    wait = self._min_request_interval_seconds - (
                        now - self._last_request_monotonic
                    )
                    if wait > 0.0:
                        await asyncio.sleep(wait)
                self._last_request_monotonic = time.monotonic()
        await super()._jitter()

    async def fetch_event_name(self, event_id: int | str) -> ApiResponse:
        """Fetch ``/GetEventName/{eventId}`` metadata for one Nationals edition."""
        validated_id = validate_uk_positive_id(event_id, name="event_id")
        route = get_uk_nationals_event_name_route(
            validated_id,
            base_url=self._base_url,
            origin=self._origin,
            referer=self._referer,
            user_agent=self._user_agent,
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_nationals_event_name_payload(response, event_id=validated_id)
        return response

    async def fetch_official_results(
        self,
        event_id: int | str,
        *,
        document_code: str = UK_NATIONALS_DOCUMENT_CODE,
    ) -> ApiResponse:
        """Fetch ``/GetOfficialResult?EventId=...&DocumentCode=TTE`` document list."""
        validated_id = validate_uk_positive_id(event_id, name="event_id")
        route = get_uk_nationals_official_result_route(
            validated_id,
            document_code=document_code,
            base_url=self._base_url,
            origin=self._origin,
            referer=self._referer,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        _validate_nationals_official_results_payload(response, event_id=validated_id)
        return response

    async def fetch_match_card_details(
        self,
        event_id: int | str,
        document_code: str,
    ) -> ApiResponse:
        """Fetch ``/GetMatchCardDetails/{eventId}/{documentCode}`` full match card."""
        validated_id = validate_uk_positive_id(event_id, name="event_id")
        validated_code = validate_uk_nationals_document_code(document_code)
        route = get_uk_nationals_match_card_route(
            validated_id,
            validated_code,
            base_url=self._base_url,
            origin=self._origin,
            referer=self._referer,
            user_agent=self._user_agent,
        )
        response = await self.get_json(url=route["url"], headers=route["headers"])
        _validate_nationals_match_card_payload(
            response,
            event_id=validated_id,
            document_code=validated_code,
        )
        return response
