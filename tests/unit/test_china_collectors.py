"""Unit tests for China domestic payload checks and catalog selection."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from tt_stats.china.discover import (
    CHINA_EVENT_TARGETS,
    WAVE1_EVENT_TARGETS,
    WAVE2_EVENT_TARGETS,
    WAVE3_EVENT_TARGETS,
    select_catalog_targets,
)
from tt_stats.china.events import (
    _endpoint_for_upstream,
    _fetch_eleven_event,
    check_event_payload,
)
from tt_stats.china.land import EventKey, PlayerSlugKey
from tt_stats.china.players import check_player_payload
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import PayloadShapeError


def test_china_catalog_covers_wave1_wave2_and_wave3_verified_events() -> None:
    targets = select_catalog_targets()
    assert len(WAVE1_EVENT_TARGETS) == 8
    assert len(WAVE2_EVENT_TARGETS) == 4
    assert len(WAVE3_EVENT_TARGETS) == 3
    assert len(targets) == 15
    keys = [t.event_key for t in targets]
    assert keys == [t.event_key for t in CHINA_EVENT_TARGETS]
    assert "2025_national_games_adult" in keys
    assert "2026_cttsl_men" in keys
    assert "2026_all_china_men" in keys
    assert "2023_cttsl_women" in keys
    assert "2024_cttsl_women" in keys
    assert "2025_cttsl_women" in keys
    assert "2026_cttsl_women" in keys
    assert "2026_all_china_women" in keys
    assert "2026_all_china_team" in keys
    assert "2026_cttsl_women_finals" in keys

    filtered = select_catalog_targets(["2025_cttsl_men", "2025_cttsl_men"])
    assert [t.event_key for t in filtered] == ["2025_cttsl_men"]

    with pytest.raises(ValueError, match="Unknown China catalog event_key"):
        select_catalog_targets(["nonexistent_event"])


def test_endpoint_routing_covers_all_five_china_upstreams() -> None:
    assert _endpoint_for_upstream("zh_wikipedia").endpoint == "china_zhwiki_page"
    assert _endpoint_for_upstream("tabletennis_media").endpoint == "china_ttmedia_event"
    assert _endpoint_for_upstream("takkyu_topic").endpoint == "china_takkyu_topic"
    assert _endpoint_for_upstream("xaviru").endpoint == "china_xaviru"
    assert _endpoint_for_upstream("eleven").endpoint == "china_eleven"
    with pytest.raises(ValueError, match="Unsupported China event upstream_source"):
        _endpoint_for_upstream("unknown_source")


def test_check_event_payload_validates_completed_event_and_duplicates() -> None:
    key = EventKey(
        event_key="2025_cttsl_men",
        upstream_source="tabletennis_media",
        competition_type="cttsl",
        gender_scope="M",
        source_identifier="2025-chinese-super-league",
        is_first_to_8_games=False,
        effective_end_date=date(2025, 12, 28),
    )

    # Completed event with 0 matches must fail validation.
    empty = check_event_payload(
        key,
        {"upstream_source": "tabletennis_media", "matches": []},
    )
    assert empty.error is not None
    assert "returned 0 matches" in empty.error

    # Duplicate source_match_id fails validation.
    match_row = {
        "source_match_id": "m1",
        "p1_source_player_id": "ttm:wang-chuqin",
        "p2_source_player_id": "ttm:lin-shidong",
        "overall_score_raw": "3-1",
    }
    dup = check_event_payload(
        key,
        {"upstream_source": "tabletennis_media", "matches": [match_row, match_row]},
    )
    assert dup.error is not None
    assert "duplicate source_match_id" in dup.error

    # Clean payload succeeds.
    ok = check_event_payload(
        key,
        {"upstream_source": "tabletennis_media", "matches": [match_row]},
    )
    assert ok.error is None
    assert ok.received_count == 1

    with pytest.raises(PayloadShapeError):
        check_event_payload(key, ["not-a-dict"])


def test_check_player_payload_counts_populated_bio_fields() -> None:
    key = PlayerSlugKey(player_slug="wang-chuqin")
    ok = check_player_payload(
        key,
        {
            "player_slug": "wang-chuqin",
            "player_name": "Wang Chuqin",
            "player_name_zh": "王楚钦",
            "dob": "2000-05-11",
            "height_cm": 182,
            "country_code": "CHN",
            "hand": "Left",
            "grip": "Shakehand",
        },
    )
    assert ok.error is None
    assert ok.received_count == 7

    mismatch = check_player_payload(key, {"player_slug": "ma-long"})
    assert mismatch.error is not None
    assert "does not match" in mismatch.error


@pytest.mark.asyncio
async def test_fetch_eleven_event_guards_multi_page_and_wraps_parse_errors() -> None:
    class _StubClient:
        def __init__(self, body: str) -> None:
            self.body = body

        async def fetch_eleven_page(self, _path: str) -> ApiResponse:
            return ApiResponse(
                status_code=200,
                content=self.body.encode("utf-8"),
                data=self.body,
            )

    multi_page_singles = EventKey(
        event_key="2026_all_china_women",
        upstream_source="eleven",
        competition_type="national_championships",
        gender_scope="F",
        source_identifier="singles:events/a|events/b",
        is_first_to_8_games=False,
        effective_end_date=date(2026, 12, 23),
    )
    stub: Any = _StubClient("<html><head><title>CNC</title></head></html>")
    with pytest.raises(ApiPayloadError, match="expects exactly 1 event page"):
        await _fetch_eleven_event(stub, multi_page_singles)

    err_page_key = EventKey(
        event_key="2026_all_china_women",
        upstream_source="eleven",
        competition_type="national_championships",
        gender_scope="F",
        source_identifier="singles:events/chinese-national-championships-2026",
        is_first_to_8_games=False,
        effective_end_date=date(2026, 12, 23),
    )
    err_stub: Any = _StubClient(
        "<html><head><title>404 Not Found</title></head></html>"
    )
    with pytest.raises(ApiPayloadError, match="Error page returned"):
        await _fetch_eleven_event(err_stub, err_page_key)
