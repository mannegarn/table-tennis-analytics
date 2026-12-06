"""TTBL contract smoke test (optional live call).

The live call is opt-in because it hits the real ``ttbl.de`` site:
    make test-integration TEST_API=1
or:
    TT_LIVE_API_TESTS=1 make test-integration
"""

from __future__ import annotations

import asyncio
import os

import pytest

from tt_stats.core.clients.http import ApiResponse
from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.ttbl.discover import parse_gamedays, parse_seasons

pytestmark = pytest.mark.integration


def _live_api_enabled() -> bool:
    raw = os.getenv("TT_LIVE_API_TESTS")
    if raw is not None:
        return raw == "1"
    return os.getenv("TEST_API") == "1"


@pytest.mark.parametrize("competition", ["bundesliga", "pokal"])
def test_live_ttbl_schedule_matches_the_contract(competition: str) -> None:
    if not _live_api_enabled():
        pytest.skip("set TEST_API=1 (or TT_LIVE_API_TESTS=1) to call the live TTBL API")

    async def fetch() -> ApiResponse:
        async with TtblClient() as client:
            return await client.fetch_schedule_page(competition=competition)

    response = asyncio.run(fetch())

    assert response.status_code == 200

    build_id = response.data.get("buildId")
    assert isinstance(build_id, str)
    assert build_id
    assert build_id == build_id.strip()
    assert not any(ch.isspace() for ch in build_id)
    assert "/" not in build_id
    assert "\\" not in build_id

    seasons, current_season = parse_seasons(response.data)
    assert len(seasons) > 0
    assert current_season in seasons

    gamedays = parse_gamedays(
        response.data,
        season=current_season,
        is_current_season=True,
        competition=competition,
    )
    assert len(gamedays) > 0
    assert gamedays[0].gameday_index >= 1
    assert gamedays[0].competition == competition
