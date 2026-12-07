"""Integration tests for ``ingest_tleague`` tables, pending views, and cooldowns."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64


def _insert_season_target(
    conn: Connection[Any],
    *,
    season: str,
    season_start_year: int,
    is_current_season: bool = False,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_tleague.season_targets (
            season, season_start_year, is_current_season
        )
        VALUES (%s, %s, %s);
        """,
        (season, season_start_year, is_current_season),
    )


def _insert_schedule_raw(
    conn: Connection[Any],
    *,
    season: str,
    season_start_year: int,
    payload: dict[str, Any],
    fetched_at: datetime | None = None,
    http_status: int = 200,
    received_count: int = 1,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_tleague.schedules_raw (
            season,
            season_start_year,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            season,
            season_start_year,
            json.dumps(payload),
            http_status,
            received_count,
            sha256,
            fetched_at or datetime.now(tz=UTC),
        ),
    )


def _insert_match_raw(
    conn: Connection[Any],
    *,
    tie_id: str,
    season: str,
    season_start_year: int,
    gender: str = "W",
    stage: str = "RegularSeason",
    payload: dict[str, Any],
    raw_html: str | None = None,
    fetched_at: datetime | None = None,
    received_count: int = 4,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_tleague.matches_raw (
            tie_id,
            season,
            season_start_year,
            gender,
            stage,
            payload,
            raw_html,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, 200, %s, %s, %s);
        """,
        (
            tie_id,
            season,
            season_start_year,
            gender,
            stage,
            json.dumps(payload),
            raw_html,
            received_count,
            sha256,
            fetched_at or datetime.now(tz=UTC),
        ),
    )


def _insert_player_raw(
    conn: Connection[Any],
    *,
    player_id: str,
    season: str,
    season_start_year: int,
    payload: dict[str, Any] | None = None,
    fetched_at: datetime | None = None,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_tleague.players_raw (
            player_id,
            season,
            season_start_year,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s, %s::jsonb, 200, 1, %s, %s);
        """,
        (
            player_id,
            season,
            season_start_year,
            json.dumps(payload or {"player_id": player_id}),
            sha256,
            fetched_at or datetime.now(tz=UTC),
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
        INSERT INTO ingest_tleague.ingest_runs (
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


def test_schedules_pending_filters_by_state_and_cooldown(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    current_fetched = now - timedelta(hours=2)
    _insert_season_target(
        db_connection,
        season="2024-2025",
        season_start_year=2024,
        is_current_season=False,
    )
    _insert_season_target(
        db_connection,
        season="2025-2026",
        season_start_year=2025,
        is_current_season=False,
    )
    _insert_season_target(
        db_connection,
        season="2026-2027",
        season_start_year=2026,
        is_current_season=True,
    )
    _insert_season_target(
        db_connection,
        season="2027-2028",
        season_start_year=2027,
        is_current_season=True,
    )

    # 2024-2025 landed past season -> excluded.
    _insert_schedule_raw(
        db_connection,
        season="2024-2025",
        season_start_year=2024,
        payload={"ties": []},
        fetched_at=now - timedelta(days=5),
    )
    # 2026-2027 landed current season -> still pending with fetched_at populated.
    _insert_schedule_raw(
        db_connection,
        season="2026-2027",
        season_start_year=2026,
        payload={"ties": []},
        fetched_at=current_fetched,
    )

    rows = db_connection.execute(
        """
        SELECT season, season_start_year, reason, fetched_at
        FROM ingest_tleague.schedules_pending
        ORDER BY season_start_year;
        """
    ).fetchall()
    assert rows == [
        {
            "season": "2025-2026",
            "season_start_year": 2025,
            "reason": "new",
            "fetched_at": None,
        },
        {
            "season": "2026-2027",
            "season_start_year": 2026,
            "reason": "current",
            "fetched_at": current_fetched,
        },
        {
            "season": "2027-2028",
            "season_start_year": 2027,
            "reason": "current",
            "fetched_at": None,
        },
    ]

    # Recent failures suppress both new and current seasons under 1-hour cooldown.
    _insert_run(
        db_connection,
        endpoint="tleague_schedule",
        entity_key="2025-2026",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint="tleague_schedule",
        entity_key="2026-2027",
        status="failed",
        finished_at=now - timedelta(minutes=8),
    )
    suppressed = db_connection.execute(
        "SELECT season FROM ingest_tleague.schedules_pending ORDER BY season;"
    ).fetchall()
    assert [row["season"] for row in suppressed] == ["2027-2028"]

    # Newer succeeded run clears the cooldown.
    _insert_run(
        db_connection,
        endpoint="tleague_schedule",
        entity_key="2025-2026",
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    recovered = db_connection.execute(
        "SELECT season FROM ingest_tleague.schedules_pending ORDER BY season;"
    ).fetchall()
    assert [row["season"] for row in recovered] == ["2025-2026", "2027-2028"]


def test_matches_pending_extracts_finished_ties_and_ignores_malformed_entries(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    same_ts = now - timedelta(hours=2)
    _insert_schedule_raw(
        db_connection,
        season="2025-2026",
        season_start_year=2025,
        fetched_at=same_ts,
        payload={
            "ties": [
                {
                    "tie_id": "1277",
                    "gender": "W",
                    "stage": "PlayOff",
                    "is_finished": True,
                },
                {
                    "tie_id": 1278,
                    "gender": "M",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
                {
                    "tie_id": " 1279 ",
                    "gender": " W ",
                    "stage": " RegularSeason ",
                    "is_finished": True,
                },
                {
                    "tie_id": "1358",
                    "gender": "W",
                    "stage": "RegularSeason",
                    "is_finished": False,
                },
                {
                    "tie_id": "1359",
                    "gender": "W",
                    "stage": "RegularSeason",
                    "is_finished": "true",
                },
                {
                    "tie_id": 1278.5,
                    "gender": "M",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
                {
                    "tie_id": "01280",
                    "gender": "W",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
                {
                    "tie_id": "1281",
                    "gender": "X",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
                {
                    "tie_id": "1282",
                    "gender": "M",
                    "stage": "Cup",
                    "is_finished": True,
                },
                "not-an-object",
                {"tie_id": None, "is_finished": True},
            ]
        },
    )
    # Non-array / missing / null ties payloads must not error in the view.
    _insert_schedule_raw(
        db_connection,
        season="2023-2024",
        season_start_year=2023,
        fetched_at=now - timedelta(hours=5),
        payload={},
    )
    _insert_schedule_raw(
        db_connection,
        season="2024-2025",
        season_start_year=2024,
        fetched_at=now - timedelta(hours=4),
        payload={"ties": None},
    )
    # Equal fetched_at breaks ties by season_start_year DESC (2026 beats 2025).
    _insert_schedule_raw(
        db_connection,
        season="2026-2027",
        season_start_year=2026,
        fetched_at=same_ts,
        payload={
            "ties": [
                {
                    "tie_id": "1278",
                    "gender": "M",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
                {
                    "tie_id": "1280",
                    "gender": "W",
                    "stage": "RegularSeason",
                    "is_finished": True,
                },
            ]
        },
    )

    # Tie 1277 already landed (with raw_html); tie 1280 in cooldown.
    _insert_match_raw(
        db_connection,
        tie_id="1277",
        season="2025-2026",
        season_start_year=2025,
        gender="W",
        stage="PlayOff",
        payload={"rubbers": []},
        raw_html="<html><body>final</body></html>",
    )
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="1280",
        status="failed",
        finished_at=now - timedelta(minutes=15),
    )

    rows = db_connection.execute(
        """
        SELECT tie_id, season, season_start_year, gender, stage, reason
        FROM ingest_tleague.matches_pending
        ORDER BY tie_id;
        """
    ).fetchall()
    assert rows == [
        {
            "tie_id": "1278",
            "season": "2026-2027",
            "season_start_year": 2026,
            "gender": "M",
            "stage": "RegularSeason",
            "reason": "new",
        },
        {
            "tie_id": "1279",
            "season": "2025-2026",
            "season_start_year": 2025,
            "gender": "W",
            "stage": "RegularSeason",
            "reason": "new",
        },
    ]


def test_players_pending_handles_rubbers_bench_newer_season_and_cooldown(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_match_raw(
        db_connection,
        tie_id="262",
        season="2021-2022",
        season_start_year=2021,
        gender="M",
        payload={
            "rubbers": [
                {
                    "is_played": True,
                    "home_players": [
                        {"player_id": "10002"},
                        {"player_id": ""},
                        "non-object",
                    ],
                    "away_players": [{"player_id": 10057}, {"player_id": "0123"}],
                },
                {"is_played": False, "home_players": None, "away_players": None},
                "malformed-rubber",
            ],
            "bench_players": [{"player_id": "10099"}, {"player_id": "30078"}, "bad"],
        },
    )
    # Missing rubbers and bench_players keys must not break the view.
    _insert_match_raw(
        db_connection,
        tie_id="263",
        season="2021-2022",
        season_start_year=2021,
        gender="M",
        payload={},
    )
    _insert_match_raw(
        db_connection,
        tie_id="1280",
        season="2026-2027",
        season_start_year=2026,
        gender="W",
        payload={
            "rubbers": [
                {
                    "is_played": True,
                    "home_players": [{"player_id": "10002"}, {"player_id": "30078"}],
                    "away_players": [{"player_id": "30055"}],
                },
                {
                    "is_played": False,
                    "home_players": [{"player_id": "30140"}],
                    "away_players": [],
                },
            ],
            "bench_players": [{"player_id": "30123"}],
        },
    )

    # 10002 landed in 2021 -> must re-queue for 2026 as 'newer_season'.
    _insert_player_raw(
        db_connection,
        player_id="10002",
        season="2021-2022",
        season_start_year=2021,
    )
    # 10057 already landed at latest season 2021 -> not pending.
    _insert_player_raw(
        db_connection,
        player_id="10057",
        season="2021-2022",
        season_start_year=2021,
    )
    # 30078 landed at 2026 (also appeared in 2021) -> must NOT re-queue.
    _insert_player_raw(
        db_connection,
        player_id="30078",
        season="2026-2027",
        season_start_year=2026,
    )
    # 30055 failed recently for 2026 -> suppressed by 2026 cooldown.
    _insert_run(
        db_connection,
        endpoint="tleague_player",
        entity_key="30055:2026",
        status="failed",
        finished_at=now - timedelta(minutes=5),
    )
    # 30123 failed for 2025 -> must NOT block 2026 fetch.
    _insert_run(
        db_connection,
        endpoint="tleague_player",
        entity_key="30123:2025",
        status="failed",
        finished_at=now - timedelta(minutes=5),
    )

    rows = db_connection.execute(
        """
        SELECT player_id, season, season_start_year, reason
        FROM ingest_tleague.players_pending
        ORDER BY player_id;
        """
    ).fetchall()
    assert rows == [
        {
            "player_id": "10002",
            "season": "2026-2027",
            "season_start_year": 2026,
            "reason": "newer_season",
        },
        {
            "player_id": "10099",
            "season": "2021-2022",
            "season_start_year": 2021,
            "reason": "new",
        },
        {
            "player_id": "30123",
            "season": "2026-2027",
            "season_start_year": 2026,
            "reason": "new",
        },
        {
            "player_id": "30140",
            "season": "2026-2027",
            "season_start_year": 2026,
            "reason": "new",
        },
    ]


def test_ingest_run_cooldowns_backoff_window_and_recovery(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    expected_hours = {1: 1, 2: 4, 3: 24, 4: 168, 5: 168}

    for count, hours in expected_hours.items():
        key = f"key-{count}"
        for idx in range(count):
            _insert_run(
                db_connection,
                endpoint="tleague_match",
                entity_key=key,
                status="failed",
                finished_at=now - timedelta(minutes=10 - idx),
            )
        row = db_connection.execute(
            """
            SELECT failure_count, last_failed_at, retry_after
            FROM ingest_tleague.ingest_run_cooldowns
            WHERE endpoint = 'tleague_match'
              AND entity_key = %s;
            """,
            (key,),
        ).fetchone()
        assert row is not None
        assert row["failure_count"] == count
        assert row["retry_after"] - row["last_failed_at"] == timedelta(hours=hours)

    # Failures older than 7 days are ignored.
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="stale-key",
        status="failed",
        finished_at=now - timedelta(days=8),
    )
    assert (
        db_connection.execute(
            """
            SELECT 1 FROM ingest_tleague.ingest_run_cooldowns
            WHERE endpoint = 'tleague_match' AND entity_key = 'stale-key';
            """
        ).fetchone()
        is None
    )

    # Same-timestamp success with higher run_id clears the failure.
    same_ts = now - timedelta(minutes=2)
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="tiebreak-key",
        status="failed",
        finished_at=same_ts,
    )
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="tiebreak-key",
        status="succeeded",
        finished_at=same_ts,
    )
    assert (
        db_connection.execute(
            """
            SELECT 1 FROM ingest_tleague.ingest_run_cooldowns
            WHERE endpoint = 'tleague_match' AND entity_key = 'tiebreak-key';
            """
        ).fetchone()
        is None
    )

    # Recovery followed by a fresh failure resets failure_count to 1 (1h backoff).
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="reset-key",
        status="failed",
        finished_at=now - timedelta(minutes=30),
    )
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="reset-key",
        status="failed",
        finished_at=now - timedelta(minutes=25),
    )
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="reset-key",
        status="succeeded",
        finished_at=now - timedelta(minutes=20),
    )
    _insert_run(
        db_connection,
        endpoint="tleague_match",
        entity_key="reset-key",
        status="failed",
        finished_at=now - timedelta(minutes=5),
    )
    reset_row = db_connection.execute(
        """
        SELECT failure_count, last_failed_at, retry_after
        FROM ingest_tleague.ingest_run_cooldowns
        WHERE endpoint = 'tleague_match' AND entity_key = 'reset-key';
        """
    ).fetchone()
    assert reset_row is not None
    assert reset_row["failure_count"] == 1
    assert reset_row["retry_after"] - reset_row["last_failed_at"] == timedelta(hours=1)


def test_tleague_table_check_constraints_reject_invalid_rows(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)

    # Mismatched season vs season_start_year & start year bounds
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_season_target(db_connection, season="2025-2027", season_start_year=2025)
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_season_target(db_connection, season="2017-2018", season_start_year=2017)
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_season_target(db_connection, season="2101-2102", season_start_year=2101)

    # Leading-zero tie_id, invalid gender, invalid stage
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            tie_id="01280",
            season="2026-2027",
            season_start_year=2026,
            payload={},
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            tie_id="1280",
            season="2026-2027",
            season_start_year=2026,
            gender="X",
            payload={},
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            tie_id="1280",
            season="2026-2027",
            season_start_year=2026,
            stage="Cup",
            payload={},
            fetched_at=now,
        )

    # Invalid player_id
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_player_raw(
            db_connection,
            player_id="abc",
            season="2026-2027",
            season_start_year=2026,
            fetched_at=now,
        )

    # Invalid sha256, http_status, received_count
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_schedule_raw(
            db_connection,
            season="2026-2027",
            season_start_year=2026,
            payload={},
            sha256="not-a-sha",
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_schedule_raw(
            db_connection,
            season="2026-2027",
            season_start_year=2026,
            payload={},
            http_status=99,
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_schedule_raw(
            db_connection,
            season="2026-2027",
            season_start_year=2026,
            payload={},
            received_count=-1,
            fetched_at=now,
        )

    # Invalid ingest_runs status and reversed timestamps
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_run(
            db_connection,
            endpoint="tleague_match",
            entity_key="1280",
            status="pending",
            finished_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_run(
            db_connection,
            endpoint="tleague_match",
            entity_key="1280",
            status="succeeded",
            started_at=now,
            finished_at=now - timedelta(seconds=5),
        )
