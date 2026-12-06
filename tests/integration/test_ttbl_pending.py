"""Integration tests for ``ingest_ttbl`` pending views, cooldowns, and constraints."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg import Connection

pytestmark = pytest.mark.integration

_SHA256 = hashlib.sha256(b"fixture").hexdigest()


def _insert_target(
    conn: Connection[Any],
    season: str,
    gameday_index: int,
    *,
    competition: str = "bundesliga",
    is_current_season: bool = False,
    name: str | None = None,
    gameday_type: str = "Normal",
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl.gameday_targets (
            competition,
            season,
            gameday_index,
            gameday_name,
            gameday_type,
            is_current_season
        )
        VALUES (%s, %s, %s, %s, %s, %s);
        """,
        (
            competition,
            season,
            gameday_index,
            name or f"{gameday_index}. Spieltag",
            gameday_type,
            is_current_season,
        ),
    )


def _insert_gameday_raw(
    conn: Connection[Any],
    season: str,
    gameday_index: int,
    payload: dict[str, Any],
    *,
    competition: str = "bundesliga",
    fetched_at: datetime | None = None,
) -> None:
    matches = payload.get("pageProps", {}).get("matches")
    received_count = len(matches) if isinstance(matches, list) else 0
    conn.execute(
        """
        INSERT INTO ingest_ttbl.gamedays_raw (
            competition, season, gameday_index, payload, build_id,
            http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s);
        """,
        (
            competition,
            season,
            gameday_index,
            json.dumps(payload),
            "build-test-1",
            200,
            received_count,
            _SHA256,
            fetched_at or datetime.now(tz=UTC),
        ),
    )


def _insert_match_raw(
    conn: Connection[Any],
    match_id: str,
    season: str,
    gameday_index: int,
    *,
    competition: str = "bundesliga",
) -> None:
    conn.execute(
        """
        INSERT INTO ingest_ttbl.matches_raw (
            match_id, competition, season, gameday_index, match_state,
            payload, http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (%s, %s, %s, %s, 'Finished', '{}'::jsonb, 200, 1, %s, %s);
        """,
        (match_id, competition, season, gameday_index, _SHA256, datetime.now(tz=UTC)),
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
        INSERT INTO ingest_ttbl.ingest_runs (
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


def test_gamedays_pending_selects_current_and_uncollected_with_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_target(db_connection, "2026-2027", 1, is_current_season=True)
    _insert_target(db_connection, "2026-2027", 2, is_current_season=True)
    _insert_target(db_connection, "2025-2026", 1, is_current_season=False)
    _insert_target(db_connection, "2025-2026", 2, is_current_season=False)
    _insert_target(db_connection, "2025-2026", 3, is_current_season=False)

    # Current-season gameday 1 is already landed, yet remains eligible ('current').
    _insert_gameday_raw(db_connection, "2026-2027", 1, {"pageProps": {"matches": []}})
    # Past-season gameday 1 is already landed, so it leaves the queue.
    _insert_gameday_raw(db_connection, "2025-2026", 1, {"pageProps": {"matches": []}})
    # Past-season gameday 3 failed 10 minutes ago -> suppressed by 1h cooldown.
    _insert_run(
        db_connection,
        "ttbl_gameday",
        "2025-2026:3",
        "failed",
        now - timedelta(minutes=10),
    )

    rows = db_connection.execute(
        """
        SELECT season, gameday_index, reason
        FROM ingest_ttbl.gamedays_pending
        ORDER BY season DESC, gameday_index;
        """
    ).fetchall()
    assert [(r["season"], r["gameday_index"], r["reason"]) for r in rows] == [
        ("2026-2027", 1, "current"),
        ("2026-2027", 2, "current"),
        ("2025-2026", 2, "new"),
    ]

    # A subsequent succeeded run clears the cooldown immediately.
    _insert_run(
        db_connection,
        "ttbl_gameday",
        "2025-2026:3",
        "succeeded",
        now - timedelta(minutes=5),
    )
    rows_after = db_connection.execute(
        """
        SELECT season, gameday_index, reason
        FROM ingest_ttbl.gamedays_pending
        ORDER BY season DESC, gameday_index;
        """
    ).fetchall()
    assert ("2025-2026", 3, "new") in [
        (r["season"], r["gameday_index"], r["reason"]) for r in rows_after
    ]


def test_matches_pending_filters_finished_handles_malformed_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        1,
        {
            "pageProps": {
                "matches": [
                    {"id": "m-finished-new", "matchState": "Finished"},
                    {"id": "m-finished-landed", "matchState": "Finished"},
                    {"id": "m-finished-cooldown", "matchState": "Finished"},
                    {"id": "m-inactive", "matchState": "Inactive"},
                    {"id": "   ", "matchState": "Finished"},
                    {"id": None, "matchState": "Finished"},
                ]
            }
        },
        fetched_at=now - timedelta(hours=2),
    )
    # Rescheduled/duplicate match ID appearing in a newer gameday is deduplicated.
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        2,
        {
            "pageProps": {
                "matches": [
                    {"id": "m-finished-new", "matchState": "Finished"},
                ]
            }
        },
        fetched_at=now - timedelta(hours=1),
    )
    # Empty matches list and malformed {} payloads must not error.
    _insert_gameday_raw(
        db_connection,
        "2026-2027",
        23,
        {"pageProps": {"matches": []}},
        fetched_at=now,
    )
    _insert_gameday_raw(
        db_connection,
        "2026-2027",
        24,
        {},
        fetched_at=now,
    )

    _insert_match_raw(db_connection, "m-finished-landed", "2025-2026", 1)
    # 2 unrecovered failures -> 4h cooldown; 2h ago is still suppressed.
    _insert_run(
        db_connection,
        "ttbl_match",
        "m-finished-cooldown",
        "failed",
        now - timedelta(hours=3),
    )
    _insert_run(
        db_connection,
        "ttbl_match",
        "m-finished-cooldown",
        "failed",
        now - timedelta(hours=2),
    )

    rows = db_connection.execute(
        """
        SELECT match_id, season, gameday_index, match_state, reason
        FROM ingest_ttbl.matches_pending
        ORDER BY match_id;
        """
    ).fetchall()
    assert len(rows) == 1
    assert rows[0] == {
        "match_id": "m-finished-new",
        "season": "2025-2026",
        "gameday_index": 2,
        "match_state": "Finished",
        "reason": "new",
    }


def test_ttbl_tables_enforce_check_constraints(
    db_connection: Connection[Any],
) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_target(db_connection, "2025-2026", 0)

    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_ttbl.matches_raw (
                match_id, season, gameday_index, match_state,
                payload, http_status, received_count, payload_sha256, fetched_at
            )
            VALUES (
                'm-1', '2025-2026', 1, 'Finished',
                '{}'::jsonb, 200, 0, 'bad-sha', now()
            );
            """
        )


def test_players_pending_extracts_games_and_lineup_subs_with_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl.matches_raw (
            match_id, season, gameday_index, match_state,
            payload, http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (
            'm-players-1',
            '2025-2026',
            1,
            'Finished',
            %s::jsonb,
            200,
            1,
            %s,
            %s
        );
        """,
        (
            json.dumps(
                {
                    "id": "m-players-1",
                    "homeSubstitutePlayerOne": {"id": "lp-sub-1"},
                    "games": [
                        {
                            "index": 1,
                            "homePlayer": {"id": "lp-game-1"},
                            "awayPlayer": {"id": "lp-game-2"},
                        },
                        {
                            "index": 5,
                            "homeDouble": {
                                "leaguePlayerOne": {"id": "lp-game-1"},
                                "leaguePlayerTwo": {"id": "lp-dbl-2"},
                            },
                            "awayDouble": {
                                "leaguePlayerOne": {"id": "lp-landed"},
                                "leaguePlayerTwo": {"id": "lp-cooldown"},
                            },
                        },
                    ],
                }
            ),
            _SHA256,
            now,
        ),
    )
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl.players_raw (
            league_player_id, season, payload, build_id,
            http_status, received_count, payload_sha256, fetched_at
        )
        VALUES ('lp-landed', '2025-2026', '{}'::jsonb, 'b1', 200, 1, %s, %s);
        """,
        (_SHA256, now),
    )
    _insert_run(
        db_connection,
        "ttbl_player",
        "lp-cooldown",
        "failed",
        now - timedelta(minutes=10),
    )

    rows = db_connection.execute(
        """
        SELECT league_player_id, season, reason
        FROM ingest_ttbl.players_pending
        ORDER BY league_player_id;
        """
    ).fetchall()
    assert rows == [
        {"league_player_id": "lp-dbl-2", "season": "2025-2026", "reason": "new"},
        {"league_player_id": "lp-game-1", "season": "2025-2026", "reason": "new"},
        {"league_player_id": "lp-game-2", "season": "2025-2026", "reason": "new"},
        {"league_player_id": "lp-sub-1", "season": "2025-2026", "reason": "new"},
    ]


def test_gamedays_pending_isolates_bundesliga_and_pokal_targets_and_cooldowns(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    for gd_idx in range(1, 5):
        _insert_target(db_connection, "2025-2026", gd_idx, competition="bundesliga")
        _insert_target(
            db_connection,
            "2025-2026",
            gd_idx,
            competition="pokal",
            name=f"Pokal Round {gd_idx}",
        )

    # Landing Bundesliga gameday 1 clears only Bundesliga; Pokal 1 stays pending.
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        1,
        {"pageProps": {"matches": []}},
        competition="bundesliga",
    )
    # Landing Pokal gameday 4 clears only Pokal; Bundesliga gameday 4 stays pending.
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        4,
        {"pageProps": {"matches": []}},
        competition="pokal",
    )

    # Cooldown on Bundesliga gameday 2 must NOT suppress Pokal gameday 2.
    _insert_run(
        db_connection,
        "ttbl_gameday",
        "2025-2026:2",
        "failed",
        now - timedelta(minutes=10),
    )
    # Cooldown on Pokal gameday 3 must NOT suppress Bundesliga gameday 3.
    _insert_run(
        db_connection,
        "ttbl_gameday",
        "pokal:2025-2026:3",
        "failed",
        now - timedelta(minutes=10),
    )

    rows = db_connection.execute(
        """
        SELECT competition, season, gameday_index, reason
        FROM ingest_ttbl.gamedays_pending
        ORDER BY competition, gameday_index;
        """
    ).fetchall()
    assert [
        (r["competition"], r["season"], r["gameday_index"], r["reason"]) for r in rows
    ] == [
        ("bundesliga", "2025-2026", 3, "new"),
        ("bundesliga", "2025-2026", 4, "new"),
        ("pokal", "2025-2026", 1, "new"),
        ("pokal", "2025-2026", 2, "new"),
    ]


def test_matches_pending_propagates_competition_and_extracts_tie_gameday_index(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    # Same R16 tie appearing in both Pokal gameday 1 and newer gameday 4 payloads
    # must deduplicate to 1 row keeping tie-level gameday_index = 1 (not 4).
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        1,
        {
            "pageProps": {
                "matches": [
                    {
                        "id": "pokal-r16",
                        "matchState": "Finished",
                        "gameday": {"index": 1, "name": "Achtelfinale"},
                    }
                ]
            }
        },
        competition="pokal",
        fetched_at=now - timedelta(hours=1),
    )
    # Pokal gameday 4 payload lists all rounds; each tie carries its own gameday.index.
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        4,
        {
            "pageProps": {
                "matches": [
                    {
                        "id": "pokal-r16",
                        "matchState": "Finished",
                        "gameday": {"index": 1, "name": "Achtelfinale"},
                    },
                    {
                        "id": "pokal-qf-str",
                        "matchState": "Finished",
                        "gameday": {"index": "2", "name": "Viertelfinale"},
                    },
                    {
                        "id": "pokal-bad-zero",
                        "matchState": "Finished",
                        "gameday": {"index": 0},
                    },
                    {
                        "id": "pokal-bad-text",
                        "matchState": "Finished",
                        "gameday": {"index": "abc"},
                    },
                    {
                        "id": "pokal-bad-overflow",
                        "matchState": "Finished",
                        "gameday": {"index": "999999999999"},
                    },
                    {
                        "id": "pokal-non-object-gd",
                        "matchState": "Finished",
                        "gameday": "not-an-object",
                    },
                ]
            }
        },
        competition="pokal",
        fetched_at=now,
    )
    _insert_gameday_raw(
        db_connection,
        "2025-2026",
        1,
        {
            "pageProps": {
                "matches": [
                    {
                        "id": "bl-gd1",
                        "matchState": "Finished",
                        "gameday": {"index": 1},
                    }
                ]
            }
        },
        competition="bundesliga",
        fetched_at=now,
    )

    rows = db_connection.execute(
        """
        SELECT competition, match_id, season, gameday_index, match_state, reason
        FROM ingest_ttbl.matches_pending
        ORDER BY match_id;
        """
    ).fetchall()
    assert [(r["competition"], r["match_id"], r["gameday_index"]) for r in rows] == [
        ("bundesliga", "bl-gd1", 1),
        ("pokal", "pokal-bad-overflow", 4),
        ("pokal", "pokal-bad-text", 4),
        ("pokal", "pokal-bad-zero", 4),
        ("pokal", "pokal-non-object-gd", 4),
        ("pokal", "pokal-qf-str", 2),
        ("pokal", "pokal-r16", 1),
    ]


def test_ttbl_competition_check_constraints_and_pokal_players_pending(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_target(db_connection, "2025-2026", 1, competition="invalid_comp")

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_gameday_raw(
            db_connection,
            "2025-2026",
            1,
            {"pageProps": {"matches": []}},
            competition="invalid_comp",
        )

    with pytest.raises(psycopg.errors.CheckViolation):
        _insert_match_raw(
            db_connection,
            "m-bad-comp",
            "2025-2026",
            1,
            competition="invalid_comp",
        )

    # Pokal matches_raw players flow through ingest_ttbl.players_pending automatically.
    db_connection.execute(
        """
        INSERT INTO ingest_ttbl.matches_raw (
            match_id, competition, season, gameday_index, match_state,
            payload, http_status, received_count, payload_sha256, fetched_at
        )
        VALUES (
            'pokal-tie-1',
            'pokal',
            '2025-2026',
            1,
            'Finished',
            %s::jsonb,
            200,
            1,
            %s,
            %s
        );
        """,
        (
            json.dumps(
                {
                    "id": "pokal-tie-1",
                    "games": [
                        {
                            "index": 1,
                            "homePlayer": {"id": "lp-pokal-home"},
                            "awayPlayer": {"id": "lp-pokal-away"},
                        }
                    ],
                }
            ),
            _SHA256,
            now,
        ),
    )
    rows = db_connection.execute(
        """
        SELECT league_player_id, season, reason
        FROM ingest_ttbl.players_pending
        ORDER BY league_player_id;
        """
    ).fetchall()
    assert rows == [
        {"league_player_id": "lp-pokal-away", "season": "2025-2026", "reason": "new"},
        {"league_player_id": "lp-pokal-home", "season": "2025-2026", "reason": "new"},
    ]
