"""Integration tests for the TTBL click-TT fallback table, view, and lander."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection
from psycopg.types.json import Jsonb

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_CLICKTT_MATCH
from tt_stats.ttbl.clicktt_fallback import pending_stubs
from tt_stats.ttbl.land import ClickTtMatchKey, land_clicktt_matches_chunk

pytestmark = pytest.mark.integration

_SHA_A = hashlib.sha256(b"payload-a").hexdigest()
_SHA_B = hashlib.sha256(b"payload-b").hexdigest()
_GROUP_PATH = "/click-tt/DTTB/23--24/ligen/TTBL_Play-offs/gruppe/444482"


def _insert_match(
    conn: Connection[Any],
    match_id: str,
    *,
    received_count: int = 0,
    match_state: str = "Finished",
    season: str = "2023-2024",
    competition: str = "bundesliga",
    time_stamp: object = 1716213600,
) -> None:
    payload = {
        "id": match_id,
        "matchState": match_state,
        "homeTeam": {"name": "TSV Bad Königshofen"},
        "awayTeam": {"name": "Borussia Düsseldorf"},
        "timeStamp": time_stamp,
        "games": [],
    }
    conn.execute(
        """
        INSERT INTO ingest_ttbl.matches_raw (
            match_id, competition, season, gameday_index, match_state, payload,
            http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, 23, %s, %s, 200, %s, %s, now());
        """,
        (
            match_id,
            competition,
            season,
            match_state,
            Jsonb(payload),
            received_count,
            _SHA_A,
        ),
    )


def _insert_failed_run(conn: Connection[Any], entity_key: str, endpoint: str) -> None:
    finished = datetime.now(tz=UTC) - timedelta(minutes=10)
    conn.execute(
        """
        INSERT INTO ingest_ttbl.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, error
        )
        VALUES (%s, %s, 'failed', %s, %s, 'boom');
        """,
        (endpoint, entity_key, finished, finished),
    )


def _key(meeting_id: str, ttbl_match_id: str) -> ClickTtMatchKey:
    return ClickTtMatchKey(
        meeting_id=meeting_id,
        ttbl_match_id=ttbl_match_id,
        competition="bundesliga",
        season="2023-2024",
        gameday_index=23,
        group_id="444482",
        group_path=_GROUP_PATH,
    )


def _summary(
    key: ClickTtMatchKey, received_count: int, sha: str = _SHA_A
) -> FetchSummary[ClickTtMatchKey]:
    return FetchSummary(
        key=key,
        status_code=200,
        received_count=received_count,
        payload_sha256=sha,
        fetched_at=datetime.now(tz=UTC),
        error=None,
        reason="missing_rubbers",
    )


def test_clicktt_pending_view_selects_only_empty_unfilled_finished_ties(
    db_connection: Connection[Any],
) -> None:
    _insert_match(db_connection, "empty-stub")
    _insert_match(db_connection, "populated", received_count=5)
    _insert_match(db_connection, "not-finished", match_state="Live")
    _insert_match(db_connection, "already-filled")
    _insert_match(db_connection, "cooldown")
    _insert_match(db_connection, "other-endpoint-failure")
    _insert_match(db_connection, "bad-timestamp", time_stamp="soon", season="2022-2023")

    land_clicktt_matches_chunk(
        db_connection,
        [(_summary(_key("14607634", "already-filled"), 4), {"meetingReport": {}})],
    )
    _insert_failed_run(db_connection, "cooldown", ENDPOINT_TTBL_CLICKTT_MATCH)
    # A failure on the ttbl.de match endpoint must not hide the click-TT queue.
    _insert_failed_run(db_connection, "other-endpoint-failure", "ttbl_match")

    rows = db_connection.execute(
        """
        SELECT *
        FROM ingest_ttbl.clicktt_matches_pending
        ORDER BY match_id;
        """
    ).fetchall()
    by_id = {row["match_id"]: row for row in rows}

    assert set(by_id) == {"bad-timestamp", "empty-stub", "other-endpoint-failure"}
    stub = by_id["empty-stub"]
    assert stub["competition"] == "bundesliga"
    assert stub["season"] == "2023-2024"
    assert stub["gameday_index"] == 23
    assert stub["home_team_name"] == "TSV Bad Königshofen"
    assert stub["away_team_name"] == "Borussia Düsseldorf"
    assert stub["start_unix_seconds"] == 1716213600
    assert stub["reason"] == "missing_rubbers"
    assert by_id["bad-timestamp"]["start_unix_seconds"] is None

    assert [s.match_id for s in pending_stubs(db_connection)] == [
        "empty-stub",
        "other-endpoint-failure",
        "bad-timestamp",
    ]
    filtered = pending_stubs(db_connection, seasons=["2022-2023"])
    assert [s.match_id for s in filtered] == ["bad-timestamp"]
    assert filtered[0].start_unix_seconds is None


def test_land_clicktt_matches_chunk_blocks_empty_overwrite(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl.land")
    key = _key("14607634", "340f6cac")

    assert land_clicktt_matches_chunk(db_connection, []) == []
    assert (
        land_clicktt_matches_chunk(
            db_connection, [(_summary(key, 4), {"version": "full"})]
        )
        == []
    )

    blocked = land_clicktt_matches_chunk(
        db_connection, [(_summary(key, 0, _SHA_B), {"version": "empty"})]
    )
    assert blocked == [key]
    assert any(
        r.getMessage() == "ttbl_clicktt_match_empty_overwrite_blocked"
        for r in caplog.records
    )

    row = db_connection.execute(
        """
        SELECT
            ttbl_match_id, competition, season, gameday_index, group_id,
            group_path, payload, received_count, payload_sha256
        FROM ingest_ttbl.clicktt_matches_raw
        WHERE meeting_id = '14607634';
        """
    ).fetchone()
    assert row is not None
    assert row["payload"] == {"version": "full"}
    assert row["received_count"] == 4
    assert row["payload_sha256"] == _SHA_A
    assert row["ttbl_match_id"] == "340f6cac"
    assert row["group_id"] == "444482"
    assert row["group_path"] == _GROUP_PATH

    # A populated payload still replaces a populated one.
    assert (
        land_clicktt_matches_chunk(
            db_connection, [(_summary(key, 5, _SHA_B), {"version": "newer"})]
        )
        == []
    )
    newer = db_connection.execute(
        """
        SELECT payload, received_count
        FROM ingest_ttbl.clicktt_matches_raw
        WHERE meeting_id = '14607634';
        """
    ).fetchone()
    assert newer is not None
    assert newer["payload"] == {"version": "newer"}
    assert newer["received_count"] == 5

    # An empty first landing may later be replaced by a populated one.
    other = _key("14607635", "2bd32389")
    land_clicktt_matches_chunk(db_connection, [(_summary(other, 0), {"v": 0})])
    assert (
        land_clicktt_matches_chunk(db_connection, [(_summary(other, 3), {"v": 1})])
        == []
    )


def test_clicktt_matches_raw_constraints(db_connection: Connection[Any]) -> None:
    land_clicktt_matches_chunk(
        db_connection, [(_summary(_key("1", "ttbl-1"), 3), {"v": 1})]
    )

    # One TTBL tie can only be filled by one click-TT meeting.
    with pytest.raises(psycopg.errors.UniqueViolation):
        land_clicktt_matches_chunk(
            db_connection, [(_summary(_key("2", "ttbl-1"), 3), {"v": 2})]
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ttbl.clicktt_matches_raw (
                meeting_id, ttbl_match_id, competition, season, gameday_index,
                group_id, group_path, payload, http_status, payload_sha256,
                fetched_at
            )
            VALUES (
                '3', 'ttbl-3', 'cup', '2023-2024', 1, '444482', '/p', '{}',
                200, %s, now()
            );
            """,
            (_SHA_A,),
        )

    bad = ClickTtMatchKey("4", "ttbl-4", "bundesliga", "2023-2024", 0, "g", "/p")
    with pytest.raises(ValueError, match="gameday_index"):
        land_clicktt_matches_chunk(db_connection, [(_summary(bad, 1), {})])
