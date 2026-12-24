"""Integration tests for ``ingest_mltt`` tables, pending views, and cooldowns."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

from tt_stats.core.ingest_runs import (
    ENDPOINT_MLTT_MATCH_RESULT,
    ENDPOINT_MLTT_SCHEDULE_MATCHES,
)

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64


def _uuid(n: int) -> str:
    """Return a deterministic lowercase UUID containing a-f hex letters."""
    return f"aaaaaaaa-bbbb-4ccc-8ddd-{n:012x}"


_SEASON_2 = _uuid(1)
_SEASON_3 = _uuid(2)
_SEASON_4 = _uuid(3)
_TEAM_A = _uuid(0xA1)
_TEAM_B = _uuid(0xB2)
_TEAM_C = _uuid(0xC3)


def _utc_today(conn: Connection[Any]) -> date:
    """Read PostgreSQL's own UTC date so boundary tests never drift across midnight."""
    row = conn.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert row is not None
    return row["today"]


def _insert_season(
    conn: Connection[Any],
    *,
    season_id: str,
    season_number: int,
    season_start_year: int,
    season_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    is_current_season: bool = False,
    raw_season: dict[str, Any] | None = None,
) -> None:
    season = f"{season_start_year}-{season_start_year + 1}"
    name = season_name if season_name is not None else f"Season {season_number}"
    conn.execute(
        """
        INSERT INTO ingest_mltt.season_targets (
            season_id,
            season_number,
            season,
            season_start_year,
            season_name,
            start_date,
            end_date,
            is_current_season,
            raw_season
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb);
        """,
        (
            season_id,
            season_number,
            season,
            season_start_year,
            name,
            start_date,
            end_date,
            is_current_season,
            json.dumps(raw_season or {"id": season_id, "seasonName": name}),
        ),
    )


def _insert_schedule(
    conn: Connection[Any],
    *,
    schedule_id: str,
    season_id: str,
    start_date: date,
    end_date: date,
    venue: str | None = "Viking Pavilion",
    city: str | None = "Portland",
    state: str | None = "Oregon",
    raw_schedule: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_mltt.schedule_targets (
            schedule_id,
            season_id,
            venue,
            city,
            state,
            start_date,
            end_date,
            raw_schedule
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb);
        """,
        (
            schedule_id,
            season_id,
            venue,
            city,
            state,
            start_date,
            end_date,
            json.dumps(raw_schedule or {"id": schedule_id, "venue": venue}),
        ),
    )


def _insert_schedule_matches_raw(
    conn: Connection[Any],
    *,
    schedule_id: str,
    season_id: str,
    payload: list[Any],
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int | None = None,
    sha256: str = _SHA_A,
) -> None:
    count = received_count if received_count is not None else len(payload)
    conn.execute(
        """
        INSERT INTO ingest_mltt.schedule_matches_raw (
            schedule_id,
            season_id,
            payload,
            http_status,
            received_count,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s, %s::jsonb, %s, %s, %s, %s);
        """,
        (
            schedule_id,
            season_id,
            json.dumps(payload),
            http_status,
            count,
            sha256,
            fetched_at,
        ),
    )


def _insert_match_raw(
    conn: Connection[Any],
    *,
    match_id: str,
    schedule_id: str,
    season_id: str,
    team1_id: str = _TEAM_A,
    team2_id: str = _TEAM_B,
    schedule_team1_points: int | None = 13,
    schedule_team2_points: int | None = 8,
    payload: dict[str, Any] | None = None,
    fetched_at: datetime,
    http_status: int = 200,
    received_count: int = 4,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_mltt.matches_raw (
            match_id,
            schedule_id,
            season_id,
            team1_id,
            team2_id,
            schedule_team1_points,
            schedule_team2_points,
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
            schedule_id,
            season_id,
            team1_id,
            team2_id,
            schedule_team1_points,
            schedule_team2_points,
            json.dumps(payload if payload is not None else {"teamA": {}, "teamB": {}}),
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
        INSERT INTO ingest_mltt.ingest_runs (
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


def _tie_item(
    match_id: str,
    *,
    schedule_id: str,
    match_date: str | None,
    start_date_time: str | None = None,
    team1_id: str | None = _TEAM_A,
    team2_id: str | None = _TEAM_B,
    team1_points: Any = 13,
    team2_points: Any = 8,
    use_nested_team_ids: bool = False,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": match_id,
        "scheduleId": schedule_id,
        "date": match_date,
        "team1": {"id": team1_id, "points": team1_points},
        "team2": {"id": team2_id, "points": team2_points},
    }
    if start_date_time is not None:
        item["startDateTime"] = start_date_time
    if not use_nested_team_ids:
        item["team1Id"] = team1_id
        item["team2Id"] = team2_id
    return item


# --- table constraints & inverted upstream dates ----------------------------


def test_mltt_table_constraints_allow_inverted_dates_and_reject_bad_rows(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)

    # Real Season 4 upstream typo: end_date < start_date must NOT fail discovery.
    _insert_season(
        db_connection,
        season_id=_SEASON_4,
        season_number=4,
        season_start_year=2026,
        start_date=date(2026, 9, 1),
        end_date=date(2026, 4, 30),
        is_current_season=True,
    )
    # Inverted schedule dates and NULL optional venue/city/state accepted.
    _insert_schedule(
        db_connection,
        schedule_id=_uuid(10),
        season_id=_SEASON_4,
        start_date=date(2026, 10, 12),
        end_date=date(2026, 10, 10),
        venue=None,
        city=None,
        state=None,
    )

    # Duplicate season_number rejected.
    with pytest.raises(psycopg.errors.UniqueViolation):
        _insert_season(
            db_connection,
            season_id=_uuid(999),
            season_number=4,
            season_start_year=2026,
        )

    # Uppercase UUID (contains a-f) and non-UUID IDs rejected.
    assert _SEASON_2.upper() != _SEASON_2
    for bad_id in (_SEASON_2.upper(), "not-a-uuid"):
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_season(
                db_connection,
                season_id=bad_id,
                season_number=2,
                season_start_year=2024,
            )

    # season_targets domain constraints.
    for bad_num, bad_year, bad_name in (
        (0, 2024, "Season 0"),
        (2, 2022, "Season 2"),
        (2, 2101, "Season 2"),
        (2, 2024, "   "),
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_season(
                db_connection,
                season_id=_SEASON_2,
                season_number=bad_num,
                season_start_year=bad_year,
                season_name=bad_name,
            )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_mltt.season_targets (
                season_id, season_number, season, season_start_year,
                season_name, raw_season
            )
            VALUES (%s, 2, '2024-2026', 2024, 'Season 2', '{}'::jsonb);
            """,
            (_SEASON_2,),
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_mltt.season_targets (
                season_id, season_number, season, season_start_year,
                season_name, raw_season
            )
            VALUES (%s, 2, '2024-2025', 2024, 'Season 2', '[]'::jsonb);
            """,
            (_SEASON_2,),
        )

    # Orphan schedule_targets rejected by FK; blank optional strings & bad JSON fail.
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        _insert_schedule(
            db_connection,
            schedule_id=_uuid(11),
            season_id=_uuid(888),
            start_date=date(2026, 10, 1),
            end_date=date(2026, 10, 3),
        )
    for bad_venue, bad_city, bad_state in (
        ("  ", "Portland", "Oregon"),
        ("Arena", "", "Oregon"),
        ("Arena", "Portland", " "),
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_schedule(
                db_connection,
                schedule_id=_uuid(12),
                season_id=_SEASON_4,
                start_date=date(2026, 10, 1),
                end_date=date(2026, 10, 3),
                venue=bad_venue,
                city=bad_city,
                state=bad_state,
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_mltt.schedule_targets (
                schedule_id, season_id, start_date, end_date, raw_schedule
            )
            VALUES (%s, %s, '2026-10-01', '2026-10-03', '[]'::jsonb);
            """,
            (_uuid(13), _SEASON_4),
        )

    # schedule_matches_raw payload/http_status/received_count/sha256 constraints.
    for payload_json, status, count, sha in (
        ("{}", 200, 0, _SHA_A),
        ("[]", 99, 0, _SHA_A),
        ("[]", 200, -1, _SHA_A),
        ("[]", 200, 0, "short"),
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            db_connection.execute(
                """
                INSERT INTO ingest_mltt.schedule_matches_raw (
                    schedule_id, season_id, payload, http_status,
                    received_count, payload_sha256, fetched_at
                )
                VALUES (%s, %s, %s::jsonb, %s, %s, %s, now());
                """,
                (_uuid(10), _SEASON_4, payload_json, status, count, sha),
            )

    # matches_raw distinct teams, non-negative points, payload, http_status, sha256.
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            match_id=_uuid(50),
            schedule_id=_uuid(10),
            season_id=_SEASON_4,
            team1_id=_TEAM_A,
            team2_id=_TEAM_A,
            fetched_at=now,
        )
    bad_match_cases: tuple[dict[str, Any], ...] = (
        {"schedule_team1_points": -1},
        {"schedule_team2_points": -1},
        {"http_status": 600},
        {"received_count": -1},
        {"sha256": "Z" * 64},
    )
    for bad_match_kwargs in bad_match_cases:
        with pytest.raises(psycopg.errors.CheckViolation):
            _insert_match_raw(
                db_connection,
                match_id=_uuid(51),
                schedule_id=_uuid(10),
                season_id=_SEASON_4,
                fetched_at=now,
                **bad_match_kwargs,
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_mltt.matches_raw (
                match_id, schedule_id, season_id, team1_id, team2_id,
                payload, http_status, received_count, payload_sha256, fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, '[]'::jsonb, 200, 0, %s, now());
            """,
            (_uuid(52), _uuid(10), _SEASON_4, _TEAM_A, _TEAM_B, _SHA_A),
        )

    # ingest_runs constraints.
    for run_params in (
        ("unknown", now, now, 200, 0, _SHA_A),
        ("succeeded", now, now - timedelta(seconds=1), 200, 0, _SHA_A),
        ("succeeded", now, now, 600, 0, _SHA_A),
        ("succeeded", now, now, 200, -1, _SHA_A),
        ("succeeded", now, now, 200, 0, "bad-sha"),
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            db_connection.execute(
                """
                INSERT INTO ingest_mltt.ingest_runs (
                    endpoint, entity_key, status, started_at, finished_at,
                    http_status, received_count, payload_sha256
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                """,
                (ENDPOINT_MLTT_MATCH_RESULT, _uuid(60), *run_params),
            )


# --- schedules_pending lifecycle & exact UTC date boundaries ----------------


def test_schedules_pending_lifecycle_boundaries_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    utc_midnight_today = datetime.combine(today, datetime.min.time(), tzinfo=UTC)
    _insert_season(
        db_connection,
        season_id=_SEASON_4,
        season_number=4,
        season_start_year=2026,
        is_current_season=True,
    )

    # 1. Future weekend (+30 days), never fetched -> 'new' (captures upcoming fixtures).
    s_future_new = _uuid(101)
    _insert_schedule(
        db_connection,
        schedule_id=s_future_new,
        season_id=_SEASON_4,
        start_date=today + timedelta(days=30),
        end_date=today + timedelta(days=32),
    )

    # 2. Future weekend (+2 days), already fetched -> paused until start_date - 1.
    s_future_fetched = _uuid(102)
    _insert_schedule(
        db_connection,
        schedule_id=s_future_fetched,
        season_id=_SEASON_4,
        start_date=today + timedelta(days=2),
        end_date=today + timedelta(days=4),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_future_fetched,
        season_id=_SEASON_4,
        payload=[],
        fetched_at=now - timedelta(hours=1),
    )

    # 3. Starting tomorrow (start_date - 1 == today), fetched -> 'active_window'.
    s_eve = _uuid(103)
    _insert_schedule(
        db_connection,
        schedule_id=s_eve,
        season_id=_SEASON_4,
        start_date=today + timedelta(days=1),
        end_date=today + timedelta(days=3),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_eve,
        season_id=_SEASON_4,
        payload=[],
        fetched_at=now - timedelta(days=5),
    )

    # 4. Ending today (today == effective_end_date) -> 'active_window'.
    s_end_today = _uuid(109)
    _insert_schedule(
        db_connection,
        schedule_id=s_end_today,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=2),
        end_date=today,
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_end_today,
        season_id=_SEASON_4,
        payload=[],
        fetched_at=now - timedelta(hours=2),
    )

    # 5. Ended yesterday (today == effective_end_date + 1) -> 'post_event_window'.
    s_day1 = _uuid(110)
    _insert_schedule(
        db_connection,
        schedule_id=s_day1,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=3),
        end_date=today - timedelta(days=1),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_day1,
        season_id=_SEASON_4,
        payload=[],
        fetched_at=now - timedelta(hours=2),
    )

    # 6. Ended 7 days ago (today == window_end), already fetched -> 'post_event_window'.
    s_day7 = _uuid(104)
    _insert_schedule(
        db_connection,
        schedule_id=s_day7,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=9),
        end_date=today - timedelta(days=7),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_day7,
        season_id=_SEASON_4,
        payload=[{"id": _uuid(9001)}],
        fetched_at=now - timedelta(hours=2),
    )

    # 7. Ended 8 days ago (today == window_end + 1), fetched at 23:59:59 UTC on
    #    window_end -> 'stale_after_end'.
    s_day8_stale = _uuid(105)
    _insert_schedule(
        db_connection,
        schedule_id=s_day8_stale,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=8),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_day8_stale,
        season_id=_SEASON_4,
        payload=[{"id": _uuid(9002)}],
        fetched_at=utc_midnight_today - timedelta(seconds=1),
    )

    # 8. Ended 8 days ago, fetched at 00:00:00 UTC today (> window_end) -> settled!
    s_day8_settled = _uuid(106)
    _insert_schedule(
        db_connection,
        schedule_id=s_day8_settled,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=8),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_day8_settled,
        season_id=_SEASON_4,
        payload=[{"id": _uuid(9003)}],
        fetched_at=utc_midnight_today,
    )

    # 9. Inverted dates (start_date = today - 7, end_date = today - 10):
    #    GREATEST(start_date, end_date) + 7 == today -> 'post_event_window'.
    s_inverted = _uuid(107)
    _insert_schedule(
        db_connection,
        schedule_id=s_inverted,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=7),
        end_date=today - timedelta(days=10),
    )
    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=s_inverted,
        season_id=_SEASON_4,
        payload=[],
        fetched_at=now - timedelta(days=2),
    )

    # 10. Eligible 'new' schedule suppressed by active cooldown on schedule endpoint,
    #     while an unrelated match_result cooldown on the same UUID does NOT suppress.
    s_cooled = _uuid(108)
    _insert_schedule(
        db_connection,
        schedule_id=s_cooled,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=30),
        end_date=today - timedelta(days=28),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
        entity_key=s_cooled,
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )

    s_other_endpoint_fail = _uuid(111)
    _insert_schedule(
        db_connection,
        schedule_id=s_other_endpoint_fail,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=30),
        end_date=today - timedelta(days=28),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=s_other_endpoint_fail,
        status="failed",
        finished_at=now - timedelta(minutes=10),
    )

    rows = db_connection.execute(
        """
        SELECT schedule_id, reason, previous_received_count
        FROM ingest_mltt.schedules_pending
        ORDER BY schedule_id;
        """
    ).fetchall()
    by_id = {row["schedule_id"]: row for row in rows}
    assert set(by_id) == {
        s_future_new,
        s_eve,
        s_end_today,
        s_day1,
        s_day7,
        s_day8_stale,
        s_inverted,
        s_other_endpoint_fail,
    }
    assert by_id[s_future_new]["reason"] == "new"
    assert by_id[s_future_new]["previous_received_count"] is None
    assert by_id[s_eve]["reason"] == "active_window"
    assert by_id[s_eve]["previous_received_count"] == 0
    assert by_id[s_end_today]["reason"] == "active_window"
    assert by_id[s_day1]["reason"] == "post_event_window"
    assert by_id[s_day7]["reason"] == "post_event_window"
    assert by_id[s_day7]["previous_received_count"] == 1
    assert by_id[s_day8_stale]["reason"] == "stale_after_end"
    assert by_id[s_inverted]["reason"] == "post_event_window"
    assert by_id[s_other_endpoint_fail]["reason"] == "new"


# --- matches_pending lifecycle, JSONB safety, deduplication & score updates -


def test_matches_pending_lifecycle_score_updates_and_jsonb_safety(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    utc_midnight_today = datetime.combine(today, datetime.min.time(), tzinfo=UTC)
    _insert_season(
        db_connection,
        season_id=_SEASON_4,
        season_number=4,
        season_start_year=2026,
        is_current_season=True,
    )
    sched_past = _uuid(201)
    sched_recent = _uuid(202)
    sched_future = _uuid(203)
    sched_orphan = _uuid(204)  # No schedule_targets row
    _insert_schedule(
        db_connection,
        schedule_id=sched_past,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=20),
        end_date=today - timedelta(days=18),
    )
    _insert_schedule(
        db_connection,
        schedule_id=sched_recent,
        season_id=_SEASON_4,
        start_date=today - timedelta(days=8),
        end_date=today - timedelta(days=7),
    )
    _insert_schedule(
        db_connection,
        schedule_id=sched_future,
        season_id=_SEASON_4,
        start_date=today + timedelta(days=20),
        end_date=today + timedelta(days=22),
    )

    m_future_zero = _uuid(301)  # Upcoming 0-0 -> excluded
    m_future_played = _uuid(314)  # Future date with points > 0 -> 'new'
    m_today_zero = _uuid(302)  # Match day 0-0 -> 'new'
    m_played_new = _uuid(303)  # Past 13-8, nested team IDs, uppercase UUID -> 'new'
    m_score_upd = _uuid(304)  # Past settled, schedule points changed -> 'score_updated'
    m_team_upd = _uuid(305)  # Past settled, team2_id changed -> 'score_updated'
    m_null_glitch = _uuid(306)  # Past settled, schedule points became NULL -> settled
    m_day7_grace = _uuid(307)  # Ended 7 days ago, fetched -> 'grace_window'
    m_day8_stale = _uuid(308)  # Ended 8 days ago, fetched at 23:59:59 -> stale
    m_day8_settled = _uuid(309)  # Ended 8 days ago, fetched at 00:00:00 -> settled
    m_cooled = _uuid(310)  # Eligible 'new', in cooldown -> excluded
    m_dedup = _uuid(311)  # Appears in two schedules -> newest schedule_fetched_at wins
    m_same_sched_dup = _uuid(315)  # Duplicate in one schedule -> scored row wins
    m_bad_date = _uuid(312)  # Invalid 2025-02-29 -> NULL match_date, falls back
    m_zero_year = _uuid(313)  # Year 0000-01-01 -> must NOT crash ::date cast
    m_leap_valid = _uuid(316)  # Valid leap day 2024-02-29 + ISO timestamp prefix
    m_century_nonleap = _uuid(317)  # 1900-02-29 rejected; falls back to startDateTime
    m_apr31 = _uuid(318)  # 2026-04-31 rejected; falls back to schedule end_date
    m_malformed_pts = _uuid(319)  # Malformed points (bool/float/10-digit) -> NULL pts
    m_orphan_dated = _uuid(320)  # Orphan schedule_matches_raw with valid date -> 'new'
    m_orphan_nodate_pts = _uuid(321)  # Orphan, NULL date + points > 0 -> 'new'
    m_orphan_nodate_zero = _uuid(322)  # Orphan, NULL date + points 0 -> excluded

    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=sched_future,
        season_id=_SEASON_4,
        payload=[
            _tie_item(
                m_future_zero,
                schedule_id=sched_future,
                match_date=(today + timedelta(days=20)).isoformat(),
                team1_points=0,
                team2_points=0,
            ),
            _tie_item(
                m_future_played,
                schedule_id=sched_future,
                match_date=(today + timedelta(days=20)).isoformat(),
                team1_points=12,
                team2_points=9,
            ),
            # Malformed rows must be ignored cleanly without crashing the view.
            "not-an-object",
            {"id": "not-a-uuid", "team1Id": _TEAM_A, "team2Id": _TEAM_B},
            {
                "id": _uuid(398),
                "date": "2026-04-31",
                "team1Id": _TEAM_A,
                "team2Id": _TEAM_B,
                "team1": "not-an-object",
                "team2": {"points": True},
            },
            _tie_item(
                _uuid(399),
                schedule_id=sched_future,
                match_date=today.isoformat(),
                team1_id=_TEAM_A,
                team2_id=_TEAM_A,
            ),
        ],
        fetched_at=now - timedelta(hours=1),
    )

    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=sched_past,
        season_id=_SEASON_4,
        payload=[
            _tie_item(
                m_played_new.upper(),
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_id=_TEAM_A.upper(),
                team2_id=_TEAM_B.upper(),
                team1_points="13",
                team2_points="8",
                use_nested_team_ids=True,
            ),
            _tie_item(
                m_score_upd,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points=14,
                team2_points=7,
            ),
            _tie_item(
                m_team_upd,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_id=_TEAM_A,
                team2_id=_TEAM_C,
                team1_points=13,
                team2_points=8,
            ),
            _tie_item(
                m_null_glitch,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points=None,
                team2_points=None,
            ),
            _tie_item(
                m_cooled,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points=12,
                team2_points=9,
            ),
            _tie_item(
                m_dedup,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points=10,
                team2_points=11,
            ),
            # Duplicate within the same schedule array: unscored stub first,
            # scored row second -> scored row must win deterministically.
            _tie_item(
                m_same_sched_dup,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points=0,
                team2_points=0,
            ),
            _tie_item(
                m_same_sched_dup,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points=15,
                team2_points=6,
            ),
            _tie_item(
                m_bad_date,
                schedule_id=sched_past,
                match_date="2025-02-29",
                team1_points=15,
                team2_points=6,
            ),
            _tie_item(
                m_zero_year,
                schedule_id=sched_past,
                match_date="0000-01-01",
                team1_points=16,
                team2_points=5,
            ),
            _tie_item(
                m_leap_valid,
                schedule_id=sched_past,
                match_date="2024-02-29T18:00:00.000Z",
                team1_points=11,
                team2_points=10,
            ),
            _tie_item(
                m_century_nonleap,
                schedule_id=sched_past,
                match_date="1900-02-29",
                start_date_time="2025-03-01T19:00:00.000Z",
                team1_points=12,
                team2_points=9,
            ),
            _tie_item(
                m_apr31,
                schedule_id=sched_past,
                match_date="2026-04-31",
                team1_points=13,
                team2_points=8,
            ),
            _tie_item(
                m_malformed_pts,
                schedule_id=sched_past,
                match_date=(today - timedelta(days=19)).isoformat(),
                team1_points="9999999999",  # 10 digits > 9-digit int guard
                team2_points=13.5,
            ),
        ],
        fetched_at=now - timedelta(hours=3),
    )

    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=sched_recent,
        season_id=_SEASON_4,
        payload=[
            _tie_item(
                m_today_zero,
                schedule_id=sched_recent,
                match_date=today.isoformat(),
                team1_points=0,
                team2_points=0,
            ),
            _tie_item(
                m_day7_grace,
                schedule_id=sched_recent,
                match_date=(today - timedelta(days=7)).isoformat(),
                team1_points=11,
                team2_points=10,
            ),
            _tie_item(
                m_day8_stale,
                schedule_id=sched_recent,
                match_date=(today - timedelta(days=8)).isoformat(),
                team1_points=11,
                team2_points=10,
            ),
            _tie_item(
                m_day8_settled,
                schedule_id=sched_recent,
                match_date=(today - timedelta(days=8)).isoformat(),
                team1_points=11,
                team2_points=10,
            ),
            # Newer schedule_fetched_at overrides sched_past for m_dedup.
            _tie_item(
                m_dedup,
                schedule_id=sched_recent,
                match_date=(today - timedelta(days=7)).isoformat(),
                team1_points=14,
                team2_points=7,
            ),
        ],
        fetched_at=now - timedelta(hours=1),
    )

    _insert_schedule_matches_raw(
        db_connection,
        schedule_id=sched_orphan,
        season_id=_SEASON_4,
        payload=[
            _tie_item(
                m_orphan_dated,
                schedule_id=sched_orphan,
                match_date=(today - timedelta(days=2)).isoformat(),
                team1_points=0,
                team2_points=0,
            ),
            _tie_item(
                m_orphan_nodate_pts,
                schedule_id=sched_orphan,
                match_date=None,
                team1_points=13,
                team2_points=8,
            ),
            _tie_item(
                m_orphan_nodate_zero,
                schedule_id=sched_orphan,
                match_date=None,
                team1_points=0,
                team2_points=0,
            ),
        ],
        fetched_at=now - timedelta(hours=1),
    )

    _insert_match_raw(
        db_connection,
        match_id=m_score_upd,
        schedule_id=sched_past,
        season_id=_SEASON_4,
        schedule_team1_points=13,
        schedule_team2_points=8,
        fetched_at=now,
    )
    _insert_match_raw(
        db_connection,
        match_id=m_team_upd,
        schedule_id=sched_past,
        season_id=_SEASON_4,
        team1_id=_TEAM_A,
        team2_id=_TEAM_B,
        schedule_team1_points=13,
        schedule_team2_points=8,
        fetched_at=now,
    )
    _insert_match_raw(
        db_connection,
        match_id=m_null_glitch,
        schedule_id=sched_past,
        season_id=_SEASON_4,
        schedule_team1_points=13,
        schedule_team2_points=8,
        fetched_at=now,
    )
    _insert_match_raw(
        db_connection,
        match_id=m_day7_grace,
        schedule_id=sched_recent,
        season_id=_SEASON_4,
        schedule_team1_points=11,
        schedule_team2_points=10,
        fetched_at=now - timedelta(hours=1),
    )
    _insert_match_raw(
        db_connection,
        match_id=m_day8_stale,
        schedule_id=sched_recent,
        season_id=_SEASON_4,
        schedule_team1_points=11,
        schedule_team2_points=10,
        fetched_at=utc_midnight_today - timedelta(seconds=1),
    )
    _insert_match_raw(
        db_connection,
        match_id=m_day8_settled,
        schedule_id=sched_recent,
        season_id=_SEASON_4,
        schedule_team1_points=11,
        schedule_team2_points=10,
        fetched_at=utc_midnight_today,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=m_cooled,
        status="failed",
        finished_at=now - timedelta(minutes=5),
    )

    rows = db_connection.execute(
        """
        SELECT
            match_id,
            schedule_id,
            team1_id,
            team2_id,
            match_date,
            schedule_team1_points,
            schedule_team2_points,
            reason,
            previous_received_count
        FROM ingest_mltt.matches_pending
        ORDER BY match_id;
        """
    ).fetchall()
    by_id = {row["match_id"]: row for row in rows}
    assert set(by_id) == {
        m_future_played,
        m_today_zero,
        m_played_new,
        m_score_upd,
        m_team_upd,
        m_day7_grace,
        m_day8_stale,
        m_dedup,
        m_same_sched_dup,
        m_bad_date,
        m_zero_year,
        m_leap_valid,
        m_century_nonleap,
        m_apr31,
        m_malformed_pts,
        m_orphan_dated,
        m_orphan_nodate_pts,
    }
    assert by_id[m_future_played]["reason"] == "new"
    assert by_id[m_today_zero]["reason"] == "new"
    assert by_id[m_played_new]["team1_id"] == _TEAM_A
    assert by_id[m_played_new]["team2_id"] == _TEAM_B
    assert by_id[m_played_new]["schedule_team1_points"] == 13
    assert by_id[m_played_new]["schedule_team2_points"] == 8
    assert by_id[m_score_upd]["reason"] == "score_updated"
    assert by_id[m_score_upd]["previous_received_count"] == 4
    assert by_id[m_team_upd]["reason"] == "score_updated"
    assert by_id[m_team_upd]["team2_id"] == _TEAM_C
    assert by_id[m_day7_grace]["reason"] == "grace_window"
    assert by_id[m_day8_stale]["reason"] == "stale_after_end"
    assert by_id[m_dedup]["schedule_id"] == sched_recent
    assert by_id[m_dedup]["schedule_team1_points"] == 14
    assert by_id[m_same_sched_dup]["schedule_team1_points"] == 15
    assert by_id[m_same_sched_dup]["schedule_team2_points"] == 6
    assert by_id[m_bad_date]["match_date"] is None
    assert by_id[m_zero_year]["match_date"] is None
    assert by_id[m_leap_valid]["match_date"] == date(2024, 2, 29)
    assert by_id[m_century_nonleap]["match_date"] == date(2025, 3, 1)
    assert by_id[m_apr31]["match_date"] is None
    assert by_id[m_malformed_pts]["schedule_team1_points"] is None
    assert by_id[m_malformed_pts]["schedule_team2_points"] is None
    assert by_id[m_orphan_dated]["reason"] == "new"
    assert by_id[m_orphan_nodate_pts]["reason"] == "new"

    # Outer predicate pushdown against malformed JSONB rows must not crash.
    filtered_by_id = db_connection.execute(
        "SELECT match_id FROM ingest_mltt.matches_pending WHERE match_id = %s;",
        (m_leap_valid,),
    ).fetchall()
    assert filtered_by_id == [{"match_id": m_leap_valid}]

    filtered_by_date = db_connection.execute(
        "SELECT match_id FROM ingest_mltt.matches_pending WHERE match_date = %s;",
        (date(2024, 2, 29),),
    ).fetchall()
    assert filtered_by_date == [{"match_id": m_leap_valid}]


# --- non-UTC session timezones (both UTC- and UTC+) -------------------------


@pytest.mark.parametrize("tz_name", ["America/Los_Angeles", "Asia/Tokyo"])
def test_pending_views_use_utc_boundaries_under_non_utc_session_tz(
    db_connection: Connection[Any],
    tz_name: str,
) -> None:
    today = _utc_today(db_connection)
    _insert_season(
        db_connection,
        season_id=_SEASON_3,
        season_number=3,
        season_start_year=2025,
    )

    sched_settled = _uuid(401)  # window_end = today - 1; fetched 00:00:00 UTC today
    sched_stale = _uuid(402)  # window_end = today - 1; fetched 23:59:59 UTC yesterday
    sched_day7 = _uuid(403)  # window_end = today; guards against CURRENT_DATE leaks
    for sid in (sched_settled, sched_stale):
        _insert_schedule(
            db_connection,
            schedule_id=sid,
            season_id=_SEASON_3,
            start_date=today - timedelta(days=10),
            end_date=today - timedelta(days=8),
        )
    _insert_schedule(
        db_connection,
        schedule_id=sched_day7,
        season_id=_SEASON_3,
        start_date=today - timedelta(days=9),
        end_date=today - timedelta(days=7),
    )

    utc_midnight_today = datetime.combine(today, datetime.min.time(), tzinfo=UTC)
    fetched_after_window = utc_midnight_today
    fetched_on_window = utc_midnight_today - timedelta(seconds=1)

    m_settled = _uuid(411)
    m_stale = _uuid(412)
    m_day7 = _uuid(413)
    for sid, mid, mdate, fat in (
        (sched_settled, m_settled, today - timedelta(days=8), fetched_after_window),
        (sched_stale, m_stale, today - timedelta(days=8), fetched_on_window),
        (sched_day7, m_day7, today - timedelta(days=7), fetched_after_window),
    ):
        _insert_schedule_matches_raw(
            db_connection,
            schedule_id=sid,
            season_id=_SEASON_3,
            payload=[_tie_item(mid, schedule_id=sid, match_date=mdate.isoformat())],
            fetched_at=fat,
        )
        _insert_match_raw(
            db_connection,
            match_id=mid,
            schedule_id=sid,
            season_id=_SEASON_3,
            fetched_at=fat,
        )

    with db_connection.transaction():
        db_connection.execute("SELECT set_config('TimeZone', %s, true);", (tz_name,))
        sched_rows = db_connection.execute(
            """
            SELECT schedule_id, reason
            FROM ingest_mltt.schedules_pending
            ORDER BY schedule_id;
            """
        ).fetchall()
        match_rows = db_connection.execute(
            """
            SELECT match_id, reason
            FROM ingest_mltt.matches_pending
            ORDER BY match_id;
            """
        ).fetchall()

    assert sched_rows == [
        {"schedule_id": sched_stale, "reason": "stale_after_end"},
        {"schedule_id": sched_day7, "reason": "post_event_window"},
    ]
    assert match_rows == [
        {"match_id": m_stale, "reason": "stale_after_end"},
        {"match_id": m_day7, "reason": "grace_window"},
    ]


# --- cooldown tiers, expiry, and recovery reset -----------------------------


def test_ingest_run_cooldowns_tiers_expiry_and_reset(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    base = now - timedelta(minutes=30)

    # 1 failure -> +1h
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
        entity_key=_uuid(501),
        status="failed",
        finished_at=base,
    )
    # 2 failures -> +4h
    for i in range(2):
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
            entity_key=_uuid(502),
            status="failed",
            finished_at=base + timedelta(seconds=i),
        )
    # 3 failures -> +24h
    for i in range(3):
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_MLTT_MATCH_RESULT,
            entity_key=_uuid(503),
            status="failed",
            finished_at=base + timedelta(seconds=i),
        )
    # 4 failures -> +7d (cap boundary)
    for i in range(4):
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_MLTT_MATCH_RESULT,
            entity_key=_uuid(504),
            status="failed",
            finished_at=base + timedelta(seconds=i),
        )
    # 5 failures -> +7d (still capped)
    for i in range(5):
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_MLTT_MATCH_RESULT,
            entity_key=_uuid(508),
            status="failed",
            finished_at=base + timedelta(seconds=i),
        )
    # Failure older than 7 days -> ignored
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=_uuid(505),
        status="failed",
        finished_at=now - timedelta(days=7, minutes=5),
    )
    # Failure followed by a same-timestamp success (higher run_id) -> cleared
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=_uuid(506),
        status="failed",
        finished_at=base,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=_uuid(506),
        status="succeeded",
        finished_at=base,
    )
    # 2 failures, then recovery success, then 1 new failure -> failure_count resets to 1
    for i in range(2):
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_MLTT_MATCH_RESULT,
            entity_key=_uuid(507),
            status="failed",
            finished_at=base - timedelta(minutes=20) + timedelta(seconds=i),
        )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=_uuid(507),
        status="succeeded",
        finished_at=base - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_MATCH_RESULT,
        entity_key=_uuid(507),
        status="failed",
        finished_at=base,
    )

    rows = db_connection.execute(
        """
        SELECT endpoint, entity_key, failure_count, last_failed_at, retry_after
        FROM ingest_mltt.ingest_run_cooldowns
        ORDER BY entity_key;
        """
    ).fetchall()
    by_key = {row["entity_key"]: row for row in rows}
    assert set(by_key) == {
        _uuid(501),
        _uuid(502),
        _uuid(503),
        _uuid(504),
        _uuid(507),
        _uuid(508),
    }
    assert by_key[_uuid(501)]["failure_count"] == 1
    assert by_key[_uuid(501)]["retry_after"] - by_key[_uuid(501)]["last_failed_at"] == (
        timedelta(hours=1)
    )
    assert by_key[_uuid(502)]["failure_count"] == 2
    assert by_key[_uuid(502)]["retry_after"] - by_key[_uuid(502)]["last_failed_at"] == (
        timedelta(hours=4)
    )
    assert by_key[_uuid(503)]["failure_count"] == 3
    assert by_key[_uuid(503)]["retry_after"] - by_key[_uuid(503)]["last_failed_at"] == (
        timedelta(hours=24)
    )
    assert by_key[_uuid(504)]["failure_count"] == 4
    assert by_key[_uuid(504)]["retry_after"] - by_key[_uuid(504)]["last_failed_at"] == (
        timedelta(days=7)
    )
    assert by_key[_uuid(508)]["failure_count"] == 5
    assert by_key[_uuid(508)]["retry_after"] - by_key[_uuid(508)]["last_failed_at"] == (
        timedelta(days=7)
    )
    assert by_key[_uuid(507)]["failure_count"] == 1
    assert by_key[_uuid(507)]["retry_after"] - by_key[_uuid(507)]["last_failed_at"] == (
        timedelta(hours=1)
    )

    # Expired 1-hour cooldown (failed 2h ago) and recovered cooldown both re-enter
    # schedules_pending and matches_pending.
    _insert_season(
        db_connection,
        season_id=_SEASON_2,
        season_number=2,
        season_start_year=2024,
    )
    s_expired = _uuid(520)
    s_recovered = _uuid(521)
    for sid in (s_expired, s_recovered):
        _insert_schedule(
            db_connection,
            schedule_id=sid,
            season_id=_SEASON_2,
            start_date=today - timedelta(days=30),
            end_date=today - timedelta(days=28),
        )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
        entity_key=s_expired,
        status="failed",
        finished_at=now - timedelta(hours=2),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
        entity_key=s_recovered,
        status="failed",
        finished_at=now - timedelta(minutes=15),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_MLTT_SCHEDULE_MATCHES,
        entity_key=s_recovered,
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    sched_ids = {
        row["schedule_id"]
        for row in db_connection.execute(
            "SELECT schedule_id FROM ingest_mltt.schedules_pending;"
        ).fetchall()
    }
    assert {s_expired, s_recovered}.issubset(sched_ids)
