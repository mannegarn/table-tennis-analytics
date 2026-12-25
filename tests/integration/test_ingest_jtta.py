"""Integration tests for ``ingest_jtta`` tables, pending views, and cooldowns."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

from tt_stats.core.ingest_runs import (
    ENDPOINT_JTTA_MATCHES,
    ENDPOINT_JTTA_TIMETABLE,
)

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64


def _utc_now(conn: Connection[Any]) -> datetime:
    """Read PostgreSQL's own UTC clock so tests are immune to host clock skew."""
    row = conn.execute(
        "SELECT CURRENT_TIMESTAMP AT TIME ZONE 'UTC' AS now_utc;"
    ).fetchone()
    assert row is not None
    return row["now_utc"].replace(tzinfo=UTC)


def _utc_today(conn: Connection[Any]) -> date:
    """Read PostgreSQL's own UTC date so boundary tests never drift across midnight."""
    row = conn.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert row is not None
    return row["today"]


def _insert_edition(
    conn: Connection[Any],
    *,
    fiscal_year: int,
    start_date: date,
    end_date: date,
    edition_label: str | None = None,
    is_current_edition: bool = False,
    raw_edition: dict[str, Any] | None = None,
) -> None:
    event_year = fiscal_year + 1
    label = edition_label or f"{event_year} 年 ({fiscal_year} 年度)"
    conn.execute(
        """
        INSERT INTO ingest_jtta.edition_targets (
            fiscal_year,
            event_year,
            edition_label,
            start_date,
            end_date,
            is_current_edition,
            raw_edition
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb);
        """,
        (
            fiscal_year,
            event_year,
            label,
            start_date,
            end_date,
            is_current_edition,
            json.dumps(raw_edition or {"fiscal_year": fiscal_year}),
        ),
    )


def _insert_timetable_target(
    conn: Connection[Any],
    *,
    fiscal_year: int,
    timetable_file: str,
    first_date: date,
    last_date: date,
    day_label: str = "第1日",
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_jtta.timetable_targets (
            fiscal_year,
            timetable_file,
            day_label,
            first_date,
            last_date
        )
        VALUES (%s, %s, %s, %s, %s);
        """,
        (fiscal_year, timetable_file, day_label, first_date, last_date),
    )


def _insert_timetable_raw(
    conn: Connection[Any],
    *,
    fiscal_year: int,
    timetable_file: str,
    fetched_at: datetime,
    received_count: int = 12,
    payload: dict[str, Any] | None = None,
    http_status: int = 200,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_jtta.timetables_raw (
            fiscal_year,
            timetable_file,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            fiscal_year,
            timetable_file,
            json.dumps(payload or {"slots": []}),
            http_status,
            received_count,
            sha256,
            fetched_at,
        ),
    )


def _insert_matches_raw(
    conn: Connection[Any],
    *,
    fiscal_year: int,
    category: str,
    fetched_at: datetime,
    received_count: int = 224,
    payload: dict[str, Any] | None = None,
    http_status: int = 200,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_jtta.matches_raw (
            fiscal_year,
            category,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            fiscal_year,
            category,
            json.dumps(payload or {"matches": []}),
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
    started_at: datetime,
    finished_at: datetime | None = None,
    http_status: int | None = 200,
    received_count: int | None = 0,
    sha256: str | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_jtta.ingest_runs (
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
            started_at,
            finished_at if finished_at is not None else started_at,
            http_status,
            received_count,
            sha256,
            error,
        ),
    )


# --- table constraints ------------------------------------------------------


def test_jtta_table_constraints_enforce_domain_rules(
    db_connection: Connection[Any],
) -> None:
    today = _utc_today(db_connection)
    now_utc = _utc_now(db_connection)
    _insert_edition(
        db_connection,
        fiscal_year=2025,
        start_date=today - timedelta(days=5),
        end_date=today - timedelta(days=1),
    )

    # Inverted dates on edition_targets and timetable_targets are permitted so
    # upstream typos never abort discovery; pending views normalize with LEAST/GREATEST.
    _insert_edition(
        db_connection,
        fiscal_year=2024,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=15),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2024,
        timetable_file="timetable5.shtml",
        first_date=today - timedelta(days=10),
        last_date=today - timedelta(days=11),
    )

    edition_sql = (
        "INSERT INTO ingest_jtta.edition_targets "
        "(fiscal_year, event_year, edition_label, start_date, end_date, raw_edition) "
        "VALUES (%s, %s, %s, %s, %s, %s::jsonb);"
    )
    tt_target_sql = (
        "INSERT INTO ingest_jtta.timetable_targets "
        "(fiscal_year, timetable_file, day_label, first_date, last_date) "
        "VALUES (%s, %s, %s, %s, %s);"
    )
    tt_raw_sql = (
        "INSERT INTO ingest_jtta.timetables_raw "
        "(fiscal_year, timetable_file, payload, http_status, received_count, "
        "payload_sha256, fetched_at) "
        "VALUES (%s, %s, %s::jsonb, %s, %s, %s, now());"
    )
    matches_raw_sql = (
        "INSERT INTO ingest_jtta.matches_raw "
        "(fiscal_year, category, payload, http_status, received_count, "
        "payload_sha256, fetched_at) "
        "VALUES (%s, %s, %s::jsonb, %s, %s, %s, now());"
    )
    runs_sql = (
        "INSERT INTO ingest_jtta.ingest_runs "
        "(endpoint, entity_key, status, started_at, finished_at, "
        "http_status, received_count, payload_sha256) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s);"
    )

    bad_cases: list[tuple[type[psycopg.Error], str, tuple[Any, ...]]] = [
        # edition_targets
        (
            psycopg.errors.CheckViolation,
            edition_sql,
            (1999, 2000, "2000", today, today, "{}"),
        ),
        (
            psycopg.errors.CheckViolation,
            edition_sql,
            (2101, 2102, "2102", today, today, "{}"),
        ),
        (
            psycopg.errors.CheckViolation,
            edition_sql,
            (2023, 2023, "2023", today, today, "{}"),
        ),
        (
            psycopg.errors.CheckViolation,
            edition_sql,
            (2022, 2023, "   ", today, today, "{}"),
        ),
        (
            psycopg.errors.CheckViolation,
            edition_sql,
            (2022, 2023, "2023", today, today, "[]"),
        ),
        # timetable_targets
        (
            psycopg.errors.ForeignKeyViolation,
            tt_target_sql,
            (2021, "timetable1.shtml", "Day 1", today, today),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_target_sql,
            (2025, "../timetable1.shtml", "Day 1", today, today),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_target_sql,
            (2025, "timetable.shtml", "Day 1", today, today),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_target_sql,
            (2025, "timetable1.html", "Day 1", today, today),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_target_sql,
            (2025, "timetable1.shtml\n", "Day 1", today, today),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_target_sql,
            (2025, "timetable1.shtml", "   ", today, today),
        ),
        # timetables_raw
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (1999, "timetable1.shtml", "{}", 200, 0, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "bad.shtml", "{}", 200, 0, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "timetable1.shtml", "[]", 200, 0, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "timetable1.shtml", "{}", 99, 0, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "timetable1.shtml", "{}", 600, 0, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "timetable1.shtml", "{}", 200, -1, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "timetable1.shtml", "{}", 200, 0, "A" * 64),
        ),
        (
            psycopg.errors.CheckViolation,
            tt_raw_sql,
            (2025, "timetable1.shtml", "{}", 200, 0, _SHA_A + "\n"),
        ),
        # matches_raw
        (
            psycopg.errors.CheckViolation,
            matches_raw_sql,
            (2101, "MS", "{}", 200, 1, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            matches_raw_sql,
            (2025, "MD", "{}", 200, 1, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            matches_raw_sql,
            (2025, "MS", "[]", 200, 1, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            matches_raw_sql,
            (2025, "MS", "{}", 99, 1, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            matches_raw_sql,
            (2025, "MS", "{}", 200, -1, _SHA_A),
        ),
        (
            psycopg.errors.CheckViolation,
            matches_raw_sql,
            (2025, "MS", "{}", 200, 1, "not-a-sha"),
        ),
        # ingest_runs
        (
            psycopg.errors.CheckViolation,
            runs_sql,
            (
                ENDPOINT_JTTA_MATCHES,
                "2025:MS",
                "pending",
                now_utc,
                now_utc,
                200,
                0,
                None,
            ),
        ),
        (
            psycopg.errors.CheckViolation,
            runs_sql,
            (
                ENDPOINT_JTTA_MATCHES,
                "2025:MS",
                "succeeded",
                now_utc,
                now_utc - timedelta(seconds=1),
                200,
                0,
                None,
            ),
        ),
        (
            psycopg.errors.CheckViolation,
            runs_sql,
            (
                ENDPOINT_JTTA_MATCHES,
                "2025:MS",
                "succeeded",
                now_utc,
                now_utc,
                600,
                0,
                None,
            ),
        ),
        (
            psycopg.errors.CheckViolation,
            runs_sql,
            (
                ENDPOINT_JTTA_MATCHES,
                "2025:MS",
                "succeeded",
                now_utc,
                now_utc,
                200,
                -1,
                None,
            ),
        ),
        (
            psycopg.errors.CheckViolation,
            runs_sql,
            (
                ENDPOINT_JTTA_MATCHES,
                "2025:MS",
                "succeeded",
                now_utc,
                now_utc,
                200,
                0,
                "A" * 64,
            ),
        ),
    ]

    for expected_exc, stmt, params in bad_cases:
        with (
            pytest.raises(expected_exc),
            db_connection.transaction(),
        ):
            db_connection.execute(stmt, params)


# --- timetables_pending lifecycle -------------------------------------------


def test_timetables_pending_full_lifecycle_and_utc_boundaries(
    db_connection: Connection[Any],
) -> None:
    today = _utc_today(db_connection)
    now_utc = _utc_now(db_connection)

    # 1. Edition starting in 2 days (today + 2): exact -1 pause boundary.
    # Unfetched row -> new; fetched row -> paused (absent until start - 1).
    _insert_edition(
        db_connection,
        fiscal_year=2026,
        start_date=today + timedelta(days=2),
        end_date=today + timedelta(days=7),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2026,
        timetable_file="timetable1.shtml",
        first_date=today + timedelta(days=2),
        last_date=today + timedelta(days=2),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2026,
        timetable_file="timetable2.shtml",
        first_date=today + timedelta(days=3),
        last_date=today + timedelta(days=3),
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2026,
        timetable_file="timetable2.shtml",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=0,
    )

    # 2. Edition starting tomorrow (start_date - 1 == today): fetched -> active_window.
    # Also verify timetable_targets extending past edition end_date below.
    _insert_edition(
        db_connection,
        fiscal_year=2025,
        start_date=today + timedelta(days=1),
        end_date=today + timedelta(days=5),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2025,
        timetable_file="timetable1.shtml",
        first_date=today + timedelta(days=1),
        last_date=today + timedelta(days=1),
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2025,
        timetable_file="timetable1.shtml",
        fetched_at=now_utc - timedelta(hours=2),
        received_count=0,
    )

    # 3. Exact end-of-event (effective_end == today via timetable last_date extending
    # past edition end_date) -> active_window.
    _insert_edition(
        db_connection,
        fiscal_year=2022,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=8),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2022,
        timetable_file="timetable9.shtml",
        first_date=today - timedelta(days=1),
        last_date=today,
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2022,
        timetable_file="timetable9.shtml",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=5,
    )

    # 4. Exact +1 and +7 post_event_window boundaries:
    # - 2021: effective_end = today - 1 -> post_event_window
    # - 2024: effective_end = today - 7 (window_end = today) -> post_event_window
    _insert_edition(
        db_connection,
        fiscal_year=2021,
        start_date=today - timedelta(days=6),
        end_date=today - timedelta(days=1),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2021,
        timetable_file="timetable5.shtml",
        first_date=today - timedelta(days=2),
        last_date=today - timedelta(days=1),
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2021,
        timetable_file="timetable5.shtml",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=10,
    )

    _insert_edition(
        db_connection,
        fiscal_year=2024,
        start_date=today - timedelta(days=12),
        end_date=today - timedelta(days=7),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2024,
        timetable_file="timetable5.shtml",
        first_date=today - timedelta(days=8),
        last_date=today - timedelta(days=7),
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2024,
        timetable_file="timetable5.shtml",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=14,
    )

    # 5. Exact +8 boundary (inverted dates: effective_end = today - 8,
    # window_end = today - 1):
    # - timetable1 fetched at 23:59:59 UTC on window_end -> stale_after_end
    # - timetable2 fetched at 00:00:00 UTC on window_end + 1 (today) -> settled
    # - timetable3 fetched in the future -> settled (no loop)
    _insert_edition(
        db_connection,
        fiscal_year=2023,
        start_date=today - timedelta(days=8),
        end_date=today - timedelta(days=14),
    )
    for fname, offset in (
        ("timetable1.shtml", 14),
        ("timetable2.shtml", 13),
        ("timetable3.shtml", 12),
    ):
        _insert_timetable_target(
            db_connection,
            fiscal_year=2023,
            timetable_file=fname,
            first_date=today - timedelta(days=offset),
            last_date=today - timedelta(days=offset),
        )
    window_end_2023 = today - timedelta(days=1)
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2023,
        timetable_file="timetable1.shtml",
        fetched_at=datetime(
            window_end_2023.year,
            window_end_2023.month,
            window_end_2023.day,
            23,
            59,
            59,
            tzinfo=UTC,
        ),
        received_count=20,
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2023,
        timetable_file="timetable2.shtml",
        fetched_at=datetime(today.year, today.month, today.day, 0, 0, 0, tzinfo=UTC),
        received_count=30,
    )
    _insert_timetable_raw(
        db_connection,
        fiscal_year=2023,
        timetable_file="timetable3.shtml",
        fetched_at=now_utc + timedelta(days=2),
        received_count=35,
    )

    for tz in ("UTC", "America/Los_Angeles", "Asia/Tokyo"):
        with db_connection.transaction():
            db_connection.execute("SELECT set_config('TimeZone', %s, true);", (tz,))
            rows = db_connection.execute(
                """
                SELECT fiscal_year, timetable_file, reason, previous_received_count
                FROM ingest_jtta.timetables_pending
                ORDER BY fiscal_year ASC, timetable_file ASC;
                """
            ).fetchall()

        assert [(r["fiscal_year"], r["timetable_file"], r["reason"]) for r in rows] == [
            (2021, "timetable5.shtml", "post_event_window"),
            (2022, "timetable9.shtml", "active_window"),
            (2023, "timetable1.shtml", "stale_after_end"),
            (2024, "timetable5.shtml", "post_event_window"),
            (2025, "timetable1.shtml", "active_window"),
            (2026, "timetable1.shtml", "new"),
        ], f"Unexpected timetables_pending under TimeZone={tz}"
        by_key = {(r["fiscal_year"], r["timetable_file"]): r for r in rows}
        assert by_key[(2023, "timetable1.shtml")]["previous_received_count"] == 20
        assert by_key[(2025, "timetable1.shtml")]["previous_received_count"] == 0
        assert by_key[(2026, "timetable1.shtml")]["previous_received_count"] is None


# --- matches_pending lifecycle ----------------------------------------------


def test_matches_pending_full_lifecycle_and_utc_boundaries(
    db_connection: Connection[Any],
) -> None:
    today = _utc_today(db_connection)
    now_utc = _utc_now(db_connection)

    # 1. Future edition starting in 2 days (today + 2): excluded until start - 1 UTC.
    _insert_edition(
        db_connection,
        fiscal_year=2026,
        start_date=today + timedelta(days=2),
        end_date=today + timedelta(days=7),
    )

    # 2. Edition starting tomorrow (start_date - 1 == today, JST UTC+9 Day-1 buffer):
    # MS not fetched -> new; WS fetched -> active_window.
    _insert_edition(
        db_connection,
        fiscal_year=2025,
        start_date=today + timedelta(days=1),
        end_date=today + timedelta(days=6),
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2025,
        category="WS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=40,
    )

    # 3. Exact end-of-event (effective_end == today -> active_window) vs
    # effective_end == today - 1 (-> post_event_window).
    _insert_edition(
        db_connection,
        fiscal_year=2022,
        start_date=today - timedelta(days=5),
        end_date=today,
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2022,
        category="MS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=200,
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2022,
        category="WS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=200,
    )

    _insert_edition(
        db_connection,
        fiscal_year=2021,
        start_date=today - timedelta(days=6),
        end_date=today - timedelta(days=1),
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2021,
        category="MS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=204,
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2021,
        category="WS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=206,
    )

    # 4. Exact +7 boundary (effective_end = today - 7 -> window_end = today).
    _insert_edition(
        db_connection,
        fiscal_year=2024,
        start_date=today - timedelta(days=12),
        end_date=today - timedelta(days=7),
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2024,
        category="MS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=224,
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2024,
        category="WS",
        fetched_at=now_utc - timedelta(hours=1),
        received_count=0,
    )

    # 5. Exact +8 boundary (inverted dates: effective_end = today - 8,
    # window_end = today - 1):
    # - MS fetched at 23:59:59 UTC on window_end -> stale_after_end
    # - WS fetched at 00:00:00 UTC on window_end + 1 (today) -> settled
    _insert_edition(
        db_connection,
        fiscal_year=2023,
        start_date=today - timedelta(days=8),
        end_date=today - timedelta(days=13),
    )
    window_end_2023 = today - timedelta(days=1)
    _insert_matches_raw(
        db_connection,
        fiscal_year=2023,
        category="MS",
        fetched_at=datetime(
            window_end_2023.year,
            window_end_2023.month,
            window_end_2023.day,
            23,
            59,
            59,
            tzinfo=UTC,
        ),
        received_count=223,
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2023,
        category="WS",
        fetched_at=datetime(today.year, today.month, today.day, 0, 0, 0, tzinfo=UTC),
        received_count=222,
    )

    # 6. Historical backfill (ended years ago): unfetched MS -> new; WS with
    # future fetched_at -> settled cleanly.
    _insert_edition(
        db_connection,
        fiscal_year=2020,
        start_date=date(2021, 1, 11),
        end_date=date(2021, 1, 17),
    )
    _insert_matches_raw(
        db_connection,
        fiscal_year=2020,
        category="WS",
        fetched_at=now_utc + timedelta(days=1),
        received_count=246,
    )

    for tz in ("UTC", "America/Los_Angeles", "Asia/Tokyo"):
        with db_connection.transaction():
            db_connection.execute("SELECT set_config('TimeZone', %s, true);", (tz,))
            rows = db_connection.execute(
                """
                SELECT fiscal_year, category, reason, previous_received_count
                FROM ingest_jtta.matches_pending
                ORDER BY fiscal_year ASC, category ASC;
                """
            ).fetchall()

        assert [(r["fiscal_year"], r["category"], r["reason"]) for r in rows] == [
            (2020, "MS", "new"),
            (2021, "MS", "post_event_window"),
            (2021, "WS", "post_event_window"),
            (2022, "MS", "active_window"),
            (2022, "WS", "active_window"),
            (2023, "MS", "stale_after_end"),
            (2024, "MS", "post_event_window"),
            (2024, "WS", "post_event_window"),
            (2025, "MS", "new"),
            (2025, "WS", "active_window"),
        ], f"Unexpected matches_pending under TimeZone={tz}"
        by_key = {(r["fiscal_year"], r["category"]): r for r in rows}
        assert by_key[(2020, "MS")]["previous_received_count"] is None
        assert by_key[(2023, "MS")]["previous_received_count"] == 223
        assert by_key[(2024, "WS")]["previous_received_count"] == 0
        assert by_key[(2025, "MS")]["previous_received_count"] is None


# --- cooldowns & exponential backoff ----------------------------------------


def test_ingest_run_cooldowns_backoff_tiers_expiry_and_reset(
    db_connection: Connection[Any],
) -> None:
    today = _utc_today(db_connection)
    now_utc = _utc_now(db_connection)

    _insert_edition(
        db_connection,
        fiscal_year=2025,
        start_date=today - timedelta(days=2),
        end_date=today + timedelta(days=2),
    )
    _insert_edition(
        db_connection,
        fiscal_year=2024,
        start_date=today - timedelta(days=2),
        end_date=today + timedelta(days=2),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2025,
        timetable_file="timetable1.shtml",
        first_date=today - timedelta(days=2),
        last_date=today - timedelta(days=2),
    )
    _insert_timetable_target(
        db_connection,
        fiscal_year=2025,
        timetable_file="timetable2.shtml",
        first_date=today - timedelta(days=1),
        last_date=today - timedelta(days=1),
    )

    # 1 failure -> 1h cooldown (active), blocks matches_pending for 2025:MS.
    t1 = now_utc - timedelta(minutes=10)
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2025:MS",
        status="failed",
        started_at=t1,
        finished_at=t1,
        http_status=503,
        error="503",
    )

    # 1 expired failure (2 hours ago -> retry_after 1 hour ago <= now):
    # still present in ingest_run_cooldowns, must NOT block matches_pending.
    t_exp = now_utc - timedelta(hours=2)
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2024:MS",
        status="failed",
        started_at=t_exp,
        finished_at=t_exp,
        http_status=503,
        error="expired-1h",
    )

    # 2 failures -> 4h cooldown, blocks timetables_pending for 2025:timetable1.shtml.
    for mins in (50, 20):
        ts = now_utc - timedelta(minutes=mins)
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_JTTA_TIMETABLE,
            entity_key="2025:timetable1.shtml",
            status="failed",
            started_at=ts,
            finished_at=ts,
            http_status=500,
            error="500",
        )

    # Cross-endpoint isolation: failing jtta_matches on key "2025:timetable2.shtml"
    # must NOT block jtta_timetable for 2025:timetable2.shtml.
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2025:timetable2.shtml",
        status="failed",
        started_at=t1,
        finished_at=t1,
        http_status=503,
        error="wrong-endpoint",
    )

    # 3 failures -> 24h cooldown.
    for hrs in (3, 2, 1):
        ts = now_utc - timedelta(hours=hrs)
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_JTTA_MATCHES,
            entity_key="2022:MS",
            status="failed",
            started_at=ts,
            finished_at=ts,
            http_status=503,
            error="503",
        )

    # Exact 4 failures -> 7d cooldown.
    for hrs in (4, 3, 2, 1):
        ts = now_utc - timedelta(hours=hrs)
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_JTTA_MATCHES,
            entity_key="2021:MS",
            status="failed",
            started_at=ts,
            finished_at=ts,
            http_status=503,
            error="503",
        )

    # 5 failures -> still capped at 7d cooldown.
    for hrs in (5, 4, 3, 2, 1):
        ts = now_utc - timedelta(hours=hrs)
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_JTTA_MATCHES,
            entity_key="2023:MS",
            status="failed",
            started_at=ts,
            finished_at=ts,
            http_status=503,
            error="503",
        )

    # Failure older than 7 days -> expired from cooldown view altogether.
    old_ts = now_utc - timedelta(days=8)
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2020:MS",
        status="failed",
        started_at=old_ts,
        finished_at=old_ts,
        http_status=503,
        error="old",
    )

    # Failed -> succeeded -> failed: pre-recovery failure must not count (count=1, 1h).
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2020:WS",
        status="failed",
        started_at=now_utc - timedelta(hours=3),
        finished_at=now_utc - timedelta(hours=3),
        http_status=503,
        error="before-recovery",
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2020:WS",
        status="succeeded",
        started_at=now_utc - timedelta(hours=2),
        finished_at=now_utc - timedelta(hours=2),
        http_status=200,
        received_count=200,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2020:WS",
        status="failed",
        started_at=now_utc - timedelta(minutes=15),
        finished_at=now_utc - timedelta(minutes=15),
        http_status=503,
        error="after-recovery",
    )

    # Same-timestamp failed -> succeeded (higher run_id is succeeded) -> cleared.
    tie_ts = now_utc - timedelta(minutes=5)
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2025:WS",
        status="failed",
        started_at=tie_ts,
        finished_at=tie_ts,
        http_status=503,
        error="transient",
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2025:WS",
        status="succeeded",
        started_at=tie_ts,
        finished_at=tie_ts,
        http_status=200,
        received_count=10,
    )

    # Same-timestamp succeeded -> failed (higher run_id is failed) -> stays in cooldown.
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2024:WS",
        status="succeeded",
        started_at=tie_ts,
        finished_at=tie_ts,
        http_status=200,
        received_count=10,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_JTTA_MATCHES,
        entity_key="2024:WS",
        status="failed",
        started_at=tie_ts,
        finished_at=tie_ts,
        http_status=503,
        error="failed-after-ok",
    )

    cooldowns = {
        (r["endpoint"], r["entity_key"]): r
        for r in db_connection.execute(
            """
            SELECT endpoint, entity_key, failure_count, last_failed_at, retry_after
            FROM ingest_jtta.ingest_run_cooldowns;
            """
        ).fetchall()
    }

    assert set(cooldowns) == {
        (ENDPOINT_JTTA_MATCHES, "2025:MS"),
        (ENDPOINT_JTTA_MATCHES, "2024:MS"),
        (ENDPOINT_JTTA_MATCHES, "2024:WS"),
        (ENDPOINT_JTTA_MATCHES, "2025:timetable2.shtml"),
        (ENDPOINT_JTTA_TIMETABLE, "2025:timetable1.shtml"),
        (ENDPOINT_JTTA_MATCHES, "2022:MS"),
        (ENDPOINT_JTTA_MATCHES, "2021:MS"),
        (ENDPOINT_JTTA_MATCHES, "2023:MS"),
        (ENDPOINT_JTTA_MATCHES, "2020:WS"),
    }

    def _backoff(endpoint: str, key: str) -> timedelta:
        row = cooldowns[(endpoint, key)]
        return row["retry_after"] - row["last_failed_at"]

    assert _backoff(ENDPOINT_JTTA_MATCHES, "2025:MS") == timedelta(hours=1)
    assert _backoff(ENDPOINT_JTTA_MATCHES, "2020:WS") == timedelta(hours=1)
    assert cooldowns[(ENDPOINT_JTTA_MATCHES, "2020:WS")]["failure_count"] == 1
    assert _backoff(ENDPOINT_JTTA_TIMETABLE, "2025:timetable1.shtml") == timedelta(
        hours=4
    )
    assert _backoff(ENDPOINT_JTTA_MATCHES, "2022:MS") == timedelta(hours=24)
    assert cooldowns[(ENDPOINT_JTTA_MATCHES, "2021:MS")]["failure_count"] == 4
    assert _backoff(ENDPOINT_JTTA_MATCHES, "2021:MS") == timedelta(days=7)
    assert cooldowns[(ENDPOINT_JTTA_MATCHES, "2023:MS")]["failure_count"] == 5
    assert _backoff(ENDPOINT_JTTA_MATCHES, "2023:MS") == timedelta(days=7)

    # 2025:MS and 2024:WS are suppressed by active cooldowns; 2024:MS (expired
    # cooldown) and 2025:WS (recovered) stay eligible.
    pending_matches = db_connection.execute(
        """
        SELECT fiscal_year, category
        FROM ingest_jtta.matches_pending
        ORDER BY fiscal_year ASC, category ASC;
        """
    ).fetchall()
    assert [(r["fiscal_year"], r["category"]) for r in pending_matches] == [
        (2024, "MS"),
        (2025, "WS"),
    ]

    # 2025:timetable1.shtml is suppressed; 2025:timetable2.shtml stays eligible
    # despite a failure on the jtta_matches endpoint with the same entity_key.
    pending_tt = db_connection.execute(
        """
        SELECT fiscal_year, timetable_file
        FROM ingest_jtta.timetables_pending
        ORDER BY fiscal_year ASC, timetable_file ASC;
        """
    ).fetchall()
    assert [(r["fiscal_year"], r["timetable_file"]) for r in pending_tt] == [
        (2025, "timetable2.shtml")
    ]
