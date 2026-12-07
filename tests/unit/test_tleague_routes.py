"""Unit tests for Japan T.League (``tleague.jp``) route builders."""

from __future__ import annotations

from typing import Any

import pytest

from tt_stats.core.clients.tleague_routes import (
    DEFAULT_TLEAGUE_USER_AGENT,
    TLEAGUE_BASE_URL,
    TLEAGUE_MATCH_DETAIL_URL,
    TLEAGUE_PLAYER_DETAIL_URL,
    TLEAGUE_PLAYERS_URL,
    TLEAGUE_SCHEDULE_URL,
    get_tleague_match_route,
    get_tleague_player_route,
    get_tleague_players_route,
    get_tleague_schedule_route,
)


def test_schedule_route_default_and_season_param() -> None:
    assert TLEAGUE_BASE_URL == "https://tleague.jp"

    default_route = get_tleague_schedule_route(user_agent="test-agent")
    assert default_route["method"] == "GET"
    assert default_route["url"] == TLEAGUE_SCHEDULE_URL
    assert "params" not in default_route
    assert "text/html" in default_route["headers"]["accept"]
    assert default_route["headers"]["referer"] == f"{TLEAGUE_BASE_URL}/"
    assert default_route["headers"]["user-agent"] == "test-agent"

    season_route = get_tleague_schedule_route(2025)
    assert season_route["method"] == "GET"
    assert season_route["url"] == TLEAGUE_SCHEDULE_URL
    assert season_route["params"] == {"season": "2025"}
    assert season_route["headers"]["user-agent"] == DEFAULT_TLEAGUE_USER_AGENT

    first_season = get_tleague_schedule_route(2018)
    assert first_season["params"] == {"season": "2018"}

    max_season = get_tleague_schedule_route(2100)
    assert max_season["params"] == {"season": "2100"}


@pytest.mark.parametrize(
    ("raw_id", "expected"),
    [(1280, "1280"), ("1280", "1280"), ("01280", "1280")],
)
def test_match_route_accepts_int_and_numeric_string(
    raw_id: int | str, expected: str
) -> None:
    route = get_tleague_match_route(raw_id, user_agent="test-agent")
    assert route["method"] == "GET"
    assert route["url"] == TLEAGUE_MATCH_DETAIL_URL
    assert route["params"] == {"id": expected}
    assert route["headers"]["user-agent"] == "test-agent"


def test_players_and_player_detail_routes() -> None:
    index_route = get_tleague_players_route(user_agent="test-agent")
    assert index_route["method"] == "GET"
    assert index_route["url"] == TLEAGUE_PLAYERS_URL
    assert "params" not in index_route
    assert index_route["headers"]["user-agent"] == "test-agent"

    detail_int = get_tleague_player_route(10002, 2026)
    assert detail_int["method"] == "GET"
    assert detail_int["url"] == TLEAGUE_PLAYER_DETAIL_URL
    assert detail_int["params"] == {"player": "10002", "year": "2026"}
    assert detail_int["headers"]["user-agent"] == DEFAULT_TLEAGUE_USER_AGENT

    detail_str = get_tleague_player_route("30078", 2021, user_agent="test-agent")
    assert detail_str["params"] == {"player": "30078", "year": "2021"}
    assert detail_str["headers"]["user-agent"] == "test-agent"


@pytest.mark.parametrize(
    "bad_year",
    [None, True, False, 2017, 2101, 0, -2025, 2026.5, "2026"],
)
def test_routes_reject_invalid_season_year(bad_year: Any) -> None:
    if bad_year is not None:
        with pytest.raises(ValueError, match="Invalid season_year"):
            get_tleague_schedule_route(bad_year)

    with pytest.raises(ValueError, match="Invalid season_year"):
        get_tleague_player_route(10002, bad_year)


@pytest.mark.parametrize(
    "bad_id",
    [
        None,
        True,
        False,
        0,
        -1,
        12.5,
        "",
        "   ",
        " 1280",
        "1280 ",
        "0",
        "000",
        "+1280",
        "-1280",
        "1280&x=1",
        "abc",
        "\uff11\uff12\uff18\uff10",
    ],
)
def test_routes_reject_invalid_ids(bad_id: Any) -> None:
    with pytest.raises(ValueError, match="Invalid tie_id query parameter"):
        get_tleague_match_route(bad_id)

    with pytest.raises(ValueError, match="Invalid player_id query parameter"):
        get_tleague_player_route(bad_id, 2026)
