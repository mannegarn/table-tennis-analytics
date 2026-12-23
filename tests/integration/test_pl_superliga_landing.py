"""Integration tests for ``ingest_pl_superliga`` landers and full collector loops."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import httpx
import pytest
from psycopg import Connection, sql

from tests.unit.test_pl_superliga_parse import (
    _MATCH_RICH_HTML,
    _TEAM_843_HTML,
    _league_html_with_sidebar,
    _player_html,
)
from tt_stats.core.clients.pl_superliga_api import PlSuperligaClient
from tt_stats.core.collector import FetchSummary, collect
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import record_runs
from tt_stats.pl_superliga import discover, matches, players, schedule, teams
from tt_stats.pl_superliga.land import (
    LeagueTarget,
    MatchKey,
    PlayerKey,
    ScheduleKey,
    TeamKey,
    land_league_targets,
    land_match_raw,
    land_matches_chunk,
    land_player_raw,
    land_players_chunk,
    land_schedule_raw,
    land_schedules_chunk,
    land_team_raw,
    land_teams_chunk,
)
from tt_stats.pl_superliga.parse import canonical_json_bytes

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _settings() -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "postgres_password": "test",
        "retry_wait_min_seconds": 0.001,
        "retry_wait_max_seconds": 0.001,
        "request_jitter_seconds": 0.0,
        "max_retry_attempts": 2,
    }
    return Settings(**values)


def _summary[KeyT](
    key: KeyT,
    *,
    received_count: int,
    sha256: str = _SHA_A,
    status_code: int = 200,
    fetched_at: datetime | None = None,
) -> FetchSummary[KeyT]:
    return FetchSummary(
        key=key,
        status_code=status_code,
        received_count=received_count,
        payload_sha256=sha256,
        fetched_at=fetched_at or datetime.now(tz=UTC),
        error=None,
        reason="new",
    )


def test_land_league_targets_preserves_season_id_and_reconciles_current_season(
    db_connection: Connection[Any],
) -> None:
    assert land_league_targets(db_connection, []) == 0

    # Initial landing with 2025-2026 as current and known season_id=17.
    t_25 = LeagueTarget(
        league_id=73,
        season_id=17,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
        league_name="Lotto Superliga mężczyzn",
        is_current_season=True,
    )
    assert land_league_targets(db_connection, [t_25], current_season="2025-2026") == 1

    # Re-landing same league with season_id=None must keep season_id=17 via COALESCE.
    t_25_no_sid = LeagueTarget(
        league_id=73,
        season_id=None,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
        league_name="LOTTO Superliga mężczyzn",
        is_current_season=True,
    )
    land_league_targets(db_connection, [t_25_no_sid], current_season="2025-2026")
    row_73 = db_connection.execute(
        """
        SELECT season_id, league_name, is_current_season
        FROM ingest_pl_superliga.league_targets
        WHERE league_id = 73;
        """
    ).fetchone()
    assert row_73 == {
        "season_id": 17,
        "league_name": "LOTTO Superliga mężczyzn",
        "is_current_season": True,
    }

    # Refreshing an older season alone with a DIFFERENT current_season absent from
    # the batch must NOT clear league 73's is_current_season flag.
    t_24 = LeagueTarget(
        league_id=67,
        season_id=16,
        season="2024-2025",
        season_start_year=2024,
        division="men_superliga",
        league_name="Lotto Superliga mężczyzn",
        is_current_season=False,
    )
    land_league_targets(db_connection, [t_24], current_season="2026-2027")
    assert db_connection.execute(
        "SELECT is_current_season FROM ingest_pl_superliga.league_targets "
        "WHERE league_id = 73;"
    ).fetchone() == {"is_current_season": True}

    # Rolling over to 2026-2027 clears 2025-2026's is_current_season flag.
    t_26 = LeagueTarget(
        league_id=79,
        season_id=None,
        season="2026-2027",
        season_start_year=2026,
        division="men_superliga",
        league_name="Lotto Superliga mężczyzn",
        is_current_season=True,
    )
    land_league_targets(db_connection, [t_26], current_season="2026-2027")
    flags = db_connection.execute(
        """
        SELECT league_id, is_current_season
        FROM ingest_pl_superliga.league_targets
        ORDER BY league_id;
        """
    ).fetchall()
    assert flags == [
        {"league_id": 67, "is_current_season": False},
        {"league_id": 73, "is_current_season": False},
        {"league_id": 79, "is_current_season": True},
    ]

    # Known seasons check passes for discovered seasons, rejects unknown ones.
    assert discover.check_known_seasons(db_connection, ["2026-2027"]) == ["2026-2027"]
    with pytest.raises(ValueError, match="Unknown pl_superliga season"):
        discover.check_known_seasons(db_connection, ["2021-2022"])

    # Invalid discovery target batches rejected upfront before touching Postgres.
    with pytest.raises(ValueError, match="duplicate league_id"):
        land_league_targets(db_connection, [t_26, t_26])
    with pytest.raises(ValueError, match="invalid current_season"):
        land_league_targets(db_connection, [t_24], current_season="2025-2027")
    with pytest.raises(ValueError, match="multiple seasons marked is_current_season"):
        land_league_targets(db_connection, [t_25, t_26])
    with pytest.raises(ValueError, match="disagrees with current_season"):
        land_league_targets(db_connection, [t_25], current_season="2026-2027")


def test_empty_overwrite_guards_and_received_count_assertions(
    db_connection: Connection[Any],
) -> None:
    t0 = datetime.now(tz=UTC) - timedelta(hours=1)
    t1 = datetime.now(tz=UTC)

    # 1. Schedules overwrite guard + received_count mismatch assertion.
    s_key = ScheduleKey(
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    real_sched = {"league_id": 73, "matches": [{"match_id": 7331}]}
    assert (
        land_schedule_raw(
            db_connection,
            _summary(s_key, received_count=1, sha256=_SHA_A, fetched_at=t0),
            real_sched,
        )
        == []
    )
    # Empty download (received_count=0) must be blocked from overwriting real data.
    assert land_schedule_raw(
        db_connection,
        _summary(s_key, received_count=0, sha256=_SHA_B, fetched_at=t1),
        {"league_id": 73, "matches": []},
    ) == [s_key]
    assert db_connection.execute(
        "SELECT received_count, payload_sha256 FROM ingest_pl_superliga.schedules_raw "
        "WHERE league_id = 73;"
    ).fetchone() == {"received_count": 1, "payload_sha256": _SHA_A}

    # Mismatched received_count must raise ValueError before touching Postgres.
    with pytest.raises(ValueError, match="does not match matches length"):
        land_schedules_chunk(
            db_connection,
            [(_summary(s_key, received_count=1), {"league_id": 73, "matches": []})],
        )

    # 2. Matches overwrite guard + monotonic schedule_is_verified_badge OR.
    m_key_badge = MatchKey(
        match_id=7887,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
        schedule_is_verified_badge=True,
    )
    real_match = {
        "match_id": 7887,
        "is_verified": None,
        "rubbers": [{"rubber_number": 1}],
    }
    assert (
        land_match_raw(
            db_connection,
            _summary(m_key_badge, received_count=1, sha256=_SHA_A, fetched_at=t0),
            real_match,
        )
        == []
    )
    # Empty overwrite blocked.
    assert land_match_raw(
        db_connection,
        _summary(m_key_badge, received_count=0, sha256=_SHA_B, fetched_at=t1),
        {"match_id": 7887, "is_verified": None, "rubbers": []},
    ) == [m_key_badge]
    # Re-landing with schedule_is_verified_badge=False must NOT downgrade True -> False!
    m_key_no_badge = MatchKey(
        match_id=7887,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
        schedule_is_verified_badge=False,
    )
    updated_match = {
        "match_id": 7887,
        "is_verified": True,
        "rubbers": [{"rubber_number": 1}, {"rubber_number": 2}],
    }
    assert (
        land_match_raw(
            db_connection,
            _summary(m_key_no_badge, received_count=2, sha256=_SHA_B, fetched_at=t1),
            updated_match,
        )
        == []
    )
    assert db_connection.execute(
        """
        SELECT received_count, is_verified, schedule_is_verified_badge
        FROM ingest_pl_superliga.matches_raw
        WHERE match_id = 7887;
        """
    ).fetchone() == {
        "received_count": 2,
        "is_verified": True,
        "schedule_is_verified_badge": True,
    }
    with pytest.raises(ValueError, match="does not match rubbers length"):
        land_matches_chunk(
            db_connection,
            [(_summary(m_key_badge, received_count=1), {"rubbers": []})],
        )

    # 3. Teams overwrite guard + received_count assertion.
    t_key = TeamKey(
        team_id=843,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    assert (
        land_team_raw(
            db_connection,
            _summary(t_key, received_count=1, sha256=_SHA_A, fetched_at=t0),
            {"team_id": 843, "roster": [{"player_id": 7099}]},
        )
        == []
    )
    assert land_team_raw(
        db_connection,
        _summary(t_key, received_count=0, sha256=_SHA_B, fetched_at=t1),
        {"team_id": 843, "roster": []},
    ) == [t_key]
    with pytest.raises(ValueError, match="does not match roster length"):
        land_teams_chunk(
            db_connection,
            [(_summary(t_key, received_count=1), {"roster": []})],
        )

    # 4. Players overwrite guard + received_count assertion.
    p_key = PlayerKey(
        player_id=7099,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    assert (
        land_player_raw(
            db_connection,
            _summary(p_key, received_count=1, sha256=_SHA_A, fetched_at=t0),
            {"player_id": 7099, "full_name": "Gionis Panagiotis"},
        )
        == []
    )
    assert land_player_raw(
        db_connection,
        _summary(p_key, received_count=0, sha256=_SHA_B, fetched_at=t1),
        {"player_id": 7099, "full_name": ""},
    ) == [p_key]
    with pytest.raises(ValueError, match="does not match profile presence"):
        land_player_raw(
            db_connection,
            _summary(p_key, received_count=1),
            {"player_id": 7099, "full_name": ""},
        )

    # Empty chunk no-ops, trailing-newline SHA rejection, and duplicate IDs in chunks.
    assert land_schedules_chunk(db_connection, []) == []
    assert land_matches_chunk(db_connection, []) == []
    assert land_teams_chunk(db_connection, []) == []
    assert land_players_chunk(db_connection, []) == []

    with pytest.raises(ValueError, match="invalid payload_sha256"):
        land_schedule_raw(
            db_connection,
            _summary(s_key, received_count=1, sha256=_SHA_A + "\n"),
            real_sched,
        )
    with pytest.raises(ValueError, match="duplicate league_id"):
        land_schedules_chunk(
            db_connection,
            [
                (_summary(s_key, received_count=1), real_sched),
                (_summary(s_key, received_count=1), real_sched),
            ],
        )
    with pytest.raises(ValueError, match="duplicate match_id"):
        land_matches_chunk(
            db_connection,
            [
                (_summary(m_key_badge, received_count=1), real_match),
                (_summary(m_key_badge, received_count=1), real_match),
            ],
        )
    with pytest.raises(ValueError, match="duplicate team_id"):
        land_teams_chunk(
            db_connection,
            [
                (_summary(t_key, received_count=0), {"roster": []}),
                (_summary(t_key, received_count=0), {"roster": []}),
            ],
        )
    with pytest.raises(ValueError, match="duplicate player_id"):
        land_players_chunk(
            db_connection,
            [
                (_summary(p_key, received_count=0), {"full_name": ""}),
                (_summary(p_key, received_count=0), {"full_name": ""}),
            ],
        )

    # Multi-row chunk partial blocking (exercises _collect_blocked + cursor.nextset):
    # Row 1 (existing non-empty) is blocked while Row 2 (brand new) lands cleanly.
    s_key_2 = ScheduleKey(
        league_id=74,
        season="2025-2026",
        season_start_year=2025,
        division="women_ekstraklasa",
    )
    assert land_schedules_chunk(
        db_connection,
        [
            (
                _summary(s_key, received_count=0, sha256=_SHA_B, fetched_at=t1),
                {"matches": []},
            ),
            (
                _summary(s_key_2, received_count=1, sha256=_SHA_B, fetched_at=t1),
                {"matches": [{"match_id": 7401}]},
            ),
        ],
    ) == [s_key]
    assert db_connection.execute(
        "SELECT received_count FROM ingest_pl_superliga.schedules_raw "
        "WHERE league_id = 74;"
    ).fetchone() == {"received_count": 1}

    # Walkover match (received_count=0 initially) CAN update is_verified=None -> True
    # and later upgrade to non-empty rubbers.
    wo_key = MatchKey(
        match_id=7999,
        league_id=73,
        season="2025-2026",
        season_start_year=2025,
        division="men_superliga",
    )
    assert (
        land_match_raw(
            db_connection,
            _summary(wo_key, received_count=0, sha256=_SHA_A, fetched_at=t0),
            {"match_id": 7999, "is_verified": None, "rubbers": []},
        )
        == []
    )
    assert (
        land_match_raw(
            db_connection,
            _summary(wo_key, received_count=0, sha256=_SHA_B, fetched_at=t1),
            {"match_id": 7999, "is_verified": True, "rubbers": []},
        )
        == []
    )
    assert db_connection.execute(
        "SELECT is_verified, received_count FROM ingest_pl_superliga.matches_raw "
        "WHERE match_id = 7999;"
    ).fetchone() == {"is_verified": True, "received_count": 0}


async def test_end_to_end_pipeline_schedule_to_match_team_and_player_landing(
    db_connection: Connection[Any],
) -> None:
    """Full raw pipeline: target -> schedule -> match + team -> player -> settled."""
    land_league_targets(
        db_connection,
        [
            LeagueTarget(
                league_id=73,
                season_id=17,
                season="2025-2026",
                season_start_year=2025,
                division="men_superliga",
                league_name="Lotto Superliga mężczyzn",
                is_current_season=False,
            )
        ],
    )

    player_7099_html = _player_html(
        player_id=7099,
        h1_name_html='<span class="uppercase">Gionis</span> <span>Panagiotis</span>',
        team_id=843,
        team_name="Orlen Bogoria Grodzisk Mazowiecki",
        birthdate_text="ur. 1980 (46 l.)",
        nationality="Grecja",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        item_id = request.url.params.get("id")
        if path == "/rozgrywki-ligowe/liga/" and item_id == "73":
            return httpx.Response(200, text=_league_html_with_sidebar("<p>Sidebar</p>"))
        if path == "/rozgrywki-ligowe/mecz/" and item_id == "7887":
            return httpx.Response(200, text=_MATCH_RICH_HTML)
        if path == "/rozgrywki-ligowe/druzyna/" and item_id == "843":
            return httpx.Response(200, text=_TEAM_843_HTML)
        if path == "/rozgrywki-ligowe/zawodnik/" and item_id == "7099":
            return httpx.Response(200, text=player_7099_html)
        return httpx.Response(404, text="not found")

    async with PlSuperligaClient(
        settings=_settings(),
        transport=httpx.MockTransport(handler),
    ) as client:
        # 1. Collect schedule 73 from schedules_pending.
        sched_queue = schedule.pending_schedules(db_connection, seasons=["2025-2026"])
        assert [k.league_id for k, _ in sched_queue] == [73]
        await collect(
            schedule.SCHEDULES,
            [k for k, _ in sched_queue],
            client=client,
            land_chunk=partial(land_schedules_chunk, db_connection),
            record=partial(record_runs, db_connection, schema="ingest_pl_superliga"),
        )

        # 2. matches_pending now exposes completed ties (7887, 7331); collect 7887.
        match_queue = matches.pending_matches(db_connection, seasons=["2025-2026"])
        match_by_id = {k.match_id: (k, r) for k, r in match_queue}
        assert 7887 in match_by_id
        assert match_by_id[7887][0].schedule_is_verified_badge is True
        await collect(
            matches.MATCHES,
            [match_by_id[7887][0]],
            client=client,
            land_chunk=partial(land_matches_chunk, db_connection),
            record=partial(record_runs, db_connection, schema="ingest_pl_superliga"),
        )
        # Verified match 7887 settles out of matches_pending immediately.
        assert 7887 not in {
            k.match_id for k, _ in matches.pending_matches(db_connection)
        }

        # 3. teams_pending exposes 843; collect 843.
        team_queue = teams.pending_teams(db_connection, seasons=["2025-2026"])
        team_by_id = {k.team_id: k for k, _ in team_queue}
        assert 843 in team_by_id
        await collect(
            teams.TEAMS,
            [team_by_id[843]],
            client=client,
            land_chunk=partial(land_teams_chunk, db_connection),
            record=partial(record_runs, db_connection, schema="ingest_pl_superliga"),
        )

        # 4. players_pending exposes 7099 from both matches_raw & teams_raw; collect it.
        player_queue = players.pending_players(db_connection, seasons=["2025-2026"])
        player_by_id = {k.player_id: k for k, _ in player_queue}
        assert 7099 in player_by_id
        await collect(
            players.PLAYERS,
            [player_by_id[7099]],
            client=client,
            land_chunk=partial(land_players_chunk, db_connection),
            record=partial(record_runs, db_connection, schema="ingest_pl_superliga"),
        )

    # Verify canonical JSONB SHA-256 parity across ALL 4 raw tables and ingest_runs.
    for table_name, id_col, entity_id, endpoint_name, expected_count in (
        ("schedules_raw", "league_id", 73, "pl_superliga_schedule", 4),
        ("matches_raw", "match_id", 7887, "pl_superliga_match", 5),
        ("teams_raw", "team_id", 843, "pl_superliga_team", 2),
        ("players_raw", "player_id", 7099, "pl_superliga_player", 1),
    ):
        raw_query = sql.SQL(
            "SELECT payload, payload_sha256, received_count "
            "FROM ingest_pl_superliga.{table} WHERE {col} = %s;"
        ).format(table=sql.Identifier(table_name), col=sql.Identifier(id_col))
        raw_row = db_connection.execute(raw_query, (entity_id,)).fetchone()
        run_row = db_connection.execute(
            """
            SELECT status, http_status, payload_sha256, received_count
            FROM ingest_pl_superliga.ingest_runs
            WHERE endpoint = %s AND entity_key = %s;
            """,
            (endpoint_name, str(entity_id)),
        ).fetchone()
        assert raw_row is not None
        expected_sha = hashlib.sha256(
            canonical_json_bytes(raw_row["payload"])
        ).hexdigest()
        assert raw_row["payload_sha256"] == expected_sha
        assert raw_row["received_count"] == expected_count
        assert run_row == {
            "status": "succeeded",
            "http_status": 200,
            "payload_sha256": expected_sha,
            "received_count": expected_count,
        }
    assert 7099 not in {k.player_id for k, _ in players.pending_players(db_connection)}


def test_pending_queue_priority_ordering_and_limit(
    db_connection: Connection[Any],
) -> None:
    now = datetime.now(tz=UTC)
    past_year = now.year - 2
    land_league_targets(
        db_connection,
        [
            LeagueTarget(
                league_id=49,
                season_id=13,
                season=f"{past_year}-{past_year + 1}",
                season_start_year=past_year,
                division="men_superliga",
                league_name="Lotto Superliga mężczyzn",
                is_current_season=False,
            ),
            LeagueTarget(
                league_id=79,
                season_id=None,
                season=f"{now.year}-{now.year + 1}",
                season_start_year=now.year,
                division="men_superliga",
                league_name="Lotto Superliga mężczyzn",
                is_current_season=True,
            ),
        ],
        current_season=f"{now.year}-{now.year + 1}",
    )
    land_schedule_raw(
        db_connection,
        _summary(
            ScheduleKey(
                league_id=79,
                season=f"{now.year}-{now.year + 1}",
                season_start_year=now.year,
                division="men_superliga",
            ),
            received_count=1,
            fetched_at=now - timedelta(hours=1),
        ),
        {
            "matches": [
                {"match_id": 9001, "is_completed": True, "is_verified_badge": True}
            ]
        },
    )

    # 'current' (79) must precede 'new' (49), and limit=1 slices cleanly.
    ordered = schedule.pending_schedules(db_connection)
    assert [(k.league_id, r) for k, r in ordered] == [(79, "current"), (49, "new")]
    assert len(schedule.pending_schedules(db_connection, limit=1)) == 1
    with pytest.raises(ValueError, match="Unknown pl_superliga season"):
        schedule.pending_schedules(db_connection, seasons=["2015-2016"])
