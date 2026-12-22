"""Integration tests for ``ingest_ettu`` tables, pending views, and cooldowns."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64


def _utc_today(conn: Connection[Any]) -> date:
    """Read PostgreSQL's own UTC date so boundary tests never drift across midnight."""
    row = conn.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert row is not None
    return row["today"]


def _insert_event_target(
    conn: Connection[Any],
    *,
    event_id: int,
    competition_family: str = "europe_top_16",
    event_name: str = "2026 CCB Europe Top16 Cup",
    event_type: str | None = "T",
    event_status: int = 15,
    start_date: date,
    end_date: date,
    raw_event: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ettu.event_targets (
            event_id,
            competition_family,
            event_name,
            event_type,
            event_status,
            start_date,
            end_date,
            raw_event
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb);
        """,
        (
            event_id,
            competition_family,
            event_name,
            event_type,
            event_status,
            start_date,
            end_date,
            json.dumps(raw_event or {"id": event_id, "name": event_name}),
        ),
    )


def _insert_category_target(
    conn: Connection[Any],
    *,
    event_category_id: int,
    event_id: int,
    category_abbr: str | None = "MS",
    category_name: str = "Men's Singles",
    participant_type_id: int | None = 1,
    gender_id: int | None = 1,
    raw_category: dict[str, Any] | None = None,
    stages_json: list[dict[str, Any]] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ettu.category_targets (
            event_category_id,
            event_id,
            category_abbr,
            category_name,
            participant_type_id,
            gender_id,
            raw_category,
            stages_json
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb);
        """,
        (
            event_category_id,
            event_id,
            category_abbr,
            category_name,
            participant_type_id,
            gender_id,
            json.dumps(raw_category or {"id": event_category_id}),
            json.dumps(stages_json or []),
        ),
    )


def _insert_category_matches_raw(
    conn: Connection[Any],
    *,
    event_category_id: int,
    event_id: int,
    payload: list[dict[str, Any]] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 1,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ettu.category_matches_raw (
            event_category_id,
            event_id,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            event_category_id,
            event_id,
            json.dumps(payload if payload is not None else [{"id": 1}]),
            http_status,
            received_count,
            sha256,
            fetched_at,
        ),
    )


def _insert_event_participants_raw(
    conn: Connection[Any],
    *,
    event_id: int,
    payload: dict[str, Any] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 1,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ettu.event_participants_raw (
            event_id,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            event_id,
            json.dumps(
                payload
                if payload is not None
                else {"code": 200, "data": {"count": 1, "participants": [{"id": 1}]}}
            ),
            http_status,
            received_count,
            sha256,
            fetched_at,
        ),
    )


def _insert_run(
    conn: Connection[Any],
    *,
    endpoint: str,
    entity_key: str,
    status: str,
    finished_at: datetime,
    started_at: datetime | None = None,
) -> None:
    start = started_at or (finished_at - timedelta(seconds=1))
    conn.execute(
        """
        INSERT INTO ingest_ettu.ingest_runs (
            endpoint,
            entity_key,
            status,
            started_at,
            finished_at,
            http_status,
            received_count,
            payload_sha256,
            error
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
        """,
        (
            endpoint,
            entity_key,
            status,
            start,
            finished_at,
            200 if status == "succeeded" else 503,
            1 if status == "succeeded" else 0,
            _SHA_A if status == "succeeded" else None,
            None if status == "succeeded" else "transient error",
        ),
    )


def test_category_matches_pending_lifecycle_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)

    # 1. Draft starting in 8 days (outside start_date - 7) -> skipped.
    _insert_event_target(
        db_connection,
        event_id=101,
        event_status=1,
        start_date=today + timedelta(days=8),
        end_date=today + timedelta(days=12),
    )
    _insert_category_target(db_connection, event_category_id=1001, event_id=101)

    # 2. Draft starting in exactly 7 days -> pending 'new'.
    _insert_event_target(
        db_connection,
        event_id=102,
        event_status=1,
        start_date=today + timedelta(days=7),
        end_date=today + timedelta(days=10),
    )
    _insert_category_target(db_connection, event_category_id=1002, event_id=102)

    # 3. Draft starting in 3 days already landed with 0 matches -> 'active_window'
    #    (not 'ongoing') with previous_received_count = 0.
    draft_fetched = now - timedelta(hours=2)
    _insert_event_target(
        db_connection,
        event_id=103,
        event_status=1,
        start_date=today + timedelta(days=3),
        end_date=today + timedelta(days=6),
    )
    _insert_category_target(db_connection, event_category_id=1003, event_id=103)
    _insert_category_matches_raw(
        db_connection,
        event_category_id=1003,
        event_id=103,
        payload=[],
        received_count=0,
        fetched_at=draft_fetched,
    )

    # 4. Ongoing event (status=13) already landed -> stays pending 'ongoing'.
    ongoing_fetched = now - timedelta(hours=1)
    _insert_event_target(
        db_connection,
        event_id=104,
        competition_family="champions_league_men",
        event_type="L",
        event_status=13,
        start_date=today - timedelta(days=30),
        end_date=today + timedelta(days=60),
    )
    _insert_category_target(db_connection, event_category_id=1004, event_id=104)
    _insert_category_matches_raw(
        db_connection,
        event_category_id=1004,
        event_id=104,
        received_count=12,
        fetched_at=ongoing_fetched,
    )

    # 5. Completed event ending exactly 7 days ago -> still 'post_event_window'.
    window_fetched = now - timedelta(hours=3)
    _insert_event_target(
        db_connection,
        event_id=105,
        event_status=15,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=7),
    )
    _insert_category_target(db_connection, event_category_id=1005, event_id=105)
    _insert_category_matches_raw(
        db_connection,
        event_category_id=1005,
        event_id=105,
        received_count=21,
        fetched_at=window_fetched,
    )

    # 6. Completed event ending 8 days ago fetched on end_date+7 23:59:59 UTC
    #    -> still 'stale_after_end' (exact aligned boundary).
    end_106 = today - timedelta(days=8)
    stale_fetched = datetime(
        (end_106 + timedelta(days=7)).year,
        (end_106 + timedelta(days=7)).month,
        (end_106 + timedelta(days=7)).day,
        23,
        59,
        59,
        tzinfo=UTC,
    )
    _insert_event_target(
        db_connection,
        event_id=106,
        event_status=15,
        start_date=end_106 - timedelta(days=4),
        end_date=end_106,
    )
    _insert_category_target(db_connection, event_category_id=1006, event_id=106)
    _insert_category_matches_raw(
        db_connection,
        event_category_id=1006,
        event_id=106,
        received_count=42,
        fetched_at=stale_fetched,
    )

    # 7. Completed event ending 8 days ago fetched at end_date+8 00:00 UTC -> settled.
    settled_fetched = datetime(
        (end_106 + timedelta(days=8)).year,
        (end_106 + timedelta(days=8)).month,
        (end_106 + timedelta(days=8)).day,
        0,
        0,
        0,
        tzinfo=UTC,
    )
    _insert_event_target(
        db_connection,
        event_id=107,
        event_status=15,
        start_date=end_106 - timedelta(days=4),
        end_date=end_106,
    )
    _insert_category_target(db_connection, event_category_id=1007, event_id=107)
    _insert_category_matches_raw(
        db_connection,
        event_category_id=1007,
        event_id=107,
        fetched_at=settled_fetched,
    )

    # 8. Past abandoned draft / cancelled statuses (1, 12, 16) fetched after
    #    window_end -> settled (do NOT stay pending forever as 'ongoing').
    for idx, status_code in enumerate((1, 12, 16), start=108):
        _insert_event_target(
            db_connection,
            event_id=idx,
            event_status=status_code,
            start_date=today - timedelta(days=40),
            end_date=today - timedelta(days=35),
        )
        _insert_category_target(
            db_connection, event_category_id=1000 + idx, event_id=idx
        )
        _insert_category_matches_raw(
            db_connection,
            event_category_id=1000 + idx,
            event_id=idx,
            fetched_at=now - timedelta(days=10),
        )

    # 9. Inverted upstream dates (end_date < start_date): GREATEST(start_date, end_date)
    #    keeps the event inside its active/post-event window instead of crashing.
    inv_fetched = now - timedelta(hours=4)
    _insert_event_target(
        db_connection,
        event_id=111,
        event_status=15,
        start_date=today - timedelta(days=2),
        end_date=today - timedelta(days=20),
    )
    _insert_category_target(db_connection, event_category_id=1011, event_id=111)
    _insert_category_matches_raw(
        db_connection,
        event_category_id=1011,
        event_id=111,
        received_count=5,
        fetched_at=inv_fetched,
    )

    rows = db_connection.execute(
        """
        SELECT event_category_id, reason, fetched_at, previous_received_count
        FROM ingest_ettu.category_matches_pending
        ORDER BY event_category_id;
        """
    ).fetchall()
    assert rows == [
        {
            "event_category_id": 1002,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "event_category_id": 1003,
            "reason": "active_window",
            "fetched_at": draft_fetched,
            "previous_received_count": 0,
        },
        {
            "event_category_id": 1004,
            "reason": "ongoing",
            "fetched_at": ongoing_fetched,
            "previous_received_count": 12,
        },
        {
            "event_category_id": 1005,
            "reason": "post_event_window",
            "fetched_at": window_fetched,
            "previous_received_count": 21,
        },
        {
            "event_category_id": 1006,
            "reason": "stale_after_end",
            "fetched_at": stale_fetched,
            "previous_received_count": 42,
        },
        {
            "event_category_id": 1011,
            "reason": "post_event_window",
            "fetched_at": inv_fetched,
            "previous_received_count": 5,
        },
    ]

    # Non-UTC session TimeZone must produce identical UTC boundary results.
    with db_connection.transaction():
        db_connection.execute("SET LOCAL TIME ZONE 'America/Los_Angeles';")
        tz_rows = db_connection.execute(
            """
            SELECT event_category_id, reason
            FROM ingest_ettu.category_matches_pending
            ORDER BY event_category_id;
            """
        ).fetchall()
    assert tz_rows == [
        {"event_category_id": r["event_category_id"], "reason": r["reason"]}
        for r in rows
    ]

    # Cooldown on ettu_category_matches suppresses 1004; participants failure does not.
    _insert_run(
        db_connection,
        endpoint="ettu_category_matches",
        entity_key="1004",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="1002",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    suppressed = db_connection.execute(
        """
        SELECT event_category_id
        FROM ingest_ettu.category_matches_pending
        ORDER BY event_category_id;
        """
    ).fetchall()
    assert [r["event_category_id"] for r in suppressed] == [
        1002,
        1003,
        1005,
        1006,
        1011,
    ]

    # Newer succeeded run clears the cooldown.
    _insert_run(
        db_connection,
        endpoint="ettu_category_matches",
        entity_key="1004",
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    recovered = db_connection.execute(
        """
        SELECT event_category_id
        FROM ingest_ettu.category_matches_pending
        ORDER BY event_category_id;
        """
    ).fetchall()
    assert [r["event_category_id"] for r in recovered] == [
        1002,
        1003,
        1004,
        1005,
        1006,
        1011,
    ]


def test_event_participants_pending_lifecycle_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)

    # Far-future draft -> skipped.
    _insert_event_target(
        db_connection,
        event_id=201,
        event_status=1,
        start_date=today + timedelta(days=8),
        end_date=today + timedelta(days=12),
    )
    # Soon-starting draft -> pending 'new'.
    _insert_event_target(
        db_connection,
        event_id=202,
        event_status=1,
        start_date=today + timedelta(days=7),
        end_date=today + timedelta(days=10),
    )
    # Ongoing event already fetched -> pending 'ongoing'.
    ongoing_ts = now - timedelta(hours=2)
    _insert_event_target(
        db_connection,
        event_id=203,
        event_status=13,
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=40),
    )
    _insert_event_participants_raw(
        db_connection, event_id=203, received_count=25, fetched_at=ongoing_ts
    )
    # Completed event in active window (end_date >= today) -> 'active_window'.
    active_ts = now - timedelta(hours=1)
    _insert_event_target(
        db_connection,
        event_id=204,
        event_status=15,
        start_date=today - timedelta(days=2),
        end_date=today,
    )
    _insert_event_participants_raw(
        db_connection, event_id=204, received_count=32, fetched_at=active_ts
    )
    # Completed event in grace window (end_date = today - 7) -> 'post_event_window'.
    window_ts = now - timedelta(hours=3)
    _insert_event_target(
        db_connection,
        event_id=205,
        event_status=15,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=7),
    )
    _insert_event_participants_raw(
        db_connection, event_id=205, received_count=0, fetched_at=window_ts
    )
    # Completed event ending 8 days ago fetched on end_date+7 -> 'stale_after_end'.
    end_206 = today - timedelta(days=8)
    stale_ts = datetime(
        (end_206 + timedelta(days=7)).year,
        (end_206 + timedelta(days=7)).month,
        (end_206 + timedelta(days=7)).day,
        23,
        59,
        59,
        tzinfo=UTC,
    )
    _insert_event_target(
        db_connection,
        event_id=206,
        event_status=15,
        start_date=end_206 - timedelta(days=3),
        end_date=end_206,
    )
    _insert_event_participants_raw(
        db_connection, event_id=206, received_count=16, fetched_at=stale_ts
    )
    # Completed old event settled -> excluded.
    _insert_event_target(
        db_connection,
        event_id=207,
        event_status=15,
        start_date=today - timedelta(days=40),
        end_date=today - timedelta(days=35),
    )
    _insert_event_participants_raw(
        db_connection,
        event_id=207,
        fetched_at=now - timedelta(days=5),
    )
    # Past cancelled event (status=16) settled -> excluded.
    _insert_event_target(
        db_connection,
        event_id=208,
        event_status=16,
        start_date=today - timedelta(days=40),
        end_date=today - timedelta(days=35),
    )
    _insert_event_participants_raw(
        db_connection,
        event_id=208,
        fetched_at=now - timedelta(days=5),
    )

    rows = db_connection.execute(
        """
        SELECT event_id, reason, fetched_at, previous_received_count
        FROM ingest_ettu.event_participants_pending
        ORDER BY event_id;
        """
    ).fetchall()
    assert rows == [
        {
            "event_id": 202,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "event_id": 203,
            "reason": "ongoing",
            "fetched_at": ongoing_ts,
            "previous_received_count": 25,
        },
        {
            "event_id": 204,
            "reason": "active_window",
            "fetched_at": active_ts,
            "previous_received_count": 32,
        },
        {
            "event_id": 205,
            "reason": "post_event_window",
            "fetched_at": window_ts,
            "previous_received_count": 0,
        },
        {
            "event_id": 206,
            "reason": "stale_after_end",
            "fetched_at": stale_ts,
            "previous_received_count": 16,
        },
    ]

    # Failure on ettu_event_participants suppresses 202; category failure does not.
    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="202",
        status="failed",
        finished_at=now - timedelta(minutes=15),
    )
    _insert_run(
        db_connection,
        endpoint="ettu_category_matches",
        entity_key="203",
        status="failed",
        finished_at=now - timedelta(minutes=15),
    )
    after_fail = db_connection.execute(
        "SELECT event_id FROM ingest_ettu.event_participants_pending ORDER BY event_id;"
    ).fetchall()
    assert [r["event_id"] for r in after_fail] == [203, 204, 205, 206]

    # Recovery via newer succeeded run brings 202 back immediately.
    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="202",
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    after_recover = db_connection.execute(
        "SELECT event_id FROM ingest_ettu.event_participants_pending ORDER BY event_id;"
    ).fetchall()
    assert [r["event_id"] for r in after_recover] == [202, 203, 204, 205, 206]


def test_ingest_run_cooldowns_backoff_expiry_and_reset(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)

    for count, expected_hours in ((1, 1), (2, 4), (3, 24), (4, 168), (5, 168)):
        key = f"cat_{count}"
        for idx in range(count):
            _insert_run(
                db_connection,
                endpoint="ettu_category_matches",
                entity_key=key,
                status="failed",
                finished_at=now - timedelta(minutes=10 - idx),
            )
        row = db_connection.execute(
            """
            SELECT failure_count, last_failed_at, retry_after
            FROM ingest_ettu.ingest_run_cooldowns
            WHERE endpoint = 'ettu_category_matches' AND entity_key = %s;
            """,
            (key,),
        ).fetchone()
        assert row is not None
        assert row["failure_count"] == count
        assert row["retry_after"] - row["last_failed_at"] == timedelta(
            hours=expected_hours
        )

    # Failures older than 7 days are ignored.
    _insert_run(
        db_connection,
        endpoint="ettu_category_matches",
        entity_key="old_fail",
        status="failed",
        finished_at=now - timedelta(days=8),
    )
    old_row = db_connection.execute(
        """
        SELECT 1 FROM ingest_ettu.ingest_run_cooldowns
        WHERE endpoint = 'ettu_category_matches' AND entity_key = 'old_fail';
        """
    ).fetchone()
    assert old_row is None

    # Expired cooldown (1 failure 2 hours ago -> 1h backoff already elapsed) re-enters.
    _insert_event_target(
        db_connection,
        event_id=401,
        event_status=15,
        start_date=today - timedelta(days=30),
        end_date=today - timedelta(days=25),
    )
    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="401",
        status="failed",
        finished_at=now - timedelta(hours=2),
    )
    reentered = db_connection.execute(
        "SELECT event_id FROM ingest_ettu.event_participants_pending;"
    ).fetchall()
    assert [r["event_id"] for r in reentered] == [401]

    # Succeeded run with the exact same finished_at clears an earlier failed run_id,
    # and a subsequent new failure resets failure_count back to 1.
    same_ts = now - timedelta(minutes=5)
    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="77",
        status="failed",
        finished_at=same_ts,
    )
    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="77",
        status="succeeded",
        finished_at=same_ts,
    )
    cleared = db_connection.execute(
        """
        SELECT 1
        FROM ingest_ettu.ingest_run_cooldowns
        WHERE endpoint = 'ettu_event_participants' AND entity_key = '77';
        """
    ).fetchone()
    assert cleared is None

    _insert_run(
        db_connection,
        endpoint="ettu_event_participants",
        entity_key="77",
        status="failed",
        finished_at=now - timedelta(minutes=1),
    )
    reset_row = db_connection.execute(
        """
        SELECT failure_count
        FROM ingest_ettu.ingest_run_cooldowns
        WHERE endpoint = 'ettu_event_participants' AND entity_key = '77';
        """
    ).fetchone()
    assert reset_row == {"failure_count": 1}


def test_ettu_table_constraints_reject_invalid_rows(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    _insert_event_target(
        db_connection,
        event_id=300,
        event_type="C",
        event_status=0,
        start_date=today,
        end_date=today - timedelta(days=1),
    )
    _insert_category_target(
        db_connection,
        event_category_id=3000,
        event_id=300,
        participant_type_id=0,
        gender_id=0,
    )

    # Bad competition family, blank name, blank event_type, negative status, non-object
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_event_target(
            db_connection,
            event_id=301,
            competition_family="europe_trophy",
            start_date=today,
            end_date=today,
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_event_target(
            db_connection,
            event_id=302,
            event_name="   ",
            start_date=today,
            end_date=today,
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_event_target(
            db_connection,
            event_id=303,
            event_type="  ",
            start_date=today,
            end_date=today,
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_event_target(
            db_connection,
            event_id=304,
            event_status=-1,
            start_date=today,
            end_date=today,
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.event_targets (
                event_id, competition_family, event_name, event_status,
                start_date, end_date, raw_event
            )
            VALUES (305, 'europe_top_16', 'Top 16', 15, %s, %s, '[]'::jsonb);
            """,
            (today, today),
        )

    # category_targets FK, blank name, negative enums, non-object raw, non-array stages
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        _insert_category_target(db_connection, event_category_id=999, event_id=999999)

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_category_target(
            db_connection, event_category_id=3001, event_id=300, category_name="   "
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_category_target(
            db_connection, event_category_id=3002, event_id=300, participant_type_id=-1
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_category_target(
            db_connection, event_category_id=3003, event_id=300, gender_id=-1
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.category_targets (
                event_category_id, event_id, category_name, raw_category, stages_json
            )
            VALUES (3004, 300, 'MS', '[]'::jsonb, '[]'::jsonb);
            """
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.category_targets (
                event_category_id, event_id, category_name, raw_category, stages_json
            )
            VALUES (3005, 300, 'MS', '{}'::jsonb, '{}'::jsonb);
            """
        )

    # category_matches_raw payload type, http_status, received_count, id
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.category_matches_raw (
                event_category_id, event_id, payload, http_status,
                received_count, payload_sha256, fetched_at
            )
            VALUES (3001, 300, '{}'::jsonb, 200, 1, %s, now());
            """,
            (_SHA_A,),
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_category_matches_raw(
            db_connection,
            event_category_id=3001,
            event_id=300,
            http_status=99,
            fetched_at=now,
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_category_matches_raw(
            db_connection,
            event_category_id=3001,
            event_id=300,
            received_count=-1,
            fetched_at=now,
        )

    # event_participants_raw payload type and SHA-256
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.event_participants_raw (
                event_id, payload, http_status,
                received_count, payload_sha256, fetched_at
            )
            VALUES (300, '[]'::jsonb, 200, 1, %s, now());
            """,
            (_SHA_A,),
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_event_participants_raw(
            db_connection,
            event_id=300,
            fetched_at=now,
            sha256="not-a-sha",
        )

    # ingest_runs status, window, http_status, received_count, sha256
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_run(
            db_connection,
            endpoint="ettu_category_matches",
            entity_key="1",
            status="pending",
            finished_at=now,
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_run(
            db_connection,
            endpoint="ettu_category_matches",
            entity_key="1",
            status="succeeded",
            started_at=now,
            finished_at=now - timedelta(seconds=5),
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.ingest_runs (
                endpoint, entity_key, status, started_at, finished_at, http_status
            )
            VALUES ('ettu_category_matches', '1', 'failed', now(), now(), 600);
            """
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.ingest_runs (
                endpoint, entity_key, status, started_at, finished_at, received_count
            )
            VALUES ('ettu_category_matches', '1', 'succeeded', now(), now(), -1);
            """
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ettu.ingest_runs (
                endpoint, entity_key, status, started_at, finished_at, payload_sha256
            )
            VALUES ('ettu_category_matches', '1', 'succeeded', now(), now(), 'bad');
            """
        )
