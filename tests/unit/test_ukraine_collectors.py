"""Unit tests for ``ukraine`` discovery, tournament, player, and land helpers."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.ukraine_api import UkraineClient
from tt_stats.core.collector import PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.ukraine.discover import (
    discover_tournament_slugs,
    parse_tournament_slug_arg,
    validate_slug_list,
)
from tt_stats.ukraine.land import (
    PlayerKey,
    count_player_overview_items,
    count_tournament_rubbers,
)
from tt_stats.ukraine.players import check_payload as check_player_payload
from tt_stats.ukraine.players import parse_player_id_arg
from tt_stats.ukraine.tournaments import check_payload as check_tournament_payload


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


def test_count_tournament_rubbers_skips_cloned_and_unplayed() -> None:
    payload = {
        "stages": [
            {
                "draws": [
                    {
                        "matches": [
                            # Individual played match
                            {"id": "m1", "pointsA": 3, "pointsX": 1, "isCloned": False},
                            # Cloned bracket duplicate -> skipped
                            {"id": "m2", "pointsA": 3, "pointsX": 1, "isCloned": True},
                            # Individual walkover -> counted
                            {"id": "m3", "pointsA": -1, "pointsX": 3},
                            # Unplayed 0-0 -> skipped
                            {"id": "m4", "pointsA": 0, "pointsX": 0},
                            # Team tie with 2 played rubbers + 1 unplayed rubber
                            {
                                "id": "t1",
                                "pointsA": 2,
                                "pointsX": 0,
                                "games": [
                                    {"pointsA": 3, "pointsX": 0},
                                    {"pointsA": 3, "pointsX": 2},
                                    {"pointsA": 0, "pointsX": 0},
                                ],
                            },
                            # Team tie walkover with empty games[]
                            {"id": "t2", "pointsA": -1, "pointsX": 3, "games": []},
                        ]
                    }
                ]
            }
        ]
    }
    # m1 (1) + m3 (1) + t1 games (2) + t2 tie wo (1) = 5
    assert count_tournament_rubbers(payload) == 5
    assert count_tournament_rubbers({"stages": []}) == 0
    assert count_tournament_rubbers("not-a-dict") == 0


def test_count_player_overview_items() -> None:
    assert count_player_overview_items({"name": "Tretiak Nazar"}) == 1
    assert count_player_overview_items({"name": "   "}) == 0
    assert count_player_overview_items({}) == 0
    assert count_player_overview_items(None) == 0


def test_tournament_check_payload_handles_scope_and_malformed_shapes() -> None:
    in_scope = {
        "id": "T-1",
        "slug": "men-championship-2026",
        "name": "Championship 2026",
        "start": "2026-03-09T22:00:00Z",
        "series": {
            "slug": "men-championship",
            "name": "Men Championship",
            "isAgeRestricted": False,
        },
        "competitors": [{"player": {"id": "P-1", "slug": "p-1"}}],
        "stages": [{"draws": [{"matches": [{"pointsA": 3, "pointsX": 2}]}]}],
    }
    checked = check_tournament_payload(
        "men-championship-2026", in_scope, start_year=2021
    )
    assert checked.received_count == 1
    assert checked.error is None
    assert checked.facts == {"series_slug": "men-championship", "competitors": 1}

    # Pre-2021 tournament returns excluded_reason cleanly (no error)
    old = {**in_scope, "start": "2020-10-10T21:00:00Z"}
    checked_old = check_tournament_payload(
        "men-championship-2026", old, start_year=2021
    )
    assert checked_old.received_count == 0
    assert checked_old.error is None
    assert checked_old.facts["excluded_reason"].startswith("before_start_year")

    # Wrong slug raises PayloadShapeError
    with pytest.raises(PayloadShapeError, match="does not match"):
        check_tournament_payload("other-slug", in_scope, start_year=2021)

    # Non-list stages returns a Checked error
    bad_stages = check_tournament_payload(
        "men-championship-2026",
        {**in_scope, "stages": "broken"},
        start_year=2021,
    )
    assert bad_stages.error is not None
    assert "stages must be a list" in bad_stages.error

    # Malformed draw or draw.matches returns a Checked error
    bad_draw = check_tournament_payload(
        "men-championship-2026",
        {**in_scope, "stages": [{"draws": ["not-a-dict"]}]},
        start_year=2021,
    )
    assert bad_draw.error is not None
    assert "draws[0] is not an object" in bad_draw.error

    bad_matches = check_tournament_payload(
        "men-championship-2026",
        {**in_scope, "stages": [{"draws": [{"matches": "bad"}]}]},
        start_year=2021,
    )
    assert bad_matches.error is not None
    assert "draws[0].matches is not a list" in bad_matches.error


def test_player_check_payload_validates_slug_and_ittf_flag() -> None:
    key = PlayerKey(player_id="P-1", player_slug="tretiak-nazar-2004")
    checked = check_player_payload(
        key,
        {
            "slug": "tretiak-nazar-2004",
            "name": "Tretiak Nazar",
            "ratings": [
                {
                    "type": "ittf",
                    "key": "https://ranking.ittf.com/#/players/profile/135966/stats",
                }
            ],
        },
    )
    assert checked.received_count == 1
    assert checked.error is None
    assert checked.facts == {"has_ittf_id": True}

    empty = check_player_payload(key, {"slug": "tretiak-nazar-2004", "name": ""})
    assert empty.received_count == 0
    assert empty.error is not None

    with pytest.raises(PayloadShapeError, match="does not match"):
        check_player_payload(key, {"slug": "wrong-slug", "name": "X"})


def test_discover_tournament_slugs_and_cli_validators() -> None:
    assert parse_tournament_slug_arg(" men-cup-2026 ") == "men-cup-2026"
    assert parse_player_id_arg(" P-1 ") == "P-1"
    assert validate_slug_list(["men-cup-2026", "men-cup-2026", "women-cup-2026"]) == [
        "men-cup-2026",
        "women-cup-2026",
    ]
    with pytest.raises(ValueError, match="cannot be empty"):
        validate_slug_list([])

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap/series.xml":
            return httpx.Response(
                200,
                text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<url><loc>https://www.ua-tabletennis.com/series/men-cup</loc></url>"
                "</urlset>",
            )
        if request.url.path == "/sitemap/tournaments.xml":
            return httpx.Response(
                200,
                text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<url><loc>https://www.ua-tabletennis.com/tournaments/men-cup-2026</loc></url>"
                "<url><loc>https://www.ua-tabletennis.com/tournaments/top-league-2026</loc></url>"
                "<url><loc>https://www.ua-tabletennis.com/tournaments/men-cup-2019</loc></url>"
                "</urlset>",
            )
        return httpx.Response(404)

    async def _run() -> list[str]:
        async with UkraineClient(
            settings=_make_settings(),
            transport=httpx.MockTransport(_handler),
        ) as client:
            return await discover_tournament_slugs(client, start_year=2021)

    assert asyncio.run(_run()) == ["men-cup-2026"]

    def _empty_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>',
        )

    async def _run_empty() -> list[str]:
        async with UkraineClient(
            settings=_make_settings(),
            transport=httpx.MockTransport(_empty_handler),
        ) as client:
            return await discover_tournament_slugs(client, start_year=2021)

    with pytest.raises(ApiPayloadError, match="No tournament slugs"):
        asyncio.run(_run_empty())
