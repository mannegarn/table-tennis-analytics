"""Integration tests: landing and weekly pending view for player_directory_raw."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_WTT_PLAYER_DIRECTORY,
    STATUS_SUCCEEDED,
    RunRecord,
    record_run,
)
from tt_stats.players.directory_collect import (
    FULL_SYNC_ENTITY_KEY,
    pending_directory_sync,
)
from tt_stats.players.land import land_player_directory_chunk

pytestmark = pytest.mark.integration

PLAYER_1 = 9_102_937
PLAYER_2 = 9_102_938


def _page_payload(players: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "Version": "0.1.0",
        "Source": "ITTF/WTT",
        "StatusCode": 200,
        "Result": players,
    }


def _summary(
    page: int,
    payload: dict[str, Any],
    *,
    received_count: int,
) -> FetchSummary[int]:
    body = json.dumps(payload).encode("utf-8")
    return FetchSummary(
        key=page,
        status_code=200,
        received_count=received_count,
        payload_sha256=hashlib.sha256(body).hexdigest(),
        fetched_at=datetime.now(tz=UTC),
        error=None,
        reason="new",
    )


def test_land_directory_chunk_upserts_dedupes_and_ignores_empty_pages(
    db_connection: Connection[Any],
) -> None:
    page_1 = _page_payload(
        [
            {"IttfId": str(PLAYER_1), "PlayerName": "Svetlana GANINA", "Gender": "F"},
            {"IttfId": str(PLAYER_2), "PlayerName": "Old Name", "Gender": "M"},
        ]
    )
    # PLAYER_2 also appears on page 2 (page boundary shift): later row wins cleanly.
    page_2 = _page_payload(
        [
            {"IttfId": str(PLAYER_2), "PlayerName": "Updated Name", "Gender": "M"},
        ]
    )
    page_3_empty = _page_payload([])

    land_player_directory_chunk(
        db_connection,
        [
            (_summary(1, page_1, received_count=2), page_1),
            (_summary(2, page_2, received_count=1), page_2),
            (_summary(3, page_3_empty, received_count=0), page_3_empty),
        ],
    )
    # Re-landing an empty page must never erase existing rows.
    land_player_directory_chunk(
        db_connection,
        [(_summary(1, page_3_empty, received_count=0), page_3_empty)],
    )

    rows = db_connection.execute(
        """
        SELECT
            player_id,
            page_number,
            payload ->> 'PlayerName' AS player_name
        FROM ingest_wtt.player_directory_raw
        ORDER BY player_id;
        """
    ).fetchall()
    assert rows == [
        {
            "player_id": PLAYER_1,
            "page_number": 1,
            "player_name": "Svetlana GANINA",
        },
        {
            "player_id": PLAYER_2,
            "page_number": 2,
            "player_name": "Updated Name",
        },
    ]


def test_player_directory_pending_weekly_monday_reset_lifecycle(
    db_connection: Connection[Any],
) -> None:
    # 1. Empty table -> due with reason='new'.
    pending = pending_directory_sync(db_connection)
    assert pending is not None
    assert pending.reason == "new"
    assert pending.existing_players == 0

    # 2. Rows landed without a succeeded full_sync run -> due with reason='incomplete'.
    page_1 = _page_payload(
        [{"IttfId": str(PLAYER_1), "PlayerName": "Svetlana GANINA", "Gender": "F"}]
    )
    land_player_directory_chunk(
        db_connection,
        [(_summary(1, page_1, received_count=1), page_1)],
    )
    pending = pending_directory_sync(db_connection)
    assert pending is not None
    assert pending.reason == "incomplete"
    assert pending.existing_players == 1

    # 3. Full sync succeeded this week -> nothing pending.
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_WTT_PLAYER_DIRECTORY,
            entity_key=FULL_SYNC_ENTITY_KEY,
            status=STATUS_SUCCEEDED,
            started_at=datetime.now(tz=UTC) - timedelta(seconds=30),
            http_status=200,
            received_count=1,
        ),
        schema="ingest_wtt",
    )
    assert pending_directory_sync(db_connection) is None

    # 4. Move that run before Monday 00:00 UTC -> due with reason='weekly'.
    db_connection.execute(
        """
        UPDATE ingest_wtt.ingest_runs
        SET
            started_at = date_trunc('week', CURRENT_TIMESTAMP AT TIME ZONE 'UTC')
                AT TIME ZONE 'UTC' - interval '2 minutes',
            finished_at = date_trunc('week', CURRENT_TIMESTAMP AT TIME ZONE 'UTC')
                AT TIME ZONE 'UTC' - interval '1 minute'
        WHERE endpoint = %s AND entity_key = %s;
        """,
        (ENDPOINT_WTT_PLAYER_DIRECTORY, FULL_SYNC_ENTITY_KEY),
    )
    pending = pending_directory_sync(db_connection)
    assert pending is not None
    assert pending.reason == "weekly"
    assert pending.existing_players == 1
