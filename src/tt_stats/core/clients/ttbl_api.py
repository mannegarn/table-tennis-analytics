"""Async HTTP client and Next.js HTML payload parser for ``ttbl.de``."""

import asyncio
import json
from html.parser import HTMLParser
from typing import Any

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.ttbl_routes import (
    get_ttbl_gameday_route,
    get_ttbl_match_route,
    get_ttbl_player_route,
    get_ttbl_schedule_route,
)
from tt_stats.core.config import Settings, get_settings


class _NextDataParser(HTMLParser):
    """Extract the raw JSON body of ``<script id="__NEXT_DATA__">``."""

    def __init__(self) -> None:
        # Never unescape entities inside raw JSON script text.
        super().__init__(convert_charrefs=False)
        self.found = False
        self.closed = False
        self._in_target = False
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.found or tag.lower() != "script":
            return
        if dict(attrs).get("id") == "__NEXT_DATA__":
            self.found = True
            self._in_target = True

    def handle_data(self, data: str) -> None:
        if self._in_target:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._in_target and tag.lower() == "script":
            self._in_target = False
            self.closed = True

    def body(self) -> str:
        return "".join(self._chunks).strip()


def extract_next_data(html: str) -> dict[str, Any]:
    """Parse ``<script id="__NEXT_DATA__">...</script>`` from a TTBL HTML page."""
    parser = _NextDataParser()
    parser.feed(html)
    parser.close()

    if not parser.found:
        raise ApiPayloadError("Missing <script id='__NEXT_DATA__'> tag in HTML")
    if not parser.closed:
        raise ApiPayloadError("Unclosed <script id='__NEXT_DATA__'> tag in HTML")

    raw = parser.body()
    if not raw:
        raise ApiPayloadError("Empty <script id='__NEXT_DATA__'> body in HTML")

    try:
        parsed = json.loads(raw)
    except ValueError as error:
        raise ApiPayloadError(f"Invalid __NEXT_DATA__ JSON: {error}") from error

    if not isinstance(parsed, dict):
        raise ApiPayloadError(
            f"Expected __NEXT_DATA__ JSON object, got {type(parsed).__name__}"
        )
    return parsed


class TtblClient(RetryingHttpClient):
    """Bounded, retrying async client for ``ttbl.de`` HTML and JSON endpoints."""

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
            else resolved_settings.ttbl_max_concurrent_requests
        )
        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=True,
            verify=resolved_settings.verify_ssl,
        )
        self._user_agent = (
            resolved_settings.user_agent or resolved_settings.ttbl_user_agent
        )
        self._build_id: str | None = None
        self._build_id_lock = asyncio.Lock()

    @property
    def build_id(self) -> str | None:
        """Cached Next.js ``buildId`` populated by :meth:`get_build_id`, if any."""
        return self._build_id

    async def fetch_schedule_page(
        self,
        season: str | None = None,
        *,
        competition: str = "bundesliga",
    ) -> ApiResponse:
        """Fetch a TTBL schedule HTML page and parse its ``__NEXT_DATA__`` payload.

        Exact raw HTML bytes are preserved in ``response.content`` for SHA-256
        hashing, while ``response.data`` holds the parsed ``__NEXT_DATA__`` dict.
        """
        route = get_ttbl_schedule_route(
            season,
            competition=competition,
            user_agent=self._user_agent,
        )
        response = await self.get_text(url=route["url"], headers=route["headers"])
        next_data = extract_next_data(response.data)
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=next_data,
        )

    async def fetch_build_id(self) -> str:
        """Fetch a fresh Next.js ``buildId`` from the current TTBL schedule page."""
        response = await self.fetch_schedule_page()
        build_id = response.data.get("buildId")
        if (
            not isinstance(build_id, str)
            or not build_id
            or build_id != build_id.strip()
            or any(ch.isspace() for ch in build_id)
            or "/" in build_id
            or "\\" in build_id
        ):
            raise ApiPayloadError(
                f"Invalid or missing buildId in __NEXT_DATA__: {build_id!r}"
            )
        return build_id

    async def get_build_id(self) -> str:
        """Return this client's ``buildId``, fetching it once on first use."""
        if self._build_id is not None:
            return self._build_id
        async with self._build_id_lock:
            if self._build_id is None:
                self._build_id = await self.fetch_build_id()
            return self._build_id

    async def refresh_build_id(self, *, failed_build_id: str | None = None) -> str:
        """Refresh ``buildId`` after a stale ``_next/data`` 404 mid-deployment."""
        async with self._build_id_lock:
            if (
                failed_build_id is not None
                and self._build_id is not None
                and self._build_id != failed_build_id
            ):
                return self._build_id
            self._build_id = await self.fetch_build_id()
            return self._build_id

    async def fetch_gameday(
        self,
        build_id: str,
        season: str,
        gameday: int,
        team: str = "all",
        *,
        competition: str = "bundesliga",
    ) -> ApiResponse:
        """Fetch one gameday's ``_next/data`` JSON schedule payload."""
        route = get_ttbl_gameday_route(
            build_id,
            season,
            gameday,
            team=team,
            competition=competition,
            user_agent=self._user_agent,
        )
        return await self.get_json(url=route["url"], headers=route["headers"])

    async def fetch_match(self, match_id: str) -> ApiResponse:
        """Fetch one TTBL tie's full match payload from ``/api/internal/match``."""
        route = get_ttbl_match_route(match_id, user_agent=self._user_agent)
        return await self.get_json(url=route["url"], headers=route["headers"])

    async def fetch_player(self, build_id: str, league_player_id: str) -> ApiResponse:
        """Fetch one player's ``_next/data`` JSON profile payload."""
        route = get_ttbl_player_route(
            build_id,
            league_player_id,
            user_agent=self._user_agent,
        )
        return await self.get_json(url=route["url"], headers=route["headers"])
