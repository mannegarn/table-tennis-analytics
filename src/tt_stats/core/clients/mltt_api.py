"""Async HTTP client and season parser for the MLTT API (``web.mltt.com``)."""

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
from tt_stats.core.clients.mltt_routes import (
    MAX_MLTT_PAGE_LIMIT,
    _build_headers,
    get_mltt_results_route,
    get_mltt_schedule_matches_route,
    get_mltt_schedules_route,
    get_mltt_seasons_route,
    validate_mltt_uuid,
)
from tt_stats.core.config import Settings, get_settings

MLTT_RUBBER_SLOTS: tuple[str, ...] = (
    "singles_1",
    "singles_2",
    "singles_3",
    "singles_4",
    "doubles_1",
)

_SEASON_NAME_RE = re.compile(r"^season ([1-9][0-9]*)$", re.IGNORECASE | re.ASCII)
_MAX_INT_DIGITS = 18


def parse_mltt_season_number(season_name: str | None) -> int | None:
    """Parse an MLTT season name (e.g. ``'Season 2'``) into its positive integer.

    Uses a strict anchored match so test, preseason, combine, or exhibition
    entries in ``/api/seasons`` return ``None`` rather than entering scope.
    """
    if not isinstance(season_name, str):
        return None
    normalized = " ".join(season_name.split())
    match = _SEASON_NAME_RE.fullmatch(normalized)
    if match is None:
        return None
    digits = match.group(1)
    if len(digits) > _MAX_INT_DIGITS:
        return None
    return int(digits)


def _validate_max_pages(max_pages: int) -> int:
    """Validate ``max_pages`` as a positive integer (rejecting bools/floats)."""
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError(f"max_pages must be a positive integer, got {max_pages!r}")
    return max_pages


def _parse_non_negative_int(
    value: Any,
    *,
    allow_digit_str: bool = False,
) -> int | None:
    """Return a non-negative integer from ``value``, or ``None`` if invalid."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if allow_digit_str and isinstance(value, str):
        stripped = value.strip()
        if (
            stripped
            and len(stripped) <= _MAX_INT_DIGITS
            and stripped.isascii()
            and stripped.isdigit()
        ):
            return int(stripped)
    return None


def _item_dedupe_key(item: dict[str, Any]) -> tuple[str, str]:
    """Build a deterministic deduplication key for a paginated MLTT record."""
    raw_id = item.get("id")
    if isinstance(raw_id, str) and raw_id.strip():
        return ("id", raw_id.strip().lower())
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        return ("id", str(raw_id))
    return ("json", json.dumps(item, sort_keys=True, separators=(",", ":")))


def _validate_dict_list(
    items: Any,
    *,
    endpoint: str,
    status_code: int,
) -> list[dict[str, Any]]:
    """Verify that ``items`` is a JSON array of objects."""
    if not isinstance(items, list):
        raise ApiPayloadError(
            f"Expected JSON array from MLTT {endpoint}, got {type(items).__name__}",
            status_code=status_code,
        )
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Expected JSON object at index {index} in MLTT {endpoint}, "
                f"got {type(item).__name__}",
                status_code=status_code,
            )
    return items


def _validate_schedules_envelope(
    response: ApiResponse,
    *,
    expected_page: int,
    expected_season_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Verify ``/api/schedules`` returns ``{"data": [...], "pagination": {...}}``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from MLTT schedules, got {type(payload).__name__}",
            status_code=response.status_code,
        )
    items = _validate_dict_list(
        payload.get("data"),
        endpoint="schedules.data",
        status_code=response.status_code,
    )
    if expected_season_id is not None:
        for index, item in enumerate(items):
            raw_season_id = item.get("seasonId")
            if raw_season_id is None:
                continue
            if (
                not isinstance(raw_season_id, str)
                or raw_season_id.strip().lower() != expected_season_id
            ):
                raise ApiPayloadError(
                    f"Mismatched seasonId at index {index} in MLTT schedules: "
                    f"expected {expected_season_id!r}, got {raw_season_id!r}",
                    status_code=response.status_code,
                )

    pagination = payload.get("pagination")
    if not isinstance(pagination, dict):
        raise ApiPayloadError(
            "Expected JSON object 'pagination' in MLTT schedules, "
            f"got {type(pagination).__name__}",
            status_code=response.status_code,
        )
    if "page" in pagination:
        parsed_page = _parse_non_negative_int(
            pagination["page"],
            allow_digit_str=True,
        )
        if parsed_page is None or parsed_page < 1 or parsed_page != expected_page:
            raise ApiPayloadError(
                f"Unexpected pagination.page in MLTT schedules: "
                f"expected {expected_page}, got {pagination['page']!r}",
                status_code=response.status_code,
            )
    if "total" in pagination:
        parsed_total = _parse_non_negative_int(
            pagination["total"],
            allow_digit_str=True,
        )
        if parsed_total is None:
            raise ApiPayloadError(
                f"Invalid pagination.total in MLTT schedules: {pagination['total']!r}",
                status_code=response.status_code,
            )
    if "totalPages" in pagination:
        parsed_total_pages = _parse_non_negative_int(
            pagination["totalPages"],
            allow_digit_str=True,
        )
        if parsed_total_pages is None:
            raise ApiPayloadError(
                "Invalid pagination.totalPages in MLTT schedules: "
                f"{pagination['totalPages']!r}",
                status_code=response.status_code,
            )
    if "hasNextPage" in pagination and not isinstance(pagination["hasNextPage"], bool):
        raise ApiPayloadError(
            "Invalid pagination.hasNextPage in MLTT schedules: "
            f"{pagination['hasNextPage']!r}",
            status_code=response.status_code,
        )
    return items, pagination


def _validate_schedule_matches_payload(
    response: ApiResponse,
    *,
    schedule_id: str,
) -> list[dict[str, Any]]:
    """Verify ``/api/schedules/{id}/matches`` returns ties belonging to ``id``."""
    items = _validate_dict_list(
        response.data,
        endpoint="schedule_matches",
        status_code=response.status_code,
    )
    for index, item in enumerate(items):
        raw_schedule_id = item.get("scheduleId")
        if raw_schedule_id is None:
            continue
        if (
            not isinstance(raw_schedule_id, str)
            or raw_schedule_id.strip().lower() != schedule_id
        ):
            raise ApiPayloadError(
                f"Mismatched scheduleId at index {index} in MLTT schedule_matches: "
                f"expected {schedule_id!r}, got {raw_schedule_id!r}",
                status_code=response.status_code,
            )
    return items


def _validate_match_result_side(
    side: Any,
    *,
    side_name: str,
    expected_team_id: str,
    match_id: str,
    status_code: int,
) -> None:
    """Validate one side (``teamA`` or ``teamB``) of an MLTT ``/api/results`` reply."""
    if not isinstance(side, dict):
        raise ApiPayloadError(
            f"Expected JSON object '{side_name}' in MLTT results for {match_id}, "
            f"got {type(side).__name__}",
            status_code=status_code,
        )

    # Unknown matchIds return HTTP 200 with an all-zero shell missing team_info;
    # real upcoming ties still populate team_info with the team's UUID.
    team_info = side.get("team_info")
    if not isinstance(team_info, dict):
        raise ApiPayloadError(
            f"Missing or invalid '{side_name}.team_info' in MLTT results for "
            f"{match_id} (possible unknown matchId empty shell)",
            status_code=status_code,
        )
    raw_team_id = team_info.get("id")
    if (
        not isinstance(raw_team_id, str)
        or raw_team_id.strip().lower() != expected_team_id
    ):
        raise ApiPayloadError(
            f"Mismatched {side_name}.team_info.id in MLTT results for {match_id}: "
            f"expected {expected_team_id!r}, got {raw_team_id!r}",
            status_code=status_code,
        )

    team_score = side.get("team_score")
    if (
        team_score is not None
        and _parse_non_negative_int(team_score, allow_digit_str=True) is None
    ):
        raise ApiPayloadError(
            f"Invalid {side_name}.team_score in MLTT results for {match_id}: "
            f"{team_score!r}",
            status_code=status_code,
        )

    for slot in MLTT_RUBBER_SLOTS:
        slot_value = side.get(slot)
        if slot_value is not None and not isinstance(slot_value, dict):
            raise ApiPayloadError(
                f"Invalid {side_name}.{slot} in MLTT results for {match_id}: "
                f"{type(slot_value).__name__}",
                status_code=status_code,
            )

    golden_game = side.get("golden_game")
    if golden_game is not None and not isinstance(golden_game, dict):
        raise ApiPayloadError(
            f"Invalid {side_name}.golden_game in MLTT results for {match_id}: "
            f"{type(golden_game).__name__}",
            status_code=status_code,
        )

    free_agents = side.get("free_agents")
    if free_agents is not None and not isinstance(free_agents, list):
        raise ApiPayloadError(
            f"Invalid {side_name}.free_agents in MLTT results for {match_id}: "
            f"{type(free_agents).__name__}",
            status_code=status_code,
        )


def _validate_match_result_payload(
    response: ApiResponse,
    *,
    match_id: str,
    team1_id: str,
    team2_id: str,
) -> dict[str, Any]:
    """Verify an MLTT ``/api/results`` payload matches the requested teams."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from MLTT results for {match_id}, "
            f"got {type(payload).__name__}",
            status_code=response.status_code,
        )
    _validate_match_result_side(
        payload.get("teamA"),
        side_name="teamA",
        expected_team_id=team1_id,
        match_id=match_id,
        status_code=response.status_code,
    )
    _validate_match_result_side(
        payload.get("teamB"),
        side_name="teamB",
        expected_team_id=team2_id,
        match_id=match_id,
        status_code=response.status_code,
    )
    return payload


class MlttClient(RetryingHttpClient):
    """Bounded, retrying async JSON client for the MLTT API (``web.mltt.com``)."""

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
            else resolved_settings.mltt_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        user_agent = resolved_settings.user_agent or resolved_settings.mltt_user_agent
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
        route = get_mltt_seasons_route(user_agent=self._user_agent)
        response = await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )
        _validate_dict_list(
            response.data,
            endpoint="seasons",
            status_code=response.status_code,
        )
        return response

    async def fetch_schedules(
        self,
        season_id: str | None = None,
        *,
        page: int = 1,
        limit: int = MAX_MLTT_PAGE_LIMIT,
    ) -> ApiResponse:
        """Fetch one page of weekend schedules from ``/api/schedules``."""
        validated_season_id = (
            validate_mltt_uuid(season_id, name="season_id")
            if season_id is not None
            else None
        )
        route = get_mltt_schedules_route(
            validated_season_id,
            page=page,
            limit=limit,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        _validate_schedules_envelope(
            response,
            expected_page=page,
            expected_season_id=validated_season_id,
        )
        return response

    async def fetch_all_schedules(
        self,
        season_id: str | None = None,
        *,
        limit: int = MAX_MLTT_PAGE_LIMIT,
        max_pages: int = 20,
    ) -> list[dict[str, Any]]:
        """Fetch every weekend schedule across pages, failing loudly on truncation."""
        validated_max_pages = _validate_max_pages(max_pages)
        # Validate season_id and limit upfront before issuing requests.
        get_mltt_schedules_route(
            season_id,
            page=1,
            limit=limit,
            user_agent=self._user_agent,
        )

        collected: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        latest_total: int | None = None
        last_status_code: int | None = None

        for page in range(1, validated_max_pages + 1):
            response = await self.fetch_schedules(
                season_id,
                page=page,
                limit=limit,
            )
            last_status_code = response.status_code
            page_items: list[dict[str, Any]] = response.data["data"]
            pagination: dict[str, Any] = response.data["pagination"]
            page_total = _parse_non_negative_int(
                pagination.get("total"),
                allow_digit_str=True,
            )
            total_pages = _parse_non_negative_int(
                pagination.get("totalPages"),
                allow_digit_str=True,
            )
            has_next_page: bool | None = pagination.get("hasNextPage")

            if page_total is not None:
                latest_total = page_total
            target_total = latest_total

            added = 0
            for item in page_items:
                key = _item_dedupe_key(item)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                collected.append(item)
                added += 1

            # Check zero-total / zero-page invariants first.
            if target_total == 0 or total_pages == 0:
                if (
                    collected
                    or has_next_page is True
                    or (target_total is not None and target_total > 0)
                    or (total_pages is not None and total_pages > 0)
                ):
                    raise ApiPayloadError(
                        "Contradictory empty pagination in MLTT schedules: "
                        f"total={target_total!r}, totalPages={total_pages!r}, "
                        f"hasNextPage={has_next_page!r}, collected={len(collected)}",
                        status_code=last_status_code,
                    )
                return collected

            # Check cross-field pagination contradictions before deciding to stop.
            if total_pages is not None:
                if page >= total_pages and has_next_page is True:
                    raise ApiPayloadError(
                        f"MLTT schedules reported hasNextPage=True at page {page} "
                        f"of totalPages={total_pages}",
                        status_code=last_status_code,
                    )
                if page < total_pages and has_next_page is False:
                    raise ApiPayloadError(
                        f"MLTT schedules reported hasNextPage=False at page {page} "
                        f"of totalPages={total_pages}",
                        status_code=last_status_code,
                    )

            if target_total is not None:
                if len(collected) < target_total and has_next_page is False:
                    raise ApiPayloadError(
                        "MLTT schedules reported hasNextPage=False with "
                        f"{len(collected)}/{target_total} schedules after page {page}",
                        status_code=last_status_code,
                    )
                if (
                    total_pages is not None
                    and page >= total_pages
                    and len(collected) < target_total
                ):
                    raise ApiPayloadError(
                        f"MLTT schedules exhausted totalPages={total_pages} with "
                        f"{len(collected)}/{target_total} schedules",
                        status_code=last_status_code,
                    )
                if (
                    len(collected) >= target_total
                    and has_next_page is not True
                    and (total_pages is None or page >= total_pages)
                ):
                    return collected
                if not page_items or added == 0:
                    raise ApiPayloadError(
                        "MLTT schedules pagination stalled with "
                        f"{len(collected)}/{target_total} schedules after page {page}",
                        status_code=last_status_code,
                    )
            elif total_pages is not None:
                if page >= total_pages:
                    return collected
                if not page_items or added == 0:
                    raise ApiPayloadError(
                        "MLTT schedules pagination stalled at page "
                        f"{page}/{total_pages}",
                        status_code=last_status_code,
                    )
            elif has_next_page is False:
                return collected
            elif has_next_page is True:
                if not page_items or added == 0:
                    raise ApiPayloadError(
                        f"MLTT schedules pagination stalled after page {page} "
                        "while hasNextPage=True",
                        status_code=last_status_code,
                    )
            else:
                if not page_items or added == 0 or len(page_items) < limit:
                    return collected

        raise ApiPayloadError(
            f"MLTT schedules exceeded max_pages={validated_max_pages} "
            f"with {len(collected)} schedules collected"
            + (f" (expected {latest_total})" if latest_total is not None else ""),
            status_code=last_status_code,
        )

    async def fetch_schedule_matches(self, schedule_id: str) -> ApiResponse:
        """Fetch all team ties scheduled for one MLTT weekend."""
        validated_schedule_id = validate_mltt_uuid(schedule_id, name="schedule_id")
        route = get_mltt_schedule_matches_route(
            validated_schedule_id,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )
        _validate_schedule_matches_payload(response, schedule_id=validated_schedule_id)
        return response

    async def fetch_match_result(
        self,
        match_id: str,
        team1_id: str,
        team2_id: str,
    ) -> ApiResponse:
        """Fetch one MLTT team tie box score and validate team alignment."""
        validated_match_id = validate_mltt_uuid(match_id, name="match_id")
        validated_team1_id = validate_mltt_uuid(team1_id, name="team1_id")
        validated_team2_id = validate_mltt_uuid(team2_id, name="team2_id")
        route = get_mltt_results_route(
            validated_match_id,
            validated_team1_id,
            validated_team2_id,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        _validate_match_result_payload(
            response,
            match_id=validated_match_id,
            team1_id=validated_team1_id,
            team2_id=validated_team2_id,
        )
        return response
