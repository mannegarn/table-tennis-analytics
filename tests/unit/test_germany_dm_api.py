"""Unit tests for Germany DM MKTT routes, strict allowlist, and HTTP client."""

from __future__ import annotations

import codecs
import time
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.germany_dm_api import (
    GermanyDmClient,
    _guard_outgoing_germany_dm_request,
    category_gender,
    decode_germany_dm_text,
)
from tt_stats.core.clients.germany_dm_routes import (
    DEFAULT_GERMANY_DM_USER_AGENT,
    get_germany_dm_draw_route,
    get_germany_dm_index_route,
    get_germany_dm_schedule_route,
    get_germany_dm_starters_route,
    get_germany_dm_subdir_route,
    get_germany_dm_turnierinfo_route,
    get_germany_dm_type_page_route,
    validate_germany_dm_category,
    validate_germany_dm_draw_file,
    validate_germany_dm_mktt_id,
    validate_germany_dm_stage,
    validate_germany_dm_subdir,
    validate_germany_dm_user_agent,
    validate_germany_dm_year,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.config import Settings


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


# --- Route validators & builders --------------------------------------------


def test_route_validators_accept_valid_and_reject_invalid_inputs() -> None:
    assert validate_germany_dm_year(2026) == 2026
    assert validate_germany_dm_year("2021") == 2021
    for bad_year in (True, False, 1999, 2101, "2026 ", "²026", "abc"):
        with pytest.raises(ValueError, match="event_year"):
            validate_germany_dm_year(bad_year)

    assert validate_germany_dm_category("MS") == "MS"
    assert validate_germany_dm_category("WS") == "WS"
    assert category_gender("MS") == "M"
    assert category_gender("WS") == "F"
    with pytest.raises(ValueError, match="category"):
        validate_germany_dm_category("MD")

    assert validate_germany_dm_stage("group") == "group"
    assert validate_germany_dm_stage("ko") == "ko"
    with pytest.raises(ValueError, match="stage"):
        validate_germany_dm_stage("final")

    assert validate_germany_dm_mktt_id("9bcfb68a") == "9bcfb68a"
    for bad_id in ("", "abc", "../etc", "9bcf b68a"):
        with pytest.raises(ValueError, match="mktt_id"):
            validate_germany_dm_mktt_id(bad_id)

    assert (
        validate_germany_dm_subdir(
            "./89._nationale_deutsche_meisterschaften_damen-herren_2021-08-28/index.html"
        )
        == "89._nationale_deutsche_meisterschaften_damen-herren_2021-08-28"
    )
    for bad_sub in ("", "..", "a/b", "../secret", ".hidden", "foo?bar=1"):
        with pytest.raises(ValueError, match="subdir"):
            validate_germany_dm_subdir(bad_sub)

    assert validate_germany_dm_draw_file("./group_9.html") == "group_9.html"
    assert validate_germany_dm_draw_file("ko_type_1_0_0.html") == "ko_type_1_0_0.html"
    assert validate_germany_dm_draw_file("ko_type_2_0_0.html") == "ko_type_2_0_0.html"
    for bad_draw in (
        "ko_type_3_0_0.html",
        "ko_type_5_0_0.html",
        "../group_1.html",
        "index.html",
    ):
        with pytest.raises(ValueError, match="draw_file"):
            validate_germany_dm_draw_file(bad_draw)

    assert validate_germany_dm_user_agent(DEFAULT_GERMANY_DM_USER_AGENT)
    for bad_ua in ("", " bad ", "bad\nline", "ümlaut"):
        with pytest.raises(ValueError, match="user_agent"):
            validate_germany_dm_user_agent(bad_ua)


def test_route_builders_target_allowlisted_tischtennis_mktt_paths() -> None:
    idx = get_germany_dm_index_route()
    assert idx["url"] == "https://www.tischtennis.de/fileadmin/mktt/index.php"
    assert idx["headers"]["user-agent"] == DEFAULT_GERMANY_DM_USER_AGENT

    sub = get_germany_dm_subdir_route("9bcfb68a")
    assert sub["url"] == "https://www.tischtennis.de/fileadmin/mktt/getSubdir.php"
    assert sub["params"] == {"id": "9bcfb68a"}

    subdir = "94_dm_2026-06-05"
    assert (
        get_germany_dm_turnierinfo_route(subdir)["url"]
        == "https://www.tischtennis.de/fileadmin/mktt/94_dm_2026-06-05/turnierinfo.xml"
    )
    assert (
        get_germany_dm_type_page_route(subdir, "MS")["url"]
        == "https://www.tischtennis.de/fileadmin/mktt/94_dm_2026-06-05/type_1.html"
    )
    assert (
        get_germany_dm_type_page_route(subdir, "WS")["url"]
        == "https://www.tischtennis.de/fileadmin/mktt/94_dm_2026-06-05/type_2.html"
    )
    assert (
        get_germany_dm_starters_route(subdir)["url"]
        == "https://www.tischtennis.de/fileadmin/mktt/94_dm_2026-06-05/starters.html"
    )
    assert (
        get_germany_dm_schedule_route(subdir)["url"]
        == "https://www.tischtennis.de/fileadmin/mktt/94_dm_2026-06-05/zeitplan.html"
    )
    assert (
        get_germany_dm_draw_route(subdir, "group_9.html")["url"]
        == "https://www.tischtennis.de/fileadmin/mktt/94_dm_2026-06-05/group_9.html"
    )


# --- Outgoing host/port/path guard ------------------------------------------


async def test_outgoing_guard_blocks_mktt_online_and_non_mktt_urls() -> None:
    allowed = httpx.Request(
        "GET",
        "https://www.tischtennis.de/fileadmin/mktt/index.php",
    )
    await _guard_outgoing_germany_dm_request(allowed)

    blocked_urls = [
        "https://www.mktt-online.de/index.php",
        "https://mktt-online.de/fileadmin/mktt/index.php",
        "http://www.tischtennis.de/fileadmin/mktt/index.php",
        "https://www.tischtennis.de:8443/fileadmin/mktt/index.php",
        "https://www.tischtennis.de/mkttonline.html?mkttid=9bcfb68a",
        "https://www.tischtennis.de/fileadmin/mktt/../secret.html",
        "https://www.tischtennis.de/fileadmin/mktt/%2e%2e/secret.html",
        "https://example.com/fileadmin/mktt/index.php",
    ]
    for bad_url in blocked_urls:
        with pytest.raises(ApiRequestError, match="Blocked"):
            await _guard_outgoing_germany_dm_request(httpx.Request("GET", bad_url))


# --- Strict text/HTML/XML decoding ------------------------------------------


def test_decode_germany_dm_text_handles_utf8_bom_cp1252_and_rejects_bad_types() -> None:
    assert (
        decode_germany_dm_text(
            "<html>Nürnberg</html>".encode(),
            content_type="text/html; charset=UTF-8",
        )
        == "<html>Nürnberg</html>"
    )
    assert (
        decode_germany_dm_text(
            codecs.BOM_UTF8 + "<html>Saarbrücken</html>".encode(),
            content_type="text/html",
        )
        == "<html>Saarbrücken</html>"
    )
    assert (
        decode_germany_dm_text(
            "<html>Nürnberg</html>".encode("cp1252"),
            content_type="text/html",
        )
        == "<html>Nürnberg</html>"
    )
    assert (
        decode_germany_dm_text(
            b'<?xml version="1.0" encoding="utf-8"?><item><ort>Erfurt</ort></item>',
            content_type="application/xml; charset=utf-8",
        )
        == '<?xml version="1.0" encoding="utf-8"?><item><ort>Erfurt</ort></item>'
    )

    with pytest.raises(ApiPayloadError, match="Empty"):
        decode_germany_dm_text(b"   ", content_type="text/html")

    with pytest.raises(ApiPayloadError, match="Content-Type"):
        decode_germany_dm_text(b'{"error": 1}', content_type="application/json")


# --- Client pacing, headers, and methods ------------------------------------


async def test_client_enforces_pacing_and_no_redirects_or_cookies() -> None:
    timestamps: list[float] = []
    seen_uas: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timestamps.append(time.monotonic())
        seen_uas.append(request.headers.get("user-agent", ""))
        return httpx.Response(
            200,
            content=b"./94_dm_2026-06-05/index.html",
            headers={
                "content-type": "text/html; charset=UTF-8",
                "set-cookie": "session=abc123",
            },
        )

    async with GermanyDmClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=1,
        min_request_interval_seconds=0.05,
    ) as client:
        assert client.max_concurrent_requests == 1
        assert client.min_request_interval_seconds == 0.05
        assert client.persist_cookies is False

        r1 = await client.fetch_subdir("9bcfb68a")
        r2 = await client.fetch_subdir("471514ed")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert len(timestamps) == 2
        assert timestamps[1] - timestamps[0] >= 0.04
        assert seen_uas == [DEFAULT_GERMANY_DM_USER_AGENT] * 2
        assert len(client._http.cookies) == 0


async def test_client_validates_init_params_and_fetches_all_routes() -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        GermanyDmClient(settings=_settings(), max_concurrent_requests=0)
    with pytest.raises(ValueError, match="min_request_interval_seconds"):
        GermanyDmClient(settings=_settings(), min_request_interval_seconds=-1.0)

    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path.endswith(".xml"):
            return httpx.Response(
                200,
                content=b"<item><ort>Erfurt</ort></item>",
                headers={"content-type": "application/xml"},
            )
        return httpx.Response(
            200,
            content=b"<html><body>ok</body></html>",
            headers={"content-type": "text/html; charset=utf-8"},
        )

    async with GermanyDmClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        min_request_interval_seconds=0.0,
    ) as client:
        await client.fetch_archive_index()
        await client.fetch_subdir("9bcfb68a")
        await client.fetch_turnierinfo("94_dm_2026")
        await client.fetch_type_page("94_dm_2026", "MS")
        await client.fetch_starters("94_dm_2026")
        await client.fetch_schedule("94_dm_2026")
        await client.fetch_draw("94_dm_2026", "ko_type_1_0_0.html")

    assert seen_paths == [
        "/fileadmin/mktt/index.php",
        "/fileadmin/mktt/getSubdir.php",
        "/fileadmin/mktt/94_dm_2026/turnierinfo.xml",
        "/fileadmin/mktt/94_dm_2026/type_1.html",
        "/fileadmin/mktt/94_dm_2026/starters.html",
        "/fileadmin/mktt/94_dm_2026/zeitplan.html",
        "/fileadmin/mktt/94_dm_2026/ko_type_1_0_0.html",
    ]
