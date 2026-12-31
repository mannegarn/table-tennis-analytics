"""Integration tests for ``ingest_uk`` landing, empty protection, and pending views."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_UK_DIVISION_MATCHES,
    ENDPOINT_UK_MATCH_CARD,
    ENDPOINT_UK_NATIONALS_EVENT_NAME,
    ENDPOINT_UK_NATIONALS_MATCH_CARD,
    ENDPOINT_UK_NATIONALS_OFFICIAL_RESULTS,
    STATUS_FAILED,
    RunRecord,
    record_run,
)
from tt_stats.uk.divisions import pending_divisions
from tt_stats.uk.land import (
    DivisionKey,
    DivisionTarget,
    land_division_matches_raw,
    land_division_targets,
    land_matches_raw,
)
from tt_stats.uk.matches import pending_matches
from tt_stats.uk.nationals_events import pending_nationals_events
from tt_stats.uk.nationals_land import (
    NationalsEventKey,
    NationalsEventTarget,
    NationalsMatchCardKey,
    land_nationals_event_targets,
    land_nationals_events_raw,
    land_nationals_match_cards_raw,
    land_nationals_official_results_raw,
)
from tt_stats.uk.nationals_matches import pending_nationals_match_cards
from tt_stats.uk.nationals_results import pending_nationals_official_results

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _div_target(
    *,
    division_id: int,
    competition_id: int = 3074,
    group: str = "senior_premier",
    season: str = "2025-2026",
    start_year: int = 2025,
    is_archived: bool = True,
    is_current_season: bool = False,
) -> DivisionTarget:
    return DivisionTarget(
        division_id=division_id,
        competition_id=competition_id,
        competition_group=group,  # type: ignore[arg-type]
        season=season,
        season_start_year=start_year,
        competition_name=f"Senior British Club League {season}",
        division_name="Premier Division",
        division_stage="regular",
        is_archived=is_archived,
        is_current_season=is_current_season,
        raw_competition={"id": competition_id},
        raw_division={"id": division_id},
    )


def test_uk_division_landing_empty_overwrite_guard_and_pending_queue(
    db_connection: Connection[Any],
) -> None:
    """Settled archived divisions exit pending; empty downloads never overwrite."""
    land_division_targets(
        db_connection,
        [
            _div_target(
                division_id=8606,
                season="2025-2026",
                start_year=2025,
                is_archived=True,
                is_current_season=False,
            ),
            _div_target(
                division_id=12800,
                competition_id=4527,
                season="2026-2027",
                start_year=2026,
                is_archived=False,
                is_current_season=True,
            ),
        ],
        current_season_start_year=2026,
    )

    queued = pending_divisions(db_connection)
    assert [(k.division_id, r) for k, r in queued] == [
        (12800, "new"),
        (8606, "new"),
    ]

    key_old = DivisionKey(
        division_id=8606,
        competition_id=3074,
        competition_group="senior_premier",
        season="2025-2026",
        season_start_year=2025,
    )
    now = datetime.now(tz=UTC)
    old_payload = {
        "results": {
            "matches": [
                {
                    "id": 892888,
                    "divisionId": 8606,
                    "date": "2026-04-12T12:30:00Z",
                    "updated": "2026-04-12T16:10:00Z",
                    "home": {"teamId": 64516, "score": 5},
                    "away": {"teamId": 64514, "score": 2},
                },
                # Withdrawn team bye (teamId=None) must never enter matches_pending.
                {
                    "id": 362291,
                    "divisionId": 8606,
                    "date": "2026-04-12T12:30:00Z",
                    "home": {"teamId": None, "name": "Team withdrawn", "score": None},
                    "away": {"teamId": 64514, "score": None},
                },
            ]
        },
        "upcoming": {"matches": []},
    }
    blocked = land_division_matches_raw(
        db_connection,
        FetchSummary(
            key=key_old,
            status_code=200,
            received_count=2,
            payload_sha256=_SHA_A,
            fetched_at=now,
            reason="new",
            error=None,
        ),
        old_payload,
    )
    assert blocked == []

    # Empty download (received_count=0) must NOT replace real landed data.
    blocked_empty = land_division_matches_raw(
        db_connection,
        FetchSummary(
            key=key_old,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=5),
            reason="manual",
            error=None,
        ),
        {"results": {"matches": []}, "upcoming": {"matches": []}},
    )
    assert blocked_empty == [key_old]
    row = db_connection.execute(
        "SELECT received_count, payload_sha256 FROM ingest_uk.division_matches_raw "
        "WHERE division_id = 8606;"
    ).fetchone()
    assert row == {"received_count": 2, "payload_sha256": _SHA_A}

    # Archived 8606 with 0 upcoming now settles out of divisions_pending; 12800 remains.
    queued_after = pending_divisions(db_connection)
    assert [(k.division_id, r) for k, r in queued_after] == [(12800, "new")]

    # Putting 12800 on cooldown hides it from divisions_pending.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_UK_DIVISION_MATCHES,
            entity_key="12800",
            status=STATUS_FAILED,
            started_at=now,
            http_status=500,
            error="boom",
        ),
        schema="ingest_uk",
    )
    assert pending_divisions(db_connection) == []


def test_uk_matches_pending_excludes_withdrawn_and_tracks_updates(
    db_connection: Connection[Any],
) -> None:
    """Real ties queue; withdrawn ties are skipped; score updates re-queue."""
    land_division_targets(
        db_connection,
        [_div_target(division_id=8606, is_current_season=True)],
        current_season_start_year=2025,
    )
    key_div = DivisionKey(
        division_id=8606,
        competition_id=3074,
        competition_group="senior_premier",
        season="2025-2026",
        season_start_year=2025,
    )
    old_date = (date.today() - timedelta(days=30)).isoformat()
    now = datetime.now(tz=UTC)
    land_division_matches_raw(
        db_connection,
        FetchSummary(
            key=key_div,
            status_code=200,
            received_count=2,
            payload_sha256=_SHA_A,
            fetched_at=now,
            reason="new",
            error=None,
        ),
        {
            "results": {
                "matches": [
                    {
                        "id": 892888,
                        "divisionId": 8606,
                        "date": f"{old_date}T12:30:00Z",
                        "updated": f"{old_date}T16:00:00Z",
                        "home": {"teamId": 64516, "score": 5},
                        "away": {"teamId": 64514, "score": 2},
                    },
                    {
                        "id": 362291,
                        "divisionId": 8606,
                        "date": f"{old_date}T12:30:00Z",
                        "home": {"teamId": None, "score": None},
                        "away": {"teamId": 64514, "score": None},
                    },
                ]
            },
            "upcoming": {"matches": []},
        },
    )

    pending = pending_matches(db_connection)
    assert [(k.match_id, r) for k, r in pending] == [(892888, "new")]

    match_key = pending[0][0]
    card_payload = {
        "match": {"id": 892888},
        "sets": [{"id": 8994908, "homeScore": 3, "awayScore": 0}],
        "players": [{"userId": "u1"}],
    }
    assert (
        land_matches_raw(
            db_connection,
            FetchSummary(
                key=match_key,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_A,
                fetched_at=now,
                reason="new",
                error=None,
            ),
            card_payload,
        )
        == []
    )
    # Historical tie fetched after its 7-day grace window settles permanently.
    assert pending_matches(db_connection) == []

    # Empty overwrite must be blocked on matches_raw.
    blocked = land_matches_raw(
        db_connection,
        FetchSummary(
            key=match_key,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=1),
            reason="manual",
            error=None,
        ),
        {"match": {"id": 892888}, "sets": [], "players": []},
    )
    assert blocked == [match_key]

    # Updating the division score re-queues the tie as score_updated once.
    land_division_matches_raw(
        db_connection,
        FetchSummary(
            key=key_div,
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=2),
            reason="active_season",
            error=None,
        ),
        {
            "results": {
                "matches": [
                    {
                        "id": 892888,
                        "divisionId": 8606,
                        "date": f"{old_date}T12:30:00Z",
                        "updated": f"{old_date}T17:00:00Z",
                        "home": {"teamId": 64516, "score": 4},
                        "away": {"teamId": 64514, "score": 3},
                    }
                ]
            },
            "upcoming": {"matches": []},
        },
    )
    requeued = pending_matches(db_connection)
    assert [(k.match_id, r) for k, r in requeued] == [(892888, "score_updated")]

    # A failed match card attempt triggers cooldown backoff.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_UK_MATCH_CARD,
            entity_key="892888",
            status=STATUS_FAILED,
            started_at=now,
            http_status=500,
            error="transient",
        ),
        schema="ingest_uk",
    )
    assert pending_matches(db_connection) == []


def test_uk_nationals_landing_dedup_empty_guards_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    """Nationals pending views dedupe codes, guard empties, and respect cooldowns."""
    land_nationals_event_targets(
        db_connection,
        [
            NationalsEventTarget(
                event_id=6005,
                event_year=2023,
                event_label="English Senior National Championships 2023",
                is_active=False,
            ),
            NationalsEventTarget(
                event_id=6014,
                event_year=2026,
                event_label="English Senior National Championships 2026",
                is_active=True,
            ),
        ],
    )

    assert [(k.event_id, r) for k, r in pending_nationals_events(db_connection)] == [
        (6014, "new"),
        (6005, "new"),
    ]
    assert [
        (k.event_id, r) for k, r in pending_nationals_official_results(db_connection)
    ] == [(6014, "new"), (6005, "new")]

    now = datetime.now(tz=UTC)
    key_6005 = NationalsEventKey(event_id=6005, event_year=2023)
    assert (
        land_nationals_events_raw(
            db_connection,
            FetchSummary(
                key=key_6005,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_A,
                fetched_at=now,
                reason="new",
                error=None,
            ),
            [{"eventId": 6005, "eventName": "Senior National Championships 2023"}],
        )
        == []
    )
    # Empty GetEventName must never overwrite existing non-empty data.
    assert land_nationals_events_raw(
        db_connection,
        FetchSummary(
            key=key_6005,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=1),
            reason="manual",
            error=None,
        ),
        [],
    ) == [key_6005]
    # Settled historical 6005 leaves pending; active 6014 stays pending.
    assert [(k.event_id, r) for k, r in pending_nationals_events(db_connection)] == [
        (6014, "new")
    ]

    # Cooldown hides 6014 from nationals_events_pending.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_UK_NATIONALS_EVENT_NAME,
            entity_key="6014",
            status=STATUS_FAILED,
            started_at=now,
            http_status=500,
            error="upstream down",
        ),
        schema="ingest_uk",
    )
    assert pending_nationals_events(db_connection) == []

    # Land GetOfficialResult for 6005 containing duplicate documentCode entries.
    doc_code = "TTEMSINGLES-----------FNL-000100----------"
    results_payload = [
        {
            "id": 1001,
            "eventId": "6005",
            "documentCode": doc_code,
            "subEventType": "Men Singles",
            "fullResults": "OFFICIAL",
        },
        {
            "id": 1005,
            "eventId": "6005",
            "documentCode": doc_code,
            "subEventType": "Men Singles",
            "fullResults": "OFFICIAL",
        },
    ]
    assert (
        land_nationals_official_results_raw(
            db_connection,
            FetchSummary(
                key=key_6005,
                status_code=200,
                received_count=2,
                payload_sha256=_SHA_A,
                fetched_at=now,
                reason="new",
                error=None,
            ),
            results_payload,
        )
        == []
    )
    # Empty GetOfficialResult overwrite is blocked.
    assert land_nationals_official_results_raw(
        db_connection,
        FetchSummary(
            key=key_6005,
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=1),
            reason="manual",
            error=None,
        ),
        [],
    ) == [key_6005]
    # Cooldown hides 6014 from nationals_official_results_pending.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_UK_NATIONALS_OFFICIAL_RESULTS,
            entity_key="6014",
            status=STATUS_FAILED,
            started_at=now,
            http_status=503,
            error="transient",
        ),
        schema="ingest_uk",
    )
    assert pending_nationals_official_results(db_connection) == []

    # Duplicate documentCodes deduplicate to 1 pending card with max id=1005.
    pending_cards = pending_nationals_match_cards(db_connection)
    assert len(pending_cards) == 1
    card_key, card_reason = pending_cards[0]
    assert card_key.event_id == 6005
    assert card_key.document_code == doc_code
    assert card_key.official_result_id == 1005
    assert card_reason == "new"

    card_payload = {
        "eventId": "6005",
        "documentCode": doc_code,
        "resultStatus": "OFFICIAL",
        "resultOverallScores": "4-2",
        "resultsGameScores": "11-8,8-11,11-6,11-7,9-11,11-5,0-0",
        "competitiors": [
            {"competitiorId": "9293", "competitiorName": "JARVIS Tom"},
            {"competitiorId": "2301", "competitiorName": "WALKER Sam"},
        ],
    }
    assert (
        land_nationals_match_cards_raw(
            db_connection,
            FetchSummary(
                key=card_key,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_A,
                fetched_at=now,
                reason="new",
                error=None,
            ),
            card_payload,
        )
        == []
    )
    # Landed card settles permanently out of nationals_match_cards_pending.
    assert pending_nationals_match_cards(db_connection) == []

    # Empty match card must not overwrite landed data.
    assert land_nationals_match_cards_raw(
        db_connection,
        FetchSummary(
            key=NationalsMatchCardKey(
                event_id=6005,
                document_code=doc_code,
                event_year=2023,
            ),
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_B,
            fetched_at=now + timedelta(minutes=2),
            reason="manual",
            error=None,
        ),
        {},
    ) == [NationalsMatchCardKey(event_id=6005, document_code=doc_code, event_year=2023)]

    # Higher official_result_id re-queues as result_updated.
    assert (
        land_nationals_official_results_raw(
            db_connection,
            FetchSummary(
                key=key_6005,
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_B,
                fetched_at=now + timedelta(minutes=3),
                reason="manual",
                error=None,
            ),
            [
                {
                    "id": 2000,
                    "eventId": "6005",
                    "documentCode": doc_code,
                    "subEventType": "Men Singles",
                    "fullResults": "OFFICIAL",
                }
            ],
        )
        == []
    )
    requeued = pending_nationals_match_cards(db_connection)
    assert [(k.document_code, k.official_result_id, r) for k, r in requeued] == [
        (doc_code, 2000, "result_updated")
    ]

    # Failure cooldown suppresses re-queued match card.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_UK_NATIONALS_MATCH_CARD,
            entity_key=f"6005:{doc_code}",
            status=STATUS_FAILED,
            started_at=now,
            http_status=500,
            error="transient",
        ),
        schema="ingest_uk",
    )
    assert pending_nationals_match_cards(db_connection) == []
