"""Integration tests for ``ingest_ttbl_damen`` tables, pending views, and cooldowns."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

pytestmark = pytest.mark.integration

_SHA256_A = hashlib.sha256(b"fixture-a").hexdigest()
_SHA256_B = hashlib.sha256(b"fixture-b").hexdigest()


def _insert_group_target(
    conn: Connection[Any],
    season: str,
    group_id: str,
    *,
    season_slug: str = "25-26",
    competition_type: str = "ligen",
    group_slug: str = "1-bundesliga-damen",
    group_name: str = "1. Bundesliga Damen",
    group_type: str = "RegularSeason",
    is_current_season: bool = False,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.group_targets (
            season, group_id, season_slug, competition_type,
            group_slug, group_name, group_type, is_current_season
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
        """,
        (
            season,
            group_id,
            season_slug,
            competition_type,
            group_slug,
            group_name,
            group_type,
            is_current_season,
        ),
    )


def _insert_group_raw(
    conn: Connection[Any],
    season: str,
    group_id: str,
    payload: Any,
    *,
    competition_type: str = "ligen",
    received_count: int = 1,
    fetched_at: datetime | None = None,
    sha256: str = _SHA256_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.groups_raw (
            season, group_id, competition_type, payload,
            http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, %s::jsonb, 200, %s, %s, %s);
        """,
        (
            season,
            group_id,
            competition_type,
            json.dumps(payload),
            received_count,
            sha256,
            fetched_at or datetime.now(tz=UTC),
        ),
    )


def _insert_match_raw(
    conn: Connection[Any],
    meeting_id: str,
    season: str,
    group_id: str,
    *,
    competition_type: str = "ligen",
    meeting_state: str = "done",
    received_count: int = 1,
    sha256: str = _SHA256_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.matches_raw (
            meeting_id, season, group_id, competition_type, meeting_state,
            payload, http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, '{}'::jsonb, 200, %s, %s, %s);
        """,
        (
            meeting_id,
            season,
            group_id,
            competition_type,
            meeting_state,
            received_count,
            sha256,
            datetime.now(tz=UTC),
        ),
    )


def _insert_run(
    conn: Connection[Any],
    endpoint: str,
    entity_key: str,
    status: str,
    finished_at: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl_damen.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, http_status
        )
        VALUES (%s, %s, %s, %s, %s, %s);
        """,
        (
            endpoint,
            entity_key,
            status,
            finished_at - timedelta(seconds=1),
            finished_at,
            200 if status == "succeeded" else 503,
        ),
    )


def test_groups_pending_selects_current_and_uncollected_with_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_group_target(
        db_connection,
        "2026-2027",
        "g-cur-landed",
        season_slug="26-27",
        is_current_season=True,
    )
    _insert_group_target(
        db_connection,
        "2026-2027",
        "g-cur-new",
        season_slug="26-27",
        is_current_season=True,
    )
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-old-landed",
        is_current_season=False,
    )
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-old-new",
        is_current_season=False,
    )
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-old-cooldown",
        is_current_season=False,
    )

    _insert_group_raw(
        db_connection, "2026-2027", "g-cur-landed", {"data": {"meetings": []}}
    )
    _insert_group_raw(
        db_connection, "2025-2026", "g-old-landed", {"data": {"meetings": []}}
    )

    fail_time = now - timedelta(minutes=10)
    _insert_run(
        db_connection,
        "ttbl_damen_group",
        "2025-2026:g-old-cooldown",
        "failed",
        fail_time,
    )

    rows = db_connection.execute(
        """
        SELECT season, group_id, reason, fetched_at
        FROM ingest_ttbl_damen.groups_pending
        ORDER BY season DESC, group_id;
        """
    ).fetchall()
    assert [(r["season"], r["group_id"], r["reason"]) for r in rows] == [
        ("2026-2027", "g-cur-landed", "current"),
        ("2026-2027", "g-cur-new", "current"),
        ("2025-2026", "g-old-new", "new"),
    ]
    assert rows[0]["fetched_at"] is not None
    assert rows[1]["fetched_at"] is None

    # Same-timestamp succeeded run clears cooldown via run_id tie-breaker.
    _insert_run(
        db_connection,
        "ttbl_damen_group",
        "2025-2026:g-old-cooldown",
        "succeeded",
        fail_time,
    )
    rows_after = db_connection.execute(
        """
        SELECT season, group_id, reason
        FROM ingest_ttbl_damen.groups_pending
        ORDER BY season DESC, group_id;
        """
    ).fetchall()
    assert ("2025-2026", "g-old-cooldown", "new") in [
        (r["season"], r["group_id"], r["reason"]) for r in rows_after
    ]


def test_matches_pending_handles_ligen_date_and_pokal_round_buckets(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-liga-1",
        season_slug="25-26",
        competition_type="ligen",
        group_slug="1-bundesliga-damen",
        group_type="RegularSeason",
    )
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-liga-2",
        season_slug="25-26",
        competition_type="ligen",
        group_slug="1-bundesliga-damen-play-off",
        group_type="PlayOff",
    )
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-pokal-1",
        season_slug="25-26",
        competition_type="pokalspiele",
        group_slug="dttb-pokal-damen-final-four",
        group_name="DTTB-Pokal Damen Final Four",
        group_type="PokalFinalFour",
    )
    _insert_group_target(
        db_connection,
        "2025-2026",
        "g-mismatch",
        season_slug="25-26",
        competition_type="pokalspiele",
        group_slug="quali-a",
        group_name="Qualifikationsturnier",
        group_type="PokalQuali",
    )

    _insert_group_raw(
        db_connection,
        "2025-2026",
        "g-liga-1",
        {
            "data": {
                "meetings": [
                    {
                        "2025-09-21": [
                            {"meeting_id": "101", "state": "done"},
                            {"meeting_id": "102", "state": "open"},
                            {"meeting_id": "103", "state": "done"},
                            {"meeting_id": "104", "state": "done"},
                            {"meeting_id": "   ", "state": "done"},
                            {"meeting_id": None, "state": "done"},
                            {"meeting_id": "105", "state": "open"},
                        ]
                    }
                ]
            }
        },
        competition_type="ligen",
        fetched_at=now - timedelta(hours=3),
    )
    # Newer fetch duplicates meeting 101 so g-liga-2 must win deduplication.
    _insert_group_raw(
        db_connection,
        "2025-2026",
        "g-liga-2",
        {
            "data": {
                "meetings": [
                    {
                        "2026-05-01": [
                            {"meeting_id": " 101 ", "state": " done "},
                        ]
                    }
                ]
            }
        },
        competition_type="ligen",
        fetched_at=now - timedelta(hours=1),
    )
    # Pokal uses integer round bucket keys (e.g. "3") and state=None when complete.
    _insert_group_raw(
        db_connection,
        "2025-2026",
        "g-pokal-1",
        {
            "data": {
                "meetings": [
                    {
                        "3": [
                            {
                                "meeting_id": 201,
                                "state": None,
                                "is_meeting_complete": True,
                            },
                            {
                                "meeting_id": 202,
                                "state": None,
                                "is_meeting_complete": False,
                            },
                        ]
                    }
                ]
            }
        },
        competition_type="pokalspiele",
        fetched_at=now - timedelta(hours=2),
    )
    # Orphan groups_raw (no target) and mismatched competition_type must not emit rows.
    _insert_group_raw(
        db_connection,
        "2025-2026",
        "g-orphan",
        {
            "data": {
                "meetings": [{"2025-10-01": [{"meeting_id": "901", "state": "done"}]}]
            }
        },
        competition_type="ligen",
    )
    _insert_group_raw(
        db_connection,
        "2025-2026",
        "g-mismatch",
        {
            "data": {
                "meetings": [{"2025-10-01": [{"meeting_id": "902", "state": "done"}]}]
            }
        },
        competition_type="ligen",
    )
    # Malformed payloads at every JSON layer must not crash the view.
    for idx, bad_payload in enumerate(
        [
            {},
            {"data": None},
            {"data": {"meetings": "bad"}},
            {
                "data": {
                    "meetings": [
                        "not-obj",
                        {"2025-10-02": "not-arr"},
                        {
                            "2025-10-02": [
                                123,
                                {"meeting_id": {}, "state": "done"},
                                {"meeting_id": ["x"], "is_meeting_complete": True},
                            ]
                        },
                    ]
                }
            },
        ],
        start=1,
    ):
        gid = f"g-bad-{idx}"
        _insert_group_target(db_connection, "2024-2025", gid, season_slug="24-25")
        _insert_group_raw(db_connection, "2024-2025", gid, bad_payload)

    _insert_match_raw(db_connection, "103", "2025-2026", "g-liga-1")
    _insert_run(
        db_connection,
        "ttbl_damen_match",
        "104",
        "failed",
        now - timedelta(minutes=15),
    )

    rows = db_connection.execute(
        """
        SELECT
            meeting_id,
            season,
            group_id,
            season_slug,
            competition_type,
            group_slug,
            group_type,
            meeting_state,
            reason
        FROM ingest_ttbl_damen.matches_pending
        ORDER BY meeting_id;
        """
    ).fetchall()
    assert rows == [
        {
            "meeting_id": "101",
            "season": "2025-2026",
            "group_id": "g-liga-2",
            "season_slug": "25-26",
            "competition_type": "ligen",
            "group_slug": "1-bundesliga-damen-play-off",
            "group_type": "PlayOff",
            "meeting_state": "done",
            "reason": "new",
        },
        {
            "meeting_id": "201",
            "season": "2025-2026",
            "group_id": "g-pokal-1",
            "season_slug": "25-26",
            "competition_type": "pokalspiele",
            "group_slug": "dttb-pokal-damen-final-four",
            "group_type": "PokalFinalFour",
            "meeting_state": "done",
            "reason": "new",
        },
    ]


def test_ingest_run_cooldowns_backoff_ladder(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    # Old failure (> 7 days) must be ignored.
    _insert_run(
        db_connection,
        "ttbl_damen_match",
        "m-old",
        "failed",
        now - timedelta(days=8),
    )

    expected_delays = [
        ("m-1", 1, timedelta(hours=1)),
        ("m-2", 2, timedelta(hours=4)),
        ("m-3", 3, timedelta(hours=24)),
        ("m-4", 4, timedelta(days=7)),
    ]
    for entity_key, fail_count, _ in expected_delays:
        for offset in range(fail_count):
            _insert_run(
                db_connection,
                "ttbl_damen_match",
                entity_key,
                "failed",
                now - timedelta(minutes=10 - offset),
            )

    # Prior failures recovered by succeeded run, then one fresh failure -> count=1 (1h).
    _insert_run(
        db_connection,
        "ttbl_damen_match",
        "m-recovered-then-fail",
        "failed",
        now - timedelta(hours=5),
    )
    _insert_run(
        db_connection,
        "ttbl_damen_match",
        "m-recovered-then-fail",
        "failed",
        now - timedelta(hours=4),
    )
    _insert_run(
        db_connection,
        "ttbl_damen_match",
        "m-recovered-then-fail",
        "succeeded",
        now - timedelta(hours=3),
    )
    _insert_run(
        db_connection,
        "ttbl_damen_match",
        "m-recovered-then-fail",
        "failed",
        now - timedelta(minutes=5),
    )

    rows = db_connection.execute(
        """
        SELECT entity_key, failure_count, last_failed_at, retry_after
        FROM ingest_ttbl_damen.ingest_run_cooldowns
        ORDER BY entity_key;
        """
    ).fetchall()
    by_key = {r["entity_key"]: r for r in rows}

    assert set(by_key) == {
        "m-1",
        "m-2",
        "m-3",
        "m-4",
        "m-recovered-then-fail",
    }
    for entity_key, fail_count, delay in expected_delays:
        row = by_key[entity_key]
        assert row["failure_count"] == fail_count
        assert row["retry_after"] == row["last_failed_at"] + delay

    recovered = by_key["m-recovered-then-fail"]
    assert recovered["failure_count"] == 1
    assert recovered["retry_after"] == recovered["last_failed_at"] + timedelta(hours=1)


def test_ttbl_damen_tables_enforce_check_constraints(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)

    # Invalid competition_type
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_group_target(
            db_connection, "2025-2026", "g-1", competition_type="other"
        )

    # Mismatched competition_type vs group_type
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_group_target(
            db_connection,
            "2025-2026",
            "g-2",
            competition_type="ligen",
            group_type="PokalFinalFour",
        )

    # Blank season
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_group_target(db_connection, "   ", "g-3")

    # Blank meeting_state
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(db_connection, "m-1", "2025-2026", "g-1", meeting_state="   ")

    # Bad SHA-256
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(db_connection, "m-2", "2025-2026", "g-1", sha256="not-a-sha")

    # Invalid http_status
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ttbl_damen.groups_raw (
                season, group_id, competition_type, payload,
                http_status, received_count, payload_sha256, fetched_at
            )
            VALUES ('2025-2026', 'g-4', 'ligen', '{}'::jsonb, 99, 0, %s, %s);
            """,
            (_SHA256_A, now),
        )

    # Negative received_count
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_group_raw(db_connection, "2025-2026", "g-5", {}, received_count=-1)

    # finished_at < started_at in ingest_runs
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ttbl_damen.ingest_runs (
                endpoint, entity_key, status, started_at, finished_at
            )
            VALUES ('ttbl_damen_group', '2025-2026:g-1', 'failed', %s, %s);
            """,
            (now, now - timedelta(seconds=5)),
        )


def test_empty_overwrite_protection_sql_pattern(
    db_connection: Connection[Any],
) -> None:
    group_upsert = """
        INSERT INTO ingest_ttbl_damen.groups_raw (
            season, group_id, competition_type, payload,
            http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, 'ligen', %s::jsonb, 200, %s, %s, %s)
        ON CONFLICT (season, group_id) DO UPDATE SET
            payload = EXCLUDED.payload,
            received_count = EXCLUDED.received_count,
            payload_sha256 = EXCLUDED.payload_sha256,
            fetched_at = EXCLUDED.fetched_at,
            ingested_at = now()
        WHERE ingest_ttbl_damen.groups_raw.received_count = 0
           OR EXCLUDED.received_count > 0
        RETURNING 1;
    """
    t0 = datetime.now(tz=UTC)

    # 0 -> 0 allowed
    assert (
        db_connection.execute(
            group_upsert, ("2025-2026", "g-guard", '{"v": 0}', 0, _SHA256_A, t0)
        ).fetchone()
        is not None
    )
    assert (
        db_connection.execute(
            group_upsert,
            ("2025-2026", "g-guard", '{"v": 1}', 0, _SHA256_B, t0),
        ).fetchone()
        is not None
    )

    # 0 -> >0 allowed
    assert (
        db_connection.execute(
            group_upsert,
            ("2025-2026", "g-guard", '{"v": 2}', 5, _SHA256_A, t0),
        ).fetchone()
        is not None
    )

    # >0 -> 0 blocked (must keep previous populated payload)
    assert (
        db_connection.execute(
            group_upsert,
            ("2025-2026", "g-guard", '{"v": 3}', 0, _SHA256_B, t0),
        ).fetchone()
        is None
    )
    kept_group = db_connection.execute(
        """
        SELECT payload, received_count
        FROM ingest_ttbl_damen.groups_raw
        WHERE season = '2025-2026' AND group_id = 'g-guard';
        """
    ).fetchone()
    assert kept_group == {"payload": {"v": 2}, "received_count": 5}

    # >0 -> >0 allowed
    assert (
        db_connection.execute(
            group_upsert,
            ("2025-2026", "g-guard", '{"v": 4}', 6, _SHA256_B, t0),
        ).fetchone()
        is not None
    )

    match_upsert = """
        INSERT INTO ingest_ttbl_damen.matches_raw (
            meeting_id, season, group_id, competition_type, meeting_state,
            payload, http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, '2025-2026', 'g-guard', 'ligen', 'done', %s::jsonb, 200, %s, %s, %s)
        ON CONFLICT (meeting_id) DO UPDATE SET
            payload = EXCLUDED.payload,
            received_count = EXCLUDED.received_count,
            payload_sha256 = EXCLUDED.payload_sha256,
            fetched_at = EXCLUDED.fetched_at,
            ingested_at = now()
        WHERE ingest_ttbl_damen.matches_raw.received_count = 0
           OR EXCLUDED.received_count > 0
        RETURNING 1;
    """
    assert (
        db_connection.execute(
            match_upsert, ("m-guard", '{"rubbers": 10}', 10, _SHA256_A, t0)
        ).fetchone()
        is not None
    )
    assert (
        db_connection.execute(
            match_upsert, ("m-guard", '{"rubbers": 0}', 0, _SHA256_B, t0)
        ).fetchone()
        is None
    )
    kept_match = db_connection.execute(
        """
        SELECT payload, received_count
        FROM ingest_ttbl_damen.matches_raw
        WHERE meeting_id = 'm-guard';
        """
    ).fetchone()
    assert kept_match == {"payload": {"rubbers": 10}, "received_count": 10}
