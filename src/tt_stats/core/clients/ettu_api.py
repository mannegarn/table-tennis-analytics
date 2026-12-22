"""Async HTTP client and event scope classifier for the ETTU Stupa OTT API."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from tt_stats.core.clients.ettu_routes import (
    MAX_ETTU_PAGE_LIMIT,
    get_ettu_event_categories_route,
    get_ettu_event_participants_route,
    get_ettu_events_route,
    get_ettu_matches_route,
    get_ettu_stages_route,
)
from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.config import Settings, get_settings

ETTU_COMPETITION_FAMILIES: tuple[str, ...] = (
    "european_individual_championships",
    "european_team_championships",
    "europe_top_16",
    "champions_league_men",
    "champions_league_women",
    "europe_cup_men",
    "europe_cup_women",
)

# Stupa event_status integers observed on ettu.tv (1 = Registration/draft,
# 13 = Ongoing, 15 = Recent/completed).
ETTU_EVENT_STATUS_DRAFT = 1
ETTU_EVENT_STATUS_ONGOING = 13
ETTU_EVENT_STATUS_COMPLETED = 15

# Normalize Unicode dashes/apostrophes before running allow/deny regexes so
# en-dash / non-breaking-hyphen variants cannot bypass negative guards.
_UNICODE_DASH_RE = re.compile(r"[\u2010-\u2015\u2212]")
_UNICODE_APOSTROPHE_RE = re.compile(r"[\u2018\u2019]")

# Negative guards run before positive competition matches so youth, regional,
# veteran, para, qualification, and test events can never leak into senior scope.
_EXCLUDED_EVENT_NAME_RE = re.compile(
    r"(?<![a-z])test(?:ing|s)?(?![a-z])"
    r"|\b("
    r"youth|eys|eyc|cadets?|juniors?|"
    r"u[-\s]?(?:11|13|15|17|19|21)|"
    r"under[-\s]?(?:11|13|15|17|19|21)|"
    r"veterans?|para|parkinson|trophy|"
    r"qualif(?:ication|ier|ying)s?"
    r")\b",
    re.IGNORECASE,
)
_CHAMPIONS_LEAGUE_RE = re.compile(r"\bchampions\s*league\b", re.IGNORECASE)
_EUROPE_CUP_RE = re.compile(r"\beurope\s*cup\b", re.IGNORECASE)
_EUROPE_TOP_16_RE = re.compile(r"\beurope(?:an)?\b.*\btop[-\s]*16\b", re.IGNORECASE)
_INDIVIDUAL_CHAMPS_RE = re.compile(
    r"\beuropean\s+individual\s+championships?\b",
    re.IGNORECASE,
)
_TEAM_CHAMPS_RE = re.compile(
    r"\beuropean\s+teams?\s+championships?\b",
    re.IGNORECASE,
)
_WOMEN_RE = re.compile(r"\bwomen(?:'?s)?\b", re.IGNORECASE)
_MEN_RE = re.compile(r"\bmen(?:'?s)?\b", re.IGNORECASE)


def classify_ettu_competition(
    name: str | None,
    *,
    published: bool | None = True,
    is_deleted: bool | None = False,
) -> str | None:
    """Classify an ETTU event into an in-scope senior competition family, or ``None``.

    Stupa leaves ``season`` and ``tournament_type`` blank on most ETTU events,
    so discovery relies on explicit allow/deny name rules over published,
    non-deleted events.
    """
    if published is not True:
        return None
    if is_deleted is not False and is_deleted is not None:
        return None
    if not isinstance(name, str):
        return None
    cleaned = _UNICODE_APOSTROPHE_RE.sub("'", _UNICODE_DASH_RE.sub("-", name))
    normalized = " ".join(cleaned.split())
    if not normalized or _EXCLUDED_EVENT_NAME_RE.search(normalized):
        return None

    has_women = _WOMEN_RE.search(normalized) is not None
    has_men = _MEN_RE.search(normalized) is not None

    if _CHAMPIONS_LEAGUE_RE.search(normalized):
        if has_women and not has_men:
            return "champions_league_women"
        if has_men and not has_women:
            return "champions_league_men"
        return None

    if _EUROPE_CUP_RE.search(normalized):
        if has_women and not has_men:
            return "europe_cup_women"
        if has_men and not has_women:
            return "europe_cup_men"
        return None

    if _EUROPE_TOP_16_RE.search(normalized):
        return "europe_top_16"

    if _INDIVIDUAL_CHAMPS_RE.search(normalized):
        return "european_individual_championships"

    if _TEAM_CHAMPS_RE.search(normalized):
        return "european_team_championships"

    return None


def _validate_max_pages(max_pages: int) -> int:
    """Validate ``max_pages`` as a positive integer (rejecting bools/floats)."""
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError(f"max_pages must be a positive integer, got {max_pages!r}")
    return max_pages


def _validate_non_negative_int(value: Any) -> int | None:
    """Return ``value`` if it is a strict non-negative ``int``, else ``None``."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _item_dedupe_key(item: dict[str, Any]) -> tuple[str, str]:
    """Build a deterministic deduplication key for a paginated Stupa record."""
    raw_id = item.get("id")
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        return ("id", str(raw_id))
    if isinstance(raw_id, str) and raw_id.strip():
        return ("id", raw_id.strip())
    return ("json", json.dumps(item, sort_keys=True, separators=(",", ":")))


def _validate_stupa_envelope(
    response: ApiResponse,
    *,
    endpoint: str,
    expected_data_type: type[Any],
) -> Any:
    """Verify Stupa's ``{"code": 200, "data": ...}`` wrapper and return ``data``."""
    payload = response.data
    if not isinstance(payload, dict):
        raise ApiPayloadError(
            f"Expected JSON object from ETTU {endpoint}, got {type(payload).__name__}",
            status_code=response.status_code,
        )
    code = payload.get("code")
    if isinstance(code, bool) or not isinstance(code, int) or code != 200:
        raise ApiPayloadError(
            f"Unexpected or missing Stupa code in ETTU {endpoint}: {code!r}",
            status_code=response.status_code,
        )
    data = payload.get("data")
    if not isinstance(data, expected_data_type):
        raise ApiPayloadError(
            f"Expected {expected_data_type.__name__} 'data' in ETTU {endpoint}, "
            f"got {type(data).__name__}",
            status_code=response.status_code,
        )
    return data


def _validate_dict_list(
    items: Any,
    *,
    endpoint: str,
    status_code: int,
) -> list[dict[str, Any]]:
    """Verify that ``items`` is a list of JSON objects."""
    if not isinstance(items, list):
        raise ApiPayloadError(
            f"Expected JSON array from ETTU {endpoint}, got {type(items).__name__}",
            status_code=status_code,
        )
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ApiPayloadError(
                f"Expected JSON object at index {index} in ETTU {endpoint}, "
                f"got {type(item).__name__}",
                status_code=status_code,
            )
    return items


class EttuClient(RetryingHttpClient):
    """Bounded, retrying async client for ETTU's Stupa OTT JSON API."""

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
            else resolved_settings.ettu_max_concurrent_requests
        )
        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=False,
            verify=resolved_settings.verify_ssl,
            persist_cookies=False,
        )
        self._user_agent = (
            resolved_settings.user_agent or resolved_settings.ettu_user_agent
        )

    async def fetch_events(
        self,
        *,
        page: int = 1,
        limit: int = 100,
        published: bool | None = True,
    ) -> ApiResponse:
        """Fetch one page of the ETTU event catalog."""
        route = get_ettu_events_route(
            page=page,
            limit=limit,
            published=published,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        items = _validate_stupa_envelope(
            response,
            endpoint="get_events",
            expected_data_type=list,
        )
        _validate_dict_list(
            items,
            endpoint="get_events",
            status_code=response.status_code,
        )
        return response

    async def fetch_all_events(
        self,
        *,
        limit: int = 100,
        published: bool | None = True,
        max_pages: int = 20,
    ) -> list[dict[str, Any]]:
        """Fetch all events across pages, failing loudly on truncation or stalls."""
        validated_max_pages = _validate_max_pages(max_pages)

        collected: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        expected_total: int | None = None

        for page in range(1, validated_max_pages + 1):
            response = await self.fetch_events(
                page=page,
                limit=limit,
                published=published,
            )
            payload = response.data
            page_items: list[dict[str, Any]] = payload["data"]
            page_total = _validate_non_negative_int(payload.get("total"))
            if page == 1:
                expected_total = page_total

            added = 0
            for item in page_items:
                key = _item_dedupe_key(item)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                collected.append(item)
                added += 1

            target_total = page_total if page_total is not None else expected_total
            if target_total is not None:
                if len(collected) >= target_total:
                    return collected
                if not page_items or added == 0:
                    raise ApiPayloadError(
                        "ETTU get_events pagination stalled with "
                        f"{len(collected)}/{target_total} events after page {page}",
                        status_code=response.status_code,
                    )
            else:
                if not page_items or added == 0 or len(page_items) < limit:
                    return collected

        raise ApiPayloadError(
            "ETTU get_events exceeded max_pages="
            f"{validated_max_pages} with {len(collected)} events collected"
            + (f" (expected {expected_total})" if expected_total is not None else "")
        )

    async def fetch_event_categories(
        self,
        event_id: int | str,
        *,
        include_subcategories: bool = True,
        sort_by_id: bool = True,
    ) -> ApiResponse:
        """Fetch the categories configured on one ETTU event."""
        route = get_ettu_event_categories_route(
            event_id,
            include_subcategories=include_subcategories,
            sort_by_id=sort_by_id,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        items = _validate_stupa_envelope(
            response,
            endpoint="get_events_categories",
            expected_data_type=list,
        )
        _validate_dict_list(
            items,
            endpoint="get_events_categories",
            status_code=response.status_code,
        )
        return response

    async def fetch_stages(
        self,
        event_id: int | str,
        event_category_id: int | str,
        *,
        fetch_rule_settings: bool = True,
    ) -> ApiResponse:
        """Fetch stage metadata (Group Stage, Main Draw, Final 4) for a category."""
        route = get_ettu_stages_route(
            event_id,
            event_category_id,
            fetch_rule_settings=fetch_rule_settings,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        items = _validate_stupa_envelope(
            response,
            endpoint="get_stages",
            expected_data_type=list,
        )
        _validate_dict_list(
            items,
            endpoint="get_stages",
            status_code=response.status_code,
        )
        return response

    async def fetch_matches(
        self,
        event_category_id: int | str,
        *,
        load_sub_matches: bool = True,
        is_golden_match: bool | None = None,
    ) -> ApiResponse:
        """Fetch all matches (and nested team ``sub_matches``) for one category.

        Unlike the other Stupa OTT endpoints, ``/ott/v1/matches`` returns a
        bare JSON array directly rather than a ``{"code": 200, "data": ...}``
        envelope.
        """
        route = get_ettu_matches_route(
            event_category_id,
            load_sub_matches=load_sub_matches,
            is_golden_match=is_golden_match,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        _validate_dict_list(
            response.data,
            endpoint="matches",
            status_code=response.status_code,
        )
        return response

    async def fetch_event_participants(
        self,
        event_id: int | str,
        *,
        page: int = 1,
        limit: int = MAX_ETTU_PAGE_LIMIT,
    ) -> ApiResponse:
        """Fetch one page of registered participants for an ETTU event."""
        route = get_ettu_event_participants_route(
            event_id,
            page=page,
            limit=limit,
            user_agent=self._user_agent,
        )
        response = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        data = _validate_stupa_envelope(
            response,
            endpoint="get_event_participants",
            expected_data_type=dict,
        )
        participants = data.get("participants")
        _validate_dict_list(
            participants,
            endpoint="get_event_participants.participants",
            status_code=response.status_code,
        )
        return response

    async def fetch_all_event_participants(
        self,
        event_id: int | str,
        *,
        limit: int = MAX_ETTU_PAGE_LIMIT,
        max_pages: int = 20,
    ) -> ApiResponse:
        """Fetch all participants for an event, preserving wire bytes on 1-page replies.

        Today Stupa ignores ``limit`` and returns the full roster on page 1, so
        the common path returns the exact ``ApiResponse`` unchanged. If Stupa
        enables server-side pagination later, remaining pages are merged into
        one deterministic payload, and stalls or ``max_pages`` exhaustion raise
        ``ApiPayloadError`` instead of landing a truncated roster.
        """
        validated_max_pages = _validate_max_pages(max_pages)

        first = await self.fetch_event_participants(event_id, page=1, limit=limit)
        first_data: dict[str, Any] = first.data["data"]
        first_items: list[dict[str, Any]] = first_data["participants"]
        total_count = _validate_non_negative_int(first_data.get("count"))

        if total_count is not None:
            if len(first_items) >= total_count:
                return first
            if not first_items:
                raise ApiPayloadError(
                    f"ETTU get_event_participants returned 0/{total_count} "
                    f"participants on page 1 for event {event_id}",
                    status_code=first.status_code,
                )
        elif not first_items or len(first_items) < limit:
            return first

        merged: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        for item in first_items:
            key = _item_dedupe_key(item)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            merged.append(item)

        if validated_max_pages == 1:
            raise ApiPayloadError(
                f"ETTU get_event_participants exceeded max_pages=1 for event "
                f"{event_id} with {len(merged)} participants collected"
                + (f" (expected {total_count})" if total_count is not None else ""),
                status_code=first.status_code,
            )

        completed = False
        for page in range(2, validated_max_pages + 1):
            next_resp = await self.fetch_event_participants(
                event_id,
                page=page,
                limit=limit,
            )
            page_data: dict[str, Any] = next_resp.data["data"]
            page_items: list[dict[str, Any]] = page_data["participants"]
            page_count = _validate_non_negative_int(page_data.get("count"))
            target_count = page_count if page_count is not None else total_count

            added = 0
            for item in page_items:
                key = _item_dedupe_key(item)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                merged.append(item)
                added += 1

            if target_count is not None:
                if len(merged) >= target_count:
                    completed = True
                    break
                if not page_items or added == 0:
                    raise ApiPayloadError(
                        "ETTU get_event_participants pagination stalled for "
                        f"event {event_id} with {len(merged)}/{target_count} "
                        f"participants after page {page}",
                        status_code=next_resp.status_code,
                    )
            else:
                if not page_items or added == 0 or len(page_items) < limit:
                    completed = True
                    break

        if not completed:
            raise ApiPayloadError(
                f"ETTU get_event_participants exceeded max_pages={validated_max_pages} "
                f"for event {event_id} with {len(merged)} participants collected"
                + (f" (expected {total_count})" if total_count is not None else ""),
                status_code=first.status_code,
            )

        merged_payload = {
            **first.data,
            "data": {
                **first_data,
                "count": len(merged),
                "participants": merged,
            },
        }
        merged_bytes = json.dumps(
            merged_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return ApiResponse(
            status_code=first.status_code,
            content=merged_bytes,
            data=merged_payload,
        )
