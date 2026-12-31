"""Unit tests for the UK English Nationals async HTTP client, routes, and config."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.uk_api import (
    UkNationalsClient,
    _guard_outgoing_uk_nationals_request,
)
from tt_stats.core.clients.uk_routes import (
    DEFAULT_UK_NATIONALS_MAX_CONCURRENT_REQUESTS,
    DEFAULT_UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS,
    DEFAULT_UK_USER_AGENT,
    UK_NATIONALS_BASE_URL,
    UK_NATIONALS_DOCUMENT_CODE,
    UK_NATIONALS_ORIGIN,
    UK_NATIONALS_REFERER,
    get_uk_nationals_event_name_route,
    get_uk_nationals_match_card_route,
    get_uk_nationals_official_result_route,
    validate_uk_nationals_base_url,
    validate_uk_nationals_document_code,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_UK_NATIONALS_EVENT_NAME,
    ENDPOINT_UK_NATIONALS_MATCH_CARD,
    ENDPOINT_UK_NATIONALS_OFFICIAL_RESULTS,
)

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "uk_nationals"


def _load_fixture(name: str) -> Any:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "uk_nationals_min_request_interval_seconds": 0.0,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


# --- config & endpoint constants --------------------------------------------


def test_uk_nationals_settings_and_endpoint_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "UK_NATIONALS_BASE_URL",
        "UK_NATIONALS_ORIGIN",
        "UK_NATIONALS_REFERER",
        "UK_NATIONALS_MAX_CONCURRENT_REQUESTS",
        "UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS",
        "UK_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    settings = Settings(_env_file=None)
    assert settings.uk_nationals_base_url == UK_NATIONALS_BASE_URL
    assert settings.uk_nationals_origin == UK_NATIONALS_ORIGIN
    assert settings.uk_nationals_referer == UK_NATIONALS_REFERER
    assert (
        settings.uk_nationals_max_concurrent_requests
        == DEFAULT_UK_NATIONALS_MAX_CONCURRENT_REQUESTS
        == 5
    )
    assert settings.uk_nationals_min_request_interval_seconds == pytest.approx(
        DEFAULT_UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS
    )
    assert ENDPOINT_UK_NATIONALS_EVENT_NAME == "uk_nationals_event_name"
    assert ENDPOINT_UK_NATIONALS_OFFICIAL_RESULTS == "uk_nationals_official_results"
    assert ENDPOINT_UK_NATIONALS_MATCH_CARD == "uk_nationals_match_card"


def test_uk_nationals_settings_load_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("UK_NATIONALS_MAX_CONCURRENT_REQUESTS", "4")
    monkeypatch.setenv("UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS", "0.2")
    monkeypatch.setenv("UK_NATIONALS_ORIGIN", "https://custom.example.test")
    monkeypatch.setenv("UK_NATIONALS_REFERER", "https://custom.example.test/")

    settings = Settings(_env_file=None)
    assert settings.uk_nationals_max_concurrent_requests == 4
    assert settings.uk_nationals_min_request_interval_seconds == pytest.approx(0.2)
    assert settings.uk_nationals_origin == "https://custom.example.test"
    assert settings.uk_nationals_referer == "https://custom.example.test/"


# --- route validation & HTTPS host guard ------------------------------------


@pytest.mark.parametrize(
    "doc_code",
    [
        "TTE",
        "TTEMSINGLES-----------FNL-000100----------",
        "TTEMSINGLES----MS6-10-GP01000300----------",
        "TTEMSINGLES--------U21FNL-000100----------",
    ],
)
def test_validate_uk_nationals_document_code_accepts_valid_codes(
    doc_code: str,
) -> None:
    assert validate_uk_nationals_document_code(doc_code) == doc_code


@pytest.mark.parametrize(
    "bad_code",
    [
        "",
        " ",
        " TTE",
        "TTE ",
        "TTE/../../etc",
        "TTE?foo=1",
        "TTE#frag",
        "A" * 81,
        "non-ascii-\u00e9",
        None,
        123,
    ],
)
def test_validate_uk_nationals_document_code_rejects_bad_codes(bad_code: Any) -> None:
    with pytest.raises(ValueError, match="document_code"):
        validate_uk_nationals_document_code(bad_code)


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://wttapigateway-new.azure-api.net/licensed-results-api/api/cms",
        "https://evil.example.com/licensed-results-api/api/cms",
        "https://wttapigateway-new.azure-api.net:8443/licensed-results-api/api/cms",
        "https://wttapigateway-new.azure-api.net/other-path",
        "https://user:pass@wttapigateway-new.azure-api.net/licensed-results-api/api/cms",
        "https://wttapigateway-new.azure-api.net/licensed-results-api/api/cms?x=1",
        "https://wttapigateway-new.azure-api.net/licensed-results-api/api/cms#frag",
    ],
)
def test_validate_uk_nationals_base_url_enforces_https_host_guard(bad_url: str) -> None:
    with pytest.raises(ValueError, match="uk_nationals_base_url"):
        validate_uk_nationals_base_url(bad_url)


def test_uk_nationals_routes_build_canonical_urls_and_headers() -> None:
    ev = get_uk_nationals_event_name_route(6002)
    assert ev["method"] == "GET"
    assert ev["url"] == f"{UK_NATIONALS_BASE_URL}/GetEventName/6002"
    assert ev["headers"]["origin"] == UK_NATIONALS_ORIGIN
    assert ev["headers"]["referer"] == UK_NATIONALS_REFERER
    assert ev["headers"]["user-agent"] == DEFAULT_UK_USER_AGENT

    res = get_uk_nationals_official_result_route(6005)
    assert res["url"] == f"{UK_NATIONALS_BASE_URL}/GetOfficialResult"
    assert res["params"] == {
        "EventId": "6005",
        "DocumentCode": UK_NATIONALS_DOCUMENT_CODE,
    }

    doc = "TTEMSINGLES-----------FNL-000100----------"
    card = get_uk_nationals_match_card_route(6014, doc)
    assert card["url"] == f"{UK_NATIONALS_BASE_URL}/GetMatchCardDetails/6014/{doc}"


async def test_outgoing_request_guard_blocks_off_host_http_port_and_path() -> None:
    bad_urls = [
        "http://wttapigateway-new.azure-api.net/licensed-results-api/api/cms/GetEventName/6002",
        "https://example.com/licensed-results-api/api/cms/GetEventName/6002",
        "https://wttapigateway-new.azure-api.net:8443/licensed-results-api/api/cms/GetEventName/6002",
        "https://wttapigateway-new.azure-api.net/wrong-prefix/GetEventName/6002",
    ]
    for url in bad_urls:
        with pytest.raises(ApiRequestError, match="Blocked"):
            await _guard_outgoing_uk_nationals_request(httpx.Request("GET", url))

    # Standard HTTPS port 443 on the allowlisted host/prefix passes.
    await _guard_outgoing_uk_nationals_request(
        httpx.Request("GET", f"{UK_NATIONALS_BASE_URL}/GetEventName/6002")
    )


@pytest.mark.parametrize("bad_limit", [0, -1, True, False, 1.5, "5"])
def test_uk_nationals_client_rejects_bad_concurrency(bad_limit: Any) -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        UkNationalsClient(settings=_settings(), max_concurrent_requests=bad_limit)


@pytest.mark.parametrize(
    "bad_interval",
    [-0.1, True, False, float("nan"), float("inf"), "0.1"],
)
def test_uk_nationals_client_rejects_bad_interval(bad_interval: Any) -> None:
    with pytest.raises(ValueError, match="min_request_interval_seconds"):
        UkNationalsClient(
            settings=_settings(),
            min_request_interval_seconds=bad_interval,
        )


def test_uk_nationals_client_rejects_bad_base_url_and_headers() -> None:
    with pytest.raises(ValueError, match="uk_nationals_base_url"):
        UkNationalsClient(
            settings=_settings(uk_nationals_base_url="https://evil.example.com/api")
        )
    with pytest.raises(ValueError, match="origin"):
        UkNationalsClient(settings=_settings(uk_nationals_origin="bad\r\nheader"))
    with pytest.raises(ValueError, match="referer"):
        UkNationalsClient(settings=_settings(uk_nationals_referer=""))


# --- real fixture HTTP client behavior --------------------------------------


async def test_uk_nationals_client_fetches_real_fixtures_and_sends_headers() -> None:
    ev_fixture = _load_fixture("get_event_name_6002.json")
    res_fixture = _load_fixture("get_official_result_6005_sample.json")
    card_fixture = _load_fixture("match_card_6002_ms_final.json")
    doc = "TTEMSINGLES-----------FNL-000100----------"
    seen_headers: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(
            (
                request.headers["origin"],
                request.headers["referer"],
                request.headers["user-agent"],
            )
        )
        path = request.url.path
        if path.endswith("/GetEventName/6002"):
            return httpx.Response(200, json=ev_fixture)
        if path.endswith("/GetOfficialResult"):
            assert request.url.params["EventId"] == "6005"
            assert request.url.params["DocumentCode"] == "TTE"
            return httpx.Response(200, json=res_fixture)
        if path.endswith(f"/GetMatchCardDetails/6002/{doc}"):
            return httpx.Response(200, json=card_fixture)
        return httpx.Response(404)

    async with UkNationalsClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.persist_cookies is False
        ev_resp = await client.fetch_event_name(6002)
        res_resp = await client.fetch_official_results(6005)
        card_resp = await client.fetch_match_card_details(6002, doc)

    assert ev_resp.data == ev_fixture
    assert len(res_resp.data) == len(res_fixture)
    assert card_resp.data["competitiors"][0]["competitiorId"] == "2301"
    assert card_resp.data["resultsGameScores"] == "11-3,8-11,8-11,4-11,11-3,6-11,0-0"
    assert (
        seen_headers
        == [(UK_NATIONALS_ORIGIN, UK_NATIONALS_REFERER, DEFAULT_UK_USER_AGENT)] * 3
    )


async def test_uk_nationals_client_rejects_cookies_and_paces_requests() -> None:
    seen_cookies: list[str | None] = []
    timestamps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cookies.append(request.headers.get("cookie"))
        timestamps.append(asyncio.get_running_loop().time())
        return httpx.Response(
            200,
            headers={"set-cookie": "session=secret; Path=/"},
            json=[{"eventId": 6002, "eventName": "Nationals 2022"}],
        )

    async with UkNationalsClient(
        settings=_settings(uk_nationals_min_request_interval_seconds=0.04),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=3,
    ) as client:
        await asyncio.gather(
            client.fetch_event_name(6002),
            client.fetch_event_name(6002),
            client.fetch_event_name(6002),
        )

    assert seen_cookies == [None, None, None]
    timestamps.sort()
    assert timestamps[-1] - timestamps[0] >= 0.06


async def test_uk_nationals_client_retries_429_and_fails_fast_on_204_and_404() -> None:
    attempts = 0
    doc = "TTEMSINGLES-----------FNL-000100----------"
    card_fixture = _load_fixture("match_card_6014_ms_final.json")

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if request.url.path.endswith(f"/GetMatchCardDetails/6014/{doc}"):
            if attempts == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json=card_fixture)
        if request.url.path.endswith("/GetMatchCardDetails/6014/MISSING"):
            return httpx.Response(204, content=b"")
        return httpx.Response(404)

    async with UkNationalsClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        resp = await client.fetch_match_card_details(6014, doc)
        assert resp.data["eventId"] == "6014"
        assert attempts == 2

        with pytest.raises(ApiPayloadError) as exc_204:
            await client.fetch_match_card_details(6014, "MISSING")
        assert exc_204.value.status_code == 204
        assert attempts == 3

        with pytest.raises(ApiRequestError) as exc_404:
            await client.fetch_event_name(9999)
        assert exc_404.value.status_code == 404
        assert attempts == 4


@pytest.mark.parametrize(
    "bad_payload",
    [
        [],
        {
            "eventId": "9999",
            "documentCode": "TTEMSINGLES-----------FNL-000100----------",
        },
        {"eventId": "6002", "documentCode": "WRONG"},
        {
            "eventId": "6002",
            "documentCode": "TTEMSINGLES-----------FNL-000100----------",
            "competitiors": "not-a-list",
        },
        {
            "eventId": "6002",
            "documentCode": "TTEMSINGLES-----------FNL-000100----------",
            "competitiors": [123],
        },
    ],
)
async def test_fetch_match_card_details_rejects_malformed_payload(
    bad_payload: Any,
) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=bad_payload))
    async with UkNationalsClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError):
            await client.fetch_match_card_details(
                6002, "TTEMSINGLES-----------FNL-000100----------"
            )
