"""Async HTTP client and HTML/Remix parsers for DTTB click-TT and mytischtennis.de."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.ttbl_damen_routes import (
    REMIX_MATCH_ROUTE_ID,
    REMIX_SCHEDULE_ROUTE_ID,
    _validate_competition_type,
    get_click_tt_archive_route,
    get_click_tt_group_page_route,
    get_click_tt_home_route,
    get_click_tt_league_page_route,
    get_click_tt_meeting_report_route,
    get_ttbl_damen_match_route,
    get_ttbl_damen_schedule_route,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_REMIX_CONTEXT_RE = re.compile(r"window\.__remixContext\s*=\s*")
_LEAGUE_CHAMPIONSHIP_RE = re.compile(r"^DTTB\s+(\d{2})/(\d{2})$")
_POKAL_CHAMPIONSHIP_RE = re.compile(r"^DTTB\s+Pokal\s+(\d{2})/(\d{2})$")
_GROUP_PATH_RE = re.compile(
    r"^/click-tt/DTTB/(?P<season_slug>[^/]+)/(?P<comp_type>ligen|pokalspiele)"
    r"/(?P<group_slug>[^/]+)/gruppe/(?P<group_id>[^/]+)/"
)
_EXCLUDED_GROUP_MARKERS = (
    "2. bundesliga",
    "3. bundesliga",
    "relegation",
    "rel.",
    "regionalliga",
    "oberliga",
)


@dataclass(frozen=True, slots=True)
class DiscoveredChampionship:
    """One DTTB season championship discovered on ``dttb.click-tt.de``."""

    season: str
    season_start_year: int
    competition_type: str
    championship_code: str
    is_current_season: bool


@dataclass(frozen=True, slots=True)
class DiscoveredGroup:
    """One Women's group link discovered under ``<h2>Damen</h2>``."""

    season: str
    season_slug: str
    competition_type: str
    group_id: str
    group_slug: str
    group_name: str
    group_type: str


class _ScriptTextParser(HTMLParser):
    """Collect raw text inside every ``<script>...</script>`` element."""

    def __init__(self) -> None:
        # Never unescape entities inside raw script JSON text.
        super().__init__(convert_charrefs=False)
        self._in_script = False
        self._chunks: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "script":
            self._in_script = True
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._in_script and tag.lower() == "script":
            self.scripts.append("".join(self._chunks))
            self._in_script = False
            self._chunks = []


class _AnchorParser(HTMLParser):
    """Extract ``(href, text)`` pairs for all ``<a>`` tags in an HTML page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_anchor = False
        self._current_href: str | None = None
        self._text_chunks: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href is not None:
                self._in_anchor = True
                self._current_href = href
                self._text_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_anchor:
            self._text_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._in_anchor and tag.lower() == "a":
            if self._current_href is not None:
                text = " ".join("".join(self._text_chunks).split())
                self.links.append((self._current_href, text))
            self._in_anchor = False
            self._current_href = None
            self._text_chunks = []


class _DamenSectionLinkParser(HTMLParser):
    """Extract ``<a>`` links strictly inside the ``<h2>Damen</h2>`` section."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_h2 = False
        self._h2_chunks: list[str] = []
        self._in_damen_section = False
        self._in_anchor = False
        self._current_href: str | None = None
        self._anchor_chunks: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered == "h2":
            self._in_h2 = True
            self._h2_chunks = []
            return
        if lowered == "a" and self._in_damen_section:
            href = dict(attrs).get("href")
            if href is not None:
                self._in_anchor = True
                self._current_href = href
                self._anchor_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_h2:
            self._h2_chunks.append(data)
        elif self._in_anchor:
            self._anchor_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered == "h2" and self._in_h2:
            heading = " ".join("".join(self._h2_chunks).split()).lower()
            self._in_damen_section = heading == "damen"
            self._in_h2 = False
            self._h2_chunks = []
            return
        if lowered == "a" and self._in_anchor:
            if self._current_href is not None:
                text = " ".join("".join(self._anchor_chunks).split())
                self.links.append((self._current_href, text))
            self._in_anchor = False
            self._current_href = None
            self._anchor_chunks = []


def extract_remix_loader_data(html: str, route_id: str) -> dict[str, Any]:
    """Extract ``state.loaderData[route_id]`` from ``window.__remixContext``."""
    parser = _ScriptTextParser()
    parser.feed(html)
    parser.close()

    decoder = json.JSONDecoder()
    for script_body in parser.scripts:
        match = _REMIX_CONTEXT_RE.search(script_body)
        if match is None:
            continue
        try:
            parsed, _ = decoder.raw_decode(script_body, match.end())
        except ValueError as error:
            raise ApiPayloadError(
                f"Invalid window.__remixContext JSON: {error}"
            ) from error
        if not isinstance(parsed, dict):
            raise ApiPayloadError(
                "Expected window.__remixContext JSON object, "
                f"got {type(parsed).__name__}"
            )
        state = parsed.get("state")
        if not isinstance(state, dict):
            raise ApiPayloadError("Missing state object in window.__remixContext")
        loader_data = state.get("loaderData")
        if not isinstance(loader_data, dict):
            raise ApiPayloadError("Missing state.loaderData in window.__remixContext")
        route_payload = loader_data.get(route_id)
        if not isinstance(route_payload, dict):
            raise ApiPayloadError(
                f"Missing route loaderData object for {route_id!r} "
                "in window.__remixContext"
            )
        return route_payload

    raise ApiPayloadError("Missing window.__remixContext in HTML")


def _parse_championship_code(
    championship_code: str,
) -> tuple[str, int, str] | None:
    """Map a normalized championship code to ``(season, start_year, comp_type)``."""
    league_match = _LEAGUE_CHAMPIONSHIP_RE.match(championship_code)
    if league_match is not None:
        competition_type = "ligen"
        start_yy = int(league_match.group(1))
        end_yy = int(league_match.group(2))
    else:
        pokal_match = _POKAL_CHAMPIONSHIP_RE.match(championship_code)
        if pokal_match is None:
            return None
        competition_type = "pokalspiele"
        start_yy = int(pokal_match.group(1))
        end_yy = int(pokal_match.group(2))

    start_year = (1900 if start_yy >= 70 else 2000) + start_yy
    end_year = (1900 if end_yy >= 70 else 2000) + end_yy
    if end_year != start_year + 1:
        return None
    return f"{start_year}-{end_year}", start_year, competition_type


def parse_dttb_championships(
    html: str, *, is_current_season: bool
) -> list[DiscoveredChampionship]:
    """Parse DTTB League and Pokal championship links from click-TT HTML."""
    parser = _AnchorParser()
    parser.feed(html)
    parser.close()

    results: list[DiscoveredChampionship] = []
    seen_keys: set[tuple[str, str]] = set()
    for href, _ in parser.links:
        parsed_url = urlparse(href)
        if not parsed_url.path.rstrip("/").endswith("/leaguePage"):
            continue
        raw_values = parse_qs(parsed_url.query).get("championship")
        if not raw_values:
            continue
        normalized_code = " ".join(raw_values[0].split())
        parsed_code = _parse_championship_code(normalized_code)
        if parsed_code is None:
            continue
        season, season_start_year, competition_type = parsed_code
        dedup_key = (season, competition_type)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        results.append(
            DiscoveredChampionship(
                season=season,
                season_start_year=season_start_year,
                competition_type=competition_type,
                championship_code=normalized_code,
                is_current_season=is_current_season,
            )
        )
    return results


def _classify_damen_group_type(group_name: str, competition_type: str) -> str | None:
    """Classify a Women's group name into a ``group_type`` or ``None`` if excluded."""
    lowered = " ".join(group_name.split()).lower()
    if any(marker in lowered for marker in _EXCLUDED_GROUP_MARKERS):
        return None
    if competition_type == "ligen":
        if "play-off" in lowered or "playoff" in lowered:
            return "PlayOff"
        if "1. bundesliga" in lowered:
            return "RegularSeason"
        return None
    if "final four" in lowered or "final4" in lowered:
        return "PokalFinalFour"
    if "qualifikationsturnier" in lowered:
        return "PokalQuali"
    return None


def parse_dttb_damen_groups(
    html: str, *, season: str, competition_type: str
) -> list[DiscoveredGroup]:
    """Parse Women's 1. Bundesliga / Pokal group links from ``<h2>Damen</h2>``."""
    validated_comp = _validate_competition_type(competition_type)
    parser = _DamenSectionLinkParser()
    parser.feed(html)
    parser.close()

    results: list[DiscoveredGroup] = []
    seen_group_ids: set[str] = set()
    for href, group_name in parser.links:
        path = urlparse(href).path
        path_match = _GROUP_PATH_RE.match(path)
        if path_match is None or path_match.group("comp_type") != validated_comp:
            continue
        group_type = _classify_damen_group_type(group_name, validated_comp)
        if group_type is None:
            continue
        group_id = unquote(path_match.group("group_id"))
        if group_id in seen_group_ids:
            continue
        seen_group_ids.add(group_id)
        results.append(
            DiscoveredGroup(
                season=season,
                season_slug=unquote(path_match.group("season_slug")),
                competition_type=validated_comp,
                group_id=group_id,
                group_slug=unquote(path_match.group("group_slug")),
                group_name=group_name,
                group_type=group_type,
            )
        )
    return results


class TtblDamenClient(RetryingHttpClient):
    """Bounded, retrying async client for DTTB click-TT and mytischtennis.de."""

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
            else resolved_settings.ttbl_damen_max_concurrent_requests
        )
        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=True,
            verify=resolved_settings.verify_ssl,
        )
        self._user_agent = (
            resolved_settings.user_agent or resolved_settings.ttbl_damen_user_agent
        )

    # dttb.click-tt.de Akamai rejects the spoofed Chrome UA over HTTP/1.1 httpx
    # with 403, while accepting the default python-httpx UA.
    async def fetch_click_tt_home(self) -> ApiResponse:
        """Fetch the ``dttb.click-tt.de`` home HTML page."""
        route = get_click_tt_home_route(user_agent=None)
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_click_tt_archive(self, federation: str = "DTTB") -> ApiResponse:
        """Fetch the ``dttb.click-tt.de`` championship archive HTML page."""
        route = get_click_tt_archive_route(federation=federation, user_agent=None)
        return await self.get_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_click_tt_league_page(self, championship: str) -> ApiResponse:
        """Fetch one championship's ``leaguePage`` HTML from ``dttb.click-tt.de``."""
        route = get_click_tt_league_page_route(championship, user_agent=None)
        return await self.get_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_clicktt_group_page(
        self,
        championship: str,
        group_id: str,
        *,
        display_typ: str | None = "gesamt",
        display_detail: str | None = None,
    ) -> ApiResponse:
        """Fetch one group's ``groupPage`` HTML from ``dttb.click-tt.de``."""
        route = get_click_tt_group_page_route(
            championship,
            group_id,
            display_typ=display_typ,
            display_detail=display_detail,
            user_agent=None,
        )
        return await self.get_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_clicktt_meeting_report(
        self,
        championship: str,
        group_id: str,
        meeting_id: str,
    ) -> ApiResponse:
        """Fetch one tie's ``groupMeetingReport`` HTML from ``dttb.click-tt.de``."""
        route = get_click_tt_meeting_report_route(
            championship,
            group_id,
            meeting_id,
            user_agent=None,
        )
        return await self.get_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_group_schedule(
        self,
        season_slug: str,
        competition_type: str,
        group_slug: str,
        group_id: str,
        *,
        filter_name: str = "gesamt",
    ) -> ApiResponse:
        """Fetch one group's schedule JSON, falling back to HTML on 404/non-JSON."""
        return await self._fetch_remix_json_or_html(
            route_builder=lambda remix_data: get_ttbl_damen_schedule_route(
                season_slug,
                competition_type,
                group_slug,
                group_id,
                filter_name=filter_name,
                remix_data=remix_data,
                user_agent=self._user_agent,
            ),
            route_id=REMIX_SCHEDULE_ROUTE_ID,
            context={
                "endpoint": "schedule",
                "season_slug": season_slug,
                "competition_type": competition_type,
                "group_id": group_id,
            },
        )

    async def fetch_match_report(
        self,
        season_slug: str,
        competition_type: str,
        group_slug: str,
        group_id: str,
        meeting_id: str,
        *,
        meeting_name: str = "match",
    ) -> ApiResponse:
        """Fetch one tie's match report JSON, falling back to HTML on 404/non-JSON."""
        return await self._fetch_remix_json_or_html(
            route_builder=lambda remix_data: get_ttbl_damen_match_route(
                season_slug,
                competition_type,
                group_slug,
                group_id,
                meeting_id,
                meeting_name=meeting_name,
                remix_data=remix_data,
                user_agent=self._user_agent,
            ),
            route_id=REMIX_MATCH_ROUTE_ID,
            context={
                "endpoint": "match_report",
                "season_slug": season_slug,
                "competition_type": competition_type,
                "group_id": group_id,
                "meeting_id": meeting_id,
            },
        )

    async def _fetch_remix_json_or_html(
        self,
        *,
        route_builder: Callable[[bool], dict[str, Any]],
        route_id: str,
        context: dict[str, Any],
    ) -> ApiResponse:
        """Fetch Remix ``_data`` JSON, falling back to HTML only on 404 or non-JSON."""
        json_route = route_builder(True)
        try:
            response = await self.get_json(
                url=json_route["url"],
                params=json_route.get("params"),
                headers=json_route["headers"],
            )
            if not isinstance(response.data, dict):
                raise ApiPayloadError(
                    "Expected Remix _data JSON object, "
                    f"got {type(response.data).__name__}",
                    status_code=response.status_code,
                )
            return response
        except ApiPayloadError as error:
            logger.warning(
                "ttbl_damen_remix_data_fallback",
                extra={
                    **context,
                    "error": str(error),
                    "status_code": error.status_code,
                },
            )
        except ApiRequestError as error:
            if error.status_code != 404:
                raise
            logger.warning(
                "ttbl_damen_remix_data_fallback",
                extra={
                    **context,
                    "error": str(error),
                    "status_code": error.status_code,
                },
            )

        html_route = route_builder(False)
        html_response = await self.get_text(
            url=html_route["url"],
            headers=html_route["headers"],
        )
        loader_data = extract_remix_loader_data(html_response.data, route_id)
        return ApiResponse(
            status_code=html_response.status_code,
            content=html_response.content,
            data=loader_data,
        )
