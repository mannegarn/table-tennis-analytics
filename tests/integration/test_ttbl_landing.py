"""Integration tests for ``ingest_ttbl`` target/raw landers and queue reads."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.ttbl.land import (
    GamedayKey,
    GamedayTarget,
    MatchKey,
    PlayerKey,
    land_gameday_raw,
    land_gameday_targets,
    land_gamedays_chunk,
    land_matches_chunk,
    land_players_chunk,
)
from tt_stats.ttbl.matches import pending_matches
from tt_stats.ttbl.players import pending_players
from tt_stats.ttbl.schedule import pending_gamedays

pytestmark = pytest.mark.integration

_SHA_A = hashlib.sha256(b"payload-a").hexdigest()
_SHA_B = hashlib.sha256(b"payload-b").hexdigest()


def test_land_gameday_targets_upserts_preserves_first_seen_and_flips_current(
    db_connection: Connection[Any],
) -> None:
    assert land_gameday_targets(db_connection, []) == 0

    first_batch = [
        GamedayTarget("2025-2026", 1, "1. Spieltag", "Normal", True),
        GamedayTarget("2024-2025", 1, "1. Spieltag", "Normal", False),
        GamedayTarget("2025-2026", 1, "Achtelfinale", "Normal", True, "pokal"),
    ]
    assert (
        land_gameday_targets(
            db_connection,
            first_batch,
            current_seasons={"bundesliga": "2025-2026", "pokal": "2025-2026"},
        )
        == 3
    )

    row1 = db_connection.execute(
        """
        SELECT first_seen_at, last_seen_at, is_current_season
        FROM ingest_ttbl.gameday_targets
        WHERE competition = 'bundesliga'
          AND season = '2025-2026'
          AND gameday_index = 1;
        """
    ).fetchone()
    assert row1 is not None
    assert row1["is_current_season"] is True

    # New Bundesliga season becomes current; old Bundesliga flips FALSE while
    # Pokal's current_season flag stays untouched because reconciliation is scoped.
    second_batch = [
        GamedayTarget("2026-2027", 1, "1. Spieltag (2026/2027)", "Normal", True),
        GamedayTarget("2025-2026", 1, "1. Spieltag (Updated)", "Normal", False),
    ]
    assert (
        land_gameday_targets(
            db_connection,
            second_batch,
            current_seasons={"bundesliga": "2026-2027"},
        )
        == 2
    )

    rows = db_connection.execute(
        """
        SELECT
            competition,
            season,
            gameday_name,
            is_current_season,
            first_seen_at,
            last_seen_at
        FROM ingest_ttbl.gameday_targets
        ORDER BY competition, season DESC;
        """
    ).fetchall()
    by_key = {(r["competition"], r["season"]): r for r in rows}
    assert by_key[("bundesliga", "2026-2027")]["is_current_season"] is True
    assert by_key[("bundesliga", "2025-2026")]["is_current_season"] is False
    assert by_key[("bundesliga", "2025-2026")]["gameday_name"] == (
        "1. Spieltag (Updated)"
    )
    assert by_key[("bundesliga", "2025-2026")]["first_seen_at"] == row1["first_seen_at"]
    assert by_key[("bundesliga", "2025-2026")]["last_seen_at"] >= row1["last_seen_at"]
    assert by_key[("pokal", "2025-2026")]["is_current_season"] is True

    # Empty call must never clear existing current_season flags.
    assert (
        land_gameday_targets(
            db_connection, [], current_seasons={"bundesliga": "2026-2027"}
        )
        == 0
    )
    # Partial historical discovery must not clear existing current_season flags either.
    assert (
        land_gameday_targets(
            db_connection,
            [GamedayTarget("2024-2025", 2, "2. Spieltag", "Normal", False)],
            current_seasons={"bundesliga": "2027-2028"},
        )
        == 1
    )
    still_current = db_connection.execute(
        """
        SELECT competition, season
        FROM ingest_ttbl.gameday_targets
        WHERE is_current_season
        ORDER BY competition, season;
        """
    ).fetchall()
    assert [(r["competition"], r["season"]) for r in still_current] == [
        ("bundesliga", "2026-2027"),
        ("pokal", "2025-2026"),
    ]


def test_land_gamedays_chunk_enforces_empty_overwrite_guard_and_pending_order(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl.land")
    now = datetime.now(tz=UTC)

    land_gameday_targets(
        db_connection,
        [
            GamedayTarget("2026-2027", 1, "GD 1", "Normal", True),
            GamedayTarget("2026-2027", 1, "Achtelfinale", "Normal", True, "pokal"),
            GamedayTarget("2025-2026", 2, "GD 2", "Normal", False),
            GamedayTarget("2025-2026", 1, "GD 1", "Normal", False),
        ],
        current_seasons={"bundesliga": "2026-2027", "pokal": "2026-2027"},
    )

    assert pending_gamedays(db_connection) == [
        (GamedayKey("2026-2027", 1, "bundesliga"), "current"),
        (GamedayKey("2026-2027", 1, "pokal"), "current"),
        (GamedayKey("2025-2026", 1, "bundesliga"), "new"),
        (GamedayKey("2025-2026", 2, "bundesliga"), "new"),
    ]
    assert pending_gamedays(db_connection, competition="pokal") == [
        (GamedayKey("2026-2027", 1, "pokal"), "current"),
    ]
    assert pending_gamedays(db_connection, seasons=["2025-2026"], limit=1) == [
        (GamedayKey("2025-2026", 1, "bundesliga"), "new"),
    ]
    with pytest.raises(ValueError, match="Invalid TTBL competition"):
        pending_gamedays(db_connection, competition="cup")

    populated = FetchSummary(
        key=GamedayKey("2026-2027", 1),
        status_code=200,
        received_count=6,
        payload_sha256=_SHA_A,
        fetched_at=now - timedelta(minutes=5),
        error=None,
        reason="current",
    )
    empty_past = FetchSummary(
        key=GamedayKey("2025-2026", 2),
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_B,
        fetched_at=now - timedelta(minutes=5),
        error=None,
        reason="new",
    )
    land_gamedays_chunk(
        db_connection,
        [
            (populated, {"pageProps": {"matches": [{"id": "m-1"}]}}),
            (empty_past, {"pageProps": {"matches": []}}),
        ],
        build_id="build-1",
    )

    # Attempting to overwrite a populated gameday (received_count=6) with 0 is blocked.
    empty_overwrite = FetchSummary(
        key=GamedayKey("2026-2027", 1),
        status_code=200,
        received_count=0,
        payload_sha256=_SHA_B,
        fetched_at=now,
        error=None,
        reason="current",
    )
    land_gameday_raw(
        db_connection,
        empty_overwrite,
        {"pageProps": {"matches": []}},
        build_id="build-2",
    )

    stored = db_connection.execute(
        """
        SELECT build_id, received_count, payload_sha256
        FROM ingest_ttbl.gamedays_raw
        WHERE competition = 'bundesliga'
          AND season = '2026-2027'
          AND gameday_index = 1;
        """
    ).fetchone()
    assert stored == {
        "build_id": "build-1",
        "received_count": 6,
        "payload_sha256": _SHA_A,
    }
    assert any(
        r.getMessage() == "ttbl_gameday_empty_overwrite_blocked" for r in caplog.records
    )

    # Pokal gameday 1 in the same season coexists cleanly alongside Bundesliga.
    pokal_gd = FetchSummary(
        key=GamedayKey("2026-2027", 1, competition="pokal"),
        status_code=200,
        received_count=12,
        payload_sha256=_SHA_B,
        fetched_at=now,
        error=None,
        reason="current",
    )
    land_gameday_raw(
        db_connection,
        pokal_gd,
        {"pageProps": {"matches": [{"id": "m-pokal-1"}]}},
        build_id="build-pokal",
    )
    pokal_stored = db_connection.execute(
        """
        SELECT competition, build_id, received_count
        FROM ingest_ttbl.gamedays_raw
        WHERE competition = 'pokal'
          AND season = '2026-2027'
          AND gameday_index = 1;
        """
    ).fetchone()
    assert pokal_stored == {
        "competition": "pokal",
        "build_id": "build-pokal",
        "received_count": 12,
    }

    # A 0-row gameday CAN be overwritten once matches appear.
    populated_past = FetchSummary(
        key=GamedayKey("2025-2026", 2),
        status_code=200,
        received_count=2,
        payload_sha256=_SHA_A,
        fetched_at=now,
        error=None,
        reason="new",
    )
    land_gameday_raw(
        db_connection,
        populated_past,
        {"pageProps": {"matches": [{"id": "m-2"}, {"id": "m-3"}]}},
        build_id="build-2",
    )
    upgraded = db_connection.execute(
        """
        SELECT build_id, received_count
        FROM ingest_ttbl.gamedays_raw
        WHERE season = '2025-2026' AND gameday_index = 2;
        """
    ).fetchone()
    assert upgraded == {"build_id": "build-2", "received_count": 2}


def test_land_matches_chunk_inserts_and_blocks_empty_overwrite(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl.land")
    now = datetime.now(tz=UTC)
    key = MatchKey("match-uuid-1", "2025-2026", 1, "Finished")

    land_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    received_count=4,
                    payload_sha256=_SHA_A,
                    fetched_at=now - timedelta(minutes=1),
                    error=None,
                ),
                {"id": "match-uuid-1", "games": [1, 2, 3, 4]},
            )
        ],
    )
    land_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    received_count=0,
                    payload_sha256=_SHA_B,
                    fetched_at=now,
                    error=None,
                ),
                {"id": "match-uuid-1", "games": []},
            )
        ],
    )

    row = db_connection.execute(
        """
        SELECT received_count, payload_sha256
        FROM ingest_ttbl.matches_raw
        WHERE match_id = 'match-uuid-1';
        """
    ).fetchone()
    assert row == {"received_count": 4, "payload_sha256": _SHA_A}
    assert any(
        r.getMessage() == "ttbl_match_empty_overwrite_blocked" for r in caplog.records
    )


def test_pending_matches_orders_filters_by_season_and_clears_after_landing(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    for season, gd_idx, competition, match_ids in [
        ("2025-2026", 1, "bundesliga", ["m-25-b", "m-25-a"]),
        ("2026-2027", 2, "bundesliga", ["m-26-2"]),
        ("2026-2027", 1, "bundesliga", ["m-26-1"]),
        ("2026-2027", 4, "pokal", ["m-26-pokal-r16"]),
    ]:
        land_gameday_raw(
            db_connection,
            FetchSummary(
                key=GamedayKey(season, gd_idx, competition=competition),
                status_code=200,
                received_count=len(match_ids),
                payload_sha256=_SHA_A,
                fetched_at=now,
                error=None,
            ),
            {
                "pageProps": {
                    "matches": [
                        {
                            "id": mid,
                            "matchState": "Finished",
                            "gameday": {
                                "index": 1 if competition == "pokal" else gd_idx
                            },
                        }
                        for mid in match_ids
                    ]
                }
            },
            build_id="b-1",
        )

    assert [
        (k.match_id, k.competition, k.gameday_index)
        for k, _ in pending_matches(db_connection)
    ] == [
        ("m-26-1", "bundesliga", 1),
        ("m-26-2", "bundesliga", 2),
        ("m-26-pokal-r16", "pokal", 1),
        ("m-25-a", "bundesliga", 1),
        ("m-25-b", "bundesliga", 1),
    ]
    assert [
        k.match_id for k, _ in pending_matches(db_connection, competition="pokal")
    ] == ["m-26-pokal-r16"]
    assert [
        k.match_id
        for k, _ in pending_matches(db_connection, seasons=["2025-2026"], limit=1)
    ] == ["m-25-a"]
    with pytest.raises(ValueError, match="Invalid TTBL competition"):
        pending_matches(db_connection, competition="cup")

    land_matches_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=MatchKey("m-26-1", "2026-2027", 1, "Finished"),
                    status_code=200,
                    received_count=5,
                    payload_sha256=_SHA_A,
                    fetched_at=now,
                    error=None,
                ),
                {"id": "m-26-1", "games": []},
            ),
            (
                FetchSummary(
                    key=MatchKey(
                        "m-26-pokal-r16",
                        "2026-2027",
                        1,
                        "Finished",
                        competition="pokal",
                    ),
                    status_code=200,
                    received_count=5,
                    payload_sha256=_SHA_A,
                    fetched_at=now,
                    error=None,
                ),
                {"id": "m-26-pokal-r16", "games": []},
            ),
        ],
    )
    pokal_row = db_connection.execute(
        """
        SELECT competition, gameday_index
        FROM ingest_ttbl.matches_raw
        WHERE match_id = 'm-26-pokal-r16';
        """
    ).fetchone()
    assert pokal_row == {"competition": "pokal", "gameday_index": 1}
    assert [k.match_id for k, _ in pending_matches(db_connection)] == [
        "m-26-2",
        "m-25-a",
        "m-25-b",
    ]


def test_land_players_chunk_guard_and_pending_players_clearing(
    db_connection: Connection[Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tt_stats.ttbl.land")
    now = datetime.now(tz=UTC)

    for mid, season, pids in [
        ("m-26", "2026-2027", ("lp-26-b", "lp-26-a")),
        ("m-25", "2025-2026", ("lp-25-a", "lp-25-b")),
    ]:
        land_matches_chunk(
            db_connection,
            [
                (
                    FetchSummary(
                        key=MatchKey(mid, season, 1, "Finished"),
                        status_code=200,
                        received_count=1,
                        payload_sha256=_SHA_A,
                        fetched_at=now,
                        error=None,
                    ),
                    {
                        "id": mid,
                        "games": [
                            {
                                "index": 1,
                                "homePlayer": {"id": pids[0]},
                                "awayPlayer": {"id": pids[1]},
                            }
                        ],
                    },
                )
            ],
        )

    assert [k.league_player_id for k, _ in pending_players(db_connection)] == [
        "lp-26-a",
        "lp-26-b",
        "lp-25-a",
        "lp-25-b",
    ]
    assert [
        k.league_player_id
        for k, _ in pending_players(db_connection, seasons=["2025-2026"], limit=1)
    ] == ["lp-25-a"]

    key = PlayerKey("lp-26-a", "2026-2027")
    land_players_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    received_count=1,
                    payload_sha256=_SHA_A,
                    fetched_at=now - timedelta(minutes=1),
                    error=None,
                ),
                {"pageProps": {"player": {"id": "lp-26-a"}}},
            )
        ],
        build_id="b-1",
    )
    land_players_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    received_count=0,
                    payload_sha256=_SHA_B,
                    fetched_at=now,
                    error=None,
                ),
                {"pageProps": {}},
            )
        ],
        build_id="b-2",
    )

    stored = db_connection.execute(
        """
        SELECT build_id, received_count, payload_sha256
        FROM ingest_ttbl.players_raw
        WHERE league_player_id = 'lp-26-a';
        """
    ).fetchone()
    assert stored == {
        "build_id": "b-1",
        "received_count": 1,
        "payload_sha256": _SHA_A,
    }
    assert any(
        r.getMessage() == "ttbl_player_empty_overwrite_blocked" for r in caplog.records
    )
    assert [k.league_player_id for k, _ in pending_players(db_connection)] == [
        "lp-26-b",
        "lp-25-a",
        "lp-25-b",
    ]
