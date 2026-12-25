"""Unit tests for JTTA All-Japan Championships routes, decoder, and HTTP client."""

from __future__ import annotations

import asyncio
import codecs
from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.jtta_api import (
    JttaClient,
    category_gender,
    decode_jtta_html,
)
from tt_stats.core.clients.jtta_routes import (
    DEFAULT_JTTA_MATCH_ID_RANGE,
    DEFAULT_JTTA_USER_AGENT,
    JTTA_ARCHIVE_INDEX_URL,
    JTTA_SINGLES_CATEGORIES,
    get_jtta_archive_index_route,
    get_jtta_edition_index_route,
    get_jtta_matches_route,
    get_jtta_timetable_route,
    validate_jtta_category,
    validate_jtta_fiscal_year,
    validate_jtta_match_id_range,
    validate_jtta_timetable_file,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import (
    ENDPOINT_JTTA_MATCHES,
    ENDPOINT_JTTA_TIMETABLE,
)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "jtta_max_concurrent_requests": 2,
        "jtta_start_fiscal_year": 2020,
        "jtta_user_agent": DEFAULT_JTTA_USER_AGENT,
        "user_agent": None,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 3,
    }
    values.update(overrides)
    return Settings(**values)


# --- config & endpoint constants --------------------------------------------


def test_jtta_settings_and_endpoint_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "JTTA_MAX_CONCURRENT_REQUESTS",
        "JTTA_START_FISCAL_YEAR",
        "JTTA_USER_AGENT",
        "USER_AGENT",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    settings = Settings(_env_file=None)
    assert settings.jtta_max_concurrent_requests == 2
    assert settings.jtta_start_fiscal_year == 2020
    assert settings.jtta_user_agent == DEFAULT_JTTA_USER_AGENT
    assert ENDPOINT_JTTA_TIMETABLE == "jtta_timetable"
    assert ENDPOINT_JTTA_MATCHES == "jtta_matches"


def test_jtta_settings_load_from_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    monkeypatch.setenv("JTTA_MAX_CONCURRENT_REQUESTS", "3")
    monkeypatch.setenv("JTTA_START_FISCAL_YEAR", "2022")
    monkeypatch.setenv("JTTA_USER_AGENT", "custom-jtta-ua")

    settings = Settings(_env_file=None)
    assert settings.jtta_max_concurrent_requests == 3
    assert settings.jtta_start_fiscal_year == 2022
    assert settings.jtta_user_agent == "custom-jtta-ua"


# --- route builders & validators --------------------------------------------


def test_jtta_routes_build_canonical_urls_and_headers() -> None:
    idx = get_jtta_archive_index_route()
    assert idx["method"] == "GET"
    assert idx["url"] == JTTA_ARCHIVE_INDEX_URL
    assert idx["headers"]["user-agent"] == DEFAULT_JTTA_USER_AGENT
    assert idx["headers"]["referer"] == JTTA_ARCHIVE_INDEX_URL

    assert validate_jtta_fiscal_year(2000) == 2000
    assert validate_jtta_fiscal_year("2100") == 2100

    edition = get_jtta_edition_index_route(2025)
    assert edition["url"] == "https://www.japantabletennis.com/AJ/result2025/"

    edition_str = get_jtta_edition_index_route("2020")
    assert edition_str["url"] == "https://www.japantabletennis.com/AJ/result2020/"

    tt = get_jtta_timetable_route(2024, "timetable5.shtml")
    assert (
        tt["url"] == "https://www.japantabletennis.com/AJ/result2024/timetable5.shtml"
    )

    matches = get_jtta_matches_route(2025, "MS")
    assert matches["url"] == "https://www.japantabletennis.com/AJ/result2025/show.cgi"
    assert matches["params"] == {"kind": "MS", "ID": DEFAULT_JTTA_MATCH_ID_RANGE}

    matches_custom = get_jtta_matches_route(2025, "WS", id_range="2101-2901")
    assert matches_custom["params"] == {"kind": "WS", "ID": "2101-2901"}

    assert validate_jtta_match_id_range("2101") == "2101"
    assert validate_jtta_match_id_range("2101-2101") == "2101-2101"


@pytest.mark.parametrize(
    "bad_year",
    [
        1999,
        2101,
        0,
        -2025,
        True,
        False,
        2025.0,
        "",
        " 2025",
        "2025 ",
        "2025\n",
        "02025",
        "202a",
        "٢٠٢٥",
        None,
    ],
)
def test_jtta_routes_reject_invalid_fiscal_year(bad_year: Any) -> None:
    with pytest.raises(ValueError, match="fiscal_year"):
        validate_jtta_fiscal_year(bad_year)
    with pytest.raises(ValueError, match="fiscal_year"):
        get_jtta_edition_index_route(bad_year)


@pytest.mark.parametrize(
    "bad_cat",
    ["ms", "ws", "MD", "WD", "XD", "JM", "JW", "MS ", " MS", "", None, 1],
)
def test_jtta_routes_reject_invalid_category(bad_cat: Any) -> None:
    with pytest.raises(ValueError, match="Invalid JTTA category"):
        validate_jtta_category(bad_cat)
    with pytest.raises(ValueError, match="Invalid JTTA category"):
        get_jtta_matches_route(2025, bad_cat)
    with pytest.raises(ValueError, match="Invalid JTTA category"):
        category_gender(bad_cat)


def test_category_gender_maps_singles_categories() -> None:
    assert JTTA_SINGLES_CATEGORIES == ("MS", "WS")
    assert category_gender("MS") == "M"
    assert category_gender("WS") == "F"


@pytest.mark.parametrize(
    "bad_file",
    [
        "",
        "timetable.shtml",
        "../timetable1.shtml",
        "timetable1.shtml?x=1",
        "timetable1.html",
        "index.shtml",
        "timetable1.shtml\n",
        "timetable 1.shtml",
        123,
        None,
    ],
)
def test_jtta_routes_reject_invalid_timetable_file(bad_file: Any) -> None:
    with pytest.raises(ValueError, match="timetable_file"):
        validate_jtta_timetable_file(bad_file)
    with pytest.raises(ValueError, match="timetable_file"):
        get_jtta_timetable_route(2025, bad_file)


@pytest.mark.parametrize(
    "bad_range",
    [
        "",
        "0",
        "0-10",
        "01-10",
        "10-5",
        "1-0",
        "1-999999",
        "1-9999 ",
        " 1-9999",
        "1-9999\n",
        "\uff11-\uff19",
        "MS1101",
        "1-2-3",
        123,
        None,
    ],
)
def test_jtta_routes_reject_invalid_match_id_range(bad_range: Any) -> None:
    with pytest.raises(ValueError, match="id_range"):
        validate_jtta_match_id_range(bad_range)
    with pytest.raises(ValueError, match="id_range"):
        get_jtta_matches_route(2025, "MS", id_range=bad_range)


@pytest.mark.parametrize(
    "bad_ua",
    [
        "",
        "   ",
        " leading-space",
        "trailing-space ",
        "bad\r\nheader",
        "bad\nheader",
        "bad\x00header",
        "bad\x7fheader",
        "全日本卓球",
        123,
        None,
    ],
)
def test_jtta_routes_and_client_reject_bad_user_agent(bad_ua: Any) -> None:
    with pytest.raises(ValueError, match="Invalid user_agent"):
        get_jtta_archive_index_route(user_agent=bad_ua)

    if isinstance(bad_ua, str):
        with pytest.raises(ValueError, match="Invalid user_agent"):
            JttaClient(settings=_settings(user_agent=None, jtta_user_agent=bad_ua))
        if bad_ua:
            with pytest.raises(ValueError, match="Invalid user_agent"):
                JttaClient(settings=_settings(user_agent=bad_ua))


# --- EUC-JP decoder ---------------------------------------------------------


def test_decode_jtta_html_decodes_euc_jp_without_header_charset() -> None:
    sample = (
        "<html><head><meta http-equiv='Content-Type' "
        "content='text/html; charset=EUC-JP'></head>"
        "<body>張本 智和 vs 松島 輝空</body></html>"
    )
    raw = sample.encode("euc_jp")
    decoded = decode_jtta_html(raw, content_type="text/html", status_code=200)
    assert "張本 智和" in decoded
    assert "松島 輝空" in decoded


def test_decode_jtta_html_respects_meta_utf8_and_shift_jis_without_header() -> None:
    utf8_html = (
        "<html><head><meta charset='utf-8'></head>"
        "<body>早田 ひな vs 張本 美和</body></html>"
    )
    decoded_utf8 = decode_jtta_html(
        utf8_html.encode("utf-8"),
        content_type="text/html",
        status_code=200,
    )
    assert "早田 ひな" in decoded_utf8

    # cp932 surname kanji (髙, U+9AD9) fails strict shift_jis and needs cp932 fallback.
    sjis_html = (
        "<html><head><meta http-equiv='Content-Type' "
        "content='text/html; charset=x-sjis'></head>"
        "<body>髙橋 拓己</body></html>"
    )
    raw_cp932 = sjis_html.encode("cp932")
    with pytest.raises(UnicodeDecodeError):
        raw_cp932.decode("shift_jis")
    decoded_sjis = decode_jtta_html(
        raw_cp932, content_type="text/html", status_code=200
    )
    assert "髙橋 拓己" in decoded_sjis


def test_decode_jtta_html_header_charset_wins_over_meta_and_ignores_comments() -> None:
    # HTTP Content-Type header charset beats a conflicting <meta> charset.
    utf8_html = (
        "<html><head><meta charset='EUC-JP'></head><body>早田 ひな</body></html>"
    )
    decoded_hdr = decode_jtta_html(
        utf8_html.encode("utf-8"),
        content_type="text/html; charset=utf-8",
        status_code=200,
    )
    assert "早田 ひな" in decoded_hdr

    # Commented-out <meta> and unrelated meta attrs are ignored; real <meta> wins.
    euc_html = (
        "<html><head>"
        "<!-- <meta charset='utf-8'> -->"
        "<meta name='description' content='x-charset=utf-8'>"
        "<meta http-equiv='Content-Type' content='text/html; charset=x-euc-jp'>"
        "</head><body>張本 智和</body></html>"
    )
    decoded_comment = decode_jtta_html(
        euc_html.encode("euc_jp"),
        content_type="text/html; notcharset=utf-8",
        status_code=200,
    )
    assert "張本 智和" in decoded_comment


def test_decode_jtta_html_handles_utf8_bom_and_euc_jis_2004() -> None:
    # UTF-8 BOM decodes cleanly and strips leading \ufeff even without charset header.
    bom_bytes = codecs.BOM_UTF8 + "<html><body>張本 美和</body></html>".encode()
    decoded_bom = decode_jtta_html(bom_bytes, content_type="text/html", status_code=200)
    assert decoded_bom.startswith("<html>")
    assert "張本 美和" in decoded_bom

    # JIS X 0213 character (鷗, U+9DD7) valid in euc_jis_2004 but not plain euc_jp.
    sample = "<html><body>鷗</body></html>"
    raw = sample.encode("euc_jis_2004")
    with pytest.raises(UnicodeDecodeError):
        raw.decode("euc_jp")
    decoded = decode_jtta_html(raw, content_type="text/html", status_code=200)
    assert "鷗" in decoded


def test_decode_jtta_html_ignores_non_text_codec_in_header_or_meta() -> None:
    # Non-text codecs (e.g. base64, hex, zlib) must never leak LookupError.
    raw = "<html><body>松島 輝空</body></html>".encode("euc_jp")
    decoded = decode_jtta_html(
        raw,
        content_type="text/html; charset=base64",
        status_code=200,
    )
    assert "松島 輝空" in decoded

    meta_raw = (
        "<html><head><meta charset='hex'></head><body>松島 輝空</body></html>"
    ).encode("euc_jp")
    decoded_meta = decode_jtta_html(
        meta_raw,
        content_type="text/html",
        status_code=200,
    )
    assert "松島 輝空" in decoded_meta


@pytest.mark.parametrize(
    ("raw", "content_type"),
    [
        (b"", "text/html"),
        (b"   \r\n\t  ", "text/html"),
        ("\u3000\u3000".encode("euc_jp"), "text/html"),
        (b"\xff\xfe\xfd", "text/html"),
        (b"\x80\x81", "text/html; charset=utf-8"),
        (b'{"error": "maintenance"}', "application/json"),
        (b"%PDF-1.4", "application/pdf"),
        (b"PNGDATA", "image/png"),
        (b"<html>ok</html>", "application/octet-stream"),
    ],
)
def test_decode_jtta_html_rejects_empty_non_html_or_corrupt_bytes(
    raw: bytes,
    content_type: str,
) -> None:
    with pytest.raises(ApiPayloadError) as exc_info:
        decode_jtta_html(raw, content_type=content_type, status_code=200)
    assert exc_info.value.status_code == 200


# --- JttaClient -------------------------------------------------------------


async def test_client_fetches_all_four_endpoints_and_preserves_raw_euc_jp_bytes() -> (
    None
):
    seen: list[tuple[str, dict[str, str], str, str]] = []
    sample_html = "<html><body>全日本卓球選手権大会 松島 輝空</body></html>"
    sample_bytes = sample_html.encode("euc_jp")

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.url.path,
                dict(request.url.params),
                request.headers.get("user-agent", ""),
                request.headers.get("referer", ""),
            )
        )
        return httpx.Response(
            200,
            content=sample_bytes,
            # Real archive omits charset on several editions; client still
            # decodes EUC-JP.
            headers={"content-type": "text/html"},
        )

    async with JttaClient(
        settings=_settings(user_agent="override-jtta-ua"),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.max_concurrent_requests == 2
        assert client.persist_cookies is False

        responses = [
            await client.fetch_archive_index(),
            await client.fetch_edition_index(2025),
            await client.fetch_timetable(2025, "timetable5.shtml"),
            await client.fetch_matches(2025, "MS"),
        ]
        for resp in responses:
            assert resp.status_code == 200
            assert resp.content == sample_bytes
            assert "松島 輝空" in resp.data

    assert seen == [
        ("/AJ/", {}, "override-jtta-ua", JTTA_ARCHIVE_INDEX_URL),
        ("/AJ/result2025/", {}, "override-jtta-ua", JTTA_ARCHIVE_INDEX_URL),
        (
            "/AJ/result2025/timetable5.shtml",
            {},
            "override-jtta-ua",
            JTTA_ARCHIVE_INDEX_URL,
        ),
        (
            "/AJ/result2025/show.cgi",
            {"kind": "MS", "ID": DEFAULT_JTTA_MATCH_ID_RANGE},
            "override-jtta-ua",
            JTTA_ARCHIVE_INDEX_URL,
        ),
    ]


@pytest.mark.parametrize(
    ("overrides", "expected_ua"),
    [
        ({}, DEFAULT_JTTA_USER_AGENT),
        ({"user_agent": ""}, DEFAULT_JTTA_USER_AGENT),
        ({"jtta_user_agent": "custom-jtta-ua"}, "custom-jtta-ua"),
        (
            {"jtta_user_agent": "custom-jtta-ua", "user_agent": "global-ua"},
            "global-ua",
        ),
    ],
)
async def test_client_user_agent_precedence(
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, Any],
    expected_ua: str,
) -> None:
    for var in ("JTTA_USER_AGENT", "USER_AGENT"):
        monkeypatch.delenv(var, raising=False)

    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("user-agent", ""))
        return httpx.Response(200, content=b"<html>ok</html>")

    async with JttaClient(
        settings=_settings(**overrides),
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.fetch_archive_index()

    assert seen_ua == [expected_ua]


async def test_client_retries_transient_errors_and_fails_fast_on_permanent_errors() -> (
    None
):
    attempts = {
        "503": 0,
        "503_exhaust": 0,
        "429": 0,
        "net": 0,
        "404": 0,
        "302": 0,
        "bad": 0,
        "json": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("timetable503.shtml"):
            attempts["503"] += 1
            if attempts["503"] == 1:
                return httpx.Response(503, content=b"busy")
            return httpx.Response(200, content="<html>ok-503</html>".encode("euc_jp"))
        if path.endswith("timetable503all.shtml"):
            attempts["503_exhaust"] += 1
            return httpx.Response(503, content=b"still busy")
        if path.endswith("timetable429.shtml"):
            attempts["429"] += 1
            if attempts["429"] == 1:
                return httpx.Response(
                    429,
                    content=b"slow down",
                    headers={"Retry-After": "0"},
                )
            return httpx.Response(200, content="<html>ok-429</html>".encode("euc_jp"))
        if path.endswith("timetablenet.shtml"):
            attempts["net"] += 1
            if attempts["net"] == 1:
                raise httpx.ConnectError("transient disconnect", request=request)
            return httpx.Response(200, content=b"<html>ok-net</html>")
        if path.endswith("timetable302.shtml"):
            attempts["302"] += 1
            return httpx.Response(
                302,
                headers={"Location": "https://evil.example/"},
            )
        if path.endswith("timetablebad.shtml"):
            attempts["bad"] += 1
            return httpx.Response(200, content=b"\xff\xfe\xfd")
        if path.endswith("timetablejson.shtml"):
            attempts["json"] += 1
            return httpx.Response(
                200,
                content=b'{"status": "down"}',
                headers={"content-type": "application/json"},
            )
        attempts["404"] += 1
        return httpx.Response(404, content=b"not found")

    async with JttaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
        max_concurrent_requests=1,
    ) as client:
        assert client.max_concurrent_requests == 1

        ok_503 = await client.fetch_timetable(2025, "timetable503.shtml")
        assert "ok-503" in ok_503.data

        ok_429 = await client.fetch_timetable(2025, "timetable429.shtml")
        assert "ok-429" in ok_429.data

        ok_net = await client.fetch_timetable(2025, "timetablenet.shtml")
        assert "ok-net" in ok_net.data

        with pytest.raises(ApiRequestError) as exc_503:
            await client.fetch_timetable(2025, "timetable503all.shtml")
        assert exc_503.value.status_code == 503

        with pytest.raises(ApiRequestError) as exc_302:
            await client.fetch_timetable(2025, "timetable302.shtml")
        assert exc_302.value.status_code == 302

        with pytest.raises(ApiRequestError) as exc_404:
            await client.fetch_timetable(2025, "timetable404.shtml")
        assert exc_404.value.status_code == 404

        with pytest.raises(ApiPayloadError) as exc_bad:
            await client.fetch_timetable(2025, "timetablebad.shtml")
        assert exc_bad.value.status_code == 200

        with pytest.raises(ApiPayloadError) as exc_json:
            await client.fetch_timetable(2025, "timetablejson.shtml")
        assert exc_json.value.status_code == 200

    assert attempts == {
        "503": 2,
        "503_exhaust": 3,
        "429": 2,
        "net": 2,
        "404": 1,
        "302": 1,
        "bad": 1,
        "json": 1,
    }


async def test_client_enforces_concurrency_limit_and_rejects_cookies() -> None:
    in_flight = 0
    peak_in_flight = 0
    seen_cookies: list[str | None] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak_in_flight
        seen_cookies.append(request.headers.get("cookie"))
        in_flight += 1
        peak_in_flight = max(peak_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(
            200,
            content=b"<html>ok</html>",
            headers={"Set-Cookie": "SESSION=abc; Path=/"},
        )

    async with JttaClient(
        settings=_settings(jtta_max_concurrent_requests=2),
        transport=httpx.MockTransport(handler),
    ) as client:
        await asyncio.gather(
            *(client.fetch_timetable(2025, f"timetable{i}.shtml") for i in range(1, 7))
        )

    assert peak_in_flight <= 2
    assert len(seen_cookies) == 6
    assert all(cookie is None for cookie in seen_cookies)


@pytest.mark.parametrize("bad_limit", [0, -1, True, False, 1.5, "2"])
def test_client_rejects_invalid_max_concurrent_requests_types(
    bad_limit: Any,
) -> None:
    with pytest.raises(ValueError, match="max_concurrent_requests"):
        JttaClient(settings=_settings(), max_concurrent_requests=bad_limit)
    if isinstance(bad_limit, int) and not isinstance(bad_limit, bool):
        with pytest.raises(ValueError, match="max_concurrent_requests"):
            JttaClient(settings=_settings(jtta_max_concurrent_requests=bad_limit))
