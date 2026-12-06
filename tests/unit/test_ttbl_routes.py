"""Unit tests for the TTBL route builders. No network involved."""

import pytest

from tt_stats.core.clients.ttbl_routes import (
    TTBL_BASE_URL,
    TTBL_COMPETITIONS,
    TTBL_SCHEDULE_CURRENT_URL,
    get_ttbl_gameday_route,
    get_ttbl_match_route,
    get_ttbl_player_route,
    get_ttbl_schedule_route,
    get_ttbl_season_url,
    validate_ttbl_competition,
)


def test_schedule_urls_and_routes() -> None:
    assert TTBL_BASE_URL == "https://www.ttbl.de"
    assert (
        TTBL_SCHEDULE_CURRENT_URL
        == "https://www.ttbl.de/en/bundesliga/gameschedule/current/current/all"
    )
    assert (
        get_ttbl_season_url("2025-2026")
        == "https://www.ttbl.de/en/bundesliga/gameschedule/2025-2026/current/all"
    )

    current_route = get_ttbl_schedule_route(user_agent="test-agent")
    assert current_route["method"] == "GET"
    assert current_route["url"] == TTBL_SCHEDULE_CURRENT_URL
    assert "text/html" in current_route["headers"]["accept"]
    assert current_route["headers"]["user-agent"] == "test-agent"
    assert "params" not in current_route
    assert "json_payload" not in current_route

    season_route = get_ttbl_schedule_route("2024-2025", user_agent="test-agent")
    assert season_route["url"] == get_ttbl_season_url("2024-2025")

    assert TTBL_COMPETITIONS == ("bundesliga", "pokal")
    assert (
        get_ttbl_season_url("2025-2026", competition="pokal")
        == "https://www.ttbl.de/en/pokal/gameschedule/2025-2026/current/all"
    )
    pokal_current = get_ttbl_schedule_route(
        competition="pokal", user_agent="test-agent"
    )
    assert (
        pokal_current["url"]
        == "https://www.ttbl.de/en/pokal/gameschedule/current/current/all"
    )
    pokal_season = get_ttbl_schedule_route(
        "2025-2026", competition="pokal", user_agent="test-agent"
    )
    assert (
        pokal_season["url"]
        == "https://www.ttbl.de/en/pokal/gameschedule/2025-2026/current/all"
    )


@pytest.mark.parametrize(
    ("gameday", "team", "expected_suffix"),
    [
        (
            1,
            "all",
            "/_next/data/hc7kBATE-_DwLE4jGFy68/en/bundesliga/gameschedule/2025-2026/1/all.json",
        ),
        (
            23,
            "all",
            "/_next/data/hc7kBATE-_DwLE4jGFy68/en/bundesliga/gameschedule/2025-2026/23/all.json",
        ),
        (
            24,
            "dusseldorf",
            "/_next/data/hc7kBATE-_DwLE4jGFy68/en/bundesliga/gameschedule/2025-2026/24/dusseldorf.json",
        ),
    ],
)
def test_gameday_route_formats_normal_playoff_and_team_urls(
    gameday: int, team: str, expected_suffix: str
) -> None:
    route = get_ttbl_gameday_route(
        "hc7kBATE-_DwLE4jGFy68",
        "2025-2026",
        gameday,
        team=team,
        user_agent="test-agent",
    )

    assert route["method"] == "GET"
    assert route["url"] == f"{TTBL_BASE_URL}{expected_suffix}"
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["accept"] == "application/json, text/plain, */*"
    assert route["headers"]["referer"] == f"{TTBL_BASE_URL}/"
    assert route["headers"]["user-agent"] == "test-agent"


def test_match_route_targets_internal_match_endpoint() -> None:
    match_id = "7033fe63-3df1-48cb-b171-2bcb5879e1c1"
    route = get_ttbl_match_route(match_id, user_agent="test-agent")

    assert route["method"] == "GET"
    assert route["url"] == f"{TTBL_BASE_URL}/api/internal/match/{match_id}"
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["accept"] == "application/json, text/plain, */*"
    assert route["headers"]["referer"] == f"{TTBL_BASE_URL}/"
    assert route["headers"]["user-agent"] == "test-agent"


def test_player_route_targets_next_data_player_endpoint() -> None:
    player_id = "e56805d7-8a10-450b-89ea-838a86a98975"
    route = get_ttbl_player_route(
        "hc7kBATE-_DwLE4jGFy68", player_id, user_agent="test-agent"
    )

    assert route["method"] == "GET"
    assert route["url"] == (
        f"{TTBL_BASE_URL}/_next/data/hc7kBATE-_DwLE4jGFy68"
        f"/en/bundesliga/players/{player_id}.json"
    )
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["accept"] == "application/json, text/plain, */*"
    assert route["headers"]["referer"] == f"{TTBL_BASE_URL}/"
    assert route["headers"]["user-agent"] == "test-agent"


@pytest.mark.parametrize(
    "bad_segment",
    ["", "   ", " 2025-2026", "2025 2026", ".", "..", "a/b", "a\\b", "a?x=1", "a#b"],
)
def test_route_builders_reject_invalid_path_segments(bad_segment: str) -> None:
    with pytest.raises(ValueError, match="Invalid season path segment"):
        get_ttbl_season_url(bad_segment)

    with pytest.raises(ValueError, match="Invalid build_id path segment"):
        get_ttbl_gameday_route(bad_segment, "2025-2026", 1)

    with pytest.raises(ValueError, match="Invalid team path segment"):
        get_ttbl_gameday_route("build-1", "2025-2026", 1, team=bad_segment)

    with pytest.raises(ValueError, match="Invalid match_id path segment"):
        get_ttbl_match_route(bad_segment)

    with pytest.raises(ValueError, match="Invalid league_player_id path segment"):
        get_ttbl_player_route("build-1", bad_segment)


@pytest.mark.parametrize("bad_gameday", [0, -1, True, False])
def test_gameday_route_rejects_non_positive_or_bool_gameday(
    bad_gameday: int,
) -> None:
    with pytest.raises(ValueError, match="gameday must be a positive integer"):
        get_ttbl_gameday_route("build-1", "2025-2026", bad_gameday)


def test_gameday_route_supports_pokal_and_rejects_invalid_competition() -> None:
    pokal_route = get_ttbl_gameday_route(
        "hc7kBATE-_DwLE4jGFy68",
        "2025-2026",
        4,
        competition="pokal",
        user_agent="test-agent",
    )
    assert pokal_route["url"] == (
        f"{TTBL_BASE_URL}/_next/data/hc7kBATE-_DwLE4jGFy68"
        "/en/pokal/gameschedule/2025-2026/4/all.json"
    )

    for bad_comp in ("", "cup", "Bundesliga", "pokalspiele"):
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            validate_ttbl_competition(bad_comp)
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            get_ttbl_season_url("2025-2026", competition=bad_comp)
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            get_ttbl_schedule_route(competition=bad_comp)
        with pytest.raises(ValueError, match="Invalid TTBL competition"):
            get_ttbl_gameday_route("build-1", "2025-2026", 1, competition=bad_comp)
