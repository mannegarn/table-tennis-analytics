"""Integration tests for ``ingest_germany_dm`` and ``ingest_usa`` landers and views."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.core.collector import FetchSummary
from tt_stats.core.ingest_runs import (
    ENDPOINT_GERMANY_DM_DRAW,
    ENDPOINT_USA_DRAW,
    STATUS_FAILED,
    RunRecord,
    record_run,
)
from tt_stats.germany_dm.land import (
    DrawKey as GermanyDrawKey,
)
from tt_stats.germany_dm.land import (
    DrawTarget as GermanyDrawTarget,
)
from tt_stats.germany_dm.land import EditionTarget
from tt_stats.germany_dm.land import (
    land_discovery_targets as land_germany_discovery_targets,
)
from tt_stats.germany_dm.land import land_draws_chunk as land_germany_draws_chunk
from tt_stats.usa.land import (
    DrawKey as UsaDrawKey,
)
from tt_stats.usa.land import (
    TournamentKey as UsaTournamentKey,
)
from tt_stats.usa.land import TournamentTarget
from tt_stats.usa.land import (
    land_discovery_targets as land_usa_discovery_targets,
)
from tt_stats.usa.land import land_draws_chunk as land_usa_draws_chunk
from tt_stats.usa.land import land_summaries_chunk as land_usa_summaries_chunk

pytestmark = pytest.mark.integration

_SHA_A = "a" * 64
_SHA_B = "b" * 64


def test_germany_dm_empty_overwrite_guard_and_pending_cooldown(
    db_connection: Connection[Any],
) -> None:
    """Real Postgres guards protect landed Germany DM draws and respect cooldowns."""
    now = datetime.now(UTC)
    edition = EditionTarget(
        event_year=2025,
        mktt_id="d1f2cd71",
        subdir="93_dm_2025",
        edition_number=93,
        edition_label="93. Nationale Deutsche Meisterschaften",
        city="Erfurt",
        start_date=date(2025, 6, 7),
        end_date=date(2025, 6, 9),
        last_updated_at=now,
        is_current_edition=False,
        raw_edition={"mktt_id": "d1f2cd71"},
    )
    draw_target = GermanyDrawTarget(
        event_year=2025,
        draw_file="ko_type_1_0_0.html",
        category="MS",
        stage="ko",
        group_label=None,
    )
    land_germany_discovery_targets(
        db_connection, [edition], [draw_target], current_event_year=2026
    )

    pending_before = db_connection.execute(
        "SELECT event_year, draw_file FROM ingest_germany_dm.draws_pending"
    ).fetchall()
    assert [(r["event_year"], r["draw_file"]) for r in pending_before] == [
        (2025, "ko_type_1_0_0.html")
    ]

    key = GermanyDrawKey(
        event_year=2025,
        subdir="93_dm_2025",
        draw_file="ko_type_1_0_0.html",
        category="MS",
        stage="ko",
    )
    real_payload = {
        "matches": [
            {
                "match_key": "MS:F:M1",
                "game_state": "Finished",
                "is_bye": False,
                "is_walkover": False,
                "overall_score_raw": "4-1",
                "game_scores_raw": ["11-7", "11-8", "9-11", "11-5", "11-6"],
            }
        ]
    }
    blocked_real = land_germany_draws_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    payload_sha256=_SHA_A,
                    received_count=1,
                    fetched_at=now,
                    error=None,
                ),
                real_payload,
            )
        ],
    )
    assert blocked_real == []

    # Empty/unscored stub (0 decided matches) must NOT overwrite the real row.
    stub_payload = {
        "matches": [
            {
                "match_key": "MS:F:M1",
                "game_state": "Scheduled",
                "is_bye": False,
                "is_walkover": False,
                "overall_score_raw": "0-0",
                "game_scores_raw": [],
            }
        ]
    }
    blocked_stub = land_germany_draws_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=key,
                    status_code=200,
                    payload_sha256=_SHA_B,
                    received_count=0,
                    fetched_at=now + timedelta(minutes=5),
                    error=None,
                ),
                stub_payload,
            )
        ],
    )
    assert blocked_stub == [key]

    row = db_connection.execute(
        "SELECT received_count, payload_sha256 FROM ingest_germany_dm.draws_raw "
        "WHERE event_year = 2025 AND draw_file = 'ko_type_1_0_0.html'"
    ).fetchone()
    assert row is not None
    assert row["received_count"] == 1
    assert row["payload_sha256"] == _SHA_A

    pending_after = db_connection.execute(
        "SELECT event_year, draw_file FROM ingest_germany_dm.draws_pending"
    ).fetchall()
    assert pending_after == []

    # A second uncollected draw enters cooldown after a failed ingest_run.
    draw_target_2 = GermanyDrawTarget(
        event_year=2025,
        draw_file="ko_type_2_0_0.html",
        category="WS",
        stage="ko",
        group_label=None,
    )
    land_germany_discovery_targets(
        db_connection, [edition], [draw_target, draw_target_2], current_event_year=2026
    )
    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_GERMANY_DM_DRAW,
            entity_key="2025:ko_type_2_0_0.html",
            status=STATUS_FAILED,
            started_at=now - timedelta(minutes=5),
            http_status=503,
            error="upstream 503",
        ),
        schema="ingest_germany_dm",
    )
    pending_cooled = db_connection.execute(
        "SELECT event_year, draw_file FROM ingest_germany_dm.draws_pending"
    ).fetchall()
    assert pending_cooled == []


def test_usa_dual_overwrite_guard_stage2_discovery_and_cooldown(
    db_connection: Connection[Any],
) -> None:
    """Real Postgres guards protect USA draws, seed Stage 2, and apply backoff."""
    now = datetime.now(UTC)
    target = TournamentTarget(
        tournament_id=4625,
        event_family="us_nationals",
        event_year=2025,
        tournament_name="2025 US National Table Tennis Championships",
        city="Ontario",
        state="CA",
        start_date=date(2025, 6, 28),
        end_date=date(2025, 7, 4),
        ball_info="Nittaku",
        has_results_link=True,
        is_current_edition=False,
        raw_listing={"tournament_id": 4625},
    )
    land_usa_discovery_targets(db_connection, [target], current_event_year=2025)

    sum_key = UsaTournamentKey(tournament_id=4625, effective_end_date=date(2025, 7, 4))
    sum_payload = {
        "tournament_id": 4625,
        "title": "2025 US National Championships",
        "total_events_found": 2,
        "senior_singles_events": [
            {
                "category": "MS",
                "ev": 1,
                "st": 1,
                "dv": 0,
                "event_label": "Men's Singles",
            }
        ],
    }
    land_usa_summaries_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=sum_key,
                    status_code=200,
                    payload_sha256=_SHA_A,
                    received_count=1,
                    fetched_at=now,
                    error=None,
                ),
                sum_payload,
            )
        ],
    )

    pending_s1 = db_connection.execute(
        "SELECT tournament_id, ev, st FROM ingest_usa.draws_pending"
    ).fetchall()
    assert [(r["tournament_id"], r["ev"], r["st"]) for r in pending_s1] == [
        (4625, 1, 1)
    ]

    draw_key = UsaDrawKey(
        tournament_id=4625,
        ev=1,
        st=1,
        category="MS",
        effective_end_date=date(2025, 7, 4),
    )
    real_draw = {
        "tournament_id": 4625,
        "ev": 1,
        "st": 1,
        "category": "MS",
        "stage_type": "rr",
        "stages": [
            {"ev": 1, "st": 1, "dv": 0, "stage_label": "Stage 1", "stage_order": 1},
            {"ev": 1, "st": 1001, "dv": 0, "stage_label": "Stage 2", "stage_order": 2},
        ],
        "matches": [
            {
                "match_key": "MS:ST1:G1:A-B",
                "game_state": "Finished",
                "is_bye": False,
                "is_skipped": False,
                "is_default": False,
                "p1_omnipong_player_id": 101,
                "p2_omnipong_player_id": 102,
                "winner_score_tokens": ["5", "6", "7"],
            }
        ],
    }
    blocked_real = land_usa_draws_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=draw_key,
                    status_code=200,
                    payload_sha256=_SHA_A,
                    received_count=1,
                    fetched_at=now,
                    error=None,
                ),
                real_draw,
            )
        ],
    )
    assert blocked_real == []

    # An unscored Scheduled stub (received_count=1, finished_matches_count=0)
    # must NOT overwrite the landed finished row.
    unscored_stub = {
        **real_draw,
        "matches": [
            {
                "match_key": "MS:ST1:G1:A-B",
                "game_state": "Scheduled",
                "is_bye": False,
                "is_skipped": False,
                "is_default": False,
                "p1_omnipong_player_id": 101,
                "p2_omnipong_player_id": 102,
                "winner_score_tokens": [],
            }
        ],
    }
    blocked_stub = land_usa_draws_chunk(
        db_connection,
        [
            (
                FetchSummary(
                    key=draw_key,
                    status_code=200,
                    payload_sha256=_SHA_B,
                    received_count=1,
                    fetched_at=now + timedelta(minutes=5),
                    error=None,
                ),
                unscored_stub,
            )
        ],
    )
    assert blocked_stub == [draw_key]

    landed = db_connection.execute(
        "SELECT finished_matches_count, payload_sha256 FROM ingest_usa.draws_raw "
        "WHERE tournament_id = 4625 AND ev = 1 AND st = 1"
    ).fetchone()
    assert landed is not None
    assert landed["finished_matches_count"] == 1
    assert landed["payload_sha256"] == _SHA_A

    pending_s2 = db_connection.execute(
        "SELECT tournament_id, ev, st FROM ingest_usa.draws_pending"
    ).fetchall()
    assert [(r["tournament_id"], r["ev"], r["st"]) for r in pending_s2] == [
        (4625, 1, 1001)
    ]

    record_run(
        db_connection,
        RunRecord(
            endpoint=ENDPOINT_USA_DRAW,
            entity_key="4625:1:1001",
            status=STATUS_FAILED,
            started_at=now - timedelta(minutes=5),
            http_status=500,
            error="IIS 500",
        ),
        schema="ingest_usa",
    )
    assert (
        db_connection.execute("SELECT 1 FROM ingest_usa.draws_pending").fetchall() == []
    )
