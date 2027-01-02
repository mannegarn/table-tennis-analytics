"""Bounded, retrying async HTTP client shared across ingestion sources.

The client owns three concerns that would otherwise leak into collectors:

* a semaphore, so concurrency stays bounded;
* a retry policy, so transient failures are retried but client errors are not;
* a typed result, so callers never guess what a response contained.
"""

import asyncio
import math
import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from http.cookiejar import Cookie, DefaultCookiePolicy
from types import TracebackType
from typing import Any, Self
from urllib.request import Request as UrllibRequest

import httpx
from tenacity import (
    AsyncRetrying,
    RetryCallState,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from tt_stats.core.config import Settings, get_settings
from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)


class ApiError(RuntimeError):
    """Base class for HTTP client failures."""


class ApiRequestError(ApiError):
    """A request failed after every retry attempt."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ApiPayloadError(ApiError):
    """The response arrived but could not be parsed as expected."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class ApiResponse:
    """A successful response, kept as bytes as well as parsed payload.

    The bytes matter because the raw payload is hashed before landing, so an
    empty or changed response is visible later.
    """

    status_code: int
    content: bytes
    data: Any


#: Status codes that signal a transient upstream condition. Everything else in
#: the 4xx/5xx range is a permanent outcome and must fail fast.
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

#: Status codes whose responses may carry a ``Retry-After`` hint.
_RETRY_AFTER_STATUS_CODES = frozenset({429, 503})

#: Upper bound applied to a server supplied ``Retry-After``. A broken or
#: hostile value must not be able to stall an ingestion run indefinitely.
_RETRY_AFTER_MAX_SECONDS = 300.0


def _is_retryable(error: BaseException) -> bool:
    """Return True only for transient failures worth another attempt."""
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in _RETRYABLE_STATUS_CODES
    return isinstance(error, httpx.RequestError)


def _retry_after_seconds(error: BaseException) -> float | None:
    """Return the ``Retry-After`` delay hinted by a rate-limited response.

    Only the numeric form (delta seconds) is honoured. The HTTP-date form is
    rare on these endpoints and not worth the parsing risk, so it is ignored
    and the normal backoff applies.
    """
    if not isinstance(error, httpx.HTTPStatusError):
        return None
    if error.response.status_code not in _RETRY_AFTER_STATUS_CODES:
        return None
    raw = error.response.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        seconds = float(raw.strip())
    except (AttributeError, ValueError):
        return None
    if not math.isfinite(seconds):
        return None
    return min(max(seconds, 0.0), _RETRY_AFTER_MAX_SECONDS)


class _RejectAllCookiesPolicy(DefaultCookiePolicy):
    """Cookie policy that refuses to store or send any cookies."""

    def set_ok(self, cookie: Cookie, request: UrllibRequest) -> bool:
        _ = (cookie, request)
        return False

    def return_ok(self, cookie: Cookie, request: UrllibRequest) -> bool:
        _ = (cookie, request)
        return False


class RetryingHttpClient:
    """Bounded, retrying async HTTP client for JSON and text endpoints."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_concurrent_requests: int | None = None,
        follow_redirects: bool = False,
        verify: bool = True,
        persist_cookies: bool = True,
    ) -> None:
        self._settings = settings or get_settings()
        limit = (
            max_concurrent_requests
            if max_concurrent_requests is not None
            else self._settings.wtt_max_concurrent_requests
        )
        if limit < 1:
            raise ValueError("max_concurrent_requests must be >= 1")
        self._max_concurrent_requests = limit
        self._persist_cookies = persist_cookies
        self._semaphore = asyncio.Semaphore(limit)
        self._http = httpx.AsyncClient(
            timeout=self._settings.request_timeout_seconds,
            verify=verify,
            transport=transport,
            follow_redirects=follow_redirects,
        )
        if not persist_cookies:
            self._http.cookies.jar.set_policy(_RejectAllCookiesPolicy())

    @property
    def max_concurrent_requests(self) -> int:
        """The configured request limit, exposed for logging and tests."""
        return self._max_concurrent_requests

    @property
    def persist_cookies(self) -> bool:
        """Whether response ``Set-Cookie`` headers are retained across requests."""
        return self._persist_cookies

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        await self._http.aclose()

    async def post_json(
        self,
        *,
        url: str,
        json_payload: Mapping[str, Any],
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        """POST a JSON body and return the parsed response."""
        # Let httpx set the content type for a json= body.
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
                parse=self._parse_json,
            )
        )

    async def get_json(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        """GET a JSON resource and return the parsed response.

        Shares the POST path's retry policy, semaphore and jitter, so a caller
        cannot accidentally introduce a second, looser concurrency policy.
        """
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_json,
            )
        )

    async def get_text(
        self,
        *,
        url: str,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> ApiResponse:
        """GET a text or HTML resource and return raw bytes plus decoded text."""
        return await self._send_with_retries(
            lambda: self._request_once(
                send=lambda: self._http.get(url, params=params, headers=headers),
                parse=self._parse_text,
            )
        )

    async def _send_with_retries(
        self,
        send: Callable[[], Awaitable[ApiResponse]],
        *,
        max_attempts: int | None = None,
    ) -> ApiResponse:
        """Run ``send`` under the retry policy and map failures to ``ApiError``.

        Retries transient errors with exponential backoff and jitter. Client
        errors such as 400 or 403 are raised immediately, because repeating
        them cannot change the outcome.
        """
        attempts = (
            self._settings.max_retry_attempts if max_attempts is None else max_attempts
        )
        if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 1:
            raise ValueError(
                f"max_attempts must be a positive integer, got {attempts!r}"
            )

        def _log_retry(retry_state: RetryCallState) -> None:
            outcome = retry_state.outcome
            error = outcome.exception() if outcome is not None else None
            wait_seconds = (
                round(retry_state.next_action.sleep, 1)
                if retry_state.next_action is not None
                else 0.0
            )
            status = (
                error.response.status_code
                if isinstance(error, httpx.HTTPStatusError)
                else None
            )
            url_str = ""
            if isinstance(error, (httpx.HTTPStatusError, httpx.RequestError)):
                try:
                    req = error.request
                    url_str = f"{req.method} {req.url}"
                except RuntimeError:
                    url_str = ""
            err_label = (
                (str(error).strip() or type(error).__name__)
                if error is not None
                else "unknown"
            )
            logger.warning(
                "http_retry",
                extra={
                    "attempt": retry_state.attempt_number,
                    "max_attempts": attempts,
                    "wait_seconds": wait_seconds,
                    "status_code": status,
                    "error": err_label,
                    "request": url_str,
                },
            )

        retrying = AsyncRetrying(
            stop=stop_after_attempt(attempts),
            wait=self._wait_strategy(),
            retry=retry_if_exception(_is_retryable),
            before_sleep=_log_retry,
            reraise=True,
        )

        try:
            async for attempt in retrying:
                with attempt:
                    return await send()
        except (httpx.HTTPStatusError, httpx.RequestError) as error:
            status = (
                error.response.status_code
                if isinstance(error, httpx.HTTPStatusError)
                else None
            )
            detail = str(error).strip() or type(error).__name__
            try:
                request: httpx.Request | None = error.request
            except RuntimeError:
                request = None
            if request is not None:
                detail = f"{detail} ({request.method} {request.url})"
            raise ApiRequestError(
                f"HTTP request failed: {detail}", status_code=status
            ) from error

        raise ApiRequestError("HTTP request retry loop exited without a result")

    def _wait_strategy(self) -> Callable[[RetryCallState], float]:
        """Build the per-attempt wait: exponential backoff, jitter, hints.

        A ``Retry-After`` header always wins over the computed backoff, because
        the server is stating exactly how long the client must stay away.
        """
        exponential = wait_exponential_jitter(
            multiplier=self._settings.retry_wait_min_seconds,
            max=self._settings.retry_wait_max_seconds,
            jitter=self._settings.request_jitter_seconds,
        )

        def _wait(retry_state: RetryCallState) -> float:
            outcome = retry_state.outcome
            error = outcome.exception() if outcome is not None else None
            if error is not None:
                hinted = _retry_after_seconds(error)
                if hinted is not None:
                    return hinted
            delay = exponential(retry_state)
            # ``tenacity`` may hand back a non-finite value for extreme settings;
            # a NaN/inf sleep would raise instead of backing off.
            if not math.isfinite(delay):
                return self._settings.retry_wait_min_seconds
            return max(delay, 0.0)

        return _wait

    async def _request_once(
        self,
        *,
        send: Callable[[], Awaitable[httpx.Response]],
        parse: Callable[[httpx.Response], ApiResponse],
    ) -> ApiResponse:
        async with self._semaphore:
            await self._jitter()
            response = await send()
            return parse(response)

    async def _jitter(self) -> None:
        """Sleep a random fraction of a second, so bursts do not align."""
        if self._settings.request_jitter_seconds > 0:
            await asyncio.sleep(
                # Request spacing, not a secret: a PRNG is the right tool.
                random.uniform(0, self._settings.request_jitter_seconds)  # noqa: S311
            )

    @staticmethod
    def _parse_json(response: httpx.Response) -> ApiResponse:
        """Raise on a non-success status, then parse the body as JSON."""
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as error:
            raise ApiPayloadError(
                f"Response was not valid JSON: {error}",
                status_code=response.status_code,
            ) from error

        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=data,
        )

    @staticmethod
    def _parse_text(response: httpx.Response) -> ApiResponse:
        """Raise on a non-success status, then return raw bytes and decoded text."""
        response.raise_for_status()
        return ApiResponse(
            status_code=response.status_code,
            content=response.content,
            data=response.text,
        )
