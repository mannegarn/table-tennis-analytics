"""Async HTTP client for the WTT API."""

import httpx

from tt_stats.core.clients.http import (
    ApiError,
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.wtt_routes import (
    get_event_sponsors_route,
    get_events_year_route,
    get_match_commentary_route,
    get_match_details_route,
    get_match_entries_route,
    get_player_details_route,
)
from tt_stats.core.config import Settings, get_settings

WttError = ApiError
WttRequestError = ApiRequestError
WttPayloadError = ApiPayloadError
WttResponse = ApiResponse


class WttClient(RetryingHttpClient):
    """Bounded, retrying async client for the WTT JSON endpoints."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=resolved_settings.wtt_max_concurrent_requests,
            verify=resolved_settings.verify_ssl,
        )
        self._user_agent = (
            resolved_settings.user_agent or resolved_settings.wtt_user_agent
        )

    async def fetch_events_by_year(self, year: int) -> WttResponse:
        """Fetch one year of the event calendar."""
        route = get_events_year_route(
            year,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.post_json(
            url=route["url"],
            json_payload=route["json_payload"],
            headers=route["headers"],
        )

    async def fetch_match_entries(self, event_id: int) -> WttResponse:
        """Fetch one event's match list.

        The response is a bare JSON array, empty (``[]``) for an event with no
        published matches. An empty array is a successful response, not an
        error: some events never had matches, and 2020-and-earlier events have
        none at all on this endpoint.
        """
        route = get_match_entries_route(
            event_id,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_event_sponsors(self, event_id: int) -> WttResponse:
        """Fetch one event's sponsor and equipment list.

        The response is a bare JSON array, empty (``[]``) when an event has no
        listed sponsors or equipment.
        """
        route = get_event_sponsors_route(
            event_id,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )

    async def fetch_match_details(
        self, event_id: int, document_code: str
    ) -> WttResponse:
        """Fetch one match's matchcentre JSON document."""
        route = get_match_details_route(
            event_id,
            document_code,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )

    async def fetch_match_commentary(
        self, event_id: int, document_code: str
    ) -> WttResponse:
        """Fetch one match's commentary payload."""
        route = get_match_commentary_route(
            event_id,
            document_code,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )

    async def fetch_player_details(self, player_id: int) -> WttResponse:
        """Fetch one player's details from the TTU Connect Players endpoint."""
        route = get_player_details_route(
            player_id,
            api_key=self._settings.wtt_api_key,
            ttu_api_key=self._settings.wtt_ttu_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
