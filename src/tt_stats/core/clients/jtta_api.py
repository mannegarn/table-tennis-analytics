"""Async HTTP client and EUC-JP decoder for All-Japan Championships (JTTA)."""

from __future__ import annotations

import codecs
import re
from collections.abc import Mapping
from typing import Literal

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.jtta_routes import (
    DEFAULT_JTTA_MATCH_ID_RANGE,
    JttaCategory,
    _build_headers,
    get_jtta_archive_index_route,
    get_jtta_edition_index_route,
    get_jtta_matches_route,
    get_jtta_timetable_route,
    validate_jtta_category,
)
from tt_stats.core.config import Settings, get_settings

_ALLOWED_HTML_MEDIA_TYPES = frozenset({"text/html", "application/xhtml+xml"})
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
_CHARSET_ALIASES: dict[str, str] = {
    "x-euc-jp": "euc_jp",
    "x-sjis": "shift_jis",
}
_EUC_JP_ALIASES = frozenset({"euc_jp", "euc_jis_2004", "euc_jisx0213"})
_SHIFT_JIS_ALIASES = frozenset(
    {"shift_jis", "cp932", "shift_jis_2004", "shift_jisx0213"}
)


def category_gender(category: str) -> Literal["M", "F"]:
    """Return canonical player gender code (``'M'`` or ``'F'``) for ``category``."""
    validated = validate_jtta_category(category)
    return "M" if validated == "MS" else "F"


def _normalize_charset(raw_charset: str | None) -> str | None:
    """Return Python's canonical text codec name for ``raw_charset``, or ``None``."""
    if not isinstance(raw_charset, str) or not raw_charset.strip():
        return None
    cleaned = raw_charset.strip().lower()
    mapped = _CHARSET_ALIASES.get(cleaned, cleaned)
    try:
        codec_info = codecs.lookup(mapped)
    except LookupError:
        return None
    # Reject non-text transform codecs (e.g. base64, hex, rot_13, zlib) that
    # codecs.lookup() accepts but bytes.decode() rejects with LookupError.
    if not getattr(codec_info, "_is_text_encoding", True):
        return None
    return codec_info.name


def _validate_html_content_type(
    content_type: str | None,
    *,
    status_code: int | None,
) -> None:
    """Reject non-HTML HTTP ``Content-Type`` values while allowing missing ones."""
    if not isinstance(content_type, str) or not content_type.strip():
        return
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type and media_type not in _ALLOWED_HTML_MEDIA_TYPES:
        raise ApiPayloadError(
            f"Unexpected Content-Type from JTTA archive: {content_type!r}",
            status_code=status_code,
        )


def _detect_declared_charset(
    content: bytes,
    content_type: str | None,
) -> str | None:
    """Read an explicit charset from HTTP ``Content-Type`` or HTML ``<meta>``."""
    if isinstance(content_type, str):
        header_match = _CONTENT_TYPE_CHARSET_RE.search(content_type)
        if header_match is not None:
            normalized = _normalize_charset(header_match.group(1))
            if normalized is not None:
                return normalized
    head = _HTML_COMMENT_RE.sub(
        "",
        content[:4096].decode("ascii", errors="ignore"),
    )
    for meta_match in _META_TAG_RE.finditer(head):
        charset_match = _META_CHARSET_ATTR_RE.search(meta_match.group(0))
        if charset_match is not None:
            normalized = _normalize_charset(charset_match.group(1))
            if normalized is not None:
                return normalized
    return None


def decode_jtta_html(
    content: bytes,
    *,
    content_type: str | None = None,
    status_code: int | None = None,
) -> str:
    """Decode a JTTA archive HTML response strictly without silent replacement.

    Most ``japantabletennis.com/AJ/`` pages serve ``EUC-JP`` bytes with a bare
    ``Content-Type: text/html`` header (no charset parameter). We validate the
    media type, honour a UTF-8 BOM or explicit HTTP / ``<meta>`` charset when
    present, default to ``euc_jp`` (with ``euc_jis_2004`` fallback for JIS X
    0213 kanji), and fail loudly with :class:`ApiPayloadError` on empty,
    non-HTML, or undecodable bodies so Japanese player names are never silently
    corrupted with replacement characters.
    """
    _validate_html_content_type(content_type, status_code=status_code)
    if not content or not content.strip():
        raise ApiPayloadError(
            "Empty HTML body from JTTA archive",
            status_code=status_code,
        )

    candidates: list[str] = []
    if content.startswith(codecs.BOM_UTF8):
        candidates.append("utf_8_sig")
    else:
        declared = _detect_declared_charset(content, content_type)
        if declared is not None:
            candidates.append(declared)
            if declared in _EUC_JP_ALIASES:
                for fallback in ("euc_jp", "euc_jis_2004"):
                    if fallback not in candidates:
                        candidates.append(fallback)
            elif declared in _SHIFT_JIS_ALIASES:
                for fallback in ("shift_jis", "cp932", "shift_jis_2004"):
                    if fallback not in candidates:
                        candidates.append(fallback)
        else:
            candidates.extend(("euc_jp", "euc_jis_2004"))

    last_error: Exception | None = None
    for encoding in candidates:
        try:
            decoded = content.decode(encoding, errors="strict")
        except (UnicodeDecodeError, LookupError) as error:
            last_error = error
            continue
        if not decoded.strip():
            raise ApiPayloadError(
                "Blank HTML body after decoding JTTA archive response",
                status_code=status_code,
            )
        return decoded

    raise ApiPayloadError(
        f"Failed to decode JTTA HTML with encodings {candidates}: {last_error}",
        status_code=status_code,
    ) from last_error


class JttaClient(RetryingHttpClient):
    """Bounded, retrying async HTML client for All-Japan Championships (JTTA)."""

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
            else resolved_settings.jtta_max_concurrent_requests
        )
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("max_concurrent_requests must be a positive integer")

        user_agent = resolved_settings.user_agent or resolved_settings.jtta_user_agent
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

    async def _get_jtta_html(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        """GET one JTTA HTML page and decode it cleanly as EUC-JP."""
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_jtta_html,
            )
        )

    @staticmethod
    def _parse_jtta_html(response: httpx.Response) -> ApiResponse:
        """Raise on non-2xx, then strictly decode HTML bytes preserving raw bytes."""
        response.raise_for_status()
        decoded = decode_jtta_html(
            response.content,
            content_type=response.headers.get("content-type"),
            status_code=response.status_code,
        )
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=decoded,
        )

    async def fetch_archive_index(self) -> ApiResponse:
        """Fetch the All-Japan archive index (``/AJ/``)."""
        route = get_jtta_archive_index_route(user_agent=self._user_agent)
        return await self._get_jtta_html(url=route["url"], headers=route["headers"])

    async def fetch_edition_index(self, fiscal_year: int | str) -> ApiResponse:
        """Fetch one fiscal-year edition index (``/AJ/result{fiscal_year}/``)."""
        route = get_jtta_edition_index_route(
            fiscal_year,
            user_agent=self._user_agent,
        )
        return await self._get_jtta_html(url=route["url"], headers=route["headers"])

    async def fetch_timetable(
        self,
        fiscal_year: int | str,
        timetable_file: str,
    ) -> ApiResponse:
        """Fetch one daily timetable page (``/AJ/result{fiscal_year}/{file}``)."""
        route = get_jtta_timetable_route(
            fiscal_year,
            timetable_file,
            user_agent=self._user_agent,
        )
        return await self._get_jtta_html(url=route["url"], headers=route["headers"])

    async def fetch_matches(
        self,
        fiscal_year: int | str,
        category: JttaCategory,
        *,
        id_range: str = DEFAULT_JTTA_MATCH_ID_RANGE,
    ) -> ApiResponse:
        """Fetch a senior singles match sheet (``show.cgi?kind=MS|WS&ID=...``)."""
        route = get_jtta_matches_route(
            fiscal_year,
            category,
            id_range=id_range,
            user_agent=self._user_agent,
        )
        return await self._get_jtta_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
