"""Paced, allowlisted async MediaWiki API client for Multisport Games."""

from __future__ import annotations

import asyncio
import hashlib
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.multisport_routes import (
    ALLOWED_MULTISPORT_HOSTS,
    MEDIAWIKI_API_PATH,
    MEDIAWIKI_MAX_TITLES_PER_QUERY,
    get_multisport_parse_route,
    get_multisport_query_titles_route,
    validate_multisport_lang,
    validate_user_agent,
    validate_wiki_title,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

_DEFAULT_429_PAUSE_SECONDS = 15.0
_MAX_429_PAUSE_SECONDS = 300.0
_MAX_REDIRECT_HOPS = 10


@dataclass(frozen=True, slots=True)
class WikiPageResponse:
    """Validated MediaWiki ``action=parse`` wikitext response for one page."""

    lang: str
    page_id: int
    revid: int
    canonical_title: str
    wikitext: str
    http_status: int
    content: bytes
    payload_sha256: str


@dataclass(frozen=True, slots=True)
class TitleResolutions:
    """Resolved MediaWiki redirects and disambiguation titles for linked pages."""

    redirect_map: dict[str, str]
    disambiguation_titles: set[str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize resolutions deterministically for JSONB storage."""
        return {
            "redirect_map": dict(sorted(self.redirect_map.items())),
            "disambiguation_titles": sorted(self.disambiguation_titles),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> TitleResolutions:
        """Reconstruct ``TitleResolutions`` from stored JSONB."""
        if not raw:
            return cls(redirect_map={}, disambiguation_titles=set())
        raw_redirects = raw.get("redirect_map", {})
        raw_disambig = raw.get("disambiguation_titles", [])
        if not isinstance(raw_redirects, Mapping):
            raise ValueError("title_resolutions.redirect_map must be a mapping")
        if not isinstance(raw_disambig, list):
            raise ValueError("title_resolutions.disambiguation_titles must be a list")
        redirect_map = {str(k): str(v) for k, v in raw_redirects.items()}
        disambiguation_titles = {str(item) for item in raw_disambig}
        return cls(
            redirect_map=redirect_map,
            disambiguation_titles=disambiguation_titles,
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


def _validate_positive_int(value: Any, *, field_name: str, status_code: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ApiPayloadError(
            f"MediaWiki response missing positive integer {field_name}: {value!r}",
            status_code=status_code,
        )
    return value


async def _guard_outgoing_multisport_request(request: httpx.Request) -> None:
    """Block any request outside HTTPS port 443 on allowlisted Wikipedia API hosts."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host not in ALLOWED_MULTISPORT_HOSTS:
        raise ApiRequestError(f"Blocked disallowed Multisport upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(
            f"Blocked non-standard port on Multisport upstream URL: {url}"
        )
    if url.path != MEDIAWIKI_API_PATH:
        raise ApiRequestError(f"Blocked non-API path on Multisport upstream URL: {url}")


def _validate_json_content_type(response: httpx.Response) -> None:
    """Require an ``application/json`` Content-Type header (reject HTML error pages)."""
    raw_ct = response.headers.get("content-type")
    if raw_ct is None or not raw_ct.strip():
        raise ApiPayloadError(
            "Missing Content-Type header from MediaWiki API "
            "(expected application/json)",
            status_code=response.status_code,
        )
    media_type = raw_ct.split(";", 1)[0].strip().lower()
    if not media_type.startswith("application/json"):
        raise ApiPayloadError(
            f"Unexpected MediaWiki Content-Type {raw_ct!r} (expected application/json)",
            status_code=response.status_code,
        )


def _follow_title_chain(
    title: str,
    normalized_map: Mapping[str, str],
    redirect_map: Mapping[str, str],
) -> str:
    """Resolve ``normalized`` and ``redirects`` mappings to the canonical title."""
    current = normalized_map.get(title, title)
    seen: set[str] = {title, current}
    for _ in range(_MAX_REDIRECT_HOPS):
        nxt = redirect_map.get(current)
        if nxt is None or nxt == current or nxt in seen:
            break
        seen.add(nxt)
        current = nxt
    return current


class MultisportClient(RetryingHttpClient):
    """Paced, strictly allowlisted async MediaWiki client for Multisport pages.

    Enforces minimum request spacing inside ``_jitter()`` so initial requests,
    retries, and ``resolve_titles`` batches are all politely paced. Honors
    ``Retry-After`` on HTTP 429 and 503 responses.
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
            else resolved_settings.multisport_max_concurrent_requests
        )
        interval = _validate_interval(
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.multisport_min_request_interval_seconds
        )
        user_agent = (
            resolved_settings.user_agent or resolved_settings.multisport_user_agent
        )
        validate_user_agent(user_agent)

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

        self._http.event_hooks["request"].append(_guard_outgoing_multisport_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum interval enforced between consecutive MediaWiki request starts."""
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
                "multisport_mediawiki_rate_limit_pause",
                extra={
                    "status_code": response.status_code,
                    "pause_seconds": round(delay, 2),
                },
            )

    async def _jitter(self) -> None:
        """Enforce minimum spacing across initial requests, batches, and retries."""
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
    def _parse_mediawiki_json(response: httpx.Response) -> ApiResponse:
        """Validate HTTP status, JSON Content-Type, and absence of MediaWiki errors."""
        response.raise_for_status()
        _validate_json_content_type(response)
        try:
            data = response.json()
        except ValueError as error:
            raise ApiPayloadError(
                f"MediaWiki response was not valid JSON: {error}",
                status_code=response.status_code,
            ) from error
        if not isinstance(data, dict):
            raise ApiPayloadError(
                f"MediaWiki response must be a JSON object, got {type(data).__name__}",
                status_code=response.status_code,
            )
        if "error" in data:
            err = data["error"]
            if isinstance(err, dict):
                code = err.get("code", "unknown")
                info = err.get("info", "")
                detail = f"{code}: {info}".strip(": ")
            else:
                detail = str(err)
            raise ApiPayloadError(
                f"MediaWiki API returned error: {detail}",
                status_code=response.status_code,
            )
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=data,
        )

    async def _get_mediawiki_json(
        self,
        *,
        url: str,
        params: Mapping[str, str],
        headers: Mapping[str, str],
    ) -> ApiResponse:
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_mediawiki_json,
            )
        )

    async def fetch_page_wikitext(
        self,
        lang: str,
        page_title: str,
    ) -> WikiPageResponse:
        """Fetch and validate raw wikitext and revision metadata for one wiki page."""
        validated_lang = validate_multisport_lang(lang)
        route = get_multisport_parse_route(
            validated_lang,
            page_title,
            user_agent=self._user_agent,
        )
        response = await self._get_mediawiki_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        parse_obj = response.data.get("parse")
        if not isinstance(parse_obj, dict):
            raise ApiPayloadError(
                f"MediaWiki parse response missing 'parse' object for {page_title!r}",
                status_code=response.status_code,
            )

        page_id = _validate_positive_int(
            parse_obj.get("pageid"),
            field_name="parse.pageid",
            status_code=response.status_code,
        )
        revid = _validate_positive_int(
            parse_obj.get("revid"),
            field_name="parse.revid",
            status_code=response.status_code,
        )
        canonical_title = parse_obj.get("title")
        if not isinstance(canonical_title, str) or not canonical_title.strip():
            raise ApiPayloadError(
                f"MediaWiki parse response missing 'parse.title' for {page_title!r}",
                status_code=response.status_code,
            )
        wikitext_obj = parse_obj.get("wikitext")
        wikitext = wikitext_obj.get("*") if isinstance(wikitext_obj, dict) else None
        if not isinstance(wikitext, str) or not wikitext.strip():
            raise ApiPayloadError(
                f"MediaWiki parse response missing non-empty 'parse.wikitext.*' "
                f"for {page_title!r}",
                status_code=response.status_code,
            )

        return WikiPageResponse(
            lang=validated_lang,
            page_id=page_id,
            revid=revid,
            canonical_title=canonical_title.strip(),
            wikitext=wikitext,
            http_status=response.status_code,
            content=response.content,
            payload_sha256=hashlib.sha256(response.content).hexdigest(),
        )

    async def resolve_titles(
        self,
        lang: str,
        titles: Sequence[str],
    ) -> TitleResolutions:
        """Resolve redirects and disambiguation flags in batches of up to 50 titles."""
        validated_lang = validate_multisport_lang(lang)
        deduped: list[str] = []
        seen: set[str] = set()
        for raw_title in titles:
            cleaned = validate_wiki_title(raw_title)
            if cleaned not in seen:
                seen.add(cleaned)
                deduped.append(cleaned)

        if not deduped:
            return TitleResolutions(redirect_map={}, disambiguation_titles=set())

        resolved_redirects: dict[str, str] = {}
        disambiguation_titles: set[str] = set()

        for offset in range(0, len(deduped), MEDIAWIKI_MAX_TITLES_PER_QUERY):
            batch = deduped[offset : offset + MEDIAWIKI_MAX_TITLES_PER_QUERY]
            route = get_multisport_query_titles_route(
                validated_lang,
                batch,
                user_agent=self._user_agent,
            )
            response = await self._get_mediawiki_json(
                url=route["url"],
                params=route["params"],
                headers=route["headers"],
            )
            query_obj = response.data.get("query")
            if not isinstance(query_obj, dict):
                raise ApiPayloadError(
                    "MediaWiki query response missing 'query' object",
                    status_code=response.status_code,
                )

            batch_norm: dict[str, str] = {}
            for entry in query_obj.get("normalized", []) or []:
                if isinstance(entry, dict):
                    src = entry.get("from")
                    dst = entry.get("to")
                    if isinstance(src, str) and isinstance(dst, str):
                        batch_norm[src] = dst

            batch_redir: dict[str, str] = {}
            for entry in query_obj.get("redirects", []) or []:
                if isinstance(entry, dict):
                    src = entry.get("from")
                    dst = entry.get("to")
                    if isinstance(src, str) and isinstance(dst, str):
                        batch_redir[src] = dst

            candidate_keys = list(batch)
            for key in (*batch_norm, *batch_redir):
                if key not in candidate_keys:
                    candidate_keys.append(key)

            for key in candidate_keys:
                final_title = _follow_title_chain(key, batch_norm, batch_redir)
                if final_title != key:
                    resolved_redirects[key] = final_title

            pages_obj = query_obj.get("pages")
            if isinstance(pages_obj, dict):
                for page in pages_obj.values():
                    if not isinstance(page, dict):
                        continue
                    page_title = page.get("title")
                    pageprops = page.get("pageprops")
                    if (
                        isinstance(page_title, str)
                        and page_title.strip()
                        and isinstance(pageprops, dict)
                        and "disambiguation" in pageprops
                    ):
                        disambiguation_titles.add(page_title.strip())

        return TitleResolutions(
            redirect_map=resolved_redirects,
            disambiguation_titles=disambiguation_titles,
        )
