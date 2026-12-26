"""Unit tests for ``results.ittf.com`` routes, classifier, and async client."""

from __future__ import annotations

import asyncio
from datetime import date, datetime

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError, ApiRequestError
from tt_stats.core.clients.results_ittf_api import (
    EXCLUDED_DUPLICATE_SHELL_CHAMPS,
    EXCLUDED_WTT_OVERLAP_CHAMPS,
    ResultsIttfClient,
    classify_results_ittf_event,
    extract_logo_country_code,
    is_excluded_event_name,
    is_senior_able_bodied_event_key,
    parse_wtt_event_id,
)
from tt_stats.core.clients.results_ittf_routes import (
    RESULTS_ITTF_BASE_URL,
    get_results_ittf_champ_route,
    get_results_ittf_day_matches_route,
    get_results_ittf_year_index_route,
    validate_champ_code,
    validate_match_date,
    validate_results_ittf_year,
)
from tt_stats.core.config import Settings
from tt_stats.results_ittf.discover import discover_targets
from tt_stats.results_ittf.land import ChampPayloadRecord, DayMatchesKey, EventTarget
from tt_stats.results_ittf.matches import (
    _EXPLICIT_CHAMP_DAYS_SQL,
    _KNOWN_CHAMPS_SQL,
    check_payload,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        postgres_password="test",  # noqa: S106
        log_to_file=False,
        max_retry_attempts=1,
        request_timeout_seconds=10.0,
    )


def test_route_builders_and_validators() -> None:
    yr_route = get_results_ittf_year_index_route(2026)
    assert yr_route["url"] == f"{RESULTS_ITTF_BASE_URL}/champs_d2026.json"
    assert yr_route["method"] == "GET"

    ch_route = get_results_ittf_champ_route("TTE3471")
    assert ch_route["url"] == f"{RESULTS_ITTF_BASE_URL}/TTE3471/champ.json"

    dm_route = get_results_ittf_day_matches_route("TTE3471", date(2026, 2, 8))
    assert dm_route["url"] == f"{RESULTS_ITTF_BASE_URL}/TTE3471/match/d2026-02-08.json"
    assert (
        get_results_ittf_day_matches_route("TTE3471", "2026-02-08")["url"]
        == dm_route["url"]
    )

    with pytest.raises(ValueError, match="year"):
        validate_results_ittf_year(True)
    with pytest.raises(ValueError, match="year"):
        validate_results_ittf_year(2017)
    with pytest.raises(ValueError, match="champ_code"):
        validate_champ_code("../etc/passwd")
    with pytest.raises(ValueError, match="champ_code"):
        validate_champ_code("TTE 3471")
    with pytest.raises(ValueError, match="match_date"):
        validate_match_date(datetime(2026, 2, 8, 12, 0))
    with pytest.raises(ValueError, match="match_date"):
        validate_match_date("2026-02-30")
    with pytest.raises(ValueError, match="user_agent"):
        get_results_ittf_year_index_route(2026, user_agent="bad\r\nheader")


def test_senior_able_bodied_odf_key_filter() -> None:
    # Accepted senior able-bodied keys (including regional Olympic quals)
    for ok_key in (
        "M.SINGLES-----------",
        "W.SINGLES-----------",
        "M.TEAM--------------",
        "W.TEAM--------------",
        "M.SINGLES----CA-----",
        "W.SINGLES----SEA----",
        "M.SINGLES----EA-----",
    ):
        assert is_senior_able_bodied_event_key(ok_key) is True

    # Rejected Para, Youth, Veteran, Doubles, Mixed
    for bad_key in (
        "M.DOUBLES-----------",
        "W.DOUBLES-----------",
        "X.DOUBLES-----------",
        "X.SINGLES-----------",
        "M.SINGLES--------U21",
        "W.SINGLES--------U19",
        "M.SINGLES----MS1-5--",
        "W.SINGLES----WS6-10-",
        "M.TEAM-------MTPARA-",
        "W.TEAM-------WTPARA-",
        "M.SINGLES--------O40",
    ):
        assert is_senior_able_bodied_event_key(bad_key) is False


def test_classify_results_ittf_event_in_scope_and_exclusions() -> None:
    sr_keys = ("M.SINGLES-----------", "W.SINGLES-----------")
    team_keys = ("M.TEAM--------------", "W.TEAM--------------")
    para_keys = ("M.SINGLES----MS2-3--", "W.SINGLES----WS4-5--")

    assert (
        classify_results_ittf_event(
            "TTE2994", "27th ITTF-Asian Table Tennis Championships 2024", sr_keys
        )
        == "continental_championships"
    )
    assert (
        classify_results_ittf_event(
            "TTE3166",
            "ITTF-ATTU 28th Asian Table Tennis Team Championships",
            team_keys,
        )
        == "continental_championships"
    )
    assert (
        classify_results_ittf_event("TTE3115", "ITTF Oceania\xa0Cup\xa02025", sr_keys)
        == "continental_cup"
    )
    assert (
        classify_results_ittf_event(
            "TTE3471", "ITTF-ATTU Asian Cup Haikou 2026", sr_keys
        )
        == "continental_cup"
    )
    assert (
        classify_results_ittf_event(
            "TTE34031",
            "ITTF-Americas Central American & Caribbean Championships "
            "Santo Domingo 2026",
            sr_keys,
        )
        == "regional_championships"
    )
    assert (
        classify_results_ittf_event(
            "TTE2578", "Eastern Africa WTTC Finals Qualification", sr_keys
        )
        == "wttc_qualification"
    )
    assert (
        classify_results_ittf_event(
            "TTE2708", "Asia Continental Stage of 2023 WTTC Finals", sr_keys
        )
        == "wttc_qualification"
    )
    assert (
        classify_results_ittf_event(
            "TTE5280",
            "2020 Asian Olympic Qualification Tournament",
            ("M.SINGLES----CA-----", "W.SINGLES----CA-----"),
        )
        == "olympic_qualification"
    )
    assert (
        classify_results_ittf_event(
            "TTE5279", "2020 World Singles Qualification Tournament", sr_keys
        )
        == "olympic_qualification"
    )
    assert (
        classify_results_ittf_event(
            "TTE2758", "Pan American Games Santiago 2023", sr_keys
        )
        == "multi_sport_games"
    )
    assert (
        classify_results_ittf_event("TTE2939", " All African Games", sr_keys)
        == "multi_sport_games"
    )

    # All WTT overlap and duplicate shell denylists must fail closed.
    for code in EXCLUDED_WTT_OVERLAP_CHAMPS | EXCLUDED_DUPLICATE_SHELL_CHAMPS:
        assert (
            classify_results_ittf_event(code, "ITTF Asian Championships", sr_keys)
            is None
        )

    # Structural Para keys fail closed even when title has no "Para".
    assert (
        classify_results_ittf_event(
            "TTE5596", "19th I FEEL SLOVENIA Open Thermana Lasko", para_keys
        )
        is None
    )
    # Mixed-doubles-only Olympic qual fails closed (no senior singles/team key).
    assert (
        classify_results_ittf_event(
            "TTE2931",
            "World Mixed Doubles Olympic Qualification",
            ("X.DOUBLES-----------",),
        )
        is None
    )
    # Negative title guards fail closed.
    for bad_title in (
        "ITTF WPC PATTAYA 2026",
        "29th Asian Youth Championships 2025",
        "ITTF WVT - Road to Oman",
        "VIRTUS Global Games 2023",
        "2024 World Table Tennis for Health Festival",
        "ITTF-Americas Masters Championships 2026",
    ):
        assert is_excluded_event_name(bad_title) is True
        assert classify_results_ittf_event("TTE9001", bad_title, sr_keys) is None


def test_logo_country_code_and_wtt_event_id_helpers() -> None:
    assert extract_logo_country_code("img/logos-default/CHN.png") == "CHN"
    assert extract_logo_country_code("img/logos/QAT_1.png") == "QAT"
    assert extract_logo_country_code("img/logos/ittf.png") is None
    assert extract_logo_country_code(None) is None

    assert parse_wtt_event_id("TTE3471") == 3471
    assert parse_wtt_event_id("TTE02896") == 2896
    assert parse_wtt_event_id("TTE34031") == 3403
    assert parse_wtt_event_id("TTE5324") is None
    assert parse_wtt_event_id("2876") is None


def test_client_and_discover_targets_filter_and_parse() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/champs_d2024.json"):
            return httpx.Response(
                200,
                json=[
                    {
                        "Champ": "TTE2994",
                        "Desc": "27th ITTF-Asian Table Tennis Championships 2024",
                        "Location": "Astana",
                        "Logo": "img/logos-default/KAZ.png",
                    },
                    {
                        "Champ": "TTE2896",
                        "Desc": "2024 Pan American Cup",
                        "Location": "Corpus Christi",
                        "Logo": "img/logos-default/USA.png",
                    },
                    {
                        "Champ": "TTE02896",
                        "Desc": "2024 Pan American Cup",
                        "Location": "Corpus Christi",
                        "Logo": "img/logos-default/USA.png",
                    },
                    {
                        "Champ": "TTE5596",
                        "Desc": "19th I FEEL SLOVENIA Open Thermana Lasko",
                        "Location": "Lasko",
                        "Logo": "img/logos-default/SLO.png",
                    },
                    {
                        "Champ": "TTE2999",
                        "Desc": "2024 Asian Youth Championships",
                        "Location": "Chongqing",
                        "Logo": "img/logos-default/CHN.png",
                    },
                ],
            )
        if path.endswith("/TTE2994/champ.json"):
            return httpx.Response(
                200,
                json={
                    "champ": "TTE2994",
                    "champDesc": "27th ITTF-Asian Table Tennis Championships 2024",
                    "location": "Astana, Kazakhstan",
                    "dates": [{"raw": "2024-10-07"}, {"raw": "2024-10-13"}],
                    "events": [
                        {"Key": "M.SINGLES-----------", "Desc": "Men's Singles"},
                        {"Key": "M.TEAM--------------", "Desc": "Men's Teams"},
                        {"Key": "M.DOUBLES-----------", "Desc": "Men's Doubles"},
                    ],
                },
            )
        if path.endswith("/TTE02896/champ.json"):
            return httpx.Response(
                200,
                json={
                    "champ": "TTE02896",
                    "champDesc": "2024 Pan American Cup",
                    "location": "Corpus Christi",
                    "dates": [{"raw": "2024-01-19"}, {"raw": "2024-01-21"}],
                    "events": [
                        {"Key": "M.SINGLES-----------", "Desc": "Men's Singles"},
                        {"Key": "W.SINGLES-----------", "Desc": "Women's Singles"},
                    ],
                },
            )
        if path.endswith("/TTE5596/champ.json"):
            return httpx.Response(
                200,
                json={
                    "champ": "TTE5596",
                    "champDesc": "19th I FEEL SLOVENIA Open Thermana Lasko",
                    "dates": [{"raw": "2024-05-07"}],
                    "events": [{"Key": "M.SINGLES----MS1----", "Desc": "Class 1"}],
                },
            )
        return httpx.Response(404, text="Not Found")

    async def _run() -> tuple[list[EventTarget], list[ChampPayloadRecord]]:
        async with ResultsIttfClient(
            settings=_settings(),
            transport=httpx.MockTransport(handler),
        ) as client:
            return await discover_targets(client, years=[2024])

    events, champs = asyncio.run(_run())
    assert [ev.champ_code for ev in events] == ["TTE02896", "TTE2994"]
    assert [ch.champ_code for ch in champs] == ["TTE02896", "TTE2994"]
    assert events[0].wtt_event_id == 2896
    assert events[0].competition_family == "continental_cup"
    assert events[1].logo_country_code == "KAZ"
    assert events[1].event_keys == ("M.SINGLES-----------", "M.TEAM--------------")


def test_client_payload_errors_and_check_payload() -> None:
    def bad_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/champs_d2026.json"):
            return httpx.Response(200, json={"not": "a list"})
        return httpx.Response(404, text="Not Found")

    async def _bad_index() -> None:
        async with ResultsIttfClient(
            settings=_settings(),
            transport=httpx.MockTransport(bad_handler),
        ) as client:
            await client.fetch_year_index(2026)

    with pytest.raises(ApiPayloadError):
        asyncio.run(_bad_index())

    async def _404_champ() -> None:
        async with ResultsIttfClient(
            settings=_settings(),
            transport=httpx.MockTransport(bad_handler),
        ) as client:
            await client.fetch_champ("TTE9999")

    with pytest.raises(ApiRequestError) as exc_info:
        asyncio.run(_404_champ())
    assert exc_info.value.status_code == 404

    key = DayMatchesKey(champ_code="TTE3471", match_date=date(2026, 2, 8))
    ok = check_payload(
        key,
        [
            {"Key": "M.SINGLES-----------.FNL-.000100--", "Status": 1, "IsTeam": False},
            {
                "Key": "M.TEAM--------------.FNL-.00010000",
                "Status": 1,
                "IsTeam": True,
                "SubMatches": [{"Home": {}, "Away": {}}],
            },
        ],
    )
    assert ok.error is None
    assert ok.received_count == 2
    assert ok.facts == {"team_ties": 1, "sub_matches": 1}

    bad = check_payload(key, [{"Key": "", "Status": "finished"}])
    assert bad.error is not None


def test_discover_tolerates_single_candidate_error_but_fails_when_explicit_or_all() -> (
    None
):
    def partial_error_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/champs_d2024.json"):
            return httpx.Response(
                200,
                json=[
                    {
                        "Champ": "TTE2994",
                        "Desc": "27th ITTF-Asian Table Tennis Championships 2024",
                        "Location": "Astana",
                        "Logo": "img/logos-default/KAZ.png",
                    },
                    {
                        "Champ": "TTE9998",
                        "Desc": "Some Broken Candidate 2024",
                        "Location": "Nowhere",
                    },
                ],
            )
        if path.endswith("/TTE2994/champ.json"):
            return httpx.Response(
                200,
                json={
                    "champ": "TTE2994",
                    "champDesc": "27th ITTF-Asian Table Tennis Championships 2024",
                    "dates": [{"raw": "2024-10-07"}],
                    "events": [{"Key": "M.SINGLES-----------"}],
                },
            )
        if path.endswith("/TTE9998/champ.json"):
            return httpx.Response(500, text="Server Error")
        return httpx.Response(404, text="Not Found")

    async def _run_all() -> tuple[list[EventTarget], list[ChampPayloadRecord]]:
        async with ResultsIttfClient(
            settings=_settings(),
            transport=httpx.MockTransport(partial_error_handler),
        ) as client:
            return await discover_targets(client, years=[2024])

    events, champs = asyncio.run(_run_all())
    assert [ev.champ_code for ev in events] == ["TTE2994"]
    assert [ch.champ_code for ch in champs] == ["TTE2994"]

    async def _run_explicit() -> tuple[list[EventTarget], list[ChampPayloadRecord]]:
        async with ResultsIttfClient(
            settings=_settings(),
            transport=httpx.MockTransport(partial_error_handler),
        ) as client:
            return await discover_targets(client, years=[2024], champ_codes=["TTE9998"])

    with pytest.raises(ApiRequestError) as exc_info:
        asyncio.run(_run_explicit())
    assert exc_info.value.status_code == 500

    assert "upstream_source = 'results_ittf'" in _KNOWN_CHAMPS_SQL
    assert "is_active" in _KNOWN_CHAMPS_SQL
    assert "upstream_source = 'results_ittf'" in _EXPLICIT_CHAMP_DAYS_SQL
    assert "is_active" in _EXPLICIT_CHAMP_DAYS_SQL
