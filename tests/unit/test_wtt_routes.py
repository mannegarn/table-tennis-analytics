"""Unit tests for the WTT route builders. No network involved."""

import json

from tt_stats.core.clients.wtt_routes import (
    WTT_ARCHIVED_RESULTS_URL_PREFIX,
    WTT_MATCH_ENTRIES_MINIMAL_URL_PREFIX,
    get_archived_results_route,
    get_event_sponsors_route,
    get_events_year_route,
    get_match_commentary_route,
    get_match_details_route,
    get_match_entries_minimal_route,
    get_match_entries_route,
    get_player_details_route,
    get_player_directory_page_route,
)


def test_calendar_route_is_a_post_to_the_eventcalendar_endpoint() -> None:
    route = get_events_year_route(2023, api_key="test-key", user_agent="test-agent")

    assert route["method"] == "POST"
    assert route["url"].endswith("/api/eventcalendar")


def test_calendar_filter_is_json_encoded_inside_the_payload() -> None:
    route = get_events_year_route(2023, api_key="test-key", user_agent="test-agent")

    raw_filter = route["json_payload"]["custom_filter"]
    assert isinstance(raw_filter, str)

    decoded = json.loads(raw_filter)
    assert [item["name"] for item in decoded] == [
        "StartDateTime",
        "FromStartDate",
    ]
    assert [item["value"] for item in decoded] == ["2023", "2023"]


def test_calendar_headers_carry_auth_and_user_agent() -> None:
    route = get_events_year_route(2023, api_key="test-key", user_agent="test-agent")

    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_match_entries_route_is_a_get_to_official_results() -> None:
    route = get_match_entries_route(3098, api_key="test-key", user_agent="test-agent")

    assert route["method"] == "GET"
    assert route["url"].endswith("/api/cms/GetOfficialResult")
    assert "json_payload" not in route


def test_match_entries_params_carry_the_event_and_document_code() -> None:
    """EventId is a string on the wire, and DocumentCode is always TTE."""
    route = get_match_entries_route(3098, api_key="test-key", user_agent="test-agent")

    assert route["params"] == {"EventId": "3098", "DocumentCode": "TTE"}


def test_match_entries_headers_carry_auth_and_user_agent() -> None:
    route = get_match_entries_route(3098, api_key="test-key", user_agent="test-agent")

    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_event_sponsors_route_is_a_get_with_event_id_in_the_path() -> None:
    route = get_event_sponsors_route(3238, api_key="test-key", user_agent="test-agent")

    assert route["method"] == "GET"
    assert route["url"].endswith(
        "/liveeventsapi/api/cms/GetEventEquipmentwithLogo/3238"
    )
    assert "params" not in route
    assert "json_payload" not in route


def test_event_sponsors_headers_carry_auth_and_user_agent() -> None:
    route = get_event_sponsors_route(3238, api_key="test-key", user_agent="test-agent")

    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_match_details_route_is_a_get_with_event_and_document_in_path() -> None:
    code = "TTEWSINGLES-----------RND1002700----------"
    route = get_match_details_route(
        3257, code, api_key="test-key", user_agent="test-agent"
    )

    assert route["method"] == "GET"
    assert route["url"].endswith(f"/matchdata/matchcentre/3257/{code}.json")
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_match_commentary_route_is_a_get_with_event_and_document_in_path() -> None:
    code = "TTEWSINGLES-----------RND1002700----------"
    route = get_match_commentary_route(
        3257, code, api_key="test-key", user_agent="test-agent"
    )

    assert route["method"] == "GET"
    assert route["url"].endswith(f"/primary/api/match/commentary/3257/{code}")
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_player_details_route_targets_ttu_connect_with_ittf_id() -> None:
    route = get_player_details_route(
        121558,
        api_key="test-key",
        ttu_api_key="ttu-key",
        user_agent="test-agent",
    )

    assert route["method"] == "GET"
    assert route["url"].endswith("/Players/GetPlayers")
    assert route["params"] == {"IttfId": "121558"}
    assert "json_payload" not in route
    assert route["headers"]["apikey"] == "ttu-key"
    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_player_directory_page_route_sends_limit_and_page() -> None:
    route = get_player_directory_page_route(
        3,
        page_size=1000,
        api_key="test-key",
        ttu_api_key="ttu-key",
        user_agent="test-agent",
    )

    assert route["method"] == "GET"
    assert route["url"].endswith("/Players/GetPlayers")
    assert route["params"] == {"limit": "1000", "page": "3"}
    assert "json_payload" not in route
    assert route["headers"]["apikey"] == "ttu-key"
    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_match_entries_minimal_route_is_a_get_on_uncached_frontdoor() -> None:
    route = get_match_entries_minimal_route(
        3216, api_key="test-key", user_agent="test-agent"
    )

    assert route["method"] == "GET"
    assert route["url"] == (
        f"{WTT_MATCH_ENTRIES_MINIMAL_URL_PREFIX}/3216"
        "/officialresult/officialresult_minimal.json"
    )
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"


def test_archived_results_route_is_a_get_with_event_id_in_the_path() -> None:
    route = get_archived_results_route(
        3216, api_key="test-key", user_agent="test-agent"
    )

    assert route["method"] == "GET"
    assert route["url"] == (
        f"{WTT_ARCHIVED_RESULTS_URL_PREFIX}/3216/officialresult/officialresult.json"
    )
    assert "params" not in route
    assert "json_payload" not in route
    assert route["headers"]["secapimkey"] == "test-key"
    assert route["headers"]["user-agent"] == "test-agent"
