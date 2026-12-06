"""Unit tests for DTTB click-TT and mytischtennis.de route builders."""

import pytest

from tt_stats.core.clients.ttbl_damen_routes import (
    CLICK_TT_ARCHIVE_URL,
    CLICK_TT_BASE_URL,
    CLICK_TT_HOME_URL,
    CLICK_TT_LEAGUE_PAGE_URL,
    DEFAULT_TTBL_DAMEN_USER_AGENT,
    MYTISCHTENNIS_BASE_URL,
    REMIX_MATCH_ROUTE_ID,
    REMIX_SCHEDULE_ROUTE_ID,
    get_click_tt_archive_route,
    get_click_tt_home_route,
    get_click_tt_league_page_route,
    get_ttbl_damen_match_route,
    get_ttbl_damen_schedule_route,
)


def test_click_tt_routes_and_params() -> None:
    assert CLICK_TT_BASE_URL == "https://dttb.click-tt.de"
    assert MYTISCHTENNIS_BASE_URL == "https://www.mytischtennis.de"

    home = get_click_tt_home_route(user_agent="test-agent")
    assert home["method"] == "GET"
    assert home["url"] == CLICK_TT_HOME_URL
    assert "text/html" in home["headers"]["accept"]
    assert home["headers"]["user-agent"] == "test-agent"
    assert "params" not in home

    archive = get_click_tt_archive_route(user_agent="test-agent")
    assert archive["method"] == "GET"
    assert archive["url"] == CLICK_TT_ARCHIVE_URL
    assert archive["params"] == {"federation": "DTTB"}
    assert archive["headers"]["user-agent"] == "test-agent"

    league = get_click_tt_league_page_route("DTTB 25/26", user_agent="test-agent")
    assert league["method"] == "GET"
    assert league["url"] == CLICK_TT_LEAGUE_PAGE_URL
    assert league["params"] == {"championship": "DTTB 25/26"}
    assert league["headers"]["user-agent"] == "test-agent"

    pokal = get_click_tt_league_page_route("DTTB Pokal 25/26")
    assert pokal["params"] == {"championship": "DTTB Pokal 25/26"}
    assert pokal["headers"]["user-agent"] == DEFAULT_TTBL_DAMEN_USER_AGENT


@pytest.mark.parametrize(
    ("competition_type", "group_slug", "group_id", "remix_data"),
    [
        ("ligen", "1-bundesliga-damen", "492634", True),
        ("ligen", "1-bundesliga-damen", "492634", False),
        ("pokalspiele", "dttb-pokal-damen-final-four", "501122", True),
        ("pokalspiele", "dttb-pokal-damen-qualifikationsturnier-gr-a", "501100", False),
    ],
)
def test_schedule_route_supports_ligen_pokal_and_remix_toggle(
    competition_type: str,
    group_slug: str,
    group_id: str,
    remix_data: bool,
) -> None:
    route = get_ttbl_damen_schedule_route(
        "2025-26",
        competition_type,
        group_slug,
        group_id,
        remix_data=remix_data,
        user_agent="test-agent",
    )

    assert route["method"] == "GET"
    assert route["url"] == (
        f"{MYTISCHTENNIS_BASE_URL}/click-tt/DTTB/2025-26/{competition_type}"
        f"/{group_slug}/gruppe/{group_id}/spielplan/gesamt"
    )
    assert route["headers"]["referer"] == f"{MYTISCHTENNIS_BASE_URL}/"
    assert route["headers"]["user-agent"] == "test-agent"
    if remix_data:
        assert route["params"] == {"_data": REMIX_SCHEDULE_ROUTE_ID}
        assert route["headers"]["accept"] == "application/json, text/plain, */*"
    else:
        assert "params" not in route
        assert "text/html" in route["headers"]["accept"]


@pytest.mark.parametrize("remix_data", [True, False])
def test_match_route_supports_remix_and_html(remix_data: bool) -> None:
    route = get_ttbl_damen_match_route(
        "2025-26",
        "pokalspiele",
        "dttb-pokal-damen-final-four",
        "501122",
        "14900123",
        remix_data=remix_data,
        user_agent="test-agent",
    )

    assert route["method"] == "GET"
    assert route["url"] == (
        f"{MYTISCHTENNIS_BASE_URL}/click-tt/DTTB/2025-26/pokalspiele"
        "/dttb-pokal-damen-final-four/gruppe/501122/spielbericht/14900123/match"
    )
    assert route["headers"]["referer"] == f"{MYTISCHTENNIS_BASE_URL}/"
    assert route["headers"]["user-agent"] == "test-agent"
    if remix_data:
        assert route["params"] == {"_data": REMIX_MATCH_ROUTE_ID}
        assert route["headers"]["accept"] == "application/json, text/plain, */*"
    else:
        assert "params" not in route
        assert "text/html" in route["headers"]["accept"]


@pytest.mark.parametrize(
    "bad_segment",
    ["", "   ", " 2025-26", "2025 26", ".", "..", "a/b", "a\\b", "a?x=1", "a#b"],
)
def test_route_builders_reject_invalid_path_segments(bad_segment: str) -> None:
    with pytest.raises(ValueError, match="Invalid season_slug path segment"):
        get_ttbl_damen_schedule_route(bad_segment, "ligen", "grp", "123")

    with pytest.raises(ValueError, match="Invalid group_slug path segment"):
        get_ttbl_damen_schedule_route("2025-26", "ligen", bad_segment, "123")

    with pytest.raises(ValueError, match="Invalid group_id path segment"):
        get_ttbl_damen_schedule_route("2025-26", "ligen", "grp", bad_segment)

    with pytest.raises(ValueError, match="Invalid filter_name path segment"):
        get_ttbl_damen_schedule_route(
            "2025-26", "ligen", "grp", "123", filter_name=bad_segment
        )

    with pytest.raises(ValueError, match="Invalid meeting_id path segment"):
        get_ttbl_damen_match_route("2025-26", "ligen", "grp", "123", bad_segment)

    with pytest.raises(ValueError, match="Invalid meeting_name path segment"):
        get_ttbl_damen_match_route(
            "2025-26", "ligen", "grp", "123", "999", meeting_name=bad_segment
        )


@pytest.mark.parametrize("bad_type", ["", "herren", "damen", "ligen/extra"])
def test_route_builders_reject_invalid_competition_type(bad_type: str) -> None:
    with pytest.raises(ValueError, match="Invalid competition_type"):
        get_ttbl_damen_schedule_route("2025-26", bad_type, "grp", "123")

    with pytest.raises(ValueError, match="Invalid competition_type"):
        get_ttbl_damen_match_route("2025-26", bad_type, "grp", "123", "999")


@pytest.mark.parametrize("bad_param", ["", "   ", " DTTB", "DTTB\n"])
def test_click_tt_routes_reject_invalid_query_params(bad_param: str) -> None:
    with pytest.raises(ValueError, match="Invalid federation query parameter"):
        get_click_tt_archive_route(federation=bad_param)

    with pytest.raises(ValueError, match="Invalid championship query parameter"):
        get_click_tt_league_page_route(bad_param)


def test_archive_route_rejects_spaces_in_federation() -> None:
    with pytest.raises(ValueError, match="Invalid federation query parameter"):
        get_click_tt_archive_route(federation="DTTB 1")
