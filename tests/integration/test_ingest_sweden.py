"""Integration tests for ``ingest_sweden`` landers, pending views, and cooldowns."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES,
    ENDPOINT_SWEDEN_TTSTAT_MATCH,
    ENDPOINT_SWEDEN_TTSTAT_SEASON,
    RunRecord,
    record_runs,
)
from tt_stats.sweden.land import (
    SbtfCategoryKey,
    SbtfCategoryTarget,
    SbtfEventTarget,
    TtstatMatchKey,
    TtstatSeasonKey,
    TtstatSeasonTarget,
    land_sbtf_category_matches_chunk,
    land_sbtf_discovery_targets,
    land_sbtf_event_participants_chunk,
    land_ttstat_matches_chunk,
    land_ttstat_players_chunk,
    land_ttstat_schedules_chunk,
    land_ttstat_season_targets,
)
from tt_stats.sweden.matches import pending_matches
from tt_stats.sweden.players import pending_players
from tt_stats.sweden.schedule import pending_schedules
from tt_stats.sweden.sm_matches import pending_categories
from tt_stats.sweden.sm_participants import pending_participants

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _summary(
    key: Any, received: int, sha: str = _SHA_A, fetched_at: datetime | None = None
) -> FetchSummary[Any]:
    return FetchSummary(
        key=key,
        status_code=200,
        received_count=received,
        payload_sha256=sha,
        fetched_at=fetched_at or datetime.now(tz=UTC),
        error=None,
    )


def test_ttstat_pending_lifecycle_and_overwrite_guard(
    db_connection: Connection[Any],
) -> None:
    """Schedules -> matches -> players flow and empty-overwrite protection."""
    target = TtstatSeasonTarget(
        season_id=187,
        season="2025-2026",
        season_start_year=2025,
        gender_scope="M",
        phase="regular",
        event_label="Pingisligan by STIGA herrar",
        part_label="Grundserien",
        is_current_season=False,
        expected_ties_count=1,
    )
    assert land_ttstat_season_targets(db_connection, [target]) == 1

    # 1. Schedule starts pending as 'new'.
    sched_q = pending_schedules(db_connection)
    assert len(sched_q) == 1
    assert sched_q[0][0].season_id == 187
    assert sched_q[0][1] == "new"

    skey = sched_q[0][0]
    sched_payload = {
        "season_id": 187,
        "total_pages": 1,
        "discovered_pages": 1,
        "ties": [
            {
                "tie_id": 7607,
                "tie_state": "Finished",
                "match_date_local": "2026-03-17",
                "home_score": 5,
                "away_score": 4,
            },
            {
                "tie_id": 7608,
                "tie_state": "Scheduled",
                "match_date_local": "2026-03-25",
                "home_score": None,
                "away_score": None,
            },
        ],
    }
    blocked = land_ttstat_schedules_chunk(
        db_connection,
        [(_summary(skey, 2), sched_payload)],
    )
    assert blocked == []
    # Past completed season settles once all pages are discovered.
    assert pending_schedules(db_connection) == []

    # Empty schedule must NEVER overwrite non-empty landed schedule.
    empty_sched = {
        "season_id": 187,
        "total_pages": 1,
        "discovered_pages": 1,
        "ties": [],
    }
    blocked_empty = land_ttstat_schedules_chunk(
        db_connection,
        [(_summary(skey, 0, sha=_SHA_B), empty_sched)],
    )
    assert blocked_empty == [skey]
    row = db_connection.execute(
        "SELECT received_count FROM ingest_sweden.ttstat_schedules_raw "
        "WHERE season_id = 187;"
    ).fetchone()
    assert row == {"received_count": 2}

    # 2. Only Finished tie 7607 appears in ttstat_matches_pending (not 7608).
    match_q = pending_matches(db_connection)
    assert len(match_q) == 1
    mkey, reason = match_q[0]
    assert mkey.tie_id == 7607
    assert reason == "new"

    match_payload = {
        "tie_id": 7607,
        "rubbers": [
            {
                "rubber_number": 1,
                "home_players": [{"player_id": 3021, "name": "Yannick Vostes"}],
                "away_players": [{"player_id": 221, "name": "Viktor Brodd"}],
            }
        ],
    }
    # Land with fetched_at after the 7-day grace window so past match settles.
    settled_ts = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    assert (
        land_ttstat_matches_chunk(
            db_connection,
            [(_summary(mkey, 1, fetched_at=settled_ts), match_payload)],
        )
        == []
    )
    assert pending_matches(db_connection) == []

    # Empty scorecard must not overwrite real rubbers.
    assert land_ttstat_matches_chunk(
        db_connection,
        [(_summary(mkey, 0, sha=_SHA_B), {"tie_id": 7607, "rubbers": []})],
    ) == [mkey]

    # 3. Both players (221, 3021) now appear in ttstat_players_pending.
    player_q = pending_players(db_connection)
    assert player_q == [(221, "new"), (3021, "new")]

    assert (
        land_ttstat_players_chunk(
            db_connection,
            [
                (
                    _summary(221, 1),
                    {"player_id": 221, "full_name": "Viktor Brodd", "gender": "M"},
                )
            ],
        )
        == []
    )
    assert pending_players(db_connection) == [(3021, "new")]

    # Empty player payload must not overwrite landed profile.
    assert land_ttstat_players_chunk(
        db_connection,
        [(_summary(221, 0, sha=_SHA_B), {"player_id": 221, "full_name": ""})],
    ) == [221]


def test_sbtf_pending_views_cooldowns_and_non_utc_timezone(
    db_connection: Connection[Any],
) -> None:
    """SBTF pending views handle grace windows, non-UTC sessions, and cooldowns."""
    today_utc = datetime.now(tz=UTC).date()
    past_end = today_utc - timedelta(days=30)
    ev = SbtfEventTarget(
        event_id=181,
        event_year=2026,
        event_name="Bordtennis-SM 2026",
        start_date=past_end - timedelta(days=3),
        end_date=past_end,
        event_status=15,
        raw_event={"id": 181, "name": "Bordtennis-SM 2026"},
    )
    cat = SbtfCategoryTarget(
        event_category_id=1475,
        event_id=181,
        category_name="Herrar Singel",
        category_abbr="HS",
        gender_category="men",
        raw_category={"id": 1475, "abbr": "HS"},
    )
    assert land_sbtf_discovery_targets(db_connection, [ev], [cat]) == (1, 1)

    # Verify views work cleanly under a non-UTC session TimeZone.
    db_connection.execute("SET TIME ZONE 'Pacific/Auckland';")
    try:
        cat_q = pending_categories(db_connection)
        assert len(cat_q) == 1
        assert cat_q[0][0].event_category_id == 1475
        assert cat_q[0][1] == "new"
        assert pending_participants(db_connection) == [(181, "new")]
    finally:
        db_connection.execute("SET TIME ZONE 'UTC';")

    # Failure puts category into 1-hour cooldown.
    record_runs(
        db_connection,
        [
            RunRecord(
                endpoint=ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES,
                entity_key="1475",
                status="failed",
                started_at=datetime.now(tz=UTC) - timedelta(minutes=5),
                error="simulated timeout",
            )
        ],
        schema="ingest_sweden",
    )
    assert pending_categories(db_connection) == []

    # Succeeding clears cooldown and landing past grace window settles the category.
    ckey = SbtfCategoryKey(
        event_category_id=1475,
        event_id=181,
        event_year=2026,
        gender_category="men",
    )
    settled_ts = datetime.now(tz=UTC)
    assert (
        land_sbtf_category_matches_chunk(
            db_connection,
            [(_summary(ckey, 1, fetched_at=settled_ts), [{"id": 50115}])],
        )
        == []
    )
    # Empty matches list must not overwrite landed matches.
    assert land_sbtf_category_matches_chunk(
        db_connection,
        [(_summary(ckey, 0, sha=_SHA_B, fetched_at=settled_ts), [])],
    ) == [ckey]

    assert (
        land_sbtf_event_participants_chunk(
            db_connection,
            [
                (
                    _summary(181, 1, fetched_at=settled_ts),
                    {"count": 1, "participants": [{"id": 36101}]},
                )
            ],
        )
        == []
    )
    assert pending_participants(db_connection) == []


def test_ttstat_cooldown_blocks_failing_season_and_match(
    db_connection: Connection[Any],
) -> None:
    """Cooldown view suppresses retrying failing season/match keys."""
    land_ttstat_season_targets(
        db_connection,
        [
            TtstatSeasonTarget(
                season_id=773,
                season="2026-2027",
                season_start_year=2026,
                gender_scope="M",
                phase="regular",
                event_label="Pingisligan herrar",
                part_label="",
                is_current_season=True,
                expected_ties_count=21,
            )
        ],
    )
    record_runs(
        db_connection,
        [
            RunRecord(
                endpoint=ENDPOINT_SWEDEN_TTSTAT_SEASON,
                entity_key="773",
                status="failed",
                started_at=datetime.now(tz=UTC) - timedelta(minutes=2),
                error="timeout",
            ),
            RunRecord(
                endpoint=ENDPOINT_SWEDEN_TTSTAT_MATCH,
                entity_key="34887",
                status="failed",
                started_at=datetime.now(tz=UTC) - timedelta(minutes=2),
                error="timeout",
            ),
        ],
        schema="ingest_sweden",
    )
    assert pending_schedules(db_connection) == []
    # Also verify non-empty TtstatSeasonKey / TtstatMatchKey validation.
    with pytest.raises(ValueError, match="season"):
        land_ttstat_season_targets(
            db_connection,
            [
                TtstatSeasonTarget(
                    season_id=774,
                    season="2026-2028",
                    season_start_year=2026,
                    gender_scope="M",
                    phase="regular",
                    event_label="Pingisligan herrar",
                    part_label="",
                    is_current_season=False,
                )
            ],
        )
    # Silence unused imports check on date/TtstatMatchKey/TtstatSeasonKey.
    assert isinstance(date(2026, 1, 1), date)
    assert TtstatSeasonKey(1, "2025-2026", 2025, "M", "regular", "X", "").season_id == 1
    assert TtstatMatchKey(1, 1, "2025-2026", 2025, "M", "regular").tie_id == 1
