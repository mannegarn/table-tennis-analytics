"""Async HTTP client for Spain RFETM (``https://resultados.rfetm.es/``)."""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections.abc import Mapping
from datetime import date

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.spain_routes import (
    SPAIN_BASE_URL,
    SPAIN_HOST,
    _build_spain_headers,
    get_spain_division_jornada_route,
    get_spain_listapar_init_route,
    get_spain_listapar_week_route,
    get_spain_player_history_route,
    get_spain_rankings_route,
    get_spain_root_route,
    get_spain_season_landing_route,
    get_spain_team_route,
    validate_spain_season,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_DEFAULT_429_PAUSE_SECONDS = 15.0
_MAX_429_PAUSE_SECONDS = 300.0
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_ALLOWED_HTML_MIME_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_ALLOWED_UTF8_CHARSETS = frozenset({"utf-8", "utf8"})
_SEASON_REDIRECT_PATH_RE = re.compile(
    r"^/((?:20[0-9]{2}|2100)-(?:20[0-9]{2}|210[01]))/?$",
    re.ASCII,
)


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


async def _guard_outgoing_spain_request(request: httpx.Request) -> None:
    """Block any request outside HTTPS port 443 on ``resultados.rfetm.es``."""
    url = request.url
    host = (url.host or "").lower()
    path = url.path.lower()
    if url.scheme != "https" or host != SPAIN_HOST:
        raise ApiRequestError(f"Blocked disallowed Spain upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(f"Blocked non-standard port on Spain URL: {url}")
    if "/descargardescarga" in path:
        raise ApiRequestError(f"Blocked disallowed Spain download URL: {url}")


def _validate_html_content_type(response: httpx.Response) -> None:
    """Ensure response declares an HTML text media type and UTF-8 charset if given."""
    raw_ct = response.headers.get("content-type")
    if raw_ct is None:
        return
    parts = [part.strip() for part in raw_ct.split(";") if part.strip()]
    if not parts:
        raise ApiPayloadError(
            "Blank Spain Content-Type header (expected text/html)",
            status_code=response.status_code,
        )
    media_type = parts[0].lower()
    if media_type not in _ALLOWED_HTML_MIME_TYPES:
        raise ApiPayloadError(
            f"Unexpected Spain Content-Type {raw_ct!r} (expected text/html)",
            status_code=response.status_code,
        )
    for param in parts[1:]:
        if "=" not in param:
            continue
        key, val = param.split("=", 1)
        if key.strip().lower() == "charset":
            charset = val.strip().strip('"').strip("'").lower()
            if charset not in _ALLOWED_UTF8_CHARSETS:
                raise ApiPayloadError(
                    f"Unsupported Spain HTML charset {charset!r} (expected utf-8)",
                    status_code=response.status_code,
                )


def _decode_strict_utf8_html(response: httpx.Response) -> str:
    """Decode RFETM HTML strictly as UTF-8, rejecting non-text or empty payloads."""
    _validate_html_content_type(response)
    if not response.content or not response.content.strip():
        raise ApiPayloadError(
            "Empty HTML body from resultados.rfetm.es",
            status_code=response.status_code,
        )
    try:
        text = response.content.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ApiPayloadError(
            f"Failed to decode Spain HTML strictly as UTF-8: {error}",
            status_code=response.status_code,
        ) from error
    if not text.strip():
        raise ApiPayloadError(
            "Blank HTML body after decoding Spain response",
            status_code=response.status_code,
        )
    return text


def validate_root_season_redirect(response: httpx.Response) -> str:
    """Validate ``GET /`` -> ``/{YYYY-YYYY}/`` same-host redirect."""
    if response.status_code not in _REDIRECT_STATUS_CODES:
        raise ApiPayloadError(
            f"Expected redirect from {SPAIN_BASE_URL}/, "
            f"got HTTP {response.status_code}",
            status_code=response.status_code,
        )
    location = response.headers.get("location")
    if not location or not location.strip():
        raise ApiPayloadError(
            f"Missing Location header on {SPAIN_BASE_URL}/ redirect",
            status_code=response.status_code,
        )

    try:
        resolved = httpx.URL(f"{SPAIN_BASE_URL}/").join(location.strip())
    except (httpx.InvalidURL, ValueError) as error:
        raise ApiPayloadError(
            f"Malformed Spain root redirect Location={location!r}: {error}",
            status_code=response.status_code,
        ) from error
    if (
        resolved.scheme != "https"
        or (resolved.host or "").lower() != SPAIN_HOST
        or resolved.port not in {None, 443}
    ):
        raise ApiPayloadError(
            f"Blocked off-host Spain root redirect Location={location!r}",
            status_code=response.status_code,
        )

    match = _SEASON_REDIRECT_PATH_RE.fullmatch(resolved.path)
    if match is None:
        raise ApiPayloadError(
            f"Unexpected Spain root redirect path {resolved.path!r} "
            f"(Location={location!r})",
            status_code=response.status_code,
        )
    try:
        validated_season, _ = validate_spain_season(match.group(1))
    except ValueError as error:
        raise ApiPayloadError(
            f"Invalid season in Spain root redirect {location!r}: {error}",
            status_code=response.status_code,
        ) from error
    return validated_season


class SpainClient(RetryingHttpClient):
    """Paced, stateless async HTML client for ``https://resultados.rfetm.es/``.

    Enforces HTTPS-443 host allowlisting, ``follow_redirects=False`` (with
    explicit same-host redirect validation on root ``/``), strict UTF-8 HTML
    decoding, and 3-worker / 0.3s pacing across initial and retry attempts.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
        min_request_interval_seconds: float | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        limit = _validate_positive_concurrency(
            max_concurrent_requests
            if max_concurrent_requests is not None
            else resolved_settings.spain_max_concurrent_requests
        )
        interval = _validate_interval(
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.spain_min_request_interval_seconds
        )
        user_agent = resolved_settings.user_agent or resolved_settings.spain_user_agent
        _build_spain_headers(user_agent)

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
        self._http.event_hooks["request"].append(_guard_outgoing_spain_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum interval enforced between consecutive Spain request starts."""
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
                "spain_rate_limit_pause",
                extra={
                    "status_code": response.status_code,
                    "pause_seconds": round(delay, 2),
                },
            )

    async def _jitter(self) -> None:
        """Enforce minimum spacing across initial and retry attempts."""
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
    def _parse_spain_html(response: httpx.Response) -> ApiResponse:
        if response.status_code in _REDIRECT_STATUS_CODES:
            raise ApiPayloadError(
                f"Unexpected redirect HTTP {response.status_code} from "
                f"{response.request.url}",
                status_code=response.status_code,
            )
        response.raise_for_status()
        decoded = _decode_strict_utf8_html(response)
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=decoded,
        )

    @staticmethod
    def _parse_root_redirect(response: httpx.Response) -> ApiResponse:
        if response.status_code >= 400:
            response.raise_for_status()
        current_season = validate_root_season_redirect(response)
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=current_season,
        )

    async def _get_spain_html(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_spain_html,
            )
        )

    async def _post_spain_html(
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
                    url, params=params, data=data, headers=headers
                ),
                parse=self._parse_spain_html,
            )
        )

    async def fetch_current_season(
        self,
        *,
        timeout: float | None = None,
        max_attempts: int | None = None,
    ) -> ApiResponse:
        """Resolve ``GET https://resultados.rfetm.es/`` -> current ``YYYY-YYYY``."""
        if timeout is not None and (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0.0
        ):
            raise ValueError(
                f"timeout must be a positive finite number, got {timeout!r}"
            )
        route = get_spain_root_route(user_agent=self._user_agent)
        req_timeout = (
            min(float(timeout), self._settings.request_timeout_seconds)
            if timeout is not None
            else httpx.USE_CLIENT_DEFAULT
        )
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(
                    route["url"],
                    headers=route["headers"],
                    timeout=req_timeout,
                ),
                parse=self._parse_root_redirect,
            ),
            max_attempts=max_attempts,
        )

    async def fetch_season_landing(self, season: str) -> ApiResponse:
        """Fetch ``GET https://resultados.rfetm.es/{season}/`` HTML."""
        route = get_spain_season_landing_route(season, user_agent=self._user_agent)
        return await self._get_spain_html(url=route["url"], headers=route["headers"])

    async def fetch_division_jornada(
        self,
        *,
        season: str,
        liga_code: str,
        grupo: int,
        subgrupo: str,
        jornada: int,
        sexo: str,
        allow_zero: bool = False,
    ) -> ApiResponse:
        """Fetch ``GET /{season}/view.php?liga=...&jornada=...`` HTML."""
        route = get_spain_division_jornada_route(
            season=season,
            liga_code=liga_code,
            grupo=grupo,
            subgrupo=subgrupo,
            jornada=jornada,
            sexo=sexo,
            allow_zero=allow_zero,
            user_agent=self._user_agent,
        )
        return await self._get_spain_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_team(
        self,
        *,
        season: str,
        team_id: int,
        tempo_b64: str,
    ) -> ApiResponse:
        """Fetch ``GET /{season}/view.php?eqdat={team_id}&tempo={tempo_b64}``."""
        route = get_spain_team_route(
            season=season,
            team_id=team_id,
            tempo_b64=tempo_b64,
            user_agent=self._user_agent,
        )
        return await self._get_spain_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_rankings(
        self,
        *,
        season: str,
        liga_code: str,
        grupo: int,
        subgrupo: str,
        sexo: str,
    ) -> ApiResponse:
        """Fetch ``GET /{season}/view.php?op=rk&liga=...&jornada=0&sexo=...``."""
        route = get_spain_rankings_route(
            season=season,
            liga_code=liga_code,
            grupo=grupo,
            subgrupo=subgrupo,
            sexo=sexo,
            user_agent=self._user_agent,
        )
        return await self._get_spain_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_listapar_init(self, season: str) -> ApiResponse:
        """Fetch ``GET /{season}/view.php?listapar=par`` (week dropdown)."""
        route = get_spain_listapar_init_route(
            season=season,
            user_agent=self._user_agent,
        )
        return await self._get_spain_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_listapar_week(
        self,
        *,
        season: str,
        lunes_semana: date | str,
    ) -> ApiResponse:
        """Fetch ``POST /{season}/view.php?listapar=par`` for one Monday week."""
        route = get_spain_listapar_week_route(
            season=season,
            lunes_semana=lunes_semana,
            user_agent=self._user_agent,
        )
        return await self._post_spain_html(
            url=route["url"],
            params=route["params"],
            data=route["data"],
            headers=route["headers"],
        )

    async def fetch_player_history(
        self,
        *,
        season: str,
        lic: str,
        tempo_b64: str,
    ) -> ApiResponse:
        """Fetch ``GET /{season}/view.php?jugador={lic}&tempo={tempo_b64}``."""
        route = get_spain_player_history_route(
            season=season,
            lic=lic,
            tempo_b64=tempo_b64,
            user_agent=self._user_agent,
        )
        return await self._get_spain_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
