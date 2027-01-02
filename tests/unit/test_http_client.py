"""Unit tests for the shared RetryingHttpClient and WTT compatibility aliases."""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import (
    ApiError,
    ApiPayloadError,
    ApiRequestError,
    ApiResponse,
    RetryingHttpClient,
)
from tt_stats.core.clients.wtt_api import (
    WttError,
    WttPayloadError,
    WttRequestError,
    WttResponse,
)
from tt_stats.core.config import Settings


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


async def test_get_text_preserves_raw_bytes_and_decoded_text() -> None:
    raw = "<html><body>Schüco Arena — TTBL</body></html>".encode()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(200, content=raw)

    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        response = await client.get_text(url="https://example.test/schedule")

    assert response.status_code == 200
    assert response.content == raw
    assert response.data == raw.decode("utf-8")
    assert (
        hashlib.sha256(response.content).hexdigest() == hashlib.sha256(raw).hexdigest()
    )


async def test_get_text_retries_transient_errors_and_fails_fast_on_404() -> None:
    attempts = 0

    def retry_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, text="ok")

    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(retry_handler),
    ) as client:
        response = await client.get_text(url="https://example.test/page")

    assert attempts == 3
    assert response.data == "ok"

    not_found_attempts = 0

    def not_found_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal not_found_attempts
        not_found_attempts += 1
        return httpx.Response(404, text="missing")

    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(not_found_handler),
    ) as client:
        with pytest.raises(ApiRequestError) as caught:
            await client.get_text(url="https://example.test/missing")

    assert not_found_attempts == 1
    assert caught.value.status_code == 404


async def test_get_json_and_post_json_handle_success_and_invalid_json() -> None:
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            seen_headers.update(dict(request.headers))
            return httpx.Response(200, json={"posted": True})
        if request.url.path == "/bad":
            return httpx.Response(200, content=b"{not json")
        return httpx.Response(200, json={"ok": 1})

    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        get_resp = await client.get_json(url="https://example.test/good")
        post_resp = await client.post_json(
            url="https://example.test/submit",
            json_payload={"year": 2026},
            headers={"Content-Type": "text/plain", "X-Test": "1"},
        )
        with pytest.raises(ApiPayloadError, match="not valid JSON") as bad_json:
            await client.get_json(url="https://example.test/bad")
        assert bad_json.value.status_code == 200

    assert get_resp.data == {"ok": 1}
    assert post_resp.data == {"posted": True}
    assert seen_headers["x-test"] == "1"
    assert seen_headers["content-type"] == "application/json"


async def test_max_concurrent_requests_override_caps_semaphore() -> None:
    in_flight = 0
    peak = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, text="ok")

    async with RetryingHttpClient(
        settings=_settings(wtt_max_concurrent_requests=50),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=2,
    ) as client:
        assert client.max_concurrent_requests == 2
        await asyncio.gather(
            *(client.get_text(url=f"https://example.test/{i}") for i in range(6))
        )

    assert peak == 2


def test_max_concurrent_requests_rejects_non_positive() -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests must be >= 1"):
        RetryingHttpClient(settings=_settings(), max_concurrent_requests=0)


async def test_follow_redirects_option() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(307, headers={"Location": "/dest"})
        return httpx.Response(200, text="arrived")

    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        follow_redirects=False,
    ) as client:
        with pytest.raises(ApiRequestError) as caught:
            await client.get_text(url="https://example.test/start")
        assert caught.value.status_code == 307

    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    ) as client:
        response = await client.get_text(url="https://example.test/start")
        assert response.status_code == 200
        assert response.data == "arrived"


def test_wtt_aliases_preserve_runtime_identity() -> None:
    assert WttError is ApiError
    assert WttRequestError is ApiRequestError
    assert WttPayloadError is ApiPayloadError
    assert WttResponse is ApiResponse


def test_settings_max_concurrent_requests_defaults_and_env_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _settings().wtt_max_concurrent_requests == 20
    assert _settings().ttbl_max_concurrent_requests == 20
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("WTT_MAX_CONCURRENT_REQUESTS", "25")
    monkeypatch.setenv("TTBL_MAX_CONCURRENT_REQUESTS", "3")
    loaded = Settings(_env_file=None)
    assert loaded.wtt_max_concurrent_requests == 25
    assert loaded.ttbl_max_concurrent_requests == 3


async def test_persist_cookies_false_ignores_set_cookie_and_redirects() -> None:
    seen_cookies: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cookies.append((request.url.path, request.headers.get("cookie")))
        if request.url.path == "/redirect":
            return httpx.Response(
                302,
                headers={
                    "Location": "/after",
                    "Set-Cookie": "SESS=from_redirect; Path=/",
                },
            )
        return httpx.Response(
            200,
            text="ok",
            headers={"Set-Cookie": "SESS=abc123; Path=/"},
        )

    # Default persist_cookies=True retains cookies across requests.
    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as default_client:
        assert default_client.persist_cookies is True
        await default_client.get_text(url="https://example.test/one")
        await default_client.get_text(url="https://example.test/two")

    assert seen_cookies == [("/one", None), ("/two", "SESS=abc123")]

    # persist_cookies=False rejects Set-Cookie on direct requests and redirects.
    seen_cookies.clear()
    async with RetryingHttpClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        persist_cookies=False,
    ) as stateless_client:
        assert stateless_client.persist_cookies is False
        await stateless_client.get_text(url="https://example.test/one")
        await stateless_client.get_text(url="https://example.test/redirect")
        await asyncio.gather(
            stateless_client.get_text(url="https://example.test/two"),
            stateless_client.get_text(url="https://example.test/three"),
        )

    assert seen_cookies == [
        ("/one", None),
        ("/redirect", None),
        ("/after", None),
        ("/two", None),
        ("/three", None),
    ]


async def test_request_error_with_empty_message_includes_type_and_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("", request=request)

    async with RetryingHttpClient(
        settings=_settings(max_retry_attempts=1),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError) as caught:
            await client.get_text(url="https://example.test/slow")

    message = str(caught.value)
    assert "ReadTimeout" in message
    assert "GET https://example.test/slow" in message
    assert caught.value.status_code is None

    async def send_without_request() -> ApiResponse:
        raise httpx.ReadTimeout("")

    async with RetryingHttpClient(
        settings=_settings(max_retry_attempts=1),
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ApiRequestError) as caught_no_req:
            await client._send_with_retries(send_without_request)

    assert str(caught_no_req.value) == "HTTP request failed: ReadTimeout"
    assert caught_no_req.value.status_code is None


async def test_retry_logs_warning_and_respects_max_attempts_override(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="busy", request=request)
        return httpx.Response(200, text="ok", request=request)

    with caplog.at_level("WARNING", logger="tt_stats.core.clients.http"):
        async with RetryingHttpClient(
            settings=_settings(max_retry_attempts=4),
            transport=httpx.MockTransport(handler),
        ) as client:
            resp = await client.get_text(url="https://example.test/retry")
            assert resp.data == "ok"
            assert calls == 2

            calls = 0
            with pytest.raises(ApiRequestError) as caught:
                await client._send_with_retries(
                    lambda: client._request_once(
                        send=lambda: client._http.get("https://example.test/retry"),
                        parse=client._parse_text,
                    ),
                    max_attempts=1,
                )
            assert caught.value.status_code == 503
            assert calls == 1

    retry_records = [r for r in caplog.records if r.getMessage() == "http_retry"]
    assert len(retry_records) == 1
    assert retry_records[0].__dict__["attempt"] == 1
    assert retry_records[0].__dict__["max_attempts"] == 4
    assert retry_records[0].__dict__["status_code"] == 503
    assert "https://example.test/retry" in retry_records[0].__dict__["request"]
