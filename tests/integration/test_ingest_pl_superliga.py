"""Integration tests for ``ingest_pl_superliga`` tables, pending views & cooldowns."""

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


def _insert_league_target(
    conn: Connection[Any],
    *,
    league_id: int,
    season_start_year: int,
    division: str = "men_superliga",
    league_name: str = "Lotto Superliga mężczyzn",
    season_id: int | None = None,
    is_current_season: bool = False,
) -> None:
    season = f"{season_start_year}-{season_start_year + 1}"
    conn.execute(
        """
        INSERT INTO ingest_pl_superliga.league_targets (
            league_id,
            season_id,
            season,
            season_start_year,
            division,
            league_name,
            is_current_season
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s);
        """,
        (
            league_id,
            season_id,
            season,
            season_start_year,
            division,
            league_name,
            is_current_season,
        ),
    )


def _insert_schedule_raw(
    conn: Connection[Any],
    *,
    league_id: int,
    season_start_year: int,
    division: str = "men_superliga",
    payload: dict[str, Any] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 1,
    sha256: str = _SHA_A,
) -> None:
    season = f"{season_start_year}-{season_start_year + 1}"
    conn.execute(
        """
        INSERT INTO ingest_pl_superliga.schedules_raw (
            league_id,
            season,
            season_start_year,
            division,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            league_id,
            season,
            season_start_year,
            division,
            json.dumps(
                payload
                if payload is not None
                else {"league_id": league_id, "standings": [], "matches": []}
            ),
            http_status,
            received_count,
            sha256,
            fetched_at,
        ),
    )


def _insert_match_raw(
    conn: Connection[Any],
    *,
    match_id: int,
    league_id: int,
    season_start_year: int,
    division: str = "men_superliga",
    is_verified: bool | None = True,
    schedule_is_verified_badge: bool = False,
    payload: dict[str, Any] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 4,
    sha256: str = _SHA_A,
) -> None:
    season = f"{season_start_year}-{season_start_year + 1}"
    conn.execute(
        """
        INSERT INTO ingest_pl_superliga.matches_raw (
            match_id,
            league_id,
            season,
            season_start_year,
            division,
            is_verified,
            schedule_is_verified_badge,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            match_id,
            league_id,
            season,
            season_start_year,
            division,
            is_verified,
            schedule_is_verified_badge,
            json.dumps(
                payload
                if payload is not None
                else {"match_id": match_id, "rubbers": []}
            ),
            http_status,
            received_count,
            sha256,
            fetched_at,
        ),
    )


def _insert_team_raw(
    conn: Connection[Any],
    *,
    team_id: int,
    league_id: int,
    season_start_year: int,
    division: str = "men_superliga",
    payload: dict[str, Any] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 2,
    sha256: str = _SHA_A,
) -> None:
    season = f"{season_start_year}-{season_start_year + 1}"
    conn.execute(
        """
        INSERT INTO ingest_pl_superliga.teams_raw (
            team_id,
            league_id,
            season,
            season_start_year,
            division,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            team_id,
            league_id,
            season,
            season_start_year,
            division,
            json.dumps(
                payload if payload is not None else {"team_id": team_id, "roster": []}
            ),
            http_status,
            received_count,
            sha256,
            fetched_at,
        ),
    )


def _insert_player_raw(
    conn: Connection[Any],
    *,
    player_id: int,
    league_id: int,
    season_start_year: int,
    division: str = "men_superliga",
    payload: dict[str, Any] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 1,
    sha256: str = _SHA_A,
) -> None:
    season = f"{season_start_year}-{season_start_year + 1}"
    conn.execute(
        """
        INSERT INTO ingest_pl_superliga.players_raw (
            player_id,
            league_id,
            season,
            season_start_year,
            division,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            player_id,
            league_id,
            season,
            season_start_year,
            division,
            json.dumps(
                payload
                if payload is not None
                else {"player_id": player_id, "birth_year": 1995}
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
    http_status: int | None = None,
    received_count: int | None = None,
    payload_sha256: str | None = None,
) -> None:
    start = started_at or (finished_at - timedelta(seconds=1))
    resolved_http = (
        http_status
        if http_status is not None
        else (200 if status == "succeeded" else 503)
    )
    resolved_count = (
        received_count
        if received_count is not None
        else (1 if status == "succeeded" else 0)
    )
    resolved_sha = (
        payload_sha256
        if payload_sha256 is not None
        else (_SHA_A if status == "succeeded" else None)
    )
    conn.execute(
        """
        INSERT INTO ingest_pl_superliga.ingest_runs (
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
            resolved_http,
            resolved_count,
            resolved_sha,
            None if status == "succeeded" else "transient error",
        ),
    )


def test_schedules_pending_lifecycle_boundaries_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    past_year = today.year - 2
    future_year = today.year + 1

    # 1. Never-fetched past season -> 'new'.
    _insert_league_target(
        db_connection, league_id=49, season_start_year=past_year, season_id=13
    )

    # 2. Current season already fetched -> stays 'current' with previous_received_count.
    current_ts = now - timedelta(hours=2)
    _insert_league_target(
        db_connection,
        league_id=79,
        season_start_year=today.year,
        season_id=None,
        is_current_season=True,
    )
    _insert_schedule_raw(
        db_connection,
        league_id=79,
        season_start_year=today.year,
        received_count=66,
        fetched_at=current_ts,
    )

    # 3. Non-current season whose window_end (July 15 next year) is still in the
    #    future -> 'post_season_window'.
    post_ts = now - timedelta(hours=1)
    _insert_league_target(
        db_connection,
        league_id=80,
        season_start_year=future_year,
        division="women_ekstraklasa",
        league_name="Ekstraklasa kobiet",
        is_current_season=False,
    )
    _insert_schedule_raw(
        db_connection,
        league_id=80,
        season_start_year=future_year,
        division="women_ekstraklasa",
        received_count=56,
        fetched_at=post_ts,
    )

    # 4. Past season fetched on exact window_end 23:59:59 UTC
    #    -> 'stale_after_season_end'.
    stale_ts = datetime(past_year + 1, 7, 15, 23, 59, 59, tzinfo=UTC)
    _insert_league_target(
        db_connection,
        league_id=50,
        season_start_year=past_year,
        division="women_ekstraklasa",
        league_name="Ekstraklasa kobiet",
        season_id=13,
    )
    _insert_schedule_raw(
        db_connection,
        league_id=50,
        season_start_year=past_year,
        division="women_ekstraklasa",
        received_count=96,
        fetched_at=stale_ts,
    )

    # 5. Past season fetched on window_end + 1 day 00:00:00 UTC -> settled (excluded).
    settled_ts = datetime(past_year + 1, 7, 16, 0, 0, 0, tzinfo=UTC)
    _insert_league_target(
        db_connection,
        league_id=55,
        season_start_year=past_year,
        season_id=14,
    )
    _insert_schedule_raw(
        db_connection,
        league_id=55,
        season_start_year=past_year,
        received_count=146,
        fetched_at=settled_ts,
    )

    rows = db_connection.execute(
        """
        SELECT league_id, reason, fetched_at, previous_received_count
        FROM ingest_pl_superliga.schedules_pending
        ORDER BY league_id;
        """
    ).fetchall()
    assert rows == [
        {
            "league_id": 49,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "league_id": 50,
            "reason": "stale_after_season_end",
            "fetched_at": stale_ts,
            "previous_received_count": 96,
        },
        {
            "league_id": 79,
            "reason": "current",
            "fetched_at": current_ts,
            "previous_received_count": 66,
        },
        {
            "league_id": 80,
            "reason": "post_season_window",
            "fetched_at": post_ts,
            "previous_received_count": 56,
        },
    ]

    # Both UTC- and UTC+ session TimeZones must produce identical UTC boundary results.
    for tz_name in ("America/Los_Angeles", "Asia/Tokyo"):
        with db_connection.transaction():
            db_connection.execute(f"SET LOCAL TIME ZONE '{tz_name}';")
            tz_rows = db_connection.execute(
                """
                SELECT league_id, reason
                FROM ingest_pl_superliga.schedules_pending
                ORDER BY league_id;
                """
            ).fetchall()
        assert tz_rows == [
            {"league_id": r["league_id"], "reason": r["reason"]} for r in rows
        ]

    # Cooldown suppresses league 79 on pl_superliga_schedule only.
    _insert_run(
        db_connection,
        endpoint="pl_superliga_schedule",
        entity_key="79",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint="pl_superliga_match",
        entity_key="49",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    after_fail = db_connection.execute(
        """
        SELECT league_id
        FROM ingest_pl_superliga.schedules_pending
        ORDER BY league_id;
        """
    ).fetchall()
    assert [r["league_id"] for r in after_fail] == [49, 50, 80]


def test_matches_pending_lifecycle_verification_dates_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    sched_ts = now - timedelta(minutes=30)

    end_8d_ago = today - timedelta(days=8)
    stale_match_ts = datetime(
        (end_8d_ago + timedelta(days=7)).year,
        (end_8d_ago + timedelta(days=7)).month,
        (end_8d_ago + timedelta(days=7)).day,
        23,
        59,
        59,
        tzinfo=UTC,
    )
    settled_match_ts = datetime(
        (end_8d_ago + timedelta(days=8)).year,
        (end_8d_ago + timedelta(days=8)).month,
        (end_8d_ago + timedelta(days=8)).day,
        0,
        0,
        0,
        tzinfo=UTC,
    )

    schedule_matches: list[Any] = [
        # 7001: Future unplayed (-:-) -> excluded.
        {
            "match_id": 7001,
            "match_date": (today + timedelta(days=10)).isoformat(),
            "is_completed": False,
            "is_verified_badge": False,
        },
        # 7002: Live 2:1 unverified -> excluded until finished/verified.
        {
            "match_id": 7002,
            "match_date": today.isoformat(),
            "is_completed": False,
            "is_verified_badge": False,
        },
        # 7003: Completed new tie with omitted is_verified_badge -> False (not NULL).
        {
            "match_id": 7003,
            "match_date": today.isoformat(),
            "is_completed": True,
        },
        # Duplicate 7003 in same array -> deduplicated deterministically.
        {
            "match_id": 7003,
            "match_date": today.isoformat(),
            "is_completed": True,
            "is_verified_badge": False,
        },
        # 7004: Landed unverified tie ending 7 days ago -> unverified_grace_window.
        {
            "match_id": 7004,
            "match_date": (today - timedelta(days=7)).isoformat(),
            "is_completed": True,
            "is_verified_badge": False,
        },
        # 7005: Unverified tie 8d ago fetched on match_date+7 -> stale_unverified.
        {
            "match_id": 7005,
            "match_date": end_8d_ago.isoformat(),
            "is_completed": True,
            "is_verified_badge": False,
        },
        # 7006: Landed unverified tie 8 days ago fetched on match_date+8 -> settled.
        {
            "match_id": 7006,
            "match_date": end_8d_ago.isoformat(),
            "is_completed": True,
            "is_verified_badge": False,
        },
        # 7007: Historical unverified tie that later got verified badge on schedule
        #       (matches_raw.schedule_is_verified_badge=False) -> 'newly_verified'.
        {
            "match_id": 7007,
            "match_date": (today - timedelta(days=30)).isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
        # 7008: Schedule badge green, matches_raw still unverified, already fetched
        #       with schedule_is_verified_badge=True -> settled even if schedule
        #       refreshes again later (no active-season infinite loop).
        {
            "match_id": 7008,
            "match_date": (today - timedelta(days=30)).isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
        # 7009: Landed and verified (is_verified=True) -> settled.
        {
            "match_id": 7009,
            "match_date": today.isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
        # 7010: Invalid calendar dates ('2026-02-30', '0000-01-01', '2026-02-29',
        #       '1900-02-29', '2026-04-31') must safely become NULL, never crash!
        {
            "match_id": 7010,
            "match_date": "2026-02-30",
            "is_completed": True,
            "is_verified_badge": False,
        },
        {
            "match_id": 7011,
            "match_date": "0000-01-01",
            "is_completed": False,
            "is_verified_badge": True,
        },
        {
            "match_id": 7012,
            "match_date": "2024-02-29",  # Valid leap day
            "is_completed": True,
            "is_verified_badge": False,
        },
        {
            "match_id": 7013,
            "match_date": "2026-02-29",  # Non-leap Feb 29 -> NULL
            "is_completed": True,
            "is_verified_badge": False,
        },
        {
            "match_id": 7014,
            "match_date": "1900-02-29",  # Century non-leap -> NULL
            "is_completed": True,
            "is_verified_badge": False,
        },
        {
            "match_id": 7015,
            "match_date": "2026-04-31",  # 30-day month -> NULL
            "is_completed": True,
            "is_verified_badge": False,
        },
        # Malformed entries/IDs ignored cleanly (non-object, 0, negative, float, huge).
        "not-an-object",
        {
            "match_id": 0,
            "match_date": today.isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
        {
            "match_id": -5,
            "match_date": today.isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
        {
            "match_id": 7331.5,
            "match_date": today.isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
        {
            "match_id": "99999999999999999999",
            "match_date": today.isoformat(),
            "is_completed": True,
            "is_verified_badge": True,
        },
    ]
    schedule_payload: dict[str, Any] = {
        "league_id": 73,
        "matches": schedule_matches,
    }
    _insert_schedule_raw(
        db_connection,
        league_id=73,
        season_start_year=2025,
        payload=schedule_payload,
        received_count=len(schedule_matches),
        fetched_at=sched_ts,
    )
    # Schedule with non-array matches must not crash the view.
    _insert_schedule_raw(
        db_connection,
        league_id=74,
        season_start_year=2025,
        division="women_ekstraklasa",
        payload={"league_id": 74, "matches": "bad"},
        received_count=0,
        fetched_at=sched_ts,
    )

    grace_ts = now - timedelta(hours=2)
    old_unverified_ts = sched_ts - timedelta(days=5)

    _insert_match_raw(
        db_connection,
        match_id=7004,
        league_id=73,
        season_start_year=2025,
        is_verified=False,
        schedule_is_verified_badge=False,
        received_count=4,
        fetched_at=grace_ts,
    )
    _insert_match_raw(
        db_connection,
        match_id=7005,
        league_id=73,
        season_start_year=2025,
        is_verified=None,
        schedule_is_verified_badge=False,
        received_count=3,
        fetched_at=stale_match_ts,
    )
    _insert_match_raw(
        db_connection,
        match_id=7006,
        league_id=73,
        season_start_year=2025,
        is_verified=None,
        schedule_is_verified_badge=False,
        received_count=3,
        fetched_at=settled_match_ts,
    )
    _insert_match_raw(
        db_connection,
        match_id=7007,
        league_id=73,
        season_start_year=2025,
        is_verified=None,
        schedule_is_verified_badge=False,
        received_count=5,
        fetched_at=old_unverified_ts,
    )
    _insert_match_raw(
        db_connection,
        match_id=7008,
        league_id=73,
        season_start_year=2025,
        is_verified=None,
        schedule_is_verified_badge=True,
        received_count=5,
        fetched_at=old_unverified_ts,
    )
    _insert_match_raw(
        db_connection,
        match_id=7009,
        league_id=73,
        season_start_year=2025,
        is_verified=True,
        schedule_is_verified_badge=True,
        received_count=4,
        fetched_at=grace_ts,
    )

    rows = db_connection.execute(
        """
        SELECT
            match_id,
            match_date,
            is_verified_badge,
            reason,
            fetched_at,
            previous_received_count
        FROM ingest_pl_superliga.matches_pending
        ORDER BY match_id;
        """
    ).fetchall()
    assert rows == [
        {
            "match_id": 7003,
            "match_date": today,
            "is_verified_badge": False,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "match_id": 7004,
            "match_date": today - timedelta(days=7),
            "is_verified_badge": False,
            "reason": "unverified_grace_window",
            "fetched_at": grace_ts,
            "previous_received_count": 4,
        },
        {
            "match_id": 7005,
            "match_date": end_8d_ago,
            "is_verified_badge": False,
            "reason": "stale_unverified",
            "fetched_at": stale_match_ts,
            "previous_received_count": 3,
        },
        {
            "match_id": 7007,
            "match_date": today - timedelta(days=30),
            "is_verified_badge": True,
            "reason": "newly_verified",
            "fetched_at": old_unverified_ts,
            "previous_received_count": 5,
        },
        {
            "match_id": 7010,
            "match_date": None,
            "is_verified_badge": False,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "match_id": 7011,
            "match_date": None,
            "is_verified_badge": True,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "match_id": 7012,
            "match_date": date(2024, 2, 29),
            "is_verified_badge": False,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "match_id": 7013,
            "match_date": None,
            "is_verified_badge": False,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "match_id": 7014,
            "match_date": None,
            "is_verified_badge": False,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "match_id": 7015,
            "match_date": None,
            "is_verified_badge": False,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
    ]

    # Outer predicate pushdown (WHERE match_id = ...) must stay safe even with
    # malformed match_id entries present in the same JSONB array.
    filtered = db_connection.execute(
        """
        SELECT match_id
        FROM ingest_pl_superliga.matches_pending
        WHERE match_id = 7003;
        """
    ).fetchall()
    assert filtered == [{"match_id": 7003}]

    # Refreshing schedules_raw.fetched_at must NOT re-queue 7008.
    db_connection.execute(
        """
        UPDATE ingest_pl_superliga.schedules_raw
        SET fetched_at = %s
        WHERE league_id = 73;
        """,
        (now,),
    )
    assert (
        db_connection.execute(
            """
            SELECT 1
            FROM ingest_pl_superliga.matches_pending
            WHERE match_id = 7008;
            """
        ).fetchone()
        is None
    )

    # Both UTC- and UTC+ session TimeZones must produce identical UTC boundary results.
    for tz_name in ("America/Los_Angeles", "Asia/Tokyo"):
        with db_connection.transaction():
            db_connection.execute(f"SET LOCAL TIME ZONE '{tz_name}';")
            tz_rows = db_connection.execute(
                """
                SELECT match_id, reason
                FROM ingest_pl_superliga.matches_pending
                ORDER BY match_id;
                """
            ).fetchall()
        assert tz_rows == [
            {"match_id": r["match_id"], "reason": r["reason"]} for r in rows
        ]

    # Cooldown suppression, cross-endpoint isolation, and recovery.
    _insert_run(
        db_connection,
        endpoint="pl_superliga_match",
        entity_key="7004",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint="pl_superliga_schedule",
        entity_key="7003",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    suppressed = db_connection.execute(
        """
        SELECT match_id
        FROM ingest_pl_superliga.matches_pending
        ORDER BY match_id;
        """
    ).fetchall()
    assert 7004 not in [r["match_id"] for r in suppressed]
    assert 7003 in [r["match_id"] for r in suppressed]

    _insert_run(
        db_connection,
        endpoint="pl_superliga_match",
        entity_key="7004",
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    recovered = db_connection.execute(
        """
        SELECT match_id
        FROM ingest_pl_superliga.matches_pending
        WHERE match_id = 7004;
        """
    ).fetchall()
    assert recovered == [{"match_id": 7004}]


def test_teams_and_players_pending_lifecycle_and_deduplication(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    past_year = today.year - 2
    future_year = today.year + 1

    _insert_league_target(
        db_connection,
        league_id=79,
        season_start_year=today.year,
        is_current_season=True,
    )
    _insert_league_target(
        db_connection,
        league_id=80,
        season_start_year=future_year,
        division="women_ekstraklasa",
        league_name="Ekstraklasa kobiet",
        is_current_season=False,
    )
    _insert_league_target(
        db_connection,
        league_id=49,
        season_start_year=past_year,
        is_current_season=False,
    )
    # Intentionally omit league_targets row for league_id=50 (LEFT JOIN fallback).

    # Current-season schedule with team 843 (standings), 844 (only in matches),
    # 845 (fetched earlier today -> throttled), plus malformed JSONB entries.
    _insert_schedule_raw(
        db_connection,
        league_id=79,
        season_start_year=today.year,
        payload={
            "standings": [
                {"team_id": 843},
                {"team_id": 845},
                {"team_id": 0},
                {"team_id": "99999999999999999999"},
                "bad-row",
            ],
            "matches": [
                {"home_team_id": 843, "away_team_id": 844},
                {"home_team_id": -1, "away_team_id": 844.5},
            ],
        },
        received_count=1,
        fetched_at=now,
    )
    # Post-season non-current schedule (window_end in future): 860 fetched yesterday
    # -> 'post_season_refresh'; 861 fetched today -> throttled.
    _insert_schedule_raw(
        db_connection,
        league_id=80,
        season_start_year=future_year,
        division="women_ekstraklasa",
        payload={
            "standings": [{"team_id": 860}, {"team_id": 861}],
            "matches": [],
        },
        received_count=0,
        fetched_at=now,
    )
    # Past-season schedule with team 501 (stale on window_end) and 502 (settled).
    _insert_schedule_raw(
        db_connection,
        league_id=49,
        season_start_year=past_year,
        payload={
            "standings": [{"team_id": 501}, {"team_id": 502}],
            "matches": [],
        },
        received_count=0,
        fetched_at=now,
    )
    # Schedule without league_targets row -> LEFT JOIN fallback still queues 503.
    _insert_schedule_raw(
        db_connection,
        league_id=50,
        season_start_year=past_year,
        division="women_ekstraklasa",
        payload={"standings": [{"team_id": 503}], "matches": "not-an-array"},
        received_count=0,
        fetched_at=now,
    )

    yesterday_ts = datetime(
        (today - timedelta(days=1)).year,
        (today - timedelta(days=1)).month,
        (today - timedelta(days=1)).day,
        23,
        59,
        0,
        tzinfo=UTC,
    )
    today_ts = datetime(today.year, today.month, today.day, 0, 5, 0, tzinfo=UTC)
    stale_team_ts = datetime(past_year + 1, 7, 15, 23, 59, 59, tzinfo=UTC)
    settled_team_ts = datetime(past_year + 1, 7, 16, 0, 0, 0, tzinfo=UTC)

    _insert_team_raw(
        db_connection,
        team_id=843,
        league_id=79,
        season_start_year=today.year,
        payload={
            "roster": [
                {"player_id": 7001},
                {"player_id": 7002},
                {"player_id": 0},
                "bad-player",
            ]
        },
        received_count=2,
        fetched_at=yesterday_ts,
    )
    _insert_team_raw(
        db_connection,
        team_id=845,
        league_id=79,
        season_start_year=today.year,
        payload={"roster": [{"player_id": 7003}]},
        received_count=1,
        fetched_at=today_ts,
    )
    _insert_team_raw(
        db_connection,
        team_id=860,
        league_id=80,
        season_start_year=future_year,
        division="women_ekstraklasa",
        payload={"roster": "not-an-array"},
        received_count=0,
        fetched_at=yesterday_ts,
    )
    _insert_team_raw(
        db_connection,
        team_id=861,
        league_id=80,
        season_start_year=future_year,
        division="women_ekstraklasa",
        received_count=4,
        fetched_at=today_ts,
    )
    _insert_team_raw(
        db_connection,
        team_id=501,
        league_id=49,
        season_start_year=past_year,
        received_count=5,
        fetched_at=stale_team_ts,
    )
    _insert_team_raw(
        db_connection,
        team_id=502,
        league_id=49,
        season_start_year=past_year,
        received_count=5,
        fetched_at=settled_team_ts,
    )

    team_rows = db_connection.execute(
        """
        SELECT team_id, reason, previous_received_count
        FROM ingest_pl_superliga.teams_pending
        ORDER BY team_id;
        """
    ).fetchall()
    assert team_rows == [
        {
            "team_id": 501,
            "reason": "stale_after_season_end",
            "previous_received_count": 5,
        },
        {"team_id": 503, "reason": "new", "previous_received_count": None},
        {"team_id": 843, "reason": "current_refresh", "previous_received_count": 2},
        {"team_id": 844, "reason": "new", "previous_received_count": None},
        {
            "team_id": 860,
            "reason": "post_season_refresh",
            "previous_received_count": 0,
        },
    ]

    # UTC- (00:05 UTC is yesterday in LA!) and UTC+ (23:59 UTC is tomorrow in Tokyo!)
    # must both agree with UTC boundaries on teams_pending.
    for tz_name in ("America/Los_Angeles", "Asia/Tokyo"):
        with db_connection.transaction():
            db_connection.execute(f"SET LOCAL TIME ZONE '{tz_name}';")
            tz_teams = db_connection.execute(
                """
                SELECT team_id, reason
                FROM ingest_pl_superliga.teams_pending
                ORDER BY team_id;
                """
            ).fetchall()
        assert tz_teams == [
            {"team_id": r["team_id"], "reason": r["reason"]} for r in team_rows
        ]

    # Team cooldown suppression, cross-endpoint isolation, and recovery.
    _insert_run(
        db_connection,
        endpoint="pl_superliga_team",
        entity_key="844",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint="pl_superliga_player",
        entity_key="843",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    suppressed_teams = db_connection.execute(
        "SELECT team_id FROM ingest_pl_superliga.teams_pending ORDER BY team_id;"
    ).fetchall()
    assert [r["team_id"] for r in suppressed_teams] == [501, 503, 843, 860]

    _insert_run(
        db_connection,
        endpoint="pl_superliga_team",
        entity_key="844",
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    assert db_connection.execute(
        "SELECT team_id FROM ingest_pl_superliga.teams_pending WHERE team_id = 844;"
    ).fetchall() == [{"team_id": 844}]

    # players_pending unions matches_raw (7002, 7004) and teams_raw (7001, 7002, 7003),
    # deduplicates 7002, skips landed 7001, ignores malformed entries, and isolates
    # cooldowns per endpoint.
    _insert_match_raw(
        db_connection,
        match_id=9001,
        league_id=79,
        season_start_year=today.year,
        payload={
            "rubbers": [
                {
                    "home_players": [{"player_id": 7002}, {"player_id": -9}],
                    "away_players": [
                        {"player_id": 7004},
                        {"player_id": "99999999999999999999"},
                    ],
                },
                "not-a-rubber",
            ]
        },
        received_count=1,
        fetched_at=now,
    )
    _insert_player_raw(
        db_connection,
        player_id=7001,
        league_id=79,
        season_start_year=today.year,
        fetched_at=now,
    )
    _insert_run(
        db_connection,
        endpoint="pl_superliga_player",
        entity_key="7003",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint="pl_superliga_team",
        entity_key="7002",
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )

    player_rows = db_connection.execute(
        """
        SELECT player_id, league_id, reason, fetched_at, previous_received_count
        FROM ingest_pl_superliga.players_pending
        ORDER BY player_id;
        """
    ).fetchall()
    assert player_rows == [
        {
            "player_id": 7002,
            "league_id": 79,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
        {
            "player_id": 7004,
            "league_id": 79,
            "reason": "new",
            "fetched_at": None,
            "previous_received_count": None,
        },
    ]


def test_ingest_run_cooldowns_backoff_expiry_and_reset(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)

    for count, expected_hours in ((1, 1), (2, 4), (3, 24), (4, 168), (5, 168)):
        key = f"league_{count}"
        for idx in range(count):
            _insert_run(
                db_connection,
                endpoint="pl_superliga_schedule",
                entity_key=key,
                status="failed",
                finished_at=now - timedelta(minutes=10 - idx),
            )
        row = db_connection.execute(
            """
            SELECT failure_count, last_failed_at, retry_after
            FROM ingest_pl_superliga.ingest_run_cooldowns
            WHERE endpoint = 'pl_superliga_schedule' AND entity_key = %s;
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
        endpoint="pl_superliga_schedule",
        entity_key="old_fail",
        status="failed",
        finished_at=now - timedelta(days=8),
    )
    assert (
        db_connection.execute(
            """
            SELECT 1 FROM ingest_pl_superliga.ingest_run_cooldowns
            WHERE endpoint = 'pl_superliga_schedule' AND entity_key = 'old_fail';
            """
        ).fetchone()
        is None
    )

    # Expired 1h cooldown (2h ago) re-enters pending.
    _insert_league_target(db_connection, league_id=401, season_start_year=2025)
    _insert_run(
        db_connection,
        endpoint="pl_superliga_schedule",
        entity_key="401",
        status="failed",
        finished_at=now - timedelta(hours=2),
    )
    reentered = db_connection.execute(
        "SELECT league_id FROM ingest_pl_superliga.schedules_pending;"
    ).fetchall()
    assert [r["league_id"] for r in reentered] == [401]

    # Succeeded run with identical finished_at clears earlier failed run_id, and
    # subsequent failure resets failure_count back to 1.
    same_ts = now - timedelta(minutes=5)
    _insert_run(
        db_connection,
        endpoint="pl_superliga_match",
        entity_key="77",
        status="failed",
        finished_at=same_ts,
    )
    _insert_run(
        db_connection,
        endpoint="pl_superliga_match",
        entity_key="77",
        status="succeeded",
        finished_at=same_ts,
    )
    assert (
        db_connection.execute(
            """
            SELECT 1 FROM ingest_pl_superliga.ingest_run_cooldowns
            WHERE endpoint = 'pl_superliga_match' AND entity_key = '77';
            """
        ).fetchone()
        is None
    )

    _insert_run(
        db_connection,
        endpoint="pl_superliga_match",
        entity_key="77",
        status="failed",
        finished_at=now - timedelta(minutes=1),
    )
    assert db_connection.execute(
        """
        SELECT failure_count FROM ingest_pl_superliga.ingest_run_cooldowns
        WHERE endpoint = 'pl_superliga_match' AND entity_key = '77';
        """
    ).fetchone() == {"failure_count": 1}


def test_pl_superliga_table_constraints_reject_invalid_rows(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)

    # league_targets constraints
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_league_target(
            db_connection, league_id=1, season_start_year=2025, division="1_liga"
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_league_target(
            db_connection, league_id=2, season_start_year=2025, league_name="   "
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO ingest_pl_superliga.league_targets (
                league_id, season, season_start_year, division, league_name
            )
            VALUES (3, '2025-2027', 2025, 'men_superliga', 'Superliga');
            """
        )
    for bad_year in (2012, 2101):
        with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
            _insert_league_target(
                db_connection, league_id=30, season_start_year=bad_year
            )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_league_target(db_connection, league_id=0, season_start_year=2025)
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_league_target(
            db_connection, league_id=4, season_id=0, season_start_year=2025
        )

    # Non-object JSONB payloads rejected across all 4 raw tables
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO ingest_pl_superliga.schedules_raw (
                league_id, season, season_start_year, division,
                payload, http_status, received_count, payload_sha256, fetched_at
            )
            VALUES (
                73, '2025-2026', 2025, 'men_superliga', '[]'::jsonb, 200, 0, %s, %s
            );
            """,
            (_SHA_A, now),
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO ingest_pl_superliga.matches_raw (
                match_id, league_id, season, season_start_year, division,
                payload, http_status, received_count, payload_sha256, fetched_at
            )
            VALUES (
                1, 73, '2025-2026', 2025, 'men_superliga', '[]'::jsonb, 200, 0, %s, %s
            );
            """,
            (_SHA_A, now),
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO ingest_pl_superliga.teams_raw (
                team_id, league_id, season, season_start_year, division,
                payload, http_status, received_count, payload_sha256, fetched_at
            )
            VALUES (
                1, 73, '2025-2026', 2025, 'men_superliga', '[]'::jsonb, 200, 0, %s, %s
            );
            """,
            (_SHA_A, now),
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        db_connection.execute(
            """
            INSERT INTO ingest_pl_superliga.players_raw (
                player_id, league_id, season, season_start_year, division,
                payload, http_status, received_count, payload_sha256, fetched_at
            )
            VALUES (
                1, 73, '2025-2026', 2025, 'men_superliga', '[]'::jsonb, 200, 0, %s, %s
            );
            """,
            (_SHA_A, now),
        )

    # Non-positive IDs, bad sha256, negative received_count, bad http_status
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_match_raw(
            db_connection,
            match_id=0,
            league_id=73,
            season_start_year=2025,
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_match_raw(
            db_connection,
            match_id=10,
            league_id=73,
            season_start_year=2025,
            sha256="not-a-sha",
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_team_raw(
            db_connection,
            team_id=0,
            league_id=73,
            season_start_year=2025,
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_team_raw(
            db_connection,
            team_id=10,
            league_id=73,
            season_start_year=2025,
            received_count=-1,
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_player_raw(
            db_connection,
            player_id=0,
            league_id=73,
            season_start_year=2025,
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_player_raw(
            db_connection,
            player_id=10,
            league_id=73,
            season_start_year=2025,
            http_status=999,
            fetched_at=now,
        )

    # ingest_runs constraints (status, window, http_status, received_count, sha256)
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_run(
            db_connection,
            endpoint="pl_superliga_schedule",
            entity_key="73",
            status="pending",
            finished_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_run(
            db_connection,
            endpoint="pl_superliga_schedule",
            entity_key="73",
            status="succeeded",
            started_at=now,
            finished_at=now - timedelta(seconds=5),
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_run(
            db_connection,
            endpoint="pl_superliga_schedule",
            entity_key="73",
            status="succeeded",
            http_status=99,
            finished_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_run(
            db_connection,
            endpoint="pl_superliga_schedule",
            entity_key="73",
            status="succeeded",
            received_count=-1,
            finished_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation), db_connection.transaction():
        _insert_run(
            db_connection,
            endpoint="pl_superliga_schedule",
            entity_key="73",
            status="succeeded",
            payload_sha256="UPPERCASE",
            finished_at=now,
        )
