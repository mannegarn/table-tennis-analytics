"""Integration tests for ``ingest_spain`` tables, views, landers, and cooldowns."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_SPAIN_JORNADA,
    ENDPOINT_SPAIN_LISTAPAR,
    ENDPOINT_SPAIN_PLAYER_HISTORY,
    ENDPOINT_SPAIN_TEAM,
)
from tt_stats.spain.discover import load_discovery_state
from tt_stats.spain.jornadas import pending_jornadas
from tt_stats.spain.land import (
    SpainDivisionTarget,
    SpainJornadaKey,
    SpainListaparKey,
    SpainListaparWeekTarget,
    SpainPlayerHistoryKey,
    SpainRankingsKey,
    SpainStandingsRecord,
    SpainTeamKey,
    SpainTeamTarget,
    land_discovery_targets,
    land_jornadas_chunk,
    land_listapar_chunk,
    land_player_histories_chunk,
    land_rankings_chunk,
    land_teams_chunk,
)
from tt_stats.spain.listapar import pending_listapar_weeks
from tt_stats.spain.player_histories import pending_player_histories
from tt_stats.spain.rankings import pending_rankings
from tt_stats.spain.teams import pending_teams

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _summary[KeyT](
    key: KeyT,
    *,
    received_count: int = 1,
    sha: str = _SHA_A,
    fetched_at: datetime | None = None,
) -> FetchSummary[KeyT]:
    return FetchSummary(
        key=key,
        reason="new",
        status_code=200,
        received_count=received_count,
        payload_sha256=sha,
        fetched_at=fetched_at or datetime.now(tz=UTC),
        error=None,
    )


def _scored_rubber(num: int = 1) -> dict[str, Any]:
    return {
        "rubber_number": num,
        "discipline": "singles",
        "home_sets_won": 3,
        "away_sets_won": 1,
        "games": [[11, 7], [9, 11], [11, 5], [11, 8]],
    }


def test_discovery_preserves_current_season_flag_and_validates_guards(
    db_connection: Connection[Any],
) -> None:
    """Filtered discovery preserves ``is_current_season`` and validates consistency."""
    assert load_discovery_state(db_connection, today=date(2027, 1, 2)) == (
        None,
        frozenset(),
    )
    now = datetime.now(tz=UTC)
    div_current = SpainDivisionTarget(
        season="2026-2027",
        season_start_year=2026,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTI=",
        division_name="SUPERDIVISIÓN MASCULINA",
        collection_mode="jornada",
        jornada_numbers=(1, 2),
        is_current_season=True,
    )
    div_hist = SpainDivisionTarget(
        season="2021-2022",
        season_start_year=2021,
        liga_id=11,
        liga_code="MTE=",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="Nw==",
        division_name="PLAY-OFF TÍTULO",
        collection_mode="jornada",
        jornada_numbers=(11, 12),
        is_current_season=False,
    )

    # Reject batch marking two different seasons as is_current_season=True.
    div_bad_cur = SpainDivisionTarget(
        season="2025-2026",
        season_start_year=2025,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTE=",
        division_name="SUM",
        collection_mode="jornada",
        jornada_numbers=(1,),
        is_current_season=True,
    )
    with pytest.raises(ValueError, match="multiple seasons"):
        land_discovery_targets(db_connection, [div_current, div_bad_cur])

    # Reject clear_other_current_seasons=True when current_season is absent.
    with pytest.raises(ValueError, match="present in divisions"):
        land_discovery_targets(
            db_connection,
            [div_hist],
            current_season="2026-2027",
            clear_other_current_seasons=True,
        )

    land_discovery_targets(
        db_connection,
        [div_current],
        [
            SpainStandingsRecord(
                season="2026-2027",
                liga_id=1,
                grupo=0,
                subgrupo="S",
                sexo="M",
                payload={"teams": [{"team_id": 24, "played_ties": 1}]},
                payload_sha256=_SHA_A,
                received_count=1,
                fetched_at=now,
            )
        ],
        [
            SpainTeamTarget(
                season="2026-2027",
                team_id=24,
                season_start_year=2026,
                tempo_b64="MTI=",
                team_name="PRIEGO",
                is_current_season=True,
            )
        ],
        current_season="2026-2027",
        clear_other_current_seasons=True,
    )

    # Filtered discovery for 2021-2022 preserves 2026-2027 is_current_season=TRUE.
    land_discovery_targets(
        db_connection,
        [div_hist],
        current_season="2026-2027",
        clear_other_current_seasons=False,
    )
    rows = db_connection.execute(
        """
        SELECT season, is_current_season
        FROM ingest_spain.division_targets
        ORDER BY season ASC;
        """
    ).fetchall()
    assert [(r["season"], r["is_current_season"]) for r in rows] == [
        ("2021-2022", False),
        ("2026-2027", True),
    ]

    # Empty DB state check (before landing): verified on a clean season check below.
    # load_discovery_state only marks completed seasons as skippable when:
    # - standings_raw exists for every active division,
    # - today & fetched_at are strictly past the July 15 post-season grace boundary,
    # - player_reconstruct seasons have active listapar_week_targets, and
    # - is_current_season is FALSE across all active divisions.
    known_cur, completed = load_discovery_state(db_connection, today=date(2027, 1, 2))
    assert known_cur == "2026-2027"
    assert completed == frozenset()

    # Land standings for 2021-2022 (past 2022-07-15) -> settled and skippable.
    land_discovery_targets(
        db_connection,
        [div_hist],
        [
            SpainStandingsRecord(
                season="2021-2022",
                liga_id=11,
                grupo=0,
                subgrupo="S",
                sexo="M",
                payload={"teams": [{"team_id": 24, "played_ties": 10}]},
                payload_sha256=_SHA_B,
                received_count=1,
                fetched_at=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
            )
        ],
        current_season="2026-2027",
        clear_other_current_seasons=False,
    )
    known_cur_2, completed_2 = load_discovery_state(
        db_connection, today=date(2027, 1, 2)
    )
    assert known_cur_2 == "2026-2027"
    assert completed_2 == frozenset({"2021-2022"})

    # A completed player_reconstruct season without active listapar_week_targets
    # is NOT skippable until its weeks are landed.
    div_recon = SpainDivisionTarget(
        season="2025-2026",
        season_start_year=2025,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTE=",
        division_name="SUPERDIVISIÓN MASCULINA",
        collection_mode="player_reconstruct",
        jornada_numbers=(1, 2),
        is_current_season=False,
    )
    land_discovery_targets(
        db_connection,
        [div_recon],
        [
            SpainStandingsRecord(
                season="2025-2026",
                liga_id=1,
                grupo=0,
                subgrupo="S",
                sexo="M",
                payload={"teams": [{"team_id": 24, "played_ties": 22}]},
                payload_sha256=_SHA_B,
                received_count=1,
                fetched_at=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
            )
        ],
        current_season="2026-2027",
        clear_other_current_seasons=False,
    )
    _, completed_no_weeks = load_discovery_state(db_connection, today=date(2027, 1, 2))
    assert "2025-2026" not in completed_no_weeks

    land_discovery_targets(
        db_connection,
        [div_recon],
        listapar_weeks=[
            SpainListaparWeekTarget(
                season="2025-2026",
                lunes_semana=date(2025, 9, 22),
                season_start_year=2025,
                is_current_season=False,
            )
        ],
        current_season="2026-2027",
        clear_other_current_seasons=False,
    )
    _, completed_with_weeks = load_discovery_state(
        db_connection, today=date(2027, 1, 2)
    )
    assert completed_with_weeks == frozenset({"2021-2022", "2025-2026"})

    # Rollover to 2027-2028 on July 1, 2027 clears 2026-2027's is_current_season,
    # but 2026-2027 stays unskipped until after July 15, 2027 AND fetched after.
    div_next = SpainDivisionTarget(
        season="2027-2028",
        season_start_year=2027,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTM=",
        division_name="SUPERDIVISIÓN MASCULINA",
        collection_mode="jornada",
        jornada_numbers=(1,),
        is_current_season=True,
    )
    land_discovery_targets(
        db_connection,
        [div_next],
        [
            SpainStandingsRecord(
                season="2027-2028",
                liga_id=1,
                grupo=0,
                subgrupo="S",
                sexo="M",
                payload={"teams": [{"team_id": 24, "played_ties": 0}]},
                payload_sha256=_SHA_A,
                received_count=1,
                fetched_at=datetime(2027, 7, 1, 12, 0, tzinfo=UTC),
            )
        ],
        current_season="2027-2028",
        clear_other_current_seasons=True,
    )
    known_cur_july1, completed_july1 = load_discovery_state(
        db_connection, today=date(2027, 7, 1)
    )
    assert known_cur_july1 == "2027-2028"
    assert "2026-2027" not in completed_july1

    # Once 2026-2027 standings are fetched after 2027-07-15, it becomes settled.
    land_discovery_targets(
        db_connection,
        [
            SpainDivisionTarget(
                season="2026-2027",
                season_start_year=2026,
                liga_id=1,
                liga_code="MQ==",
                grupo=0,
                subgrupo="S",
                sexo="M",
                tempo_b64="MTI=",
                division_name="SUPERDIVISIÓN MASCULINA",
                collection_mode="jornada",
                jornada_numbers=(1, 2),
                is_current_season=False,
            )
        ],
        [
            SpainStandingsRecord(
                season="2026-2027",
                liga_id=1,
                grupo=0,
                subgrupo="S",
                sexo="M",
                payload={"teams": [{"team_id": 24, "played_ties": 22}]},
                payload_sha256=_SHA_B,
                received_count=1,
                fetched_at=datetime(2027, 7, 16, 12, 0, tzinfo=UTC),
            )
        ],
        current_season="2027-2028",
        clear_other_current_seasons=False,
    )
    known_cur_post, completed_post = load_discovery_state(
        db_connection, today=date(2027, 7, 16)
    )
    assert known_cur_post == "2027-2028"
    assert completed_post == frozenset({"2021-2022", "2025-2026", "2026-2027"})


def test_jornadas_pending_utc_boundaries_dual_guards_and_mixed_chunks(
    db_connection: Connection[Any],
) -> None:
    """Verify +7/+8 UTC boundaries, UTC-/UTC+ TZs, dual guards, and mixed chunks."""
    today = datetime.now(tz=UTC).date()
    now = datetime.now(tz=UTC)
    d_minus_7 = today - timedelta(days=7)
    d_minus_8 = today - timedelta(days=8)

    div_current = SpainDivisionTarget(
        season="2026-2027",
        season_start_year=2026,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTI=",
        division_name="SUPERDIVISIÓN MASCULINA",
        collection_mode="jornada",
        jornada_numbers=(1, 2, 3, 4, 5),
        is_current_season=True,
    )
    div_hist = SpainDivisionTarget(
        season="2021-2022",
        season_start_year=2021,
        liga_id=1,
        liga_code="MQ==",
        grupo=1,
        subgrupo="S",
        sexo="M",
        tempo_b64="Nw==",
        division_name="SUPERDIVISIÓN MASCULINA G1",
        collection_mode="jornada",
        jornada_numbers=(1, 2),
        is_current_season=False,
    )
    land_discovery_targets(
        db_connection,
        [div_current, div_hist],
        current_season="2026-2027",
        clear_other_current_seasons=True,
    )

    k_curr_1 = SpainJornadaKey(
        "2026-2027", 1, "MQ==", 0, "S", "M", 1, 2026, "MTI=", True
    )
    k_curr_2 = SpainJornadaKey(
        "2026-2027", 1, "MQ==", 0, "S", "M", 2, 2026, "MTI=", True
    )
    k_curr_3 = SpainJornadaKey(
        "2026-2027", 1, "MQ==", 0, "S", "M", 3, 2026, "MTI=", True
    )
    k_curr_4 = SpainJornadaKey(
        "2026-2027", 1, "MQ==", 0, "S", "M", 4, 2026, "MTI=", True
    )
    k_curr_5 = SpainJornadaKey(
        "2026-2027", 1, "MQ==", 0, "S", "M", 5, 2026, "MTI=", True
    )
    k_hist_1 = SpainJornadaKey(
        "2021-2022", 1, "MQ==", 1, "S", "M", 1, 2021, "Nw==", False
    )
    k_hist_2 = SpainJornadaKey(
        "2021-2022", 1, "MQ==", 1, "S", "M", 2, 2021, "Nw==", False
    )

    # J1 current: finished +8d ago (settled!), backfills team_id=24 & 1348.
    played_payload = {
        "season": "2026-2027",
        "liga_id": 1,
        "jornada": 1,
        "ties": [
            {
                "home_team_id": 24,
                "home_team_name": "PRIEGO",
                "away_team_id": 1348,
                "away_team_name": "LES BORGES",
                "tie_state": "Finished",
                "tie_date_local": d_minus_8.isoformat(),
                "rubbers": [_scored_rubber(1)],
            }
        ],
    }
    # J2 current: unplayed Scheduled tomorrow, fetched 25h ago -> near_kickoff.
    near_payload = {
        "season": "2026-2027",
        "liga_id": 1,
        "jornada": 2,
        "ties": [
            {
                "home_team_id": 24,
                "home_team_name": "PRIEGO",
                "away_team_id": 1348,
                "away_team_name": "LES BORGES",
                "tie_state": "Scheduled",
                "tie_date_local": (today + timedelta(days=1)).isoformat(),
                "rubbers": [],
            }
        ],
    }
    # J3 current: Cancelled only (+8d ago, 0 Scheduled) -> settled!
    cancelled_payload = {
        "season": "2026-2027",
        "liga_id": 1,
        "jornada": 3,
        "ties": [
            {
                "home_team_id": 24,
                "home_team_name": "PRIEGO",
                "away_team_id": 1348,
                "away_team_name": "LES BORGES",
                "tie_state": "Cancelled",
                "tie_date_local": d_minus_8.isoformat(),
                "rubbers": [],
            }
        ],
    }
    # J4 current: finished right at +7d grace boundary, fetched 25h ago -> grace_window!
    grace_payload = {
        "season": "2026-2027",
        "liga_id": 1,
        "jornada": 4,
        "ties": [
            {
                "home_team_id": 24,
                "home_team_name": "PRIEGO",
                "away_team_id": 1348,
                "away_team_name": "LES BORGES",
                "tie_state": "Finished",
                "tie_date_local": d_minus_7.isoformat(),
                "rubbers": [_scored_rubber(1)],
            }
        ],
    }
    # J5 current: received_count=0 fetched 1h ago -> THROTTLED (not hot-looping!).
    # Historical J1 (played) & J2 (0 ties) fetched now -> BOTH settled!
    hist_payload = {
        "season": "2021-2022",
        "liga_id": 1,
        "jornada": 1,
        "ties": [
            {
                "home_team_id": 24,
                "home_team_name": "PRIEGO",
                "away_team_id": 9,
                "away_team_name": "CARTAGENA",
                "tie_state": "Finished",
                "tie_date_local": "2021-10-01",
                "rubbers": [_scored_rubber(1)],
            }
        ],
    }

    blocked = land_jornadas_chunk(
        db_connection,
        [
            (_summary(k_curr_1, received_count=1, fetched_at=now), played_payload),
            (
                _summary(
                    k_curr_2,
                    received_count=1,
                    fetched_at=now - timedelta(hours=25),
                ),
                near_payload,
            ),
            (_summary(k_curr_3, received_count=1, fetched_at=now), cancelled_payload),
            (
                _summary(
                    k_curr_4,
                    received_count=1,
                    fetched_at=now - timedelta(hours=25),
                ),
                grace_payload,
            ),
            (
                _summary(
                    k_curr_5,
                    received_count=0,
                    fetched_at=now - timedelta(hours=1),
                ),
                {"ties": []},
            ),
            (_summary(k_hist_1, received_count=1, fetched_at=now), hist_payload),
            (_summary(k_hist_2, received_count=0, fetched_at=now), {"ties": []}),
        ],
    )
    assert blocked == []

    # Verify team_targets were backfilled from match sheets!
    backfilled = db_connection.execute(
        """
        SELECT season, team_id
        FROM ingest_spain.team_targets
        ORDER BY season, team_id;
        """
    ).fetchall()
    assert [(r["season"], r["team_id"]) for r in backfilled] == [
        ("2021-2022", 9),
        ("2021-2022", 24),
        ("2026-2027", 24),
        ("2026-2027", 1348),
    ]

    # Dual overwrite guard + mixed multi-row chunk (_collect_blocked + nextset()):
    # Item 1 (k_curr_1) is blocked by unscored rubber stubs (played_rubbers_count=0);
    # Item 2 (k_curr_5) succeeds (updating previously empty 0-row shell);
    # Item 3 (k_curr_4) is blocked by empty received_count=0!
    unscored_stub_payload = {
        "ties": [
            {
                "home_team_id": 24,
                "home_team_name": "PRIEGO",
                "away_team_id": 1348,
                "away_team_name": "LES BORGES",
                "tie_state": "Scheduled",
                "rubbers": [
                    {
                        "rubber_number": 1,
                        "home_sets_won": 0,
                        "away_sets_won": "0",
                        "games": [],
                    }
                ],
            }
        ]
    }
    mixed_blocked = land_jornadas_chunk(
        db_connection,
        [
            (_summary(k_curr_1, received_count=1, sha=_SHA_B), unscored_stub_payload),
            (
                _summary(
                    k_curr_5,
                    received_count=0,
                    sha=_SHA_B,
                    fetched_at=now - timedelta(hours=25),
                ),
                {"ties": []},
            ),
            (_summary(k_curr_4, received_count=0, sha=_SHA_B), {"ties": []}),
        ],
    )
    assert mixed_blocked == [k_curr_1, k_curr_4]

    # Verify pending queue under BOTH UTC- (America/Los_Angeles) and UTC+ (Asia/Tokyo)!
    expected_pending = {
        k_curr_2.entity_key: "unplayed_near_kickoff",
        k_curr_4.entity_key: "grace_window",
        k_curr_5.entity_key: "empty_retry",
    }
    for tz in ("America/Los_Angeles", "Asia/Tokyo", "UTC"):
        db_connection.execute(f"SET TIME ZONE '{tz}';")
        try:
            pending = {k.entity_key: r for k, r in pending_jornadas(db_connection)}
        finally:
            db_connection.execute("SET TIME ZONE 'UTC';")
        assert pending == expected_pending


def test_cooldown_tiers_expiry_and_run_id_tiebreak_reset(
    db_connection: Connection[Any],
) -> None:
    """Verify 1h/4h/24h/7d backoff tiers, >7d expiry, and equal-timestamp recovery."""
    now = datetime.now(tz=UTC)
    key = "2026-2027:1:0:S:M:j1"

    def _cooldown_row() -> dict[str, Any] | None:
        return db_connection.execute(
            """
            SELECT failure_count, last_failed_at, retry_after
            FROM ingest_spain.ingest_run_cooldowns
            WHERE endpoint = %s AND entity_key = %s;
            """,
            (ENDPOINT_SPAIN_JORNADA, key),
        ).fetchone()

    # >7 days old failure expires and is ignored.
    old = now - timedelta(days=8)
    db_connection.execute(
        """
        INSERT INTO ingest_spain.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, error
        )
        VALUES (%s, %s, 'failed', %s, %s, 'old');
        """,
        (ENDPOINT_SPAIN_JORNADA, key, old, old),
    )
    assert _cooldown_row() is None

    # Failures 1, 2, 3, 4 map to +1h, +4h, +24h, +7d.
    t0 = now - timedelta(minutes=10)
    expected_hours = [1, 4, 24, 24 * 7]
    for count, hours in enumerate(expected_hours, start=1):
        ts = t0 + timedelta(seconds=count)
        db_connection.execute(
            """
            INSERT INTO ingest_spain.ingest_runs (
                endpoint, entity_key, status, started_at, finished_at, error
            )
            VALUES (%s, %s, 'failed', %s, %s, 'err');
            """,
            (ENDPOINT_SPAIN_JORNADA, key, ts, ts),
        )
        row = _cooldown_row()
        assert row is not None
        assert row["failure_count"] == count
        assert row["retry_after"] == ts + timedelta(hours=hours)

    # A 'succeeded' run at the EXACT same finished_at (higher run_id) clears cooldown!
    last_fail_ts = t0 + timedelta(seconds=4)
    db_connection.execute(
        """
        INSERT INTO ingest_spain.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at
        )
        VALUES (%s, %s, 'succeeded', %s, %s);
        """,
        (ENDPOINT_SPAIN_JORNADA, key, last_fail_ts, last_fail_ts),
    )
    assert _cooldown_row() is None


def test_teams_and_reconstruct_views_empty_guards_and_settlement(
    db_connection: Connection[Any],
) -> None:
    """Verify teams 0-license settlement, rankings/listapar guards, and fan-out."""
    today = datetime.now(tz=UTC).date()
    now = datetime.now(tz=UTC)

    div_reconstruct = SpainDivisionTarget(
        season="2025-2026",
        season_start_year=2025,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTE=",
        division_name="SUPERDIVISIÓN MASCULINA",
        collection_mode="player_reconstruct",
        jornada_numbers=(1, 2),
        is_current_season=False,
    )
    div_current_reconstruct = SpainDivisionTarget(
        season="2026-2027",
        season_start_year=2026,
        liga_id=1,
        liga_code="MQ==",
        grupo=0,
        subgrupo="S",
        sexo="M",
        tempo_b64="MTI=",
        division_name="SUPERDIVISIÓN MASCULINA",
        collection_mode="player_reconstruct",
        jornada_numbers=(1,),
        is_current_season=True,
    )
    wk_hist = date(2025, 9, 29)
    wk_curr_past = today - timedelta(days=20)
    wk_curr_recent = today - timedelta(days=3)

    land_discovery_targets(
        db_connection,
        [div_reconstruct, div_current_reconstruct],
        teams=[
            SpainTeamTarget("2025-2026", 99, 2025, "MTE=", "WITHDRAWN CLUB", False),
            SpainTeamTarget("2026-2027", 24, 2026, "MTI=", "PRIEGO", True),
        ],
        listapar_weeks=[
            SpainListaparWeekTarget("2025-2026", wk_hist, 2025, False),
            SpainListaparWeekTarget("2026-2027", wk_curr_past, 2026, True),
            SpainListaparWeekTarget("2026-2027", wk_curr_recent, 2026, True),
        ],
        current_season="2026-2027",
        clear_other_current_seasons=True,
    )

    # 1. Withdrawn historical club with 0 licenses settles immediately.
    t_hist = SpainTeamKey("2025-2026", 99, "MTE=")
    t_curr = SpainTeamKey("2026-2027", 24, "MTI=")
    land_teams_chunk(
        db_connection,
        [
            (_summary(t_hist, received_count=0, fetched_at=now), {"roster": []}),
            (
                _summary(t_curr, received_count=1, fetched_at=now - timedelta(days=8)),
                {"roster": [{"lic": "17121", "raw_name": "CARVALHO"}]},
            ),
        ],
    )
    assert {k.entity_key: r for k, r in pending_teams(db_connection)} == {
        t_curr.entity_key: "current_weekly"
    }
    assert land_teams_chunk(
        db_connection,
        [(_summary(t_curr, received_count=0, sha=_SHA_B), {"roster": []})],
    ) == [t_curr]

    # 2. Listapar: 0-tie holiday weeks settle on historical & past (> +14d);
    #    populated listapar week blocks empty overwrite!
    lp_hist = SpainListaparKey("2025-2026", wk_hist)
    lp_past = SpainListaparKey("2026-2027", wk_curr_past)
    lp_recent = SpainListaparKey("2026-2027", wk_curr_recent)
    land_listapar_chunk(
        db_connection,
        [
            (
                _summary(lp_hist, received_count=1, fetched_at=now),
                {"ties": [{"cat": "SUM", "home_team_id": 24, "away_team_id": 9}]},
            ),
            (_summary(lp_past, received_count=0, fetched_at=now), {"ties": []}),
            (
                _summary(
                    lp_recent,
                    received_count=0,
                    fetched_at=now - timedelta(hours=25),
                ),
                {"ties": []},
            ),
        ],
    )
    assert {k.entity_key: r for k, r in pending_listapar_weeks(db_connection)} == {
        lp_recent.entity_key: "empty_retry"
    }
    assert land_listapar_chunk(
        db_connection,
        [(_summary(lp_hist, received_count=0, sha=_SHA_B), {"ties": []})],
    ) == [lp_hist]

    # 3. Rankings -> player_histories_pending fan-out, empty overwrite guard,
    #    and 24h throttle on current-season received_count=0 rankings!
    rk_hist = SpainRankingsKey("2025-2026", 1, "MQ==", 0, "S", "M")
    rk_curr = SpainRankingsKey("2026-2027", 1, "MQ==", 0, "S", "M")
    assert {k.entity_key for k, _ in pending_rankings(db_connection)} == {
        rk_hist.entity_key,
        rk_curr.entity_key,
    }
    land_rankings_chunk(
        db_connection,
        [
            (
                _summary(rk_hist, received_count=2, fetched_at=now),
                {
                    "players": [
                        {"lic": "17121", "raw_name": "CARVALHO"},
                        {"lic": "2856", "raw_name": "DURAN"},
                    ]
                },
            ),
            # Current season 0-row ranking fetched 1h ago MUST be throttled for 24h.
            (
                _summary(
                    rk_curr,
                    received_count=0,
                    fetched_at=now - timedelta(hours=1),
                ),
                {"players": []},
            ),
        ],
    )
    assert pending_rankings(db_connection) == []
    assert land_rankings_chunk(
        db_connection,
        [(_summary(rk_hist, received_count=0, sha=_SHA_B), {"players": []})],
    ) == [rk_hist]

    assert {k.entity_key: r for k, r in pending_player_histories(db_connection)} == {
        "2025-2026:17121": "new",
        "2025-2026:2856": "new",
    }

    ph_1 = SpainPlayerHistoryKey("2025-2026", "17121", 2025, "MTE=")
    ph_2 = SpainPlayerHistoryKey("2025-2026", "2856", 2025, "MTE=")
    # Historical 0-rubber player settles past season grace end (no hot loop!).
    land_player_histories_chunk(
        db_connection,
        [
            (
                _summary(ph_1, received_count=1, fetched_at=now),
                {"rubbers": [{"slot_abc": "A", "slot_xyz": "Y"}]},
            ),
            (_summary(ph_2, received_count=0, fetched_at=now), {"rubbers": []}),
        ],
    )
    assert pending_player_histories(db_connection) == []
    assert land_player_histories_chunk(
        db_connection,
        [(_summary(ph_1, received_count=0, sha=_SHA_B), {"rubbers": []})],
    ) == [ph_1]

    # Cooldown suppresses team/listapar endpoints too.
    db_connection.execute(
        """
        INSERT INTO ingest_spain.ingest_runs (
            endpoint, entity_key, status, started_at, finished_at, error
        )
        VALUES
            (%s, %s, 'failed', %s, %s, 'err'),
            (%s, %s, 'failed', %s, %s, 'err'),
            (%s, %s, 'failed', %s, %s, 'err');
        """,
        (
            ENDPOINT_SPAIN_TEAM,
            t_curr.entity_key,
            now,
            now,
            ENDPOINT_SPAIN_LISTAPAR,
            lp_recent.entity_key,
            now,
            now,
            ENDPOINT_SPAIN_PLAYER_HISTORY,
            "2025-2026:2856",
            now,
            now,
        ),
    )
    assert pending_teams(db_connection) == []
    assert pending_listapar_weeks(db_connection) == []
