"""Integration tests for MLTT landers, overwrite guards, and collector queues."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.config import DEFAULT_MLTT_USER_AGENT, Settings
from tt_stats.mltt import discover as mltt_discover
from tt_stats.mltt import matches as mltt_matches
from tt_stats.mltt import schedule as mltt_schedule
from tt_stats.mltt.land import (
    MatchKey,
    ScheduleKey,
    ScheduleTarget,
    SeasonTarget,
    land_discovery_targets,
    land_matches_chunk,
    land_matches_raw,
    land_schedule_matches_chunk,
    land_schedule_matches_raw,
)

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64
_SHA_C = "c" * 64


def _uuid(n: int) -> str:
    return f"aaaaaaaa-bbbb-4ccc-8ddd-{n:012x}"


_SEASON_2 = _uuid(2)
_SEASON_3 = _uuid(3)
_SEASON_4 = _uuid(4)
_SEASON_4_ALT = _uuid(0x404)
_SCHED_1 = _uuid(101)
_SCHED_2 = _uuid(102)
_SCHED_3 = _uuid(103)
_SCHED_4 = _uuid(104)
_SCHED_5 = _uuid(105)
_MATCH_1 = _uuid(201)
_MATCH_2 = _uuid(202)
_MATCH_3 = _uuid(203)
_MATCH_4 = _uuid(204)
_MATCH_5 = _uuid(205)
_MATCH_6 = _uuid(206)
_TEAM_A = _uuid(0xA1)
_TEAM_B = _uuid(0xB2)
_TEAM_C = _uuid(0xC3)


class _NoOffsetTz(tzinfo):
    """Custom tzinfo whose utcoffset() returns None (considered naive by Python)."""

    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return "NOOFF"

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None


def _utc_today(conn: Connection[Any]) -> date:
    row = conn.execute(
        "SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date AS today;"
    ).fetchone()
    assert row is not None
    return row["today"]


def _settings() -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "mltt_user_agent": DEFAULT_MLTT_USER_AGENT,
    }
    return Settings(**values)


def _season_target(
    season_id: str,
    *,
    season_number: int,
    start_year: int,
    start_date: date | None = None,
    end_date: date | None = None,
    is_current: bool = False,
) -> SeasonTarget:
    return SeasonTarget(
        season_id=season_id,
        season_number=season_number,
        season=f"{start_year}-{start_year + 1}",
        season_start_year=start_year,
        season_name=f"Season {season_number}",
        start_date=start_date,
        end_date=end_date,
        is_current_season=is_current,
        raw_season={"id": season_id, "seasonName": f"Season {season_number}"},
    )


def _schedule_target(
    schedule_id: str,
    *,
    season_id: str,
    start_date: date,
    end_date: date,
    venue: str | None = "Viking Pavilion",
) -> ScheduleTarget:
    return ScheduleTarget(
        schedule_id=schedule_id,
        season_id=season_id,
        venue=venue,
        city="Portland",
        state="Oregon",
        start_date=start_date,
        end_date=end_date,
        raw_schedule={"id": schedule_id, "venue": venue},
    )


def _played_box_score(
    *,
    populated_slots: int = 5,
    team_a_id: str = _TEAM_A,
    team_b_id: str = _TEAM_B,
) -> dict[str, Any]:
    player = {"id": _uuid(0xF1), "name": "Hampus Nordberg"}
    slots = {}
    for idx, slot in enumerate(
        ("singles_1", "singles_2", "singles_3", "singles_4", "doubles_1")
    ):
        active = idx < populated_slots
        if slot == "doubles_1":
            slots[slot] = {
                "round_score": 2 if active else 0,
                "playerA": player if active else None,
                "playerB": player if active else None,
                "gm_1": 11 if active else 0,
                "gm_2": 8 if active else 0,
                "gm_3": 11 if active else 0,
            }
        else:
            slots[slot] = {
                "round_score": 2 if active else 0,
                "player": player if active else None,
                "gm_1": 11 if active else 0,
                "gm_2": 8 if active else 0,
                "gm_3": 11 if active else 0,
            }
    return {
        "teamA": {
            "team_info": {"id": team_a_id, "name": "Team A"},
            "team_score": 13 if populated_slots > 0 else 0,
            **slots,
        },
        "teamB": {
            "team_info": {"id": team_b_id, "name": "Team B"},
            "team_score": 8 if populated_slots > 0 else 0,
            **slots,
        },
    }


def _current_flags(conn: Connection[Any]) -> dict[int, bool]:
    return {
        int(row["season_number"]): bool(row["is_current_season"])
        for row in conn.execute(
            "SELECT season_number, is_current_season FROM ingest_mltt.season_targets;"
        ).fetchall()
    }


# --- land_discovery_targets & is_current_season rollover --------------------


def test_land_discovery_targets_rollover_and_preservation_guard(
    db_connection: Connection[Any],
) -> None:
    # Empty batch is a safe no-op.
    assert land_discovery_targets(db_connection, [], []) == (0, 0)

    # 1. Land Season 3 as current.
    s3 = _season_target(
        _SEASON_3,
        season_number=3,
        start_year=2025,
        start_date=date(2025, 9, 5),
        end_date=date(2026, 4, 25),
        is_current=True,
    )
    sched_s3 = _schedule_target(
        _SCHED_1,
        season_id=_SEASON_3,
        start_date=date(2025, 9, 5),
        end_date=date(2025, 9, 7),
    )
    assert land_discovery_targets(
        db_connection, [s3], [sched_s3], current_season_number=3
    ) == (1, 1)

    # 2. Targeted discovery of Season 3 while Season 4 exists upstream (not yet in DB)
    #    must preserve Season 3's is_current_season=True rather than leaving 0 current.
    s3_non_current = _season_target(
        _SEASON_3,
        season_number=3,
        start_year=2025,
        start_date=date(2025, 9, 5),
        end_date=date(2026, 4, 25),
        is_current=False,
    )
    assert land_discovery_targets(
        db_connection, [s3_non_current], [], current_season_number=4
    ) == (1, 0)
    assert _current_flags(db_connection) == {3: True}

    # 3. Targeted discovery of Season 2 while Season 3 is current (absent from batch)
    #    preserves Season 3's is_current_season=True.
    s2 = _season_target(
        _SEASON_2,
        season_number=2,
        start_year=2024,
        start_date=date(2024, 9, 13),
        end_date=date(2025, 4, 27),
        is_current=False,
    )
    assert land_discovery_targets(db_connection, [s2], [], current_season_number=3) == (
        1,
        0,
    )
    assert _current_flags(db_connection) == {2: False, 3: True}

    # 4. Rollover to Season 4 with current_season_number=None (default) derives
    #    effective_current=4 and clears Season 3, never leaving 2 current seasons.
    s4 = _season_target(
        _SEASON_4,
        season_number=4,
        start_year=2026,
        start_date=date(2026, 9, 1),
        end_date=date(2026, 4, 30),
        is_current=True,
    )
    sched_s4 = _schedule_target(
        _SCHED_2,
        season_id=_SEASON_4,
        start_date=date(2026, 9, 11),
        end_date=date(2026, 9, 13),
    )
    assert land_discovery_targets(db_connection, [s4], [sched_s4]) == (1, 1)
    assert _current_flags(db_connection) == {2: False, 3: False, 4: True}

    # 5. If Season 4 exists in DB with is_current_season=False (stale DB state)
    #    and Season 2 is landed with current_season_number=4, Season 4 is restored
    #    to True while all other seasons become False.
    db_connection.execute(
        """
        UPDATE ingest_mltt.season_targets
        SET is_current_season = (season_number = 3);
        """
    )
    assert land_discovery_targets(db_connection, [s2], [], current_season_number=4) == (
        1,
        0,
    )
    assert _current_flags(db_connection) == {2: False, 3: False, 4: True}


def test_land_discovery_targets_validation_rejects_bad_batches_and_uuid_collisions(
    db_connection: Connection[Any],
) -> None:
    s2 = _season_target(_SEASON_2, season_number=2, start_year=2024, is_current=True)
    s3 = _season_target(_SEASON_3, season_number=3, start_year=2025, is_current=True)
    orphan_sched = _schedule_target(
        _SCHED_1,
        season_id=_SEASON_4,
        start_date=date(2026, 9, 11),
        end_date=date(2026, 9, 13),
    )

    with pytest.raises(ValueError, match="without season_targets"):
        land_discovery_targets(db_connection, [], [orphan_sched])
    with pytest.raises(ValueError, match="multiple seasons marked is_current_season"):
        land_discovery_targets(db_connection, [s2, s3], [])
    with pytest.raises(ValueError, match="disagrees with current_season_number"):
        land_discovery_targets(db_connection, [s2], [], current_season_number=4)
    with pytest.raises(ValueError, match="not present in batch"):
        land_discovery_targets(db_connection, [s2], [orphan_sched])
    with pytest.raises(ValueError, match="duplicate season_number"):
        land_discovery_targets(
            db_connection,
            [
                _season_target(_SEASON_2, season_number=2, start_year=2024),
                _season_target(_SEASON_3, season_number=2, start_year=2024),
            ],
            [],
        )

    # Seed Season 4, then attempt to land Season 4 with a different UUID -> ValueError
    # (caught inside discover.main(), not raw UniqueViolation).
    s4 = _season_target(_SEASON_4, season_number=4, start_year=2026, is_current=True)
    land_discovery_targets(db_connection, [s4], [], current_season_number=4)

    s4_swapped = _season_target(
        _SEASON_4_ALT, season_number=4, start_year=2026, is_current=True
    )
    with pytest.raises(ValueError, match="already belongs to season_id"):
        land_discovery_targets(db_connection, [s4_swapped], [], current_season_number=4)

    # Swapping season_numbers of two existing UUIDs also fails cleanly with ValueError.
    s3_real = _season_target(_SEASON_3, season_number=3, start_year=2025)
    land_discovery_targets(db_connection, [s3_real], [], current_season_number=4)
    with pytest.raises(ValueError, match="already belongs to season_id"):
        land_discovery_targets(
            db_connection,
            [
                _season_target(
                    _SEASON_3, season_number=4, start_year=2026, is_current=True
                ),
                _season_target(
                    _SEASON_4, season_number=3, start_year=2025, is_current=False
                ),
            ],
            [],
            current_season_number=4,
        )


# --- land_schedule_matches_chunk overwrite guard & multi-row blocks ---------


def test_land_schedule_matches_chunk_guards_empty_overwrites_and_mixed_batches(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    k1 = ScheduleKey(schedule_id=_SCHED_1, season_id=_SEASON_4)
    k2 = ScheduleKey(schedule_id=_SCHED_2, season_id=_SEASON_4)
    k3 = ScheduleKey(schedule_id=_SCHED_3, season_id=_SEASON_4)

    # 1. Empty initial landing succeeds (0 rows).
    s1_empty = FetchSummary(
        key=k1,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_A,
        fetched_at=now - timedelta(hours=3),
        error=None,
    )
    assert land_schedule_matches_raw(db_connection, s1_empty, []) == []

    # 2. Real payload upgrades 0 -> 1, and legitimate 1 -> 2 update succeeds.
    real_tie_1 = {"id": _MATCH_1, "scheduleId": _SCHED_1}
    real_tie_2 = {"id": _MATCH_2, "scheduleId": _SCHED_1}
    s1_one = FetchSummary(
        key=k1,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA_B,
        fetched_at=now - timedelta(hours=2),
        error=None,
    )
    assert land_schedule_matches_raw(db_connection, s1_one, [real_tie_1]) == []

    s1_two = FetchSummary(
        key=k1,
        status_code=200,
        received_count=2,
        payload_sha256=_SHA_C,
        fetched_at=now - timedelta(hours=1),
        error=None,
    )
    assert (
        land_schedule_matches_raw(db_connection, s1_two, [real_tie_1, real_tie_2]) == []
    )

    # 3. Mixed chunk [blocked, lands]: k1 empty overwrite BLOCKED while k2 LANDS.
    s1_regressed = FetchSummary(
        key=k1,
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_A,
        fetched_at=now,
        error=None,
    )
    s2_real = FetchSummary(
        key=k2,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA_B,
        fetched_at=now,
        error=None,
    )
    blocked_first = land_schedule_matches_chunk(
        db_connection,
        [(s1_regressed, []), (s2_real, [{"id": _MATCH_2, "scheduleId": _SCHED_2}])],
    )
    assert blocked_first == [k1]

    # 4. Reverse mixed chunk [lands, blocked]: k3 LANDS while k1 is BLOCKED.
    s3_real = FetchSummary(
        key=k3,
        status_code=200,
        received_count=1,
        payload_sha256=_SHA_B,
        fetched_at=now,
        error=None,
    )
    blocked_second = land_schedule_matches_chunk(
        db_connection,
        [(s3_real, [{"id": _MATCH_3, "scheduleId": _SCHED_3}]), (s1_regressed, [])],
    )
    assert blocked_second == [k1]

    rows = {
        row["schedule_id"]: row
        for row in db_connection.execute(
            """
            SELECT schedule_id, received_count, payload_sha256
            FROM ingest_mltt.schedule_matches_raw;
            """
        ).fetchall()
    }
    assert rows[_SCHED_1]["received_count"] == 2
    assert rows[_SCHED_1]["payload_sha256"] == _SHA_C
    assert rows[_SCHED_2]["received_count"] == 1
    assert rows[_SCHED_3]["received_count"] == 1

    # 5. Validation guards reject mismatched counts, bad sha256, naive/no-offset dt,
    #    and duplicate keys before hitting Postgres.
    with pytest.raises(ValueError, match="does not match payload length"):
        land_schedule_matches_raw(db_connection, s1_one, [])
    with pytest.raises(ValueError, match="payload_sha256"):
        land_schedule_matches_raw(
            db_connection,
            FetchSummary(k2, 200, 0, _SHA_A + "\n", now, None),
            [],
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        land_schedule_matches_raw(
            db_connection,
            FetchSummary(k2, 200, 0, _SHA_A, datetime(2026, 9, 11, 12, 0), None),
            [],
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        land_schedule_matches_raw(
            db_connection,
            FetchSummary(
                k2,
                200,
                0,
                _SHA_A,
                datetime(2026, 9, 11, 12, 0, tzinfo=_NoOffsetTz()),
                None,
            ),
            [],
        )
    with pytest.raises(ValueError, match="duplicate schedule_id"):
        land_schedule_matches_chunk(
            db_connection, [(s1_regressed, []), (s1_regressed, [])]
        )


# --- land_matches_chunk overwrite guard, mixed chunks & NULL preservation ---


def test_land_matches_chunk_guards_empty_overwrites_and_preserves_null_points(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    m1 = MatchKey(_MATCH_1, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_B, 0, 0)
    m1_played = MatchKey(_MATCH_1, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_B, 13, 8)
    m1_null_pts = MatchKey(_MATCH_1, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_B, None, None)
    m1_new_teams = MatchKey(_MATCH_1, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_C, None, None)
    m2 = MatchKey(_MATCH_2, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_B, 14, 7)
    m3 = MatchKey(_MATCH_3, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_B, 11, 10)

    unplayed_payload = _played_box_score(populated_slots=0)
    played_payload = _played_box_score(populated_slots=5)
    new_team_payload = _played_box_score(
        populated_slots=5, team_a_id=_TEAM_A, team_b_id=_TEAM_C
    )

    # 1. Land unplayed 0-rubber match, then upgrade 0 -> 5.
    assert (
        land_matches_raw(
            db_connection,
            FetchSummary(m1, 200, 0, _SHA_A, now - timedelta(hours=3), None),
            unplayed_payload,
        )
        == []
    )
    assert (
        land_matches_raw(
            db_connection,
            FetchSummary(m1_played, 200, 5, _SHA_B, now - timedelta(hours=2), None),
            played_payload,
        )
        == []
    )

    # 2. Legitimate 5 -> 5 refresh with transient NULL schedule points preserves
    #    stored (13, 8) when (team1_id, team2_id) are unchanged.
    assert (
        land_matches_raw(
            db_connection,
            FetchSummary(m1_null_pts, 200, 5, _SHA_C, now - timedelta(hours=1), None),
            played_payload,
        )
        == []
    )
    row_after_null = db_connection.execute(
        """
        SELECT schedule_team1_points, schedule_team2_points, payload_sha256
        FROM ingest_mltt.matches_raw
        WHERE match_id = %s;
        """,
        (_MATCH_1,),
    ).fetchone()
    assert row_after_null is not None
    assert row_after_null["schedule_team1_points"] == 13
    assert row_after_null["schedule_team2_points"] == 8
    assert row_after_null["payload_sha256"] == _SHA_C

    # 3. Mixed chunk [blocked, lands] AND reverse [lands, blocked].
    assert land_matches_chunk(
        db_connection,
        [
            (FetchSummary(m1, 200, 0, _SHA_A, now, None), unplayed_payload),
            (FetchSummary(m2, 200, 5, _SHA_B, now, None), played_payload),
        ],
    ) == [m1]
    assert land_matches_chunk(
        db_connection,
        [
            (FetchSummary(m3, 200, 5, _SHA_B, now, None), played_payload),
            (FetchSummary(m1, 200, 0, _SHA_A, now, None), unplayed_payload),
        ],
    ) == [m1]

    # 4. If (team1_id, team2_id) change with NULL incoming points, stale points
    #    from the old pairing are cleared (NOT preserved).
    assert (
        land_matches_raw(
            db_connection,
            FetchSummary(m1_new_teams, 200, 5, _SHA_B, now, None),
            new_team_payload,
        )
        == []
    )
    row_new_teams = db_connection.execute(
        """
        SELECT team2_id, schedule_team1_points, schedule_team2_points
        FROM ingest_mltt.matches_raw
        WHERE match_id = %s;
        """,
        (_MATCH_1,),
    ).fetchone()
    assert row_new_teams is not None
    assert row_new_teams["team2_id"] == _TEAM_C
    assert row_new_teams["schedule_team1_points"] is None
    assert row_new_teams["schedule_team2_points"] is None

    # 5. Mismatched received_count, identical teams, and duplicate match_id rejected.
    with pytest.raises(ValueError, match="populated rubbers"):
        land_matches_raw(
            db_connection,
            FetchSummary(m1_played, 200, 5, _SHA_B, now, None),
            unplayed_payload,
        )
    same_team_key = MatchKey(_MATCH_4, _SCHED_1, _SEASON_4, _TEAM_A, _TEAM_A, 0, 0)
    with pytest.raises(ValueError, match="must be distinct"):
        land_matches_raw(
            db_connection,
            FetchSummary(same_team_key, 200, 0, _SHA_A, now, None),
            unplayed_payload,
        )
    with pytest.raises(ValueError, match="duplicate match_id"):
        land_matches_chunk(
            db_connection,
            [
                (FetchSummary(m2, 200, 5, _SHA_B, now, None), played_payload),
                (FetchSummary(m2, 200, 5, _SHA_B, now, None), played_payload),
            ],
        )


# --- collector queues, full priority order, limits & explicit bypass --------


def test_mltt_queues_full_priority_ordering_limits_and_explicit_bypass(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)

    land_discovery_targets(
        db_connection,
        [
            _season_target(_SEASON_2, season_number=2, start_year=2024),
            _season_target(
                _SEASON_4, season_number=4, start_year=2026, is_current=True
            ),
        ],
        [
            # Settled historical weekend (Season 2).
            _schedule_target(
                _SCHED_1,
                season_id=_SEASON_2,
                start_date=today - timedelta(days=60),
                end_date=today - timedelta(days=58),
            ),
            # active_window (today is inside [start-1, end]).
            _schedule_target(
                _SCHED_2,
                season_id=_SEASON_4,
                start_date=today - timedelta(days=1),
                end_date=today + timedelta(days=1),
            ),
            # post_event_window (ended 3 days ago, inside 7-day grace window).
            _schedule_target(
                _SCHED_3,
                season_id=_SEASON_4,
                start_date=today - timedelta(days=5),
                end_date=today - timedelta(days=3),
            ),
            # stale_after_end (ended 20 days ago, last fetched before window_end).
            _schedule_target(
                _SCHED_4,
                season_id=_SEASON_4,
                start_date=today - timedelta(days=22),
                end_date=today - timedelta(days=20),
            ),
            # new (never fetched).
            _schedule_target(
                _SCHED_5,
                season_id=_SEASON_4,
                start_date=today + timedelta(days=30),
                end_date=today + timedelta(days=32),
            ),
        ],
        current_season_number=4,
    )

    k1 = ScheduleKey(_SCHED_1, _SEASON_2)
    k2 = ScheduleKey(_SCHED_2, _SEASON_4)
    k3 = ScheduleKey(_SCHED_3, _SEASON_4)
    k4 = ScheduleKey(_SCHED_4, _SEASON_4)
    land_schedule_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(k1, 200, 1, _SHA_A, now, None),
                [
                    {
                        "id": _MATCH_1,
                        "scheduleId": _SCHED_1,
                        "date": (today - timedelta(days=59)).isoformat(),
                        "team1Id": _TEAM_A,
                        "team2Id": _TEAM_B,
                        "team1": {"id": _TEAM_A, "points": 13},
                        "team2": {"id": _TEAM_B, "points": 8},
                    }
                ],
            ),
            (
                FetchSummary(k2, 200, 3, _SHA_B, now, None),
                [
                    # _MATCH_2 -> 'new' (unfetched today tie).
                    {
                        "id": _MATCH_2,
                        "scheduleId": _SCHED_2,
                        "date": today.isoformat(),
                        "team1Id": _TEAM_A,
                        "team2Id": _TEAM_B,
                        "team1": {"id": _TEAM_A, "points": 12},
                        "team2": {"id": _TEAM_B, "points": 9},
                    },
                    # _MATCH_3 -> future 0-0 (skipped by both pending and explicit).
                    {
                        "id": _MATCH_3,
                        "scheduleId": _SCHED_2,
                        "date": (today + timedelta(days=20)).isoformat(),
                        "team1Id": _TEAM_A,
                        "team2Id": _TEAM_B,
                        "team1": {"id": _TEAM_A, "points": 0},
                        "team2": {"id": _TEAM_B, "points": 0},
                    },
                    # _MATCH_4 -> 'grace_window' (fetched today, match within 7d).
                    {
                        "id": _MATCH_4,
                        "scheduleId": _SCHED_2,
                        "date": (today - timedelta(days=2)).isoformat(),
                        "team1Id": _TEAM_A,
                        "team2Id": _TEAM_B,
                        "team1": {"id": _TEAM_A, "points": 14},
                        "team2": {"id": _TEAM_B, "points": 7},
                    },
                ],
            ),
            (
                FetchSummary(k3, 200, 1, _SHA_B, now, None),
                [
                    # _MATCH_5 -> 'score_updated' (schedule says 15-6, raw says 11-10).
                    {
                        "id": _MATCH_5,
                        "scheduleId": _SCHED_3,
                        "date": (today - timedelta(days=25)).isoformat(),
                        "team1Id": _TEAM_A,
                        "team2Id": _TEAM_B,
                        "team1": {"id": _TEAM_A, "points": 15},
                        "team2": {"id": _TEAM_B, "points": 6},
                    }
                ],
            ),
            (
                # Stale schedule fetched 18 days ago (before end_date + 7 = today - 13).
                FetchSummary(k4, 200, 1, _SHA_B, now - timedelta(days=18), None),
                [
                    # _MATCH_6 -> 'stale_after_end' (match 21d ago, fetched 18d ago).
                    {
                        "id": _MATCH_6,
                        "scheduleId": _SCHED_4,
                        "date": (today - timedelta(days=21)).isoformat(),
                        "team1Id": _TEAM_A,
                        "team2Id": _TEAM_B,
                        "team1": {"id": _TEAM_A, "points": 13},
                        "team2": {"id": _TEAM_B, "points": 8},
                    }
                ],
            ),
        ],
    )

    played = _played_box_score(populated_slots=5)
    land_matches_chunk(
        db_connection,
        [
            # _MATCH_1: settled.
            (
                FetchSummary(
                    MatchKey(_MATCH_1, _SCHED_1, _SEASON_2, _TEAM_A, _TEAM_B, 13, 8),
                    200,
                    5,
                    _SHA_A,
                    now,
                    None,
                ),
                played,
            ),
            # _MATCH_4: inside grace_window.
            (
                FetchSummary(
                    MatchKey(_MATCH_4, _SCHED_2, _SEASON_4, _TEAM_A, _TEAM_B, 14, 7),
                    200,
                    5,
                    _SHA_A,
                    now,
                    None,
                ),
                played,
            ),
            # _MATCH_5: stale points (11-10 vs 15-6 -> score_updated).
            (
                FetchSummary(
                    MatchKey(_MATCH_5, _SCHED_3, _SEASON_4, _TEAM_A, _TEAM_B, 11, 10),
                    200,
                    5,
                    _SHA_A,
                    now,
                    None,
                ),
                played,
            ),
            # _MATCH_6: stale_after_end (fetched 18d ago, window_end was 14d ago).
            (
                FetchSummary(
                    MatchKey(_MATCH_6, _SCHED_4, _SEASON_4, _TEAM_A, _TEAM_B, 13, 8),
                    200,
                    5,
                    _SHA_A,
                    now - timedelta(days=18),
                    None,
                ),
                played,
            ),
        ],
    )

    # Schedule priority: active_window > post_event_window > stale_after_end > new.
    pending_sched = mltt_schedule.pending_schedules(db_connection)
    assert [(k.schedule_id, reason) for k, reason in pending_sched] == [
        (_SCHED_2, "active_window"),
        (_SCHED_3, "post_event_window"),
        (_SCHED_4, "stale_after_end"),
        (_SCHED_5, "new"),
    ]
    assert [
        k.schedule_id
        for k, _ in mltt_schedule.pending_schedules(db_connection, limit=2)
    ] == [_SCHED_2, _SCHED_3]

    # Full match priority order: score_updated > grace_window > stale_after_end > new.
    pending_m = mltt_matches.pending_matches(db_connection)
    assert [(k.match_id, reason) for k, reason in pending_m] == [
        (_MATCH_5, "score_updated"),
        (_MATCH_4, "grace_window"),
        (_MATCH_6, "stale_after_end"),
        (_MATCH_2, "new"),
    ]
    assert [
        k.match_id for k, _ in mltt_matches.pending_matches(db_connection, limit=2)
    ] == [_MATCH_5, _MATCH_4]

    # Invalid limits raise ValueError rather than silently slicing.
    for bad_limit in (0, -1, True):
        with pytest.raises(ValueError, match="limit"):
            mltt_schedule.pending_schedules(db_connection, limit=bad_limit)
        with pytest.raises(ValueError, match="limit"):
            mltt_matches.pending_matches(db_connection, limit=bad_limit)

    # Explicit --seasons 2 bypasses pending view and includes settled rows.
    assert [
        (k.schedule_id, reason)
        for k, reason in mltt_schedule._queue(db_connection, _settings(), [2])
    ] == [(_SCHED_1, None)]
    assert [
        k.match_id for k, _ in mltt_matches._queue(db_connection, _settings(), [2])
    ] == [_MATCH_1]

    # Explicit --seasons 4 still skips future 0-0 _MATCH_3.
    explicit_m4_ids = {
        k.match_id for k, _ in mltt_matches._queue(db_connection, _settings(), [4])
    }
    assert explicit_m4_ids == {_MATCH_2, _MATCH_4, _MATCH_5, _MATCH_6}

    # Unknown season number fails loudly before touching the API.
    with pytest.raises(ValueError, match="Unknown MLTT season"):
        mltt_discover.check_known_seasons(db_connection, [99])


def test_explicit_season_matches_sql_parity_edge_cases(
    db_connection: Connection[Any],
) -> None:
    """Verify _EXPLICIT_SEASON_MATCHES_SQL matches matches_pending on weird JSONB."""
    now = datetime.now(tz=UTC)
    today = _utc_today(db_connection)
    future_date = today + timedelta(days=30)

    land_discovery_targets(
        db_connection,
        [_season_target(_SEASON_2, season_number=2, start_year=2024, is_current=True)],
        [
            # Future schedule end_date so invalid-date unscored ties are excluded
            # unless a valid past date or startDateTime fallback rescues them.
            _schedule_target(
                _SCHED_1,
                season_id=_SEASON_2,
                start_date=future_date,
                end_date=future_date,
            )
        ],
        current_season_number=2,
    )

    payload: list[Any] = [
        # 1. Valid leap day 2024-02-29 + nested-only team IDs -> included.
        {
            "id": _MATCH_1,
            "date": "2024-02-29",
            "team1": {"id": _TEAM_A, "points": 0},
            "team2": {"id": _TEAM_B, "points": 0},
        },
        # 2. Invalid leap day 2025-02-29 falls back to startDateTime -> included.
        {
            "id": _MATCH_2,
            "date": "2025-02-29",
            "startDateTime": "2025-03-01T18:00:00Z",
            "team1Id": _TEAM_A,
            "team2Id": _TEAM_B,
            "team1": {"points": 0},
            "team2": {"points": 0},
        },
        # 3. Non-leap century 1900-02-29, year 0000-01-01, and 2026-04-31 with no
        #    fallback and 0-0 points -> fall back to future schedule date (skipped),
        #    and critically NEVER crash Postgres ::date casts.
        {
            "id": _MATCH_3,
            "date": "1900-02-29",
            "team1Id": _TEAM_A,
            "team2Id": _TEAM_B,
            "team1": {"points": 0},
            "team2": {"points": 0},
        },
        {
            "id": _MATCH_4,
            "date": "0000-01-01",
            "startDateTime": "2026-04-31T10:00:00Z",
            "team1Id": _TEAM_A,
            "team2Id": _TEAM_B,
            "team1": {"points": 0},
            "team2": {"points": 0},
        },
        # 4. Intra-schedule duplicate _MATCH_5: ordinal 1 is unscored (0-0),
        #    ordinal 2 is scored (13-8) -> scored row wins deterministically.
        {
            "id": _MATCH_5,
            "date": "2025-01-10",
            "team1Id": _TEAM_A,
            "team2Id": _TEAM_B,
            "team1": {"points": 0},
            "team2": {"points": 0},
        },
        {
            "id": _MATCH_5,
            "date": "2025-01-10",
            "team1Id": _TEAM_A,
            "team2Id": _TEAM_B,
            "team1": {"points": 13},
            "team2": {"points": 8},
        },
    ]

    land_schedule_matches_raw(
        db_connection,
        FetchSummary(
            ScheduleKey(_SCHED_1, _SEASON_2), 200, len(payload), _SHA_A, now, None
        ),
        payload,
    )
    # Also inject a non-object element directly into payload to verify SQL resilience.
    db_connection.execute(
        """
        UPDATE ingest_mltt.schedule_matches_raw
        SET payload = payload || '["malformed", 123, null]'::jsonb
        WHERE schedule_id = %s;
        """,
        (_SCHED_1,),
    )

    pending_rows = {
        k.match_id: (
            k.team1_id,
            k.team2_id,
            k.schedule_team1_points,
            k.schedule_team2_points,
        )
        for k, _ in mltt_matches.pending_matches(db_connection)
    }
    explicit_rows = {
        k.match_id: (
            k.team1_id,
            k.team2_id,
            k.schedule_team1_points,
            k.schedule_team2_points,
        )
        for k, _ in mltt_matches._queue(db_connection, _settings(), [2])
    }

    expected = {
        _MATCH_1: (_TEAM_A, _TEAM_B, 0, 0),
        _MATCH_2: (_TEAM_A, _TEAM_B, 0, 0),
        _MATCH_5: (_TEAM_A, _TEAM_B, 13, 8),
    }
    assert pending_rows == expected
    assert explicit_rows == expected
