"""Async HTTP client for Chinese domestic table tennis upstreams."""

from __future__ import annotations

import httpx

from tt_stats.core.clients.china_routes import (
    get_china_eleven_route,
    get_china_takkyu_topic_cttsl_route,
    get_china_ttmedia_event_route,
    get_china_ttmedia_player_route,
    get_china_xaviru_event_route,
    get_china_zhwiki_parse_route,
    validate_user_agent,
)
from tt_stats.core.clients.http import (
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.config import Settings, get_settings

_ALLOWED_CHINA_HOSTS = frozenset(
    {
        "zh.wikipedia.org",
        "tabletennis.media",
        "www.tabletennis.media",
        "takkyu-topic.com",
        "www.takkyu-topic.com",
        "xaviru.com",
        "www.xaviru.com",
        "eleventabletennis.com",
        "www.eleventabletennis.com",
    }
)


async def _guard_outgoing_china_request(request: httpx.Request) -> None:
    """Block redirects or requests to disallowed hosts, HTTP, or wp-admin."""
    url = request.url
    host = (url.host or "").lower()
    path = url.path.lower()

    if url.scheme != "https" or host not in _ALLOWED_CHINA_HOSTS:
        raise ApiRequestError(f"Blocked disallowed China upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(f"Blocked non-standard port on China upstream URL: {url}")
    if "/wp-admin/" in path or path.endswith("/wp-admin") or "/cms/wp-admin" in path:
        raise ApiRequestError(f"Blocked robots-disallowed wp-admin URL: {url}")


class ChinaClient(RetryingHttpClient):
    """Bounded async client for China domestic upstream archives.

    Covers ``zh.wikipedia.org``, ``tabletennis.media``, ``takkyu-topic.com``,
    ``xaviru.com``, and ``eleventabletennis.com``.
    """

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
            else resolved_settings.china_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        user_agent = resolved_settings.user_agent or resolved_settings.china_user_agent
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
        self._http.event_hooks["request"].append(_guard_outgoing_china_request)

    async def fetch_zhwiki_page(self, page_title: str) -> ApiResponse:
        """Fetch one ``zh.wikipedia.org`` page wikitext payload via MediaWiki API."""
        route = get_china_zhwiki_parse_route(
            page_title,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            params=route.get("params"),
            headers=route["headers"],
        )

    async def fetch_ttmedia_event(self, event_slug: str) -> ApiResponse:
        """Fetch one ``tabletennis.media`` tournament HTML page."""
        route = get_china_ttmedia_event_route(
            event_slug,
            user_agent=self._user_agent,
        )
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_ttmedia_player(self, player_slug: str) -> ApiResponse:
        """Fetch one ``tabletennis.media`` player profile HTML page."""
        route = get_china_ttmedia_player_route(
            player_slug,
            user_agent=self._user_agent,
        )
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_takkyu_topic_cttsl(self, page_slug: str) -> ApiResponse:
        """Fetch one ``takkyu-topic.com`` CTTSL results HTML page."""
        route = get_china_takkyu_topic_cttsl_route(
            page_slug,
            user_agent=self._user_agent,
        )
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_xaviru_event(self, page_slug: str) -> ApiResponse:
        """Fetch one ``xaviru.com`` CTTSL results HTML page."""
        route = get_china_xaviru_event_route(
            page_slug,
            user_agent=self._user_agent,
        )
        return await self.get_text(url=route["url"], headers=route["headers"])

    async def fetch_eleven_page(self, page_path: str) -> ApiResponse:
        """Fetch one ``eleventabletennis.com`` tournament or finals HTML page."""
        route = get_china_eleven_route(
            page_path,
            user_agent=self._user_agent,
        )
        return await self.get_text(url=route["url"], headers=route["headers"])
