"""Integration tests for ``ingest_tleague`` landers, guards, and pending queues."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import STATUS_FAILED, RunRecord, record_runs
from tt_stats.tleague.land import (
    MatchKey,
    MatchLandingData,
    PlayerKey,
    ScheduleKey,
    SeasonTarget,
    land_match_raw,
    land_matches_chunk,
    land_player_raw,
    land_schedule_raw,
    land_season_targets,
)
from tt_stats.tleague.matches import MATCHES, pending_matches
from tt_stats.tleague.players import PLAYERS, pending_players
from tt_stats.tleague.schedule import SCHEDULES, pending_schedules

pytestmark = pytest.mark.integration

_SHA_1 = "1" * 64
_SHA_2 = "2" * 64


def test_land_season_targets_reconciles_current_and_ignores_empty(
    db_connection: Connection[Any],
) -> None:
    landed = land_season_targets(
        db_connection,
        [
            SeasonTarget("2025-2026", 2025, True),
            SeasonTarget("2024-2025", 2024, False),
        ],
        current_season="2025-2026",
    )
    assert landed == 2

    # Empty call is a safe no-op and never clears is_current_season.
    assert land_season_targets(db_connection, [], current_season="2026-2027") == 0

    # Rollover to 2026-2027 clears is_current_season on 2025-2026.
    land_season_targets(
        db_connection,
        [SeasonTarget("2026-2027", 2026, True)],
        current_season="2026-2027",
    )
    rows = db_connection.execute(
        """
        SELECT season, is_current_season
        FROM ingest_tleague.season_targets
        ORDER BY season_start_year;
        """
    ).fetchall()
    assert rows == [
        {"season": "2024-2025", "is_current_season": False},
        {"season": "2025-2026", "is_current_season": False},
        {"season": "2026-2027", "is_current_season": True},
    ]


def test_end_to_end_pending_pipeline_and_empty_overwrite_guards(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    land_season_targets(
        db_connection,
        [
            SeasonTarget("2025-2026", 2025, False),
            SeasonTarget("2026-2027", 2026, True),
        ],
        current_season="2026-2027",
    )

    # 1. Schedule queue puts current season first.
    sched_queue = pending_schedules(db_connection)
    assert sched_queue == [
        (ScheduleKey("2026-2027", 2026), "current"),
        (ScheduleKey("2025-2026", 2025), "new"),
    ]

    # Land 2026-2027 schedule with 2 finished ties and 1 upcoming tie.
    s_key = ScheduleKey("2026-2027", 2026)
    s_payload = {
        "season": "2026-2027",
        "season_start_year": 2026,
        "ties": [
            {
                "tie_id": "1280",
                "gender": "W",
                "stage": "RegularSeason",
                "is_finished": True,
            },
            {
                "tie_id": "262",
                "gender": "M",
                "stage": "PlayOff",
                "is_finished": True,
            },
            {
                "tie_id": "1358",
                "gender": "W",
                "stage": "RegularSeason",
                "is_finished": False,
            },
        ],
    }
    land_schedule_raw(
        db_connection,
        FetchSummary(
            key=s_key,
            reason="current",
            status_code=200,
            received_count=3,
            payload_sha256=_SHA_1,
            fetched_at=now - timedelta(minutes=5),
            error=None,
        ),
        s_payload,
    )

    # Empty schedule reply must NEVER overwrite real data.
    land_schedule_raw(
        db_connection,
        FetchSummary(
            key=s_key,
            reason="current",
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_2,
            fetched_at=now,
            error=None,
        ),
        {"ties": []},
    )
    sched_row = db_connection.execute(
        "SELECT received_count, payload_sha256 FROM ingest_tleague.schedules_raw "
        "WHERE season = '2026-2027';"
    ).fetchone()
    assert sched_row == {"received_count": 3, "payload_sha256": _SHA_1}

    # 2. Match queue sorts numerically (262 before 1280) and skips upcoming 1358.
    match_queue = pending_matches(db_connection, seasons=["2026-2027"])
    assert match_queue == [
        (MatchKey("262", "2026-2027", 2026, "M", "PlayOff"), "new"),
        (MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason"), "new"),
    ]

    m_key = MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason")
    m_key_2 = MatchKey("262", "2026-2027", 2026, "M", "PlayOff")
    m_payload = {
        "tie_id": "1280",
        "rubbers": [
            {
                "rubber_number": 2,
                "is_played": True,
                "home_players": [{"player_id": "30076", "name_ja": "佐藤 瞳"}],
                "away_players": [{"player_id": "30055", "name_ja": "赤江 夏星"}],
            }
        ],
        "bench_players": [{"team_side": "home", "player_id": "30078"}],
    }
    land_match_raw(
        db_connection,
        FetchSummary(
            key=m_key,
            reason="new",
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_1,
            fetched_at=now - timedelta(minutes=3),
            error=None,
        ),
        MatchLandingData(payload=m_payload, raw_html="<html>tie-1280</html>"),
    )

    # Multi-item chunk: mixed blocked (1280 empty overwrite) + allowed (262 new)
    # exercises cursor.nextset() in _collect_blocked.
    land_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=m_key,
                    reason="new",
                    status_code=200,
                    received_count=0,
                    payload_sha256=_SHA_2,
                    fetched_at=now - timedelta(minutes=2),
                    error=None,
                ),
                MatchLandingData(
                    payload={"rubbers": []}, raw_html="<html>empty</html>"
                ),
            ),
            (
                FetchSummary(
                    key=m_key_2,
                    reason="new",
                    status_code=200,
                    received_count=1,
                    payload_sha256=_SHA_2,
                    fetched_at=now - timedelta(minutes=2),
                    error=None,
                ),
                MatchLandingData(
                    payload={"tie_id": "262", "rubbers": []},
                    raw_html="<html>tie-262</html>",
                ),
            ),
        ],
    )
    match_row = db_connection.execute(
        "SELECT received_count, raw_html, payload_sha256 "
        "FROM ingest_tleague.matches_raw WHERE tie_id = '1280';"
    ).fetchone()
    assert match_row == {
        "received_count": 1,
        "raw_html": "<html>tie-1280</html>",
        "payload_sha256": _SHA_1,
    }
    match_row_2 = db_connection.execute(
        "SELECT raw_html FROM ingest_tleague.matches_raw WHERE tie_id = '262';"
    ).fetchone()
    assert match_row_2 == {"raw_html": "<html>tie-262</html>"}

    # Blank raw_html in MatchLandingData must NOT clobber existing raw_html.
    land_match_raw(
        db_connection,
        FetchSummary(
            key=m_key,
            reason="new",
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_2,
            fetched_at=now - timedelta(minutes=1),
            error=None,
        ),
        MatchLandingData(payload=m_payload, raw_html="   "),
    )
    preserved = db_connection.execute(
        "SELECT raw_html, payload_sha256 FROM ingest_tleague.matches_raw "
        "WHERE tie_id = '1280';"
    ).fetchone()
    assert preserved == {
        "raw_html": "<html>tie-1280</html>",
        "payload_sha256": _SHA_2,
    }

    # 3. Player queue extracts all 3 players from matches_raw.
    player_queue = pending_players(db_connection)
    assert player_queue == [
        (PlayerKey("30055", "2026-2027", 2026), "new"),
        (PlayerKey("30076", "2026-2027", 2026), "new"),
        (PlayerKey("30078", "2026-2027", 2026), "new"),
    ]

    p_key_2026 = PlayerKey("30076", "2026-2027", 2026)
    land_player_raw(
        db_connection,
        FetchSummary(
            key=p_key_2026,
            reason="new",
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_1,
            fetched_at=now - timedelta(minutes=2),
            error=None,
        ),
        {"player_id": "30076", "name_ja": "佐藤 瞳"},
    )

    # Older-season downgrade (2021) AND empty overwrite are both blocked.
    land_player_raw(
        db_connection,
        FetchSummary(
            key=PlayerKey("30076", "2021-2022", 2021),
            reason="new",
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_2,
            fetched_at=now - timedelta(minutes=1),
            error=None,
        ),
        {"player_id": "30076", "name_ja": "OLD"},
    )
    land_player_raw(
        db_connection,
        FetchSummary(
            key=p_key_2026,
            reason="new",
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_2,
            fetched_at=now,
            error=None,
        ),
        {},
    )
    player_row = db_connection.execute(
        "SELECT season, season_start_year, payload_sha256 "
        "FROM ingest_tleague.players_raw WHERE player_id = '30076';"
    ).fetchone()
    assert player_row == {
        "season": "2026-2027",
        "season_start_year": 2026,
        "payload_sha256": _SHA_1,
    }
    assert [k.player_id for k, _ in pending_players(db_connection)] == [
        "30055",
        "30078",
    ]

    # 4. Cooldown round-trip via record_runs + Endpoint.entity_key suppresses queues.
    record_runs(
        db_connection,
        [
            RunRecord(
                endpoint=SCHEDULES.endpoint,
                entity_key=SCHEDULES.entity_key(ScheduleKey("2025-2026", 2025)),
                status=STATUS_FAILED,
                started_at=now - timedelta(seconds=10),
                http_status=503,
                error="boom",
            ),
            RunRecord(
                endpoint=PLAYERS.endpoint,
                entity_key=PLAYERS.entity_key(PlayerKey("30055", "2026-2027", 2026)),
                status=STATUS_FAILED,
                started_at=now - timedelta(seconds=10),
                http_status=503,
                error="boom",
            ),
        ],
        schema="ingest_tleague",
    )
    assert [k.season for k, _ in pending_schedules(db_connection)] == ["2026-2027"]
    assert [k.player_id for k, _ in pending_players(db_connection)] == ["30078"]
    assert (
        MATCHES.entity_key(MatchKey("1280", "2026-2027", 2026, "W", "RegularSeason"))
        == "1280"
    )


def test_player_fallback_seasons_and_not_found_sentinel_guards(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(UTC)

    # Seed 2022-2024 matches for player 30004 plus a 2024 walkover 99999.
    for tie_id, season, year, players_list in [
        (
            "701",
            "2022-2023",
            2022,
            [{"player_id": "30004", "name_ja": "高橋 航太郎"}],
        ),
        (
            "801",
            "2023-2024",
            2023,
            [{"player_id": "30004", "name_ja": "高橋 航太郎"}],
        ),
        (
            "901",
            "2024-2025",
            2024,
            [
                {"player_id": "30004", "name_ja": "高橋 航太郎"},
                {"player_id": "99999", "name_ja": "不戦勝"},
            ],
        ),
    ]:
        land_match_raw(
            db_connection,
            FetchSummary(
                key=MatchKey(tie_id, season, year, "M", "RegularSeason"),
                reason="new",
                status_code=200,
                received_count=1,
                payload_sha256=_SHA_1,
                fetched_at=now,
                error=None,
            ),
            MatchLandingData(
                payload={
                    "tie_id": tie_id,
                    "rubbers": [
                        {
                            "rubber_number": 1,
                            "is_played": True,
                            "home_players": players_list,
                            "away_players": [],
                        }
                    ],
                    "bench_players": [],
                },
                raw_html=f"<html>tie-{tie_id}</html>",
            ),
        )

    queue = pending_players(db_connection)
    assert queue == [
        (
            PlayerKey(
                "30004",
                "2024-2025",
                2024,
                fallback_season_years=(2023, 2022),
            ),
            "new",
        ),
        (PlayerKey("99999", "2024-2025", 2024, fallback_season_years=()), "new"),
    ]

    # Landing a not_found sentinel (received_count=0) prevents endless re-queue.
    k_dummy = queue[1][0]
    land_player_raw(
        db_connection,
        FetchSummary(
            key=k_dummy,
            reason="new",
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_1,
            fetched_at=now - timedelta(minutes=2),
            error=None,
        ),
        {
            "player_id": "99999",
            "season": "2024-2025",
            "season_start_year": 2024,
            "not_found": True,
            "attempted_season_years": [2024],
        },
    )
    assert [k.player_id for k, _ in pending_players(db_connection)] == ["30004"]
    dummy_row = db_connection.execute(
        "SELECT received_count, payload FROM ingest_tleague.players_raw "
        "WHERE player_id = '99999';"
    ).fetchone()
    assert dummy_row is not None
    assert dummy_row["received_count"] == 0
    assert dummy_row["payload"]["not_found"] is True

    # A real profile (received_count=1) upgrades an existing not_found row, and a
    # later not_found sentinel (received_count=0) must NOT overwrite a real profile.
    land_player_raw(
        db_connection,
        FetchSummary(
            key=PlayerKey("99999", "2022-2023", 2022),
            reason="new",
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_2,
            fetched_at=now - timedelta(minutes=1),
            error=None,
        ),
        {"player_id": "99999", "name_ja": "実在 選手"},
    )
    land_player_raw(
        db_connection,
        FetchSummary(
            key=PlayerKey("99999", "2025-2026", 2025),
            reason="newer_season",
            status_code=200,
            received_count=0,
            payload_sha256=_SHA_1,
            fetched_at=now,
            error=None,
        ),
        {"player_id": "99999", "not_found": True},
    )
    upgraded_row = db_connection.execute(
        "SELECT season, received_count, payload FROM ingest_tleague.players_raw "
        "WHERE player_id = '99999';"
    ).fetchone()
    assert upgraded_row == {
        "season": "2022-2023",
        "received_count": 1,
        "payload": {"player_id": "99999", "name_ja": "実在 選手"},
    }

    # Landing a fallback profile under 2024-2025 clears 30004 from pending_players.
    land_player_raw(
        db_connection,
        FetchSummary(
            key=queue[0][0],
            reason="new",
            status_code=200,
            received_count=1,
            payload_sha256=_SHA_2,
            fetched_at=now,
            error=None,
        ),
        {
            "player_id": "30004",
            "season": "2024-2025",
            "season_start_year": 2024,
            "profile_source_season": "2023-2024",
            "profile_source_season_start_year": 2023,
            "name_ja": "高橋 航太郎",
        },
    )
    assert pending_players(db_connection) == [
        (
            PlayerKey("99999", "2024-2025", 2024, fallback_season_years=()),
            "newer_season",
        )
    ]
    p_row = db_connection.execute(
        "SELECT season, season_start_year, received_count, payload "
        "FROM ingest_tleague.players_raw WHERE player_id = '30004';"
    ).fetchone()
    assert p_row is not None
    assert p_row["season"] == "2024-2025"
    assert p_row["season_start_year"] == 2024
    assert p_row["received_count"] == 1
    assert p_row["payload"]["profile_source_season"] == "2023-2024"
