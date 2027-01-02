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
    DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE,
    get_archived_results_route,
    get_event_sponsors_route,
    get_events_year_route,
    get_match_commentary_route,
    get_match_details_route,
    get_match_entries_minimal_route,
    get_match_entries_route,
    get_player_details_route,
    get_player_directory_page_route,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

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

        Falls back to the minimal cached endpoint when ``GetOfficialResult``
        returns HTTP 500 on archived events.
        """
        route = get_match_entries_route(
            event_id,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        try:
            return await self.get_json(
                url=route["url"],
                params=route["params"],
                headers=route["headers"],
            )
        except ApiRequestError as primary_error:
            if primary_error.status_code != 500:
                raise
            logger.warning(
                "wtt_match_entries_fallback_minimal",
                extra={"event_id": event_id, "status_code": primary_error.status_code},
            )
            try:
                return await self.fetch_match_entries_minimal(event_id)
            except ApiError as fallback_error:
                raise primary_error from fallback_error

    async def fetch_match_entries_minimal(self, event_id: int) -> WttResponse:
        """Fetch one event's cached minimal match list JSON."""
        route = get_match_entries_minimal_route(
            event_id,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            headers=route["headers"],
        )

    async def fetch_archived_results(self, event_id: int) -> WttResponse:
        """Fetch one event's archived ``officialresult.json`` payload."""
        route = get_archived_results_route(
            event_id,
            api_key=self._settings.wtt_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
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

    async def fetch_player_directory_page(
        self,
        page: int,
        *,
        page_size: int = DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE,
    ) -> WttResponse:
        """Fetch one page of the full WTT player directory."""
        route = get_player_directory_page_route(
            page,
            page_size=page_size,
            api_key=self._settings.wtt_api_key,
            ttu_api_key=self._settings.wtt_ttu_api_key,
            user_agent=self._user_agent,
        )
        return await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
