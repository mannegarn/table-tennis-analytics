"""Async HTTP clients for South Korea (KSOC and KTTP)."""

from __future__ import annotations

import asyncio
import json
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from functools import partial
from http.cookiejar import Cookie, DefaultCookiePolicy
from typing import Any
from urllib.request import Request as UrllibRequest

import httpx

from tt_stats.core.clients.http import (
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.korea_routes import (
    KSOC_HOST,
    KSOC_INF201_URL,
    KTTP_HOST,
    KoreaGender,
    KsocGubun,
    KsocPcntGbn,
    KttpCompetitionType,
    KttpGenderType,
    _build_ksoc_headers,
    _build_kttp_headers,
    format_kttp_competition_key,
    get_ksoc_detail_class_ajax_route,
    get_ksoc_event_info_route,
    get_ksoc_match_detail_route,
    get_ksoc_roster_route,
    get_ksoc_schedule_route,
    get_ksoc_tournaments_init_route,
    get_ksoc_tournaments_page_route,
    get_kttp_competitions_route,
    get_kttp_player_detail_route,
    get_kttp_results_page_route,
    get_kttp_team_roster_route,
    get_kttp_teams_route,
    validate_korea_gender,
    validate_korea_year,
    validate_ksoc_to_cd,
    validate_kttp_competition_type,
    validate_kttp_gender_type,
    validate_kttp_positive_id,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger
from tt_stats.korea.parse_ksoc import (
    KsocSessionExpiredError,
    is_ksoc_session_expired_html,
    parse_ksoc_detail_class_ajax,
    parse_ksoc_event_info_kind_codes,
    parse_ksoc_match_detail_page,
    parse_ksoc_roster_page,
    parse_ksoc_schedule_page,
    parse_ksoc_search_vo,
    parse_ksoc_tournaments_page,
)
from tt_stats.korea.parse_kttp import (
    parse_kttp_competitions,
    parse_kttp_player_detail_page,
    parse_kttp_results_page,
    parse_kttp_team_roster_page,
    parse_kttp_teams_page,
)

logger = get_logger(__name__)

_DEFAULT_429_PAUSE_SECONDS = 15.0
_MAX_429_PAUSE_SECONDS = 300.0
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})


def serialize_korea_json_bytes(payload: Any) -> bytes:
    """Serialize normalized Korea JSON deterministically for SHA-256 hashing."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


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


async def _guard_outgoing_ksoc_request(request: httpx.Request) -> None:
    """Block any KSOC request outside HTTPS port 443 on ``result.sports.or.kr``."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host != KSOC_HOST:
        raise ApiRequestError(f"Blocked disallowed KSOC upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(f"Blocked non-standard port on KSOC URL: {url}")


async def _guard_outgoing_kttp_request(request: httpx.Request) -> None:
    """Block any KTTP request outside HTTPS port 443 on ``www.kttp.kr``."""
    url = request.url
    host = (url.host or "").lower()
    if url.scheme != "https" or host != KTTP_HOST:
        raise ApiRequestError(f"Blocked disallowed KTTP upstream URL: {url}")
    if url.port not in {None, 443}:
        raise ApiRequestError(f"Blocked non-standard port on KTTP URL: {url}")


def _decode_utf8_html(response: httpx.Response, *, source_name: str) -> str:
    """Decode HTML response bytes cleanly, failing loudly on empty bodies."""
    if not response.content or not response.content.strip():
        raise ApiPayloadError(
            f"Empty HTML body from {source_name}",
            status_code=response.status_code,
        )
    try:
        text = response.content.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        try:
            text = response.content.decode("cp949", errors="strict")
        except UnicodeDecodeError as error:
            raise ApiPayloadError(
                f"Failed to decode {source_name} HTML body as UTF-8 or CP949",
                status_code=response.status_code,
            ) from error
    if not text.strip():
        raise ApiPayloadError(
            f"Blank HTML body after decoding {source_name} response",
            status_code=response.status_code,
        )
    return text


class _SessionGatedCookiePolicy(DefaultCookiePolicy):
    """Accept ``Set-Cookie`` ONLY during authorized ``INF201.do`` session init/reinit.

    Always sends stored session cookies on outgoing requests (``return_ok``),
    while preventing late/stale in-flight responses from overwriting a freshly
    refreshed ``JSESSIONID`` after a session reinitialization.
    """

    def __init__(self) -> None:
        super().__init__()
        self.allow_set_cookie: bool = False

    def set_ok(self, cookie: Cookie, request: UrllibRequest) -> bool:
        if not self.allow_set_cookie:
            return False
        if request.get_full_url() != KSOC_INF201_URL:
            return False
        return super().set_ok(cookie, request)


class KsocClient(RetryingHttpClient):
    """Stateful, paced async HTML/AJAX client for KSOC (``result.sports.or.kr/TT/``).

    Session initialization (``ensure_session``) and recovery
    (``reinit_session``) run strictly OUTSIDE ``self._semaphore`` under
    ``self._session_lock`` + ``self._session_generation`` so concurrent
    workers can never deadlock on the 3-slot semaphore and never clear or
    overwrite a newly refreshed ``JSESSIONID``.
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
            else resolved_settings.korea_ksoc_max_concurrent_requests
        )
        interval = _validate_interval(
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.korea_ksoc_min_request_interval_seconds
        )
        user_agent = resolved_settings.user_agent or resolved_settings.korea_user_agent
        # Validate headers before super().__init__ so bad config fails fast.
        _build_ksoc_headers(user_agent)

        super().__init__(
            settings=resolved_settings,
            transport=transport,
            max_concurrent_requests=limit,
            follow_redirects=False,
            verify=resolved_settings.verify_ssl,
            persist_cookies=True,
        )
        self._user_agent = user_agent
        self._min_request_interval_seconds = interval
        self._pace_lock = asyncio.Lock()
        self._next_request_at = 0.0

        self._session_lock = asyncio.Lock()
        self._session_generation: int = 0
        self._cookie_policy = _SessionGatedCookiePolicy()
        self._http.cookies.jar.set_policy(self._cookie_policy)

        self._http.event_hooks["request"].append(_guard_outgoing_ksoc_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum interval enforced between consecutive KSOC request starts."""
        return self._min_request_interval_seconds

    @property
    def session_generation(self) -> int:
        """Monotonic counter incremented on each KSOC session cookie refresh."""
        return self._session_generation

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
                "korea_ksoc_rate_limit_pause",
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
    def _parse_ksoc_html(response: httpx.Response) -> ApiResponse:
        """Check redirects and soft-expiry shells before returning decoded HTML."""
        if response.status_code in _REDIRECT_STATUS_CODES:
            raise KsocSessionExpiredError(
                f"KSOC returned redirect HTTP {response.status_code}",
                status_code=response.status_code,
            )
        response.raise_for_status()
        decoded = _decode_utf8_html(response, source_name="KSOC")
        if is_ksoc_session_expired_html(decoded):
            raise KsocSessionExpiredError(
                "KSOC returned session-expired pageInit() shell",
                status_code=response.status_code,
            )
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=decoded,
        )

    @staticmethod
    def _parse_ksoc_json(response: httpx.Response) -> ApiResponse:
        """Check redirects/session-expiry shells before parsing KSOC AJAX JSON."""
        if response.status_code in _REDIRECT_STATUS_CODES:
            raise KsocSessionExpiredError(
                f"KSOC AJAX returned redirect HTTP {response.status_code}",
                status_code=response.status_code,
            )
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as error:
            text = response.content.decode("utf-8", errors="ignore")
            if is_ksoc_session_expired_html(text):
                raise KsocSessionExpiredError(
                    "KSOC AJAX returned session-expired HTML shell",
                    status_code=response.status_code,
                ) from error
            raise ApiPayloadError(
                f"KSOC AJAX response was not valid JSON: {error}",
                status_code=response.status_code,
            ) from error
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=data,
        )

    async def post_form(
        self,
        *,
        url: str,
        data: Mapping[str, str],
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        """POST ``application/x-www-form-urlencoded`` data to KSOC with retries."""
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.post(url, data=data, headers=headers),
                parse=self._parse_ksoc_html,
            )
        )

    async def post_json(
        self,
        *,
        url: str,
        json_payload: Mapping[str, Any],
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        """POST JSON to KSOC AJAX endpoints (e.g. detail-class lookup)."""
        clean_headers = (
            {
                key: value
                for key, value in headers.items()
                if key.lower() != "content-type"
            }
            if headers is not None
            else None
        )
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.post(
                    url,
                    json=json_payload,
                    headers=clean_headers,
                ),
                parse=self._parse_ksoc_json,
            )
        )

    async def _init_session_locked(self) -> ApiResponse:
        """Init KSOC cookies via ``GET /TT/INF201.do`` (caller holds lock)."""
        route = get_ksoc_tournaments_init_route(user_agent=self._user_agent)
        self._http.cookies.clear()
        self._cookie_policy.allow_set_cookie = True
        try:
            response = await self._send_with_retries(
                lambda: self._request_once(
                    send=lambda: self._http.get(
                        route["url"],
                        headers=route["headers"],
                    ),
                    parse=self._parse_ksoc_html,
                )
            )
        finally:
            self._cookie_policy.allow_set_cookie = False
        self._session_generation += 1
        return response

    async def ensure_session(self) -> int:
        """Ensure an active KSOC session exists (strictly outside ``_semaphore``)."""
        if self._session_generation > 0:
            return self._session_generation
        async with self._session_lock:
            if self._session_generation == 0:
                await self._init_session_locked()
            return self._session_generation

    async def reinit_session(self, failed_gen: int) -> int:
        """Reinit KSOC cookies only if ``failed_gen == self._session_generation``.

        Runs strictly outside ``self._semaphore`` to avoid deadlocking the
        3-worker pool.
        """
        async with self._session_lock:
            if failed_gen < self._session_generation:
                return self._session_generation
            logger.warning(
                "korea_ksoc_session_reinit",
                extra={"failed_generation": failed_gen},
            )
            await self._init_session_locked()
            return self._session_generation

    async def _execute_with_session[T](
        self,
        action: Callable[[], Awaitable[T]],
    ) -> T:
        """Run ``action`` with an active session, allowing at most 1 reinit retry."""
        gen = await self.ensure_session()
        try:
            return await action()
        except KsocSessionExpiredError:
            await self.reinit_session(gen)
            return await action()

    # --- High-level KSOC endpoints ------------------------------------------

    async def fetch_all_tournaments(
        self,
        *,
        max_pages: int = 50,
    ) -> list[dict[str, Any]]:
        """Walk all ``INF201.do`` pages, verifying total_pages and total_count."""
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
        ):
            raise ValueError(f"max_pages must be a positive integer, got {max_pages!r}")

        async with self._session_lock:
            first_resp = await self._init_session_locked()
        first_page = parse_ksoc_tournaments_page(str(first_resp.data))

        total_count: int = first_page["total_count"]
        total_pages: int = first_page["total_pages"]
        search_vo: dict[str, str] = dict(first_page["search_vo"])

        if total_pages > max_pages:
            raise ApiPayloadError(
                f"KSOC INF201.do reports {total_pages} pages, exceeding "
                f"max_pages={max_pages}"
            )

        rows_by_to_cd: dict[str, dict[str, Any]] = {}
        ordered_rows: list[dict[str, Any]] = []

        def _append_rows(page_rows: list[dict[str, Any]]) -> None:
            for row in page_rows:
                to_cd = row["to_cd"]
                if to_cd not in rows_by_to_cd:
                    rows_by_to_cd[to_cd] = row
                    ordered_rows.append(row)

        _append_rows(first_page["rows"])

        for page_idx in range(2, total_pages + 1):
            route = get_ksoc_tournaments_page_route(
                page_idx,
                search_vo=search_vo,
                user_agent=self._user_agent,
            )
            page_resp = await self._execute_with_session(
                partial(
                    self.post_form,
                    url=route["url"],
                    data=route["data"],
                    headers=route["headers"],
                )
            )
            parsed = parse_ksoc_tournaments_page(str(page_resp.data))
            if parsed["page_index"] != page_idx:
                raise ApiPayloadError(
                    f"KSOC INF201.do pagination mismatch: requested page "
                    f"{page_idx}, got page {parsed['page_index']}"
                )
            _append_rows(parsed["rows"])
            if parsed["search_vo"]:
                search_vo = dict(parsed["search_vo"])

        if total_count > 0 and len(ordered_rows) < total_count:
            raise ApiPayloadError(
                f"KSOC INF201.do incomplete pagination: expected {total_count} "
                f"tournaments across {total_pages} pages, got {len(ordered_rows)}"
            )
        return ordered_rows

    async def fetch_event_divisions(self, to_cd: str) -> ApiResponse:
        """Fetch ``INF202.do`` ``kindCd``s and call detail-class AJAX."""
        validated_to = validate_ksoc_to_cd(to_cd)
        info_route = get_ksoc_event_info_route(
            validated_to, user_agent=self._user_agent
        )
        info_resp = await self._execute_with_session(
            lambda: self.post_form(
                url=info_route["url"],
                data=info_route["data"],
                headers=info_route["headers"],
            )
        )
        info_html = str(info_resp.data)
        info_vo = parse_ksoc_search_vo(info_html)
        if not info_vo:
            raise ApiPayloadError(
                f"Missing form#SearchVO on KSOC INF202.do for {validated_to}",
                status_code=info_resp.status_code,
            )
        actual_to = info_vo.get("toCd", "").strip()
        if actual_to and actual_to != validated_to:
            raise ApiPayloadError(
                f"KSOC INF202.do toCd mismatch: expected {validated_to!r}, "
                f"got {actual_to!r}",
                status_code=info_resp.status_code,
            )
        kind_codes = parse_ksoc_event_info_kind_codes(info_html)

        all_divisions: list[dict[str, Any]] = []
        for kind_cd in kind_codes:
            ajax_route = get_ksoc_detail_class_ajax_route(
                validated_to,
                kind_cd,
                user_agent=self._user_agent,
            )
            ajax_resp = await self._execute_with_session(
                partial(
                    self.post_json,
                    url=ajax_route["url"],
                    json_payload=ajax_route["json"],
                    headers=ajax_route["headers"],
                )
            )
            parsed_divs = parse_ksoc_detail_class_ajax(
                ajax_resp.data,
                to_cd=validated_to,
                kind_cd=kind_cd,
            )
            all_divisions.extend(parsed_divs)

        payload: dict[str, Any] = {
            "to_cd": validated_to,
            "kind_codes": kind_codes,
            "divisions": all_divisions,
        }
        return ApiResponse(
            status_code=info_resp.status_code,
            content=serialize_korea_json_bytes(payload),
            data=payload,
        )

    async def fetch_schedule(
        self,
        to_cd: str,
        kind_cd: str,
        detail_class_cd: str,
    ) -> ApiResponse:
        """Fetch and parse one ``INF301.do`` division schedule page."""
        route = get_ksoc_schedule_route(
            to_cd,
            kind_cd,
            detail_class_cd,
            user_agent=self._user_agent,
        )
        resp = await self._execute_with_session(
            lambda: self.post_form(
                url=route["url"],
                data=route["data"],
                headers=route["headers"],
            )
        )
        parsed = parse_ksoc_schedule_page(
            str(resp.data),
            to_cd=to_cd,
            kind_cd=kind_cd,
            detail_class_cd=detail_class_cd,
        )
        return ApiResponse(
            status_code=resp.status_code,
            content=serialize_korea_json_bytes(parsed),
            data=parsed,
        )

    async def fetch_match_detail(
        self,
        *,
        to_cd: str,
        kind_cd: str,
        detail_class_cd: str,
        gubun: KsocGubun,
        match_slot_key: str,
        pcnt_gbn: KsocPcntGbn = "I",
        rh_cd: str | None = None,
        nsl_round: str | None = None,
        group_cd: str | None = None,
        game_cd: str | None = None,
        search_vo: Mapping[str, str] | None = None,
        round_label_ko: str | None = None,
    ) -> ApiResponse:
        """Fetch and parse one ``INF306.do`` scorecard (``div.pcView`` only)."""
        route = get_ksoc_match_detail_route(
            to_cd=to_cd,
            kind_cd=kind_cd,
            detail_class_cd=detail_class_cd,
            gubun=gubun,
            pcnt_gbn=pcnt_gbn,
            rh_cd=rh_cd,
            nsl_round=nsl_round,
            group_cd=group_cd,
            game_cd=game_cd,
            search_vo=search_vo,
            user_agent=self._user_agent,
        )
        resp = await self._execute_with_session(
            lambda: self.post_form(
                url=route["url"],
                data=route["data"],
                headers=route["headers"],
            )
        )
        parsed, _count = parse_ksoc_match_detail_page(
            str(resp.data),
            to_cd=to_cd,
            kind_cd=kind_cd,
            detail_class_cd=detail_class_cd,
            gubun=gubun,
            match_slot_key=match_slot_key,
            round_label_ko=round_label_ko,
        )
        return ApiResponse(
            status_code=resp.status_code,
            content=serialize_korea_json_bytes(parsed),
            data=parsed,
        )

    async def fetch_roster(self, to_cd: str) -> ApiResponse:
        """Fetch and parse the full tournament roster via ``INF302.do`` in 1 request."""
        route = get_ksoc_roster_route(to_cd, user_agent=self._user_agent)
        resp = await self._execute_with_session(
            lambda: self.post_form(
                url=route["url"],
                data=route["data"],
                headers=route["headers"],
            )
        )
        parsed = parse_ksoc_roster_page(str(resp.data), to_cd=to_cd)
        return ApiResponse(
            status_code=resp.status_code,
            content=serialize_korea_json_bytes(parsed),
            data=parsed,
        )


class KttpClient(RetryingHttpClient):
    """Paced, stateless async client for KTTP (``https://www.kttp.kr/``).

    Defaults to concurrency 1, 2.0s request pacing (enforced on initial AND
    retry attempts), ``Connection: close`` on every request (avoiding idle
    keep-alive resets), and a 429/503 pause response hook.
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
            else resolved_settings.korea_kttp_max_concurrent_requests
        )
        interval = _validate_interval(
            min_request_interval_seconds
            if min_request_interval_seconds is not None
            else resolved_settings.korea_kttp_min_request_interval_seconds
        )
        user_agent = resolved_settings.user_agent or resolved_settings.korea_user_agent
        _build_kttp_headers(user_agent)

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
        self._http.event_hooks["request"].append(_guard_outgoing_kttp_request)
        self._http.event_hooks["response"].append(self._handle_rate_limit_response)

    @property
    def min_request_interval_seconds(self) -> float:
        """Minimum interval enforced between consecutive KTTP request starts."""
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
                "korea_kttp_rate_limit_pause",
                extra={
                    "status_code": response.status_code,
                    "pause_seconds": round(delay, 2),
                },
            )

    async def _jitter(self) -> None:
        """Enforce pacing on initial AND retry attempts."""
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
    def _parse_kttp_html(response: httpx.Response) -> ApiResponse:
        response.raise_for_status()
        decoded = _decode_utf8_html(response, source_name="KTTP")
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=decoded,
        )

    async def _get_kttp_html(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_kttp_html,
            )
        )

    # --- High-level KTTP endpoints ------------------------------------------

    async def fetch_competitions(self, competition_year: int) -> list[dict[str, Any]]:
        """Fetch competitions for ``competition_year`` via ``get_competition.php``."""
        year = validate_korea_year(competition_year, name="competition_year")
        route = get_kttp_competitions_route(year, user_agent=self._user_agent)
        resp = await self.get_json(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        return parse_kttp_competitions(resp.data, competition_year=year)

    async def fetch_competition_results(
        self,
        *,
        competition_year: int,
        competition_num: int,
        competition_type: KttpCompetitionType,
        competition_name_ko: str,
        max_pages: int = 40,
    ) -> ApiResponse:
        """Walk all ``cp_result`` pages for one competition, verifying completeness."""
        year = validate_korea_year(competition_year, name="competition_year")
        comp_num = validate_kttp_positive_id(competition_num, name="competition_num")
        comp_type = validate_kttp_competition_type(competition_type)
        comp_key = format_kttp_competition_key(comp_num, comp_type)
        if (
            isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
        ):
            raise ValueError(f"max_pages must be a positive integer, got {max_pages!r}")

        all_cards: list[dict[str, Any]] = []
        seen_slots: set[tuple[str, str]] = set()
        tournaments: dict[str, str] = {}
        expected_total: int | None = None
        last_status = 200

        for page in range(1, max_pages + 1):
            route = get_kttp_results_page_route(
                competition_year=year,
                competition_num=comp_num,
                competition_type=comp_type,
                page=page,
                user_agent=self._user_agent,
            )
            resp = await self._get_kttp_html(
                url=route["url"],
                params=route["params"],
                headers=route["headers"],
            )
            last_status = resp.status_code
            parsed = parse_kttp_results_page(
                str(resp.data),
                competition_year=year,
                competition_num=comp_num,
                competition_type=comp_type,
            )

            page_total: int = parsed["total_count"]
            if expected_total is None:
                expected_total = page_total
            elif page_total != expected_total:
                raise ApiPayloadError(
                    f"KTTP cp_result total_count drifted mid-pagination for "
                    f"{comp_key}: {expected_total} -> {page_total}",
                    status_code=last_status,
                )

            tournaments.update(parsed["tournaments"])
            page_cards: list[dict[str, Any]] = parsed["cards"]

            if expected_total == 0:
                if page_cards:
                    raise ApiPayloadError(
                        f"KTTP cp_result reported Total 0건 for {comp_key} "
                        f"but returned {len(page_cards)} cards",
                        status_code=last_status,
                    )
                break

            if not page_cards:
                raise ApiPayloadError(
                    f"KTTP cp_result page {page} for {comp_key} returned 0 cards "
                    f"with only {len(all_cards)}/{expected_total} collected",
                    status_code=last_status,
                )

            for card in page_cards:
                slot = (card["tournament_id"], card["match_slot"])
                if slot in seen_slots:
                    raise ApiPayloadError(
                        f"Duplicate/repeated KTTP card slot {slot!r} on page {page} "
                        f"for {comp_key}",
                        status_code=last_status,
                    )
                seen_slots.add(slot)
                all_cards.append(card)

            if len(all_cards) == expected_total:
                break
            if len(all_cards) > expected_total:
                raise ApiPayloadError(
                    f"KTTP cp_result collected {len(all_cards)} cards exceeding "
                    f"Total {expected_total}건 for {comp_key}",
                    status_code=last_status,
                )
            if page >= max_pages:
                raise ApiPayloadError(
                    f"KTTP cp_result hit max_pages={max_pages} for {comp_key} "
                    f"with only {len(all_cards)}/{expected_total} cards",
                    status_code=last_status,
                )

        if expected_total is None or len(all_cards) != expected_total:
            raise ApiPayloadError(
                f"KTTP cp_result card count mismatch for {comp_key}: "
                f"parsed {len(all_cards)} != Total {expected_total}건",
                status_code=last_status,
            )

        payload: dict[str, Any] = {
            "competition_key": comp_key,
            "competition_num": comp_num,
            "competition_type": comp_type,
            "competition_year": year,
            "competition_name_ko": competition_name_ko,
            "total_count": expected_total,
            "tournaments": dict(sorted(tournaments.items())),
            "cards": all_cards,
        }
        return ApiResponse(
            status_code=last_status,
            content=serialize_korea_json_bytes(payload),
            data=payload,
        )

    async def fetch_teams(self) -> list[dict[str, Any]]:
        """Fetch all Men's and Women's teams from ``bo_table=team``."""
        route = get_kttp_teams_route(user_agent=self._user_agent)
        resp = await self._get_kttp_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        return parse_kttp_teams_page(str(resp.data))

    async def fetch_team_roster(
        self,
        *,
        gender_type: KttpGenderType,
        team_id: int,
        gender: KoreaGender,
        team_name_ko: str,
        snapshot_year: int,
    ) -> ApiResponse:
        """Fetch and parse one KTTP team roster page (skipping coaches)."""
        gtype = validate_kttp_gender_type(gender_type)
        tid = validate_kttp_positive_id(team_id, name="team_id")
        validated_gender = validate_korea_gender(gender)
        year = validate_korea_year(snapshot_year, name="snapshot_year")
        route = get_kttp_team_roster_route(
            gender_type=gtype,
            team_id=tid,
            user_agent=self._user_agent,
        )
        resp = await self._get_kttp_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        parsed = parse_kttp_team_roster_page(
            str(resp.data),
            team_id=tid,
            gender=validated_gender,
            team_name_ko=team_name_ko,
            snapshot_year=year,
        )
        return ApiResponse(
            status_code=resp.status_code,
            content=serialize_korea_json_bytes(parsed),
            data=parsed,
        )

    async def fetch_player_detail(
        self,
        *,
        team_id: int,
        wr_id: int,
        gender: KoreaGender,
    ) -> ApiResponse:
        """Fetch and parse one KTTP athlete detail page (never logging exact DOB)."""
        tid = validate_kttp_positive_id(team_id, name="team_id")
        pid = validate_kttp_positive_id(wr_id, name="wr_id")
        validated_gender = validate_korea_gender(gender)
        route = get_kttp_player_detail_route(
            team_id=tid,
            wr_id=pid,
            user_agent=self._user_agent,
        )
        resp = await self._get_kttp_html(
            url=route["url"],
            params=route["params"],
            headers=route["headers"],
        )
        parsed, _count = parse_kttp_player_detail_page(
            str(resp.data),
            wr_id=pid,
            team_id=tid,
            gender=validated_gender,
        )
        return ApiResponse(
            status_code=resp.status_code,
            content=serialize_korea_json_bytes(parsed),
            data=parsed,
        )
