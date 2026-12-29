"""Paced, allowlisted async HTML client for USA Omnipong (``www.omnipong.com``)."""

from __future__ import annotations

import asyncio
import codecs
import math
import time
from collections.abc import Mapping
from typing import Literal

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.usa_routes import (
    ALLOWED_USA_HOSTS,
    DEFAULT_USA_MAX_CONCURRENT_REQUESTS,
    DEFAULT_USA_MIN_REQUEST_INTERVAL_SECONDS,
    DEFAULT_USA_USER_AGENT,
    USA_TOURNEY_PATH,
    _build_headers,
    get_usa_draw_route,
    get_usa_listing_index_route,
    get_usa_player_log_route,
    get_usa_roster_route,
    get_usa_summary_route,
    get_usa_year_listing_route,
    validate_usa_category,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_ALLOWED_HTML_MEDIA_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_DEFAULT_429_PAUSE_SECONDS = 15.0
_MAX_429_PAUSE_SECONDS = 300.0


def category_gender(category: str) -> Literal["M", "F"]:
    """Return canonical player gender code (``'M'`` or ``'F'``) for ``category``."""
    validated = validate_usa_category(category)
    return "M" if validated == "MS" else "F"


def _parse_header_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw.strip())
    except (AttributeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _validate_positive_concurrency(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("max_concurrent_requests must be a positive integer")
    return value


def _validate_interval(value: float) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0.0
    ):
        raise ValueError(
            "min_request_interval_seconds must be a finite non-negative number"
        )
    return float(value)


async def _guard_outgoing_usa_request(request: httpx.Request) -> None:
    """Block requests outside HTTPS port 443 on ``www.omnipong.com/T-tourney.asp``."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host not in ALLOWED_USA_HOSTS:
        raise ApiRequestError(f"Blocked disallowed USA Omnipong upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(
            f"Blocked non-standard port on USA Omnipong upstream URL: {url}"
        )
    if url.path.lower() != USA_TOURNEY_PATH.lower():
        raise ApiRequestError(
            f"Blocked unexpected path on USA Omnipong upstream URL: {url}"
        )


def _validate_html_content_type(
    content_type: str | None,
    *,
    status_code: int | None,
) -> None:
    """Reject non-HTML HTTP ``Content-Type`` headers while allowing missing ones."""
    if not isinstance(content_type, str) or not content_type.strip():
        return
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type and media_type not in _ALLOWED_HTML_MEDIA_TYPES:
        raise ApiPayloadError(
            f"Unexpected Content-Type from Omnipong: {content_type!r}",
            status_code=status_code,
        )


def decode_usa_html(
    content: bytes,
    *,
    content_type: str | None = None,
    status_code: int | None = None,
) -> str:
    """Decode an Omnipong classic ASP HTML response explicitly as CP1252/ISO-8859-1.

    Omnipong serves Windows-1252 / ISO-8859-1 bytes (e.g. ``0xed`` for ``i``
    acute in ``Loria``, ``0xf1`` for ``n`` tilde in ``Acuna``) with a bare
    ``Content-Type: text/html`` header, and some pages declare a misleading
    ``<meta charset="utf-8">`` while still emitting single-byte Latin-1. We
    therefore honour only an explicit UTF-8 BOM and otherwise decode strictly
    with ``cp1252`` followed by ``iso-8859-1``, never assuming UTF-8.
    """
    _validate_html_content_type(content_type, status_code=status_code)
    if not content or not content.strip():
        raise ApiPayloadError(
            "Empty HTML body from Omnipong",
            status_code=status_code,
        )

    candidates: list[str] = (
        ["utf_8_sig"]
        if content.startswith(codecs.BOM_UTF8)
        else ["cp1252", "iso-8859-1"]
    )
    last_error: Exception | None = None
    for encoding in candidates:
        try:
            decoded = content.decode(encoding, errors="strict")
        except (UnicodeDecodeError, LookupError) as error:
            last_error = error
            continue
        if not decoded.strip():
            raise ApiPayloadError(
                "Blank HTML body after decoding Omnipong response",
                status_code=status_code,
            )
        return decoded

    raise ApiPayloadError(
        f"Failed to decode Omnipong HTML with encodings {candidates}: {last_error}",
        status_code=status_code,
    ) from last_error


class UsaClient(RetryingHttpClient):
    """Paced, allowlisted async HTML client for USA Omnipong pages."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
        min_request_interval_seconds: float | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        default_limit = getattr(
            resolved_settings,
            "usa_max_concurrent_requests",
            DEFAULT_USA_MAX_CONCURRENT_REQUESTS,
        )
        limit = _validate_positive_concurrency(
            max_concurrent_requests
            if max_concurrent_requests is not None
            else default_limit
        )
        default_interval = getattr(
            resolved_settings,
            "usa_min_request_interval_seconds",
            DEFAULT_USA_MIN_REQUEST_INTERVAL_SECONDS,
        )
        interval = _validate_interval(
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else default_interval
        )
        user_agent = resolved_settings.user_agent or getattr(
            resolved_settings,
            "usa_user_agent",
            DEFAULT_USA_USER_AGENT,
        )
        # Validate headers before super().__init__ so invalid config never
        # leaks an unclosed httpx.AsyncClient.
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
        self._min_request_interval_seconds = interval
        self._pace_lock = asyncio.Lock()
        self._next_request_at = 0.0

        self._http.event_hooks["request"].append(_guard_outgoing_usa_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum interval enforced between consecutive Omnipong request starts."""
        return self._min_request_interval_seconds

    async def _handle_rate_limit_response(self, response: httpx.Response) -> None:
        now = time.monotonic()
        if response.status_code in {429, 503}:
            retry_after = _parse_header_float(response.headers.get("Retry-After"))
            if retry_after is not None:
                delay = min(
                    max(retry_after, self._min_request_interval_seconds),
                    _MAX_429_PAUSE_SECONDS,
                )
            elif response.status_code == 429:
                delay = _DEFAULT_429_PAUSE_SECONDS
            else:
                return
            self._next_request_at = max(self._next_request_at, now + delay)
            logger.warning(
                "usa_omnipong_rate_limit_pause",
                extra={
                    "status_code": response.status_code,
                    "pause_seconds": round(delay, 2),
                },
            )

    async def _jitter(self) -> None:
        """Enforce minimum spacing across initial requests and retries."""
        while True:
            async with self._pace_lock:
                now = time.monotonic()
                wait = self._next_request_at - now
                if wait <= 0.0:
                    self._next_request_at = now + self._min_request_interval_seconds
                    break
            await asyncio.sleep(wait)
        await super()._jitter()

    @staticmethod
    def _parse_usa_html(response: httpx.Response) -> ApiResponse:
        """Raise on non-2xx, then decode CP1252/ISO-8859-1 preserving raw bytes."""
        response.raise_for_status()
        decoded = decode_usa_html(
            response.content,
            content_type=response.headers.get("content-type"),
            status_code=response.status_code,
        )
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=decoded,
        )

    async def _get_usa_html(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_usa_html,
            )
        )

    async def _post_usa_html(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        data: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.post(
                    url,
                    params=params,
                    data=data,
                    headers=headers,
                ),
                parse=self._parse_usa_html,
            )
        )

    async def fetch_listing_index(self) -> ApiResponse:
        """Fetch the ``T-tourney.asp?e=0`` tournament search form."""
        route = get_usa_listing_index_route(user_agent=self._user_agent)
        return await self._get_usa_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_year_listing(self, year: int | str) -> ApiResponse:
        """POST ``T-tourney.asp?t=9&e=0`` for one calendar year's tournament list."""
        route = get_usa_year_listing_route(year, user_agent=self._user_agent)
        return await self._post_usa_html(
            url=route["url"],
            params=route["params"],
            data=route["data"],
            headers=route["headers"],
        )

    async def fetch_summary(self, tournament_id: int | str) -> ApiResponse:
        """Fetch one tournament's ``t=103`` event draws and medalists summary."""
        route = get_usa_summary_route(tournament_id, user_agent=self._user_agent)
        return await self._get_usa_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_roster(self, tournament_id: int | str) -> ApiResponse:
        """Fetch one tournament's ``t=100`` players-by-name roster."""
        route = get_usa_roster_route(tournament_id, user_agent=self._user_agent)
        return await self._get_usa_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_draw(
        self,
        tournament_id: int | str,
        ev: int | str,
        st: int | str,
        *,
        dv: int | str = 0,
    ) -> ApiResponse:
        """Fetch one ``t=112`` event stage draw page (Stage 1 RR or Stage 2 KO)."""
        route = get_usa_draw_route(
            tournament_id,
            ev,
            st,
            dv=dv,
            user_agent=self._user_agent,
        )
        return await self._get_usa_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_player_log(
        self,
        tournament_id: int | str,
        player_id: int | str,
    ) -> ApiResponse:
        """Fetch one ``t=109`` player match log page."""
        route = get_usa_player_log_route(
            tournament_id,
            player_id,
            user_agent=self._user_agent,
        )
        return await self._get_usa_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
