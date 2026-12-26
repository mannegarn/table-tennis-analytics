"""Async HTTP client and validators for India UTT (``ultimatetabletennis.in``)."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.utt_routes import (
    MAX_UTT_SEASON_NUMBER,
    _build_headers,
    get_utt_fixtures_route,
    get_utt_match_center_route,
    get_utt_seasons_route,
    validate_utt_season_number,
    validate_utt_slug,
)
from tt_stats.core.config import Settings, get_settings

_POSITIVE_INT_STR_RE = re.compile(r"^[1-9][0-9]*$", re.ASCII)
_MAX_SEASON_DIGITS = 5


def parse_utt_season_title(value: Any) -> int | None:
    """Parse a UTT season ``title`` (e.g. ``'6'``, ``'7'``) into a positive int.

    Rejects booleans, non-strings, zero/negative values, oversized numbers, and
    non-numeric labels (e.g. test or exhibition titles) by returning ``None``.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if (
        not cleaned
        or len(cleaned) > _MAX_SEASON_DIGITS
        or _POSITIVE_INT_STR_RE.fullmatch(cleaned) is None
    ):
        return None
    parsed = int(cleaned)
    if parsed > MAX_UTT_SEASON_NUMBER:
        return None
    return parsed


def serialize_utt_json_bytes(payload: Any) -> bytes:
    """Serialize synthesized UTT JSON deterministically for SHA-256 hashing."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _validate_dict_list(
    items: Any,
    *,
    endpoint: str,
    status_code: int,
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        raise ApiPayloadError(
            f"Expected JSON array from UTT {endpoint}, got {type(items).__name__}",
            status_code=status_code,
        )
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Expected JSON object at index {index} in UTT {endpoint}, "
                f"got {type(item).__name__}",
                status_code=status_code,
            )
    return items


def _validate_non_negative_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _validate_seasons_envelope(response: ApiResponse) -> list[dict[str, Any]]:
    """Verify ``/api/seasons`` returns ``{"data": [...], "meta": {...}}``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UTT seasons, got {type(payload).__name__}",
            status_code=response.status_code,
        )
    items = _validate_dict_list(
        payload.get("data"),
        endpoint="seasons.data",
        status_code=response.status_code,
    )
    meta = payload.get("meta")
    if meta is not None:
        if not isinstance(meta, dict):
            raise ApiPayloadError(
                "Expected JSON object 'meta' in UTT seasons, "
                f"got {type(meta).__name__}",
                status_code=response.status_code,
            )
        pagination = meta.get("pagination")
        if pagination is not None:
            if not isinstance(pagination, dict):
                raise ApiPayloadError(
                    "Expected JSON object 'meta.pagination' in UTT seasons, "
                    f"got {type(pagination).__name__}",
                    status_code=response.status_code,
                )
            if "pageCount" in pagination:
                page_count = _validate_non_negative_int(pagination["pageCount"])
                if page_count is None:
                    raise ApiPayloadError(
                        "Invalid meta.pagination.pageCount in UTT seasons: "
                        f"{pagination['pageCount']!r}",
                        status_code=response.status_code,
                    )
                if page_count > 1:
                    raise ApiPayloadError(
                        f"UTT seasons response is paginated (pageCount={page_count}); "
                        "refusing to return truncated seasons list",
                        status_code=response.status_code,
                    )
            if "total" in pagination:
                total = _validate_non_negative_int(pagination["total"])
                if total is None:
                    raise ApiPayloadError(
                        "Invalid meta.pagination.total in UTT seasons: "
                        f"{pagination['total']!r}",
                        status_code=response.status_code,
                    )
                if total > len(items):
                    raise ApiPayloadError(
                        f"UTT seasons response truncated: received {len(items)} of "
                        f"total={total}",
                        status_code=response.status_code,
                    )
    return items


def _validate_fixtures_envelope(
    response: ApiResponse,
    *,
    season_number: int,
) -> list[dict[str, Any]]:
    """Verify ``/api/fixtures?season={N}`` returns fixtures for ``season_number``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UTT fixtures for season {season_number}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ApiPayloadError(
            f"Expected JSON object 'data' in UTT fixtures for season {season_number}, "
            f"got {type(data).__name__}",
            status_code=response.status_code,
        )
    items = _validate_dict_list(
        data.get("fixturesAndResults"),
        endpoint=f"fixtures(season={season_number}).data.fixturesAndResults",
        status_code=response.status_code,
    )
    for index, item in enumerate(items):
        raw_season = item.get("season")
        if raw_season is None:
            continue
        if not isinstance(raw_season, dict):
            raise ApiPayloadError(
                f"Expected object 'season' at index {index} in UTT fixtures for "
                f"season {season_number}, got {type(raw_season).__name__}",
                status_code=response.status_code,
            )
        raw_title = raw_season.get("title")
        if raw_title is None:
            continue
        parsed_season = parse_utt_season_title(raw_title)
        if parsed_season != season_number:
            raise ApiPayloadError(
                f"Mismatched season.title at index {index} in UTT fixtures: "
                f"expected {season_number}, got {raw_title!r}",
                status_code=response.status_code,
            )
    return items


def _validate_match_center_envelope(
    response: ApiResponse,
    *,
    slug: str,
) -> dict[str, Any]:
    """Verify ``/api/utt/match-center?slug={slug}`` returns a valid tie payload."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from UTT match-center for {slug}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    poll = payload.get("poll")
    if poll is not None and not isinstance(poll, bool):
        raise ApiPayloadError(
            f"Expected boolean 'poll' in UTT match-center for {slug}, got {poll!r}",
            status_code=response.status_code,
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ApiPayloadError(
            f"Expected JSON object 'data' in UTT match-center for {slug}, "
            f"got {type(data).__name__}",
            status_code=response.status_code,
        )
    raw_slug = data.get("slug")
    if not isinstance(raw_slug, str) or raw_slug.strip() != slug:
        raise ApiPayloadError(
            f"Mismatched or missing data.slug in UTT match-center: "
            f"expected {slug!r}, got {raw_slug!r}",
            status_code=response.status_code,
        )
    _validate_dict_list(
        data.get("matches"),
        endpoint=f"match_center({slug}).data.matches",
        status_code=response.status_code,
    )
    for team_key in ("team1", "team2"):
        team_obj = data.get(team_key)
        if team_obj is not None and not isinstance(team_obj, dict):
            raise ApiPayloadError(
                f"Expected JSON object 'data.{team_key}' in UTT match-center for "
                f"{slug}, got {type(team_obj).__name__}",
                status_code=response.status_code,
            )
    return data


class UttClient(RetryingHttpClient):
    """Bounded, retrying async JSON client for ``ultimatetabletennis.in``."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        limit = (
            max_concurrent_requests
            if max_concurrent_requests is not None
            else resolved_settings.utt_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        user_agent = resolved_settings.user_agent or resolved_settings.utt_user_agent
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

    async def fetch_seasons(self) -> ApiResponse:
        """Fetch all seasons from ``/api/seasons``."""
        route = get_utt_seasons_route(user_agent=self._user_agent)
        response = await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )
        _validate_seasons_envelope(response)
        return response

    async def fetch_fixtures(self, season_number: int) -> ApiResponse:
        """Fetch all fixtures and results for one UTT season."""
        validated_season = validate_utt_season_number(season_number)
        route = get_utt_fixtures_route(
            validated_season,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        _validate_fixtures_envelope(response, season_number=validated_season)
        return response

    async def fetch_match_center(self, slug: str) -> ApiResponse:
        """Fetch one UTT team tie match-center payload."""
        validated_slug = validate_utt_slug(slug)
        route = get_utt_match_center_route(
            validated_slug,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        _validate_match_center_envelope(response, slug=validated_slug)
        return response
