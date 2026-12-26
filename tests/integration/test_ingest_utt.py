"""Integration tests for ``ingest_utt`` tables, views, landers, and cooldowns."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_UTT_FIXTURES,
    ENDPOINT_UTT_MATCH_CENTER,
)
from tt_stats.utt import matches as utt_matches
from tt_stats.utt.land import (
    MatchKey,
    SeasonTarget,
    count_fixture_ties,
    count_populated_rubbers,
    land_fixtures_chunk,
    land_matches_chunk,
    land_season_targets,
)

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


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
    season_number: int,
    document_id: str | None = None,
    api_id: int | None = None,
    published_at: datetime | None = None,
    is_active_upstream: bool = False,
    is_current_season: bool = False,
    raw_season: dict[str, Any] | None = None,
) -> None:
    doc = document_id if document_id is not None else f"doc_season_{season_number}"
    conn.execute(
        """
        INSERT INTO ingest_utt.season_targets (
            season_number,
            season_document_id,
            season_api_id,
            published_at,
            is_active_upstream,
            is_current_season,
            raw_season
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb);
        """,
        (
            season_number,
            doc,
            api_id if api_id is not None else season_number,
            published_at,
            is_active_upstream,
            is_current_season,
            json.dumps(
                raw_season or {"id": season_number, "title": str(season_number)}
            ),
        ),
    )


def _fixture_item(
    slug: str | None,
    *,
    season: int = 7,
    tie_date: str | None = None,
    team1_score: Any = "8",
    team2_score: Any = "7",
    event_status: Any = "Completed",
) -> dict[str, Any]:
    return {
        "season": {"title": str(season)},
        "fixtureTitle": "League",
        "title": "Team A vs Team B",
        "slug": slug,
        "date": tie_date,
        "eventStatus": event_status,
        "team1Score": team1_score,
        "team2Score": team2_score,
    }


def _insert_fixtures_raw(
    conn: Connection[Any],
    *,
    season_number: int,
    items: list[Any],
    fetched_at: datetime,
    received_count: int | None = None,
    sha256: str = _SHA_A,
) -> None:
    payload = {"data": {"fixturesAndResults": items}}
    count = received_count if received_count is not None else len(items)
    conn.execute(
        """
        INSERT INTO ingest_utt.fixtures_raw (
            season_number,
            payload,
            payload_sha256,
            received_count,
            fetched_at
        )
        VALUES (%s, %s::jsonb, %s, %s, %s);
        """,
        (season_number, json.dumps(payload), sha256, count, fetched_at),
    )


def _insert_match_raw(
    conn: Connection[Any],
    *,
    tie_slug: str,
    season_number: int,
    fetched_at: datetime,
    schedule_team1_score: int | None = 8,
    schedule_team2_score: int | None = 7,
    schedule_event_status: str | None = "Completed",
    payload: dict[str, Any] | None = None,
    received_count: int = 5,
    sha256: str = _SHA_A,
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_utt.matches_raw (
            tie_slug,
            season_number,
            schedule_team1_score,
            schedule_team2_score,
            schedule_event_status,
            payload,
            payload_sha256,
            received_count,
            fetched_at
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s);
        """,
        (
            tie_slug,
            season_number,
            schedule_team1_score,
            schedule_team2_score,
            schedule_event_status,
            json.dumps(payload or {"data": {"slug": tie_slug, "matches": []}}),
            sha256,
            received_count,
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
        INSERT INTO ingest_utt.ingest_runs (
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


def _populated_match_payload(slug: str, *, rubbers: int = 5) -> dict[str, Any]:
    return {
        "data": {
            "slug": slug,
            "season": "7",
            "matches": [
                {
                    "id": f"m{i}",
                    "team_1_players": [{"player_id": f"p1_{i}", "player_name": "P1"}],
                    "team_2_players": [{"player_id": f"p2_{i}", "player_name": "P2"}],
                    "team_1_score": "2",
                    "team_2_score": "1",
                    "games": [
                        {"team_1_Game_Score": "11", "team_2_Game_Score": "8"},
                    ],
                }
                for i in range(rubbers)
            ],
        },
        "poll": False,
    }


# --- table constraints ------------------------------------------------------


def test_utt_table_constraints_enforce_domain_and_fks(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_season(db_connection, season_number=6, document_id="doc_s6")

    # Duplicate documentId rejected
    with pytest.raises(psycopg.errors.UniqueViolation):
        _insert_season(db_connection, season_number=7, document_id="doc_s6")

    # season_targets CHECKs
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_season(db_connection, season_number=0, document_id="doc_s0")
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_season(db_connection, season_number=7, document_id="   ")
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_season(db_connection, season_number=7, document_id="doc_s7", api_id=-1)
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_utt.season_targets (
                season_number, season_document_id, raw_season
            )
            VALUES (7, 'doc_s7', '[]'::jsonb);
            """
        )

    # FK violations on fixtures_raw and matches_raw
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        _insert_fixtures_raw(db_connection, season_number=99, items=[], fetched_at=now)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        _insert_match_raw(
            db_connection,
            tie_slug="orphan-tie",
            season_number=99,
            fetched_at=now,
        )

    # fixtures_raw and matches_raw CHECKs
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_fixtures_raw(
            db_connection,
            season_number=6,
            items=[],
            fetched_at=now,
            sha256="not-sha256",
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_fixtures_raw(
            db_connection,
            season_number=6,
            items=[],
            fetched_at=now,
            received_count=-1,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            tie_slug="   ",
            season_number=6,
            fetched_at=now,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            tie_slug="bad-score",
            season_number=6,
            fetched_at=now,
            schedule_team1_score=-1,
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            tie_slug="blank-status",
            season_number=6,
            fetched_at=now,
            schedule_event_status="   ",
        )


# --- landers: is_current_season preservation & empty-overwrite guard --------


def test_land_season_targets_preserves_current_season_on_filtered_runs(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    s6 = SeasonTarget(6, "doc_s6", 6, now, False, False, {"title": "6"})
    s7 = SeasonTarget(7, "doc_s7", 7, now, True, True, {"title": "7"})

    assert land_season_targets(db_connection, [s6, s7], current_season_number=7) == 2

    # Filtered --seasons 6 run must preserve S7 as is_current_season=True.
    s6_updated = SeasonTarget(6, "doc_s6", 60, now, False, False, {"title": "6"})
    assert (
        land_season_targets(db_connection, [s6_updated], current_season_number=7) == 1
    )

    rows = db_connection.execute(
        """
        SELECT season_number, season_api_id, is_current_season
        FROM ingest_utt.season_targets
        ORDER BY season_number;
        """
    ).fetchall()
    assert rows == [
        {"season_number": 6, "season_api_id": 60, "is_current_season": False},
        {"season_number": 7, "season_api_id": 7, "is_current_season": True},
    ]

    # Filtered run where current_season_number=8 is not yet in DB preserves S7=True.
    s6_again = SeasonTarget(6, "doc_s6", 61, now, False, False, {"title": "6"})
    assert land_season_targets(db_connection, [s6_again], current_season_number=8) == 1
    cur = db_connection.execute(
        "SELECT season_number FROM ingest_utt.season_targets WHERE is_current_season;"
    ).fetchall()
    assert cur == [{"season_number": 7}]

    # Landing S8 flips S7 -> False and S8 -> True.
    s8 = SeasonTarget(8, "doc_s8", 8, now, True, True, {"title": "8"})
    assert land_season_targets(db_connection, [s8], current_season_number=8) == 1
    cur2 = db_connection.execute(
        "SELECT season_number FROM ingest_utt.season_targets WHERE is_current_season;"
    ).fetchall()
    assert cur2 == [{"season_number": 8}]

    # Conflicting season_document_id owned by another season raises ValueError.
    with pytest.raises(ValueError, match="already belongs to season 6"):
        land_season_targets(
            db_connection,
            [SeasonTarget(9, "doc_s6", 9, now, True, True, {"title": "9"})],
            current_season_number=9,
        )


def test_land_fixtures_and_matches_empty_overwrite_guard_and_coalesce(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_season(db_connection, season_number=7, is_current_season=True)

    # Fixtures: initial non-empty landing succeeds; subsequent empty payload is blocked.
    full_fix: dict[str, Any] = {
        "data": {"fixturesAndResults": [_fixture_item("tie-1", season=7)]}
    }
    empty_fix: dict[str, Any] = {"data": {"fixturesAndResults": []}}
    assert (
        land_fixtures_chunk(
            db_connection,
            [
                (
                    FetchSummary(
                        7, 200, count_fixture_ties(full_fix), _SHA_A, now, None
                    ),
                    full_fix,
                )
            ],
        )
        == []
    )
    blocked_fix = land_fixtures_chunk(
        db_connection,
        [
            (
                FetchSummary(7, 200, 0, _SHA_B, now + timedelta(minutes=5), None),
                empty_fix,
            )
        ],
    )
    assert blocked_fix == [7]
    stored_fix = db_connection.execute(
        """
        SELECT received_count, payload_sha256
        FROM ingest_utt.fixtures_raw
        WHERE season_number = 7;
        """
    ).fetchone()
    assert stored_fix == {"received_count": 1, "payload_sha256": _SHA_A}

    # Matches: initial 0-rubber landing CAN be replaced by real rubbers;
    # subsequent 0-rubber shell is blocked; transient NULL schedule metadata preserved.
    key_init = MatchKey("tie-1", 7, 8, 4, "Completed")
    empty_mc = {"data": {"slug": "tie-1", "season": "7", "matches": []}}
    real_mc = _populated_match_payload("tie-1", rubbers=4)
    assert (
        land_matches_chunk(
            db_connection,
            [(FetchSummary(key_init, 200, 0, _SHA_A, now, None), empty_mc)],
        )
        == []
    )
    assert (
        land_matches_chunk(
            db_connection,
            [
                (
                    FetchSummary(
                        MatchKey("tie-1", 7, None, None, None),
                        200,
                        count_populated_rubbers(real_mc),
                        _SHA_B,
                        now + timedelta(minutes=1),
                        None,
                    ),
                    real_mc,
                )
            ],
        )
        == []
    )
    blocked_mc = land_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key_init,
                    200,
                    0,
                    _SHA_A,
                    now + timedelta(minutes=2),
                    None,
                ),
                empty_mc,
            )
        ],
    )
    assert blocked_mc == [key_init]
    stored_mc = db_connection.execute(
        """
        SELECT
            received_count,
            payload_sha256,
            schedule_team1_score,
            schedule_team2_score,
            schedule_event_status
        FROM ingest_utt.matches_raw
        WHERE tie_slug = 'tie-1';
        """
    ).fetchone()
    assert stored_mc == {
        "received_count": 4,
        "payload_sha256": _SHA_B,
        "schedule_team1_score": 8,
        "schedule_team2_score": 4,
        "schedule_event_status": "Completed",
    }


# --- fixtures_pending lifecycle ---------------------------------------------


def test_fixtures_pending_settles_finished_active_season_and_handles_boundaries(
    db_connection: Connection[Any],
) -> None:
    today = _utc_today(db_connection)
    now = datetime.now(tz=UTC)
    utc_midnight_today = datetime.combine(today, datetime.min.time(), tzinfo=UTC)

    # S1: new (no fixtures_raw) -> 'new'
    # S2: empty_retry (received_count=0) -> 'empty_retry'
    # S3: historical non-current, completed, old -> settled (NOT pending)
    # S4: current season, activeSeason=true, finished 8d ago, fetched after -> settled
    # S5: current season, activeSeason=true, finished 8d ago, fetched on -> stale
    # S6: current season, finished 7d ago (grace boundary), fetched today -> grace
    # S7: current season, null eventStatus + scores, finished 8d ago -> settled
    # S8: current season, uncompleted tie (Upcoming) -> 'active_season'
    # S9: current season, uncompleted tie (null status, 0-0 score) -> 'active_season'
    # S10: new but in cooldown -> suppressed
    for snum, is_active, is_current in (
        (1, False, False),
        (2, False, False),
        (3, False, False),
        (4, True, True),
        (5, True, True),
        (6, True, True),
        (7, True, True),
        (8, True, True),
        (9, True, True),
        (10, False, False),
    ):
        _insert_season(
            db_connection,
            season_number=snum,
            is_active_upstream=is_active,
            is_current_season=is_current,
        )

    day_minus_8 = f"{(today - timedelta(days=8)).isoformat()}T14:00:00.000Z"
    day_minus_7 = f"{(today - timedelta(days=7)).isoformat()}T14:00:00.000Z"
    day_plus_3 = f"{(today + timedelta(days=3)).isoformat()}T14:00:00.000Z"

    _insert_fixtures_raw(db_connection, season_number=2, items=[], fetched_at=now)
    _insert_fixtures_raw(
        db_connection,
        season_number=3,
        items=[_fixture_item("s3-t1", season=3, tie_date=day_minus_8)],
        fetched_at=utc_midnight_today - timedelta(days=1),
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=4,
        items=[_fixture_item("s4-t1", season=4, tie_date=day_minus_8)],
        fetched_at=utc_midnight_today,
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=5,
        items=[_fixture_item("s5-t1", season=5, tie_date=day_minus_8)],
        fetched_at=utc_midnight_today - timedelta(seconds=1),
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=6,
        items=[_fixture_item("s6-t1", season=6, tie_date=day_minus_7)],
        fetched_at=utc_midnight_today,
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=7,
        items=[
            _fixture_item(
                "s7-t1",
                season=7,
                tie_date=day_minus_8,
                team1_score="10",
                team2_score="5",
                event_status=None,
            )
        ],
        fetched_at=utc_midnight_today,
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=8,
        items=[
            _fixture_item(
                "s8-t1",
                season=8,
                tie_date=day_minus_8,
                team1_score="0",
                team2_score="0",
                event_status="Upcoming",
            )
        ],
        fetched_at=utc_midnight_today,
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=9,
        items=[
            _fixture_item(
                "s9-t1",
                season=9,
                tie_date=day_plus_3,
                team1_score="",
                team2_score="",
                event_status=None,
            )
        ],
        fetched_at=utc_midnight_today,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_FIXTURES,
        entity_key="10",
        status="failed",
        finished_at=now - timedelta(minutes=5),
    )

    rows = db_connection.execute(
        """
        SELECT season_number, reason, has_uncompleted_tie, previous_received_count
        FROM ingest_utt.fixtures_pending
        ORDER BY season_number;
        """
    ).fetchall()
    assert rows == [
        {
            "season_number": 1,
            "reason": "new",
            "has_uncompleted_tie": False,
            "previous_received_count": None,
        },
        {
            "season_number": 2,
            "reason": "empty_retry",
            "has_uncompleted_tie": False,
            "previous_received_count": 0,
        },
        {
            "season_number": 5,
            "reason": "stale_after_end",
            "has_uncompleted_tie": False,
            "previous_received_count": 1,
        },
        {
            "season_number": 6,
            "reason": "grace_window",
            "has_uncompleted_tie": False,
            "previous_received_count": 1,
        },
        {
            "season_number": 8,
            "reason": "active_season",
            "has_uncompleted_tie": True,
            "previous_received_count": 1,
        },
        {
            "season_number": 9,
            "reason": "active_season",
            "has_uncompleted_tie": True,
            "previous_received_count": 1,
        },
    ]


# --- matches_pending & explicit --seasons queue -----------------------------


def test_matches_pending_lifecycle_dedupe_dates_and_explicit_seasons_queue(
    db_connection: Connection[Any],
) -> None:
    today = _utc_today(db_connection)
    now = datetime.now(tz=UTC)
    utc_midnight_today = datetime.combine(today, datetime.min.time(), tzinfo=UTC)

    _insert_season(db_connection, season_number=7, is_current_season=True)

    d_future = f"{(today + timedelta(days=2)).isoformat()}T14:00:00.000Z"
    d_today = f"{today.isoformat()}T14:00:00.000Z"
    d_minus_7 = f"{(today - timedelta(days=7)).isoformat()}T14:00:00.000Z"
    d_minus_8 = f"{(today - timedelta(days=8)).isoformat()}T14:00:00.000Z"
    d_old = f"{(today - timedelta(days=20)).isoformat()}T14:00:00.000Z"

    _insert_fixtures_raw(
        db_connection,
        season_number=7,
        items=[
            # Skipped: null/blank slug, malformed non-object, future/dateless unscored
            _fixture_item(None, tie_date=d_old),
            _fixture_item("   ", tie_date=d_old),
            "not-an-object",
            _fixture_item(
                "skip-future-unscored",
                tie_date=d_future,
                team1_score="0",
                team2_score="0",
                event_status="Upcoming",
            ),
            _fixture_item(
                "skip-dateless-unscored",
                tie_date=None,
                team1_score="",
                team2_score="",
                event_status=None,
            ),
            # Eligible 'new': future scored/Completed, today 0-0, leap + bad dates
            _fixture_item(
                "new-future-scored",
                tie_date=d_future,
                team1_score="8",
                team2_score="4",
                event_status=None,
            ),
            _fixture_item(
                "new-future-completed",
                tie_date=d_future,
                team1_score="0",
                team2_score="0",
                event_status="Completed",
            ),
            _fixture_item(
                "new-today-zero",
                tie_date=d_today,
                team1_score="",
                team2_score="",
                event_status=None,
            ),
            _fixture_item(
                "new-leap-valid",
                tie_date="2024-02-29T14:00:00.000Z",
                team1_score="9",
                team2_score="6",
            ),
            _fixture_item(
                "new-bad-date",
                tie_date="2025-02-29T14:00:00.000Z",
                team1_score="9",
                team2_score="6",
            ),
            _fixture_item(
                "new-apr31",
                tie_date="2026-04-31T14:00:00.000Z",
                team1_score="9",
                team2_score="6",
            ),
            # Duplicate slug: unscored stub first, scored row second -> scored wins
            _fixture_item(
                "dup-tie",
                tie_date=d_old,
                team1_score="0",
                team2_score="0",
                event_status=None,
            ),
            _fixture_item(
                "dup-tie",
                tie_date=d_old,
                team1_score="10",
                team2_score="5",
                event_status="Completed",
            ),
            # Existing matches_raw states
            _fixture_item(
                "upd-score", tie_date=d_old, team1_score="10", team2_score="5"
            ),
            _fixture_item(
                "upd-status",
                tie_date=d_old,
                team1_score="8",
                team2_score="7",
                event_status="Completed",
            ),
            _fixture_item(
                "null-glitch",
                tie_date=d_old,
                team1_score="",
                team2_score="",
                event_status=None,
            ),
            _fixture_item("day7-grace", tie_date=d_minus_7),
            _fixture_item("day8-stale", tie_date=d_minus_8),
            _fixture_item("day8-settled", tie_date=d_minus_8),
            _fixture_item("cooled-tie", tie_date=d_old),
        ],
        fetched_at=now,
    )

    _insert_match_raw(
        db_connection,
        tie_slug="upd-score",
        season_number=7,
        schedule_team1_score=9,
        schedule_team2_score=6,
        schedule_event_status="Completed",
        fetched_at=utc_midnight_today,
    )
    _insert_match_raw(
        db_connection,
        tie_slug="upd-status",
        season_number=7,
        schedule_team1_score=8,
        schedule_team2_score=7,
        schedule_event_status="Live",
        fetched_at=utc_midnight_today,
    )
    _insert_match_raw(
        db_connection,
        tie_slug="null-glitch",
        season_number=7,
        schedule_team1_score=8,
        schedule_team2_score=7,
        schedule_event_status="Completed",
        fetched_at=utc_midnight_today,
    )
    _insert_match_raw(
        db_connection,
        tie_slug="day7-grace",
        season_number=7,
        fetched_at=utc_midnight_today,
    )
    _insert_match_raw(
        db_connection,
        tie_slug="day8-stale",
        season_number=7,
        fetched_at=utc_midnight_today - timedelta(seconds=1),
    )
    _insert_match_raw(
        db_connection,
        tie_slug="day8-settled",
        season_number=7,
        fetched_at=utc_midnight_today,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_MATCH_CENTER,
        entity_key="cooled-tie",
        status="failed",
        finished_at=now - timedelta(minutes=5),
    )

    rows = db_connection.execute(
        """
        SELECT
            tie_slug,
            tie_date,
            schedule_team1_score,
            schedule_team2_score,
            schedule_event_status,
            reason,
            previous_received_count
        FROM ingest_utt.matches_pending
        ORDER BY tie_slug;
        """
    ).fetchall()
    by_slug = {row["tie_slug"]: row for row in rows}
    assert set(by_slug) == {
        "new-future-scored",
        "new-future-completed",
        "new-today-zero",
        "new-leap-valid",
        "new-bad-date",
        "new-apr31",
        "dup-tie",
        "upd-score",
        "upd-status",
        "day7-grace",
        "day8-stale",
    }
    assert by_slug["new-leap-valid"]["tie_date"] == date(2024, 2, 29)
    assert by_slug["new-bad-date"]["tie_date"] is None
    assert by_slug["new-apr31"]["tie_date"] is None
    assert by_slug["dup-tie"]["schedule_team1_score"] == 10
    assert by_slug["dup-tie"]["schedule_team2_score"] == 5
    assert by_slug["upd-score"]["reason"] == "score_updated"
    assert by_slug["upd-score"]["previous_received_count"] == 5
    assert by_slug["upd-status"]["reason"] == "score_updated"
    assert by_slug["day7-grace"]["reason"] == "grace_window"
    assert by_slug["day8-stale"]["reason"] == "stale_after_end"

    # Outer predicate pushdown against malformed JSONB rows must not crash.
    assert db_connection.execute(
        "SELECT tie_slug FROM ingest_utt.matches_pending WHERE tie_date = %s;",
        (date(2024, 2, 29),),
    ).fetchall() == [{"tie_slug": "new-leap-valid"}]

    # Explicit --seasons reads fixtures_raw, including unlanded & cooled ties.
    explicit_queue = utt_matches._queue(db_connection, None, [7])  # type: ignore[arg-type]
    explicit_slugs = {key.tie_slug for key, _reason in explicit_queue}
    assert "new-future-scored" in explicit_slugs
    assert "cooled-tie" in explicit_slugs
    assert "day8-settled" in explicit_slugs
    assert "skip-future-unscored" not in explicit_slugs


# --- non-UTC session timezones (UTC- and UTC+) ------------------------------


@pytest.mark.parametrize("tz_name", ["America/Los_Angeles", "Asia/Tokyo"])
def test_pending_views_use_utc_boundaries_under_non_utc_session_tz(
    db_connection: Connection[Any],
    tz_name: str,
) -> None:
    today = _utc_today(db_connection)
    utc_midnight_today = datetime.combine(today, datetime.min.time(), tzinfo=UTC)
    d_minus_8 = f"{(today - timedelta(days=8)).isoformat()}T14:00:00.000Z"
    d_minus_7 = f"{(today - timedelta(days=7)).isoformat()}T14:00:00.000Z"

    for snum in (1, 2, 3):
        _insert_season(db_connection, season_number=snum, is_current_season=True)

    _insert_fixtures_raw(
        db_connection,
        season_number=1,
        items=[_fixture_item("t-settled", season=1, tie_date=d_minus_8)],
        fetched_at=utc_midnight_today,
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=2,
        items=[_fixture_item("t-stale", season=2, tie_date=d_minus_8)],
        fetched_at=utc_midnight_today - timedelta(seconds=1),
    )
    _insert_fixtures_raw(
        db_connection,
        season_number=3,
        items=[_fixture_item("t-day7", season=3, tie_date=d_minus_7)],
        fetched_at=utc_midnight_today,
    )
    for slug, snum, fat in (
        ("t-settled", 1, utc_midnight_today),
        ("t-stale", 2, utc_midnight_today - timedelta(seconds=1)),
        ("t-day7", 3, utc_midnight_today),
    ):
        _insert_match_raw(
            db_connection,
            tie_slug=slug,
            season_number=snum,
            fetched_at=fat,
        )

    with db_connection.transaction():
        db_connection.execute("SELECT set_config('TimeZone', %s, true);", (tz_name,))
        fix_rows = db_connection.execute(
            """
            SELECT season_number, reason
            FROM ingest_utt.fixtures_pending
            ORDER BY season_number;
            """
        ).fetchall()
        mc_rows = db_connection.execute(
            """
            SELECT tie_slug, reason
            FROM ingest_utt.matches_pending
            ORDER BY tie_slug;
            """
        ).fetchall()

    assert fix_rows == [
        {"season_number": 2, "reason": "stale_after_end"},
        {"season_number": 3, "reason": "grace_window"},
    ]
    assert mc_rows == [
        {"tie_slug": "t-day7", "reason": "grace_window"},
        {"tie_slug": "t-stale", "reason": "stale_after_end"},
    ]


# --- cooldown tiers, expiry, and recovery reset -----------------------------


def test_ingest_run_cooldowns_tiers_expiry_and_reset(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    base = now - timedelta(minutes=30)

    # 1 -> +1h, 2 -> +4h, 3 -> +24h, 4 -> +7d, 5 -> +7d
    for entity_key, count, ep in (
        ("6", 1, ENDPOINT_UTT_FIXTURES),
        ("7", 2, ENDPOINT_UTT_FIXTURES),
        ("tie-3", 3, ENDPOINT_UTT_MATCH_CENTER),
        ("tie-4", 4, ENDPOINT_UTT_MATCH_CENTER),
        ("tie-5", 5, ENDPOINT_UTT_MATCH_CENTER),
    ):
        for i in range(count):
            _insert_run(
                db_connection,
                endpoint=ep,
                entity_key=entity_key,
                status="failed",
                finished_at=base + timedelta(seconds=i),
            )

    # Failure older than 7 days -> ignored
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_MATCH_CENTER,
        entity_key="tie-old",
        status="failed",
        finished_at=now - timedelta(days=7, minutes=5),
    )
    # Same-timestamp success (higher run_id) -> cleared
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_MATCH_CENTER,
        entity_key="tie-cleared",
        status="failed",
        finished_at=base,
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_MATCH_CENTER,
        entity_key="tie-cleared",
        status="succeeded",
        finished_at=base,
    )
    # 2 failures -> success -> 1 new failure -> resets to count=1 (+1h)
    for i in range(2):
        _insert_run(
            db_connection,
            endpoint=ENDPOINT_UTT_MATCH_CENTER,
            entity_key="tie-reset",
            status="failed",
            finished_at=base - timedelta(minutes=20) + timedelta(seconds=i),
        )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_MATCH_CENTER,
        entity_key="tie-reset",
        status="succeeded",
        finished_at=base - timedelta(minutes=10),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_MATCH_CENTER,
        entity_key="tie-reset",
        status="failed",
        finished_at=base,
    )

    rows = db_connection.execute(
        """
        SELECT endpoint, entity_key, failure_count, last_failed_at, retry_after
        FROM ingest_utt.ingest_run_cooldowns
        ORDER BY entity_key;
        """
    ).fetchall()
    by_key = {row["entity_key"]: row for row in rows}
    assert set(by_key) == {"6", "7", "tie-3", "tie-4", "tie-5", "tie-reset"}
    assert by_key["6"]["retry_after"] - by_key["6"]["last_failed_at"] == timedelta(
        hours=1
    )
    assert by_key["7"]["retry_after"] - by_key["7"]["last_failed_at"] == timedelta(
        hours=4
    )
    assert by_key["tie-3"]["retry_after"] - by_key["tie-3"]["last_failed_at"] == (
        timedelta(hours=24)
    )
    assert by_key["tie-4"]["retry_after"] - by_key["tie-4"]["last_failed_at"] == (
        timedelta(days=7)
    )
    assert by_key["tie-5"]["retry_after"] - by_key["tie-5"]["last_failed_at"] == (
        timedelta(days=7)
    )
    assert by_key["tie-reset"]["failure_count"] == 1
    assert by_key["tie-reset"]["retry_after"] - by_key["tie-reset"][
        "last_failed_at"
    ] == (timedelta(hours=1))

    # Expired 1h cooldown (2h ago) and recovered cooldown re-enter fixtures_pending.
    _insert_season(db_connection, season_number=20)
    _insert_season(db_connection, season_number=21)
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_FIXTURES,
        entity_key="20",
        status="failed",
        finished_at=now - timedelta(hours=2),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_FIXTURES,
        entity_key="21",
        status="failed",
        finished_at=now - timedelta(minutes=15),
    )
    _insert_run(
        db_connection,
        endpoint=ENDPOINT_UTT_FIXTURES,
        entity_key="21",
        status="succeeded",
        finished_at=now - timedelta(minutes=5),
    )
    pending_seasons = {
        row["season_number"]
        for row in db_connection.execute(
            "SELECT season_number FROM ingest_utt.fixtures_pending;"
        ).fetchall()
    }
    assert {20, 21}.issubset(pending_seasons)
