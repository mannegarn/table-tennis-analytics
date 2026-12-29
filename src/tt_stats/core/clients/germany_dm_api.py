"""Paced, allowlisted async HTTP client for German National Championships (MKTT).

Restricts every outgoing request to HTTPS port 443 on ``www.tischtennis.de``
under ``/fileadmin/mktt/``, enforces minimum inter-request spacing, and decodes
HTML/XML responses strictly without silent character replacement.
"""

from __future__ import annotations

import asyncio
import codecs
import math
import re
import time
from collections.abc import Mapping
from typing import Literal

import httpx

from tt_stats.core.clients.germany_dm_routes import (
    ALLOWED_GERMANY_DM_HOSTS,
    DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
    DEFAULT_GERMANY_DM_MIN_REQUEST_INTERVAL_SECONDS,
    DEFAULT_GERMANY_DM_USER_AGENT,
    GERMANY_DM_PATH_PREFIX,
    GermanyDmCategory,
    build_germany_dm_headers,
    get_germany_dm_draw_route,
    get_germany_dm_index_route,
    get_germany_dm_schedule_route,
    get_germany_dm_starters_route,
    get_germany_dm_subdir_route,
    get_germany_dm_turnierinfo_route,
    get_germany_dm_type_page_route,
    validate_germany_dm_category,
)
from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_DEFAULT_429_PAUSE_SECONDS = 15.0
_MAX_429_PAUSE_SECONDS = 300.0

_ALLOWED_TEXT_MEDIA_TYPES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "application/xml",
        "text/xml",
        "text/plain",
    }
)
_CONTENT_TYPE_CHARSET_RE = re.compile(
    r";\s*charset\s*=\s*['\"]?([A-Za-z0-9._-]+)['\"]?",
    re.IGNORECASE | re.ASCII,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE | re.ASCII)
_META_CHARSET_ATTR_RE = re.compile(
    r"(?:^|[\s;\"'])charset\s*=\s*['\"]?([A-Za-z0-9._-]+)['\"]?",
    re.IGNORECASE | re.ASCII,
)
_XML_ENCODING_RE = re.compile(
    r"<\?xml\b[^>]*encoding\s*=\s*['\"]([A-Za-z0-9._-]+)['\"]",
    re.IGNORECASE | re.ASCII,
)


def category_gender(category: str) -> Literal["M", "F"]:
    """Return canonical player gender code (``'M'`` or ``'F'``) for ``category``."""
    validated = validate_germany_dm_category(category)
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


async def _guard_outgoing_germany_dm_request(request: httpx.Request) -> None:
    """Block any request outside HTTPS:443 on ``www.tischtennis.de/fileadmin/mktt/``."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host not in ALLOWED_GERMANY_DM_HOSTS:
        raise ApiRequestError(f"Blocked disallowed Germany DM upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(
            f"Blocked non-standard port on Germany DM upstream URL: {url}"
        )
    raw_path = url.raw_path.decode("ascii", errors="ignore").lower()
    if (
        not url.path.startswith(GERMANY_DM_PATH_PREFIX)
        or ".." in url.path
        or "%2e" in raw_path
        or "%2f" in raw_path
        or "\\" in url.path
    ):
        raise ApiRequestError(
            f"Blocked disallowed path on Germany DM upstream URL: {url}"
        )


def _normalize_charset(raw_charset: str | None) -> str | None:
    if not isinstance(raw_charset, str) or not raw_charset.strip():
        return None
    cleaned = raw_charset.strip().lower()
    try:
        codec_info = codecs.lookup(cleaned)
    except LookupError:
        return None
    if not getattr(codec_info, "_is_text_encoding", True):
        return None
    return codec_info.name


def _validate_text_content_type(
    content_type: str | None,
    *,
    status_code: int | None,
) -> None:
    """Reject unexpected binary/JSON media types while allowing missing headers."""
    if not isinstance(content_type, str) or not content_type.strip():
        return
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type and media_type not in _ALLOWED_TEXT_MEDIA_TYPES:
        raise ApiPayloadError(
            f"Unexpected Content-Type from Germany DM MKTT: {content_type!r}",
            status_code=status_code,
        )


def _detect_declared_charset(
    content: bytes,
    content_type: str | None,
) -> str | None:
    """Read an explicit charset from HTTP headers, XML declaration, or HTML meta."""
    if isinstance(content_type, str):
        header_match = _CONTENT_TYPE_CHARSET_RE.search(content_type)
        if header_match is not None:
            normalized = _normalize_charset(header_match.group(1))
            if normalized is not None:
                return normalized
    head = content[:4096].decode("ascii", errors="ignore")
    xml_match = _XML_ENCODING_RE.search(head)
    if xml_match is not None:
        normalized = _normalize_charset(xml_match.group(1))
        if normalized is not None:
            return normalized
    head_no_comments = _HTML_COMMENT_RE.sub("", head)
    for meta_match in _META_TAG_RE.finditer(head_no_comments):
        charset_match = _META_CHARSET_ATTR_RE.search(meta_match.group(0))
        if charset_match is not None:
            normalized = _normalize_charset(charset_match.group(1))
            if normalized is not None:
                return normalized
    return None


def decode_germany_dm_text(
    content: bytes,
    *,
    content_type: str | None = None,
    status_code: int | None = None,
) -> str:
    """Decode an MKTT HTML/XML/text response strictly without silent replacement."""
    _validate_text_content_type(content_type, status_code=status_code)
    if not content or not content.strip():
        raise ApiPayloadError(
            "Empty response body from Germany DM MKTT",
            status_code=status_code,
        )

    candidates: list[str] = []
    if content.startswith(codecs.BOM_UTF8):
        candidates.append("utf_8_sig")
    else:
        declared = _detect_declared_charset(content, content_type)
        if declared is not None:
            candidates.append(declared)
        for fallback in ("utf-8", "cp1252"):
            norm_fb = _normalize_charset(fallback)
            if norm_fb is not None and norm_fb not in candidates:
                candidates.append(norm_fb)

    last_error: Exception | None = None
    for encoding in candidates:
        try:
            decoded = content.decode(encoding, errors="strict")
        except (UnicodeDecodeError, LookupError) as error:
            last_error = error
            continue
        if not decoded.strip():
            raise ApiPayloadError(
                "Blank text body after decoding Germany DM MKTT response",
                status_code=status_code,
            )
        return decoded

    raise ApiPayloadError(
        f"Failed to decode Germany DM MKTT body with encodings {candidates}: "
        f"{last_error}",
        status_code=status_code,
    ) from last_error


class GermanyDmClient(RetryingHttpClient):
    """Paced, allowlisted async client for DTTB MKTT static archive files."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
        min_request_interval_seconds: float | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        default_limit = int(
            getattr(
                resolved_settings,
                "germany_dm_max_concurrent_requests",
                DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
            )
        )
        default_interval = float(
            getattr(
                resolved_settings,
                "germany_dm_min_request_interval_seconds",
                DEFAULT_GERMANY_DM_MIN_REQUEST_INTERVAL_SECONDS,
            )
        )
        limit = _validate_positive_concurrency(
            max_concurrent_requests
            if max_concurrent_requests is not None
            else default_limit
        )
        interval = _validate_interval(
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else default_interval
        )
        user_agent = str(
            resolved_settings.user_agent
            or getattr(
                resolved_settings,
                "germany_dm_user_agent",
                DEFAULT_GERMANY_DM_USER_AGENT,
            )
        )
        build_germany_dm_headers(user_agent)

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

        self._http.event_hooks["request"].append(_guard_outgoing_germany_dm_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum spacing enforced between consecutive MKTT request starts."""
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
                "germany_dm_rate_limit_pause",
                extra={
                    "status_code": response.status_code,
                    "pause_seconds": round(delay, 2),
                },
            )

    async def _jitter(self) -> None:
        """Enforce polite minimum spacing across all requests and retries."""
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
    def _parse_mktt_text(response: httpx.Response) -> ApiResponse:
        response.raise_for_status()
        decoded = decode_germany_dm_text(
            response.content,
            content_type=response.headers.get("content-type"),
            status_code=response.status_code,
        )
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=decoded,
        )

    async def _get_mktt_text(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_mktt_text,
            )
        )

    async def fetch_archive_index(self) -> ApiResponse:
        """Fetch ``/fileadmin/mktt/index.php`` tournament listing."""
        route = get_germany_dm_index_route(user_agent=self._user_agent)
        return await self._get_mktt_text(url=route["url"], headers=route["headers"])

    async def fetch_subdir(self, mktt_id: str) -> ApiResponse:
        """Fetch ``/fileadmin/mktt/getSubdir.php?id=<mktt_id>``."""
        route = get_germany_dm_subdir_route(mktt_id, user_agent=self._user_agent)
        return await self._get_mktt_text(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )

    async def fetch_turnierinfo(self, subdir: str) -> ApiResponse:
        """Fetch ``/fileadmin/mktt/<subdir>/turnierinfo.xml``."""
        route = get_germany_dm_turnierinfo_route(subdir, user_agent=self._user_agent)
        return await self._get_mktt_text(url=route["url"], headers=route["headers"])

    async def fetch_type_page(
        self,
        subdir: str,
        category: GermanyDmCategory,
    ) -> ApiResponse:
        """Fetch ``type_1.html`` (MS) or ``type_2.html`` (WS) for one edition."""
        route = get_germany_dm_type_page_route(
            subdir,
            category,
            user_agent=self._user_agent,
        )
        return await self._get_mktt_text(url=route["url"], headers=route["headers"])

    async def fetch_starters(self, subdir: str) -> ApiResponse:
        """Fetch ``/fileadmin/mktt/<subdir>/starters.html``."""
        route = get_germany_dm_starters_route(subdir, user_agent=self._user_agent)
        return await self._get_mktt_text(url=route["url"], headers=route["headers"])

    async def fetch_schedule(self, subdir: str) -> ApiResponse:
        """Fetch ``/fileadmin/mktt/<subdir>/zeitplan.html``."""
        route = get_germany_dm_schedule_route(subdir, user_agent=self._user_agent)
        return await self._get_mktt_text(url=route["url"], headers=route["headers"])

    async def fetch_draw(self, subdir: str, draw_file: str) -> ApiResponse:
        """Fetch one KO bracket or group detail HTML file for one edition."""
        route = get_germany_dm_draw_route(
            subdir,
            draw_file,
            user_agent=self._user_agent,
        )
        return await self._get_mktt_text(url=route["url"], headers=route["headers"])
