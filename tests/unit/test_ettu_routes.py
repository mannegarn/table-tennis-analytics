"""Unit tests for ETTU Stupa OTT API (``ettu.tv``) route builders."""

from __future__ import annotations

from typing import Any

import pytest

from tt_stats.core.clients.ettu_routes import (
    DEFAULT_ETTU_USER_AGENT,
    ETTU_API_BASE_URL,
    ETTU_EVENT_CATEGORIES_URL,
    ETTU_EVENT_PARTICIPANTS_URL,
    ETTU_EVENTS_URL,
    ETTU_MATCHES_URL,
    ETTU_STAGES_URL,
    ETTU_TENANT,
    ETTU_WEB_BASE_URL,
    MAX_ETTU_PAGE_LIMIT,
    get_ettu_event_categories_route,
    get_ettu_event_participants_route,
    get_ettu_events_route,
    get_ettu_matches_route,
    get_ettu_stages_route,
)


def test_events_route_defaults_and_options() -> None:
    assert ETTU_WEB_BASE_URL == "https://www.ettu.tv"
    assert ETTU_API_BASE_URL == "https://api-eu.stupaevents.com"
    assert ETTU_TENANT == "ettu"

    default_route = get_ettu_events_route()
    assert default_route["method"] == "GET"
    assert default_route["url"] == ETTU_EVENTS_URL
    assert default_route["params"] == {"page": "1", "limit": "100", "published": "true"}
    assert default_route["headers"]["tenant"] == "ettu"
    assert default_route["headers"]["origin"] == ETTU_WEB_BASE_URL
    assert default_route["headers"]["referer"] == f"{ETTU_WEB_BASE_URL}/"
    assert default_route["headers"]["user-agent"] == DEFAULT_ETTU_USER_AGENT

    all_events_route = get_ettu_events_route(
        page=2,
        limit=50,
        published=None,
        user_agent="custom-agent",
    )
    assert all_events_route["params"] == {"page": "2", "limit": "50"}
    assert all_events_route["headers"]["user-agent"] == "custom-agent"

    unpublished_route = get_ettu_events_route(published=False)
    assert unpublished_route["params"]["published"] == "false"


@pytest.mark.parametrize(
    ("raw_id", "expected"),
    [(167, "167"), ("167", "167"), ("00167", "167")],
)
def test_category_stages_matches_and_participants_routes_accept_valid_ids(
    raw_id: int | str,
    expected: str,
) -> None:
    cat_route = get_ettu_event_categories_route(
        raw_id,
        include_subcategories=False,
        sort_by_id=False,
        user_agent="test-ua",
    )
    assert cat_route["url"] == ETTU_EVENT_CATEGORIES_URL
    assert cat_route["params"] == {
        "event_id": expected,
        "include_subcategories": "false",
        "sort_by_id": "false",
    }
    assert cat_route["headers"]["tenant"] == "ettu"
    assert cat_route["headers"]["user-agent"] == "test-ua"

    stages_route = get_ettu_stages_route(raw_id, "787", fetch_rule_settings=False)
    assert stages_route["url"] == ETTU_STAGES_URL
    assert stages_route["params"] == {
        "event_id": expected,
        "event_category_id": "787",
        "fetch_rule_settings": "false",
    }

    matches_route = get_ettu_matches_route(raw_id)
    assert matches_route["url"] == ETTU_MATCHES_URL
    assert matches_route["params"] == {
        "event_category_id": expected,
        "load_sub_matches": "true",
    }

    golden_route = get_ettu_matches_route(
        raw_id,
        load_sub_matches=False,
        is_golden_match=True,
    )
    assert golden_route["params"] == {
        "event_category_id": expected,
        "load_sub_matches": "false",
        "is_golden_match": "true",
    }

    participants_route = get_ettu_event_participants_route(raw_id, page=3, limit=250)
    assert participants_route["url"] == ETTU_EVENT_PARTICIPANTS_URL
    assert participants_route["params"] == {
        "event_id": expected,
        "page": "3",
        "limit": "250",
    }


@pytest.mark.parametrize(
    "bad_id",
    [
        None,
        True,
        False,
        0,
        -5,
        12.5,
        "",
        "   ",
        " 167",
        "167 ",
        "0",
        "000",
        "+167",
        "-167",
        "167&x=1",
        "abc",
        "\uff11\uff16\uff17",
    ],
)
def test_routes_reject_invalid_ids(bad_id: Any) -> None:
    with pytest.raises(ValueError, match="Invalid event_id"):
        get_ettu_event_categories_route(bad_id)

    with pytest.raises(ValueError, match="Invalid event_id"):
        get_ettu_stages_route(bad_id, 787)

    with pytest.raises(ValueError, match="Invalid event_category_id"):
        get_ettu_stages_route(167, bad_id)

    with pytest.raises(ValueError, match="Invalid event_category_id"):
        get_ettu_matches_route(bad_id)

    with pytest.raises(ValueError, match="Invalid event_id"):
        get_ettu_event_participants_route(bad_id)


@pytest.mark.parametrize("bad_page", [None, True, False, 0, -1, 1.5, "1"])
def test_routes_reject_invalid_page(bad_page: Any) -> None:
    with pytest.raises(ValueError, match="Invalid page"):
        get_ettu_events_route(page=bad_page)

    with pytest.raises(ValueError, match="Invalid page"):
        get_ettu_event_participants_route(167, page=bad_page)


@pytest.mark.parametrize(
    "bad_limit",
    [None, True, False, 0, -1, MAX_ETTU_PAGE_LIMIT + 1, "100"],
)
def test_routes_reject_invalid_limit(bad_limit: Any) -> None:
    with pytest.raises(ValueError, match="Invalid limit"):
        get_ettu_events_route(limit=bad_limit)

    with pytest.raises(ValueError, match="Invalid limit"):
        get_ettu_event_participants_route(167, limit=bad_limit)


def test_routes_reject_invalid_booleans_and_user_agent() -> None:
    bad_flag: Any = "true"
    with pytest.raises(ValueError, match="Invalid published"):
        get_ettu_events_route(published=bad_flag)

    with pytest.raises(ValueError, match="Invalid include_subcategories"):
        get_ettu_event_categories_route(167, include_subcategories=bad_flag)

    with pytest.raises(ValueError, match="Invalid fetch_rule_settings"):
        get_ettu_stages_route(167, 787, fetch_rule_settings=bad_flag)

    with pytest.raises(ValueError, match="Invalid load_sub_matches"):
        get_ettu_matches_route(787, load_sub_matches=bad_flag)

    with pytest.raises(ValueError, match="Invalid is_golden_match"):
        get_ettu_matches_route(787, is_golden_match=bad_flag)


@pytest.mark.parametrize(
    "bad_ua",
    [
        None,
        "",
        "   ",
        " PingPongStats/1.0",
        "PingPongStats/1.0 ",
        "PingPongStats/1.0\r\nX-Injected: 1",
        "PingPongStats/1.0\nEvil",
        "PingPongStats/1.0\x00",
        "PingPongStats/1.0\x7f",
        "PingPongStats/1.0 \u2014 utf8",
    ],
)
def test_routes_reject_invalid_user_agent(bad_ua: Any) -> None:
    with pytest.raises(ValueError, match="Invalid user_agent"):
        get_ettu_events_route(user_agent=bad_ua)
