"""Unit tests for UK British Clubs League discovery and collector validators."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.uk_api import UkClient
from tt_stats.core.collector import PayloadShapeError
from tt_stats.core.config import Settings
from tt_stats.uk.discover import (
    discover_targets,
    parse_uk_season_arg,
    validate_season_list,
)
from tt_stats.uk.divisions import (
    check_payload as check_division_payload,
)
from tt_stats.uk.divisions import (
    fetch_division_bundle,
)
from tt_stats.uk.land import DivisionKey, MatchKey
from tt_stats.uk.matches import check_payload as check_match_payload


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "user_agent": None,
        "uk_min_request_interval_seconds": 0.0,
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


# --- season CLI parsing -----------------------------------------------------


@pytest.mark.parametrize("raw", ["2021-2022", "2026-2027", "  2025-2026  "])
def test_parse_uk_season_arg_accepts_valid_slugs(raw: str) -> None:
    assert parse_uk_season_arg(raw) == raw.strip()


@pytest.mark.parametrize(
    "bad",
    ["2021/22", "2021-2023", "2019-2020", "2025", "", "abcd-efgh"],
)
def test_parse_uk_season_arg_rejects_invalid_slugs(bad: str) -> None:
    with pytest.raises(Exception, match="invalid season"):
        parse_uk_season_arg(bad)


def test_validate_season_list_dedupes() -> None:
    assert validate_season_list(["2025-2026", "2026-2027", "2025-2026"]) == [
        "2025-2026",
        "2026-2027",
    ]
    with pytest.raises(ValueError, match="empty"):
        validate_season_list([])


# --- discover_targets -------------------------------------------------------


async def test_discover_targets_filters_premier_and_preserves_current_season() -> None:
    active_comps = [
        {"id": 4527, "name": "Senior British Club League 2026-27"},
        {"id": 4589, "name": "Womens British Club League 2026/27"},
        {"id": 4645, "name": "Youth British Club League (Boys open) 2026-27"},
    ]
    archived_comps = [
        {"id": 994, "name": "Senior British League 2021/22"},
        {"id": 996, "name": "Womens British League 2021/22"},
        {"id": 997, "name": "Junior British League (Boys) 2021/22"},
        # Duplicate of active comp in archive must stay is_archived=False.
        {"id": 4527, "name": "Senior British Club League 2026-27"},
    ]
    divisions_by_comp: dict[int, list[dict[str, Any]]] = {
        994: [
            {"id": 2959, "name": "Premier Division"},
            {"id": 4275, "name": "Premier Division Top Half"},
            {"id": 4276, "name": "Premier Division Bottom Half"},
            {"id": 2960, "name": "Championship Division"},
        ],
        996: [
            {"id": 2987, "name": "Premier Division"},
            {"id": 2988, "name": "Division 1"},
        ],
        4527: [
            {"id": 12800, "name": "Premier Division"},
            {"id": 12801, "name": "Championship Division-Nottingham"},
        ],
        4589: [
            {"id": 13039, "name": "Premier Division"},
            {"id": 13040, "name": "Division 1"},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/competitions"):
            return httpx.Response(200, json=active_comps)
        if path.endswith("/competitions/archives"):
            return httpx.Response(200, json=archived_comps)
        for cid, divs in divisions_by_comp.items():
            if path.endswith(f"/competitions/{cid}/divisions"):
                return httpx.Response(200, json=divs)
        return httpx.Response(404)

    async with UkClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        targets, current_year = await discover_targets(client, start_season=2021)
        targeted, targeted_current = await discover_targets(
            client,
            seasons=["2021-2022"],
            start_season=2021,
        )

    assert current_year == 2026
    assert [
        (t.division_id, t.competition_group, t.division_stage) for t in targets
    ] == [
        (2959, "senior_premier", "regular"),
        (4275, "senior_premier", "top_half"),
        (4276, "senior_premier", "bottom_half"),
        (2987, "women_premier", "regular"),
        (12800, "senior_premier", "regular"),
        (13039, "women_premier", "regular"),
    ]
    by_id = {t.division_id: t for t in targets}
    assert by_id[12800].is_archived is False
    assert by_id[12800].is_current_season is True
    assert by_id[2959].is_archived is True
    assert by_id[2959].is_current_season is False

    # Targeted --seasons discovery still returns current_year=2026 to keep DB flags.
    assert targeted_current == 2026
    assert all(t.season == "2021-2022" and not t.is_current_season for t in targeted)


async def test_discover_targets_rejects_empty_competitions() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[]))
    async with UkClient(settings=_settings(), transport=transport) as client:
        with pytest.raises(ApiPayloadError, match="No in-scope"):
            await discover_targets(client, start_season=2021)


# --- division bundle fetch & check_payload ----------------------------------


async def test_fetch_division_bundle_combines_results_and_upcoming() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/divisions/12800/matches/results"):
            return httpx.Response(
                200,
                json={"matches": [{"id": 1064337, "divisionId": 12800}], "total": 1},
            )
        if request.url.path.endswith("/divisions/12800/matches/upcoming"):
            return httpx.Response(
                200,
                json={"matches": [{"id": 1064338, "divisionId": 12800}], "total": 1},
            )
        return httpx.Response(404)

    key = DivisionKey(
        division_id=12800,
        competition_id=4527,
        competition_group="senior_premier",
        season="2026-2027",
        season_start_year=2026,
    )
    async with UkClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        resp = await fetch_division_bundle(client, key)

    checked = check_division_payload(key, resp.data)
    assert checked.received_count == 2
    assert checked.error is None
    assert checked.facts == {"results": 1, "upcoming": 1}


def test_division_check_payload_rejects_bad_shape_and_mismatched_division() -> None:
    key = DivisionKey(
        division_id=8606,
        competition_id=3074,
        competition_group="senior_premier",
        season="2025-2026",
        season_start_year=2025,
    )
    with pytest.raises(PayloadShapeError):
        check_division_payload(key, [])

    bad = check_division_payload(
        key,
        {
            "results": {"matches": [{"id": 100, "divisionId": 9999}]},
            "upcoming": {"matches": []},
        },
    )
    assert bad.error is not None
    assert "9999" in bad.error


# --- match card check_payload -----------------------------------------------


def test_match_check_payload_validates_scored_empty_and_forfeit_ties() -> None:
    key = MatchKey(
        match_id=892888,
        division_id=8606,
        competition_id=3074,
        competition_group="senior_premier",
        season="2025-2026",
        season_start_year=2025,
        division_home_score=5,
        division_away_score=2,
    )
    with pytest.raises(PayloadShapeError):
        check_match_payload(key, [])

    ok = check_match_payload(
        key,
        {
            "match": {"id": 892888, "forfeit": None, "abandoned": None},
            "sets": [{"id": 1}],
            "players": [{"userId": "u1"}],
        },
    )
    assert ok.error is None
    assert ok.received_count == 1

    # Scored non-forfeit tie returning 0 sets must fail validation.
    empty_scored = check_match_payload(
        key,
        {
            "match": {"id": 892888, "forfeit": None, "abandoned": None},
            "sets": [],
            "players": [],
        },
    )
    assert empty_scored.error is not None
    assert "0 sets" in empty_scored.error

    # Whole-tie forfeit returning 0 sets is allowed.
    forfeit_tie = check_match_payload(
        key,
        {
            "match": {"id": 892888, "forfeit": "2026-04-12T12:00:00Z"},
            "sets": [],
            "players": [],
        },
    )
    assert forfeit_tie.error is None
    assert forfeit_tie.received_count == 0
