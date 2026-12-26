"""Unit tests for ``ukraine_routes`` and ``ukraine_api``."""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ukraine_api import (
    CORE_UKRAINE_SERIES,
    UkraineClient,
    classify_ukraine_tournament,
    extract_ukraine_ittf_id,
    is_candidate_tournament_slug,
    parse_sitemap_slugs,
    parse_ukraine_kyiv_date,
    serialize_ukraine_json_bytes,
)
from tt_stats.core.clients.ukraine_routes import (
    UKRAINE_PLAYER_API_BASE,
    UKRAINE_SERIES_SITEMAP_URL,
    UKRAINE_TOURNAMENT_API_BASE,
    UKRAINE_TOURNAMENTS_SITEMAP_URL,
    get_ukraine_player_overview_route,
    get_ukraine_series_sitemap_route,
    get_ukraine_tournament_route,
    get_ukraine_tournaments_sitemap_route,
    validate_ukraine_player_id,
    validate_ukraine_slug,
    validate_ukraine_start_year,
)
from tt_stats.core.config import Settings


def _make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "_env_file": None,
        "postgres_password": "test",
        "log_to_file": False,
        "max_retry_attempts": 1,
        "retry_base_delay_seconds": 0.01,
        "retry_max_delay_seconds": 0.02,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_ukraine_route_validators_and_builders() -> None:
    assert validate_ukraine_start_year(2021) == 2021
    assert validate_ukraine_slug("women-super-league-sezon-2026-2027") == (
        "women-super-league-sezon-2026-2027"
    )
    assert validate_ukraine_player_id("6AA1FA20-288A-443A-9AE3-3935AB9EE7EA") == (
        "6AA1FA20-288A-443A-9AE3-3935AB9EE7EA"
    )

    for bad_year in (True, False, 1999, 2101, "2021"):
        with pytest.raises(ValueError, match="start_year"):
            validate_ukraine_start_year(bad_year)  # type: ignore[arg-type]

    for bad_slug in ("", " bad", "../etc", "a/b", "a?x=1", "a" * 201):
        with pytest.raises(ValueError, match="slug"):
            validate_ukraine_slug(bad_slug)

    for bad_pid in ("", " pid", "a/b", "a" * 129):
        with pytest.raises(ValueError, match="player_id"):
            validate_ukraine_player_id(bad_pid)

    assert (
        get_ukraine_tournaments_sitemap_route()["url"]
        == UKRAINE_TOURNAMENTS_SITEMAP_URL
    )
    assert get_ukraine_series_sitemap_route()["url"] == UKRAINE_SERIES_SITEMAP_URL
    assert (
        get_ukraine_tournament_route("men-cup-2026")["url"]
        == f"{UKRAINE_TOURNAMENT_API_BASE}/men-cup-2026"
    )
    assert (
        get_ukraine_player_overview_route("tretiak-nazar-2004")["url"]
        == f"{UKRAINE_PLAYER_API_BASE}/tretiak-nazar-2004/overview"
    )

    with pytest.raises(ValueError, match="Invalid user_agent"):
        get_ukraine_tournament_route("men-cup-2026", user_agent="bad\nheader")


def test_parse_ukraine_kyiv_date_handles_dst_and_invalid() -> None:
    # Summer DST (UTC+3): 2025-10-23T21:00:00Z -> 2025-10-24 in Europe/Kyiv
    assert parse_ukraine_kyiv_date("2025-10-23T21:00:00Z") == date(2025, 10, 24)
    # Winter EET (UTC+2): 2026-03-09T22:00:00Z -> 2026-03-10 in Europe/Kyiv
    assert parse_ukraine_kyiv_date("2026-03-09T22:00:00Z") == date(2026, 3, 10)
    assert parse_ukraine_kyiv_date("2026-03-10") == date(2026, 3, 10)
    assert parse_ukraine_kyiv_date(None) is None
    assert parse_ukraine_kyiv_date("") is None
    assert parse_ukraine_kyiv_date("not-a-date") is None


def test_parse_sitemap_slugs_validates_host_and_rejects_xxe() -> None:
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://www.ua-tabletennis.com/tournaments/men-cup-2026</loc></url>"
        "<url><loc>https://www.ua-tabletennis.com/en/tournaments/women-super-league-sezon-2026-2027</loc></url>"
        "<url><loc>https://www.ua-tabletennis.com/tournaments/men-cup-2026/</loc></url>"
        "<url><loc>https://www.ua-tabletennis.com/other/ignored</loc></url>"
        "</urlset>"
    )
    assert parse_sitemap_slugs(xml, section="tournaments") == [
        "men-cup-2026",
        "women-super-league-sezon-2026-2027",
    ]

    with pytest.raises(ApiPayloadError, match="Unsafe DTD"):
        parse_sitemap_slugs(
            '<!DOCTYPE foo><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>',
            section="tournaments",
        )
    with pytest.raises(ApiPayloadError, match="Unexpected sitemap URL host"):
        parse_sitemap_slugs(
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            "<url><loc>https://evil.example/tournaments/men-cup-2026</loc></url>"
            "</urlset>",
            section="tournaments",
        )
    with pytest.raises(ApiPayloadError, match="Malformed XML"):
        parse_sitemap_slugs("<urlset><broken>", section="tournaments")
    with pytest.raises(ValueError, match="Unsupported sitemap section"):
        parse_sitemap_slugs(xml, section="players")


def test_is_candidate_tournament_slug_filters_cleanly() -> None:
    assert is_candidate_tournament_slug("women-super-league-sezon-2026-2027") is True
    assert is_candidate_tournament_slug("super-league-season-2024-2025") is True
    assert is_candidate_tournament_slug("men-championship-2026") is True
    assert is_candidate_tournament_slug("team-women-cup-2025") is True
    assert is_candidate_tournament_slug("supercup-2021") is True
    assert (
        is_candidate_tournament_slug("qualification-matches-super-league-2024") is True
    )

    # Excluded categories & pre-start years
    assert is_candidate_tournament_slug("top-league-2025-2026") is False
    assert is_candidate_tournament_slug("first-league-2025-2026") is False
    assert is_candidate_tournament_slug("regional-league-2025-2026") is False
    assert is_candidate_tournament_slug("men-championship-under-19-2025") is False
    assert is_candidate_tournament_slug("men-doubles-championship-2025") is False
    assert is_candidate_tournament_slug("setka-cup-2025") is False
    assert (
        is_candidate_tournament_slug("super-league-2019-2020", start_year=2021) is False
    )


def test_classify_ukraine_tournament_enforces_scope_and_dates() -> None:
    base = {
        "id": "T-1",
        "slug": "men-championship-2026",
        "name": "Championship 2026",
        "start": "2026-03-09T22:00:00Z",
        "series": {
            "slug": "men-championship",
            "name": "Men Championship",
            "isAgeRestricted": False,
        },
    }
    assert classify_ukraine_tournament(base, start_year=2021) == (True, "ok")

    # Pre-2021 Super League excluded cleanly
    pre_2021 = {
        **base,
        "slug": "super-league-2021",
        "start": "2020-10-10T21:00:00Z",
        "series": {
            "slug": "super-league",
            "name": "Super League",
            "isAgeRestricted": False,
        },
    }
    ok, reason = classify_ukraine_tournament(pre_2021, start_year=2021)
    assert ok is False
    assert reason.startswith("before_start_year:2020-10-11")

    # Age-restricted series rejected
    youth = {
        **base,
        "series": {
            "slug": "men-championship",
            "name": "Men Championship",
            "isAgeRestricted": True,
        },
    }
    assert classify_ukraine_tournament(youth)[0] is False

    # Out-of-scope Higher League rejected
    higher = {
        **base,
        "series": {
            "slug": "top-league",
            "name": "Top League",
            "isAgeRestricted": False,
        },
    }
    assert classify_ukraine_tournament(higher) == (
        False,
        "out_of_scope_series:top-league",
    )

    # Non-Super League qualifier rejected, SL qualifier accepted
    qual_bad = {
        **base,
        "slug": "qualification-matches-top-league-2024",
        "name": "Top League Qualification",
        "series": {
            "slug": "qualification-matches",
            "name": "Qualification Matches",
            "isAgeRestricted": False,
        },
    }
    assert classify_ukraine_tournament(qual_bad) == (
        False,
        "non_super_league_qualifier",
    )
    qual_ok = {
        **qual_bad,
        "slug": "qualification-matches-super-league-2024",
        "name": "Super League Qualification",
    }
    assert classify_ukraine_tournament(qual_ok) == (True, "ok")

    # Commercial betting circuits rejected
    betting = {**base, "name": "Setka Cup Open"}
    assert classify_ukraine_tournament(betting) == (
        False,
        "excluded_betting_circuit",
    )
    assert len(CORE_UKRAINE_SERIES) == 12


def test_extract_ukraine_ittf_id_prefers_senior_and_both_url_styles() -> None:
    # Senior ittf wins over ittf_youth across both URL styles
    payload = {
        "ratings": [
            {
                "type": "ittf_youth",
                "key": "https://worldtabletennis.com/playerDescription?playerId=202032",
            },
            {
                "type": "ittf",
                "key": "https://ranking.ittf.com/#/players/profile/135966/stats",
            },
        ]
    }
    assert extract_ukraine_ittf_id(payload) == "135966"

    # Falls back to ittf_youth when senior ittf is absent
    youth_only = {
        "ratings": [
            {
                "type": "ittf_youth",
                "key": "https://worldtabletennis.com/playerDescription?playerId=202032",
            }
        ]
    }
    assert extract_ukraine_ittf_id(youth_only) == "202032"

    # Rejects 7+ digit or non-ITTF entries
    bad = {
        "ratings": [
            {"type": "ligas", "key": "https://ligas.io/player/123456"},
            {
                "type": "ittf",
                "key": "https://ranking.ittf.com/#/players/profile/1234567/stats",
            },
        ]
    }
    assert extract_ukraine_ittf_id(bad) is None


def test_ukraine_client_fetch_and_envelope_validation() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap/tournaments.xml":
            return httpx.Response(
                200,
                text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<url><loc>https://www.ua-tabletennis.com/tournaments/men-cup-2026</loc></url>"
                "</urlset>",
            )
        if request.url.path == "/sitemap/series.xml":
            return httpx.Response(
                200,
                text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<url><loc>https://www.ua-tabletennis.com/series/men-cup</loc></url>"
                "</urlset>",
            )
        if request.url.path == "/en/api/tournaments/men-cup-2026":
            return httpx.Response(
                200,
                json={
                    "id": "T-1",
                    "slug": "men-cup-2026",
                    "stages": [],
                    "competitors": [],
                },
            )
        if request.url.path == "/en/api/players/tretiak-nazar-2004/overview":
            return httpx.Response(
                200,
                json={
                    "slug": "tretiak-nazar-2004",
                    "name": "Tretiak Nazar",
                    "ratings": [],
                },
            )
        if request.url.path == "/en/api/tournaments/mismatched":
            return httpx.Response(
                200,
                json={"id": "T-2", "slug": "wrong-slug", "stages": []},
            )
        return httpx.Response(404)

    async def _run() -> None:
        settings = _make_settings()
        async with UkraineClient(
            settings=settings,
            transport=httpx.MockTransport(_handler),
        ) as client:
            assert await client.fetch_tournaments_sitemap() == ["men-cup-2026"]
            assert await client.fetch_series_sitemap() == ["men-cup"]
            t_resp = await client.fetch_tournament("men-cup-2026")
            assert t_resp.data["id"] == "T-1"
            p_resp = await client.fetch_player_overview("tretiak-nazar-2004")
            assert p_resp.data["name"] == "Tretiak Nazar"
            with pytest.raises(ApiPayloadError, match="Mismatched slug"):
                await client.fetch_tournament("mismatched")

    asyncio.run(_run())
    assert serialize_ukraine_json_bytes({"b": 1, "a": 2}) == b'{"a":2,"b":1}'
