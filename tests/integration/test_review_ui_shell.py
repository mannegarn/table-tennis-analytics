"""Integration tests for the Step 4 read-only Review UI shell against tt_stats_test."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection
from starlette.testclient import TestClient

from tt_stats.corrections import revert_correction, save_correction
from tt_stats.review_ui import ReviewUIConfig, SecurityConfig, create_app
from tt_stats.review_ui.security import CSP_POLICY

pytestmark = pytest.mark.integration

_TEMP_SCHEMAS = (
    "intermediate",
    "staging_wtt",
    "marts_wtt",
    "marts",
)


@pytest.fixture
def _review_ui_schemas(db_connection: Connection[Any]) -> Iterator[None]:
    """Create minimal dbt-like warehouse schemas in tt_stats_test."""
    for schema in _TEMP_SCHEMAS:
        db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
        db_connection.execute(f"CREATE SCHEMA {schema};")
    try:
        yield
    finally:
        for schema in _TEMP_SCHEMAS:
            db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def _seed_warehouse(
    conn: Connection[Any],
    *,
    built_at: datetime,
    sample_dob: date,
) -> None:
    conn.execute(
        """
        CREATE TABLE marts.mart_metadata (built_at_utc timestamptz NOT NULL);
        CREATE TABLE marts_wtt.dim_events (
            event_sk bigint PRIMARY KEY,
            source_event_id bigint NOT NULL,
            event_name text NOT NULL,
            start_date date,
            ball_sponsor text,
            table_sponsor text
        );
        CREATE TABLE staging_wtt.stg_match_details (
            event_id bigint NOT NULL,
            document_code text NOT NULL,
            comp_1_name text,
            comp_2_name text,
            overall_scores text
        );
        CREATE TABLE marts_wtt.fct_senior_singles_matches (
            event_sk bigint NOT NULL,
            match_sk bigint NOT NULL
        );
        CREATE TABLE marts.dim_events (
            event_sk bigint PRIMARY KEY,
            source_system text NOT NULL,
            source_event_id text NOT NULL,
            event_name text NOT NULL,
            event_type text NOT NULL,
            event_year integer NOT NULL,
            start_date date,
            ball_sponsor text,
            table_sponsor text,
            senior_singles_matches integer NOT NULL DEFAULT 0
        );
        CREATE TABLE marts.dim_players (
            player_sk bigint PRIMARY KEY,
            ittf_id text,
            player_name text NOT NULL,
            country_code text,
            gender text,
            dob date,
            hand text,
            grip text,
            style text
        );
        CREATE TABLE intermediate.int_player_identity (
            player_sk bigint NOT NULL,
            source_system text NOT NULL,
            source_priority integer NOT NULL,
            canonical_source_player_id text NOT NULL,
            anchor_source_system text NOT NULL,
            anchor_source_player_id text NOT NULL,
            ittf_id text,
            is_wtt_blocked boolean NOT NULL DEFAULT FALSE,
            wtt_player_name text,
            anchor_full_name text,
            source_full_name text
        );
        CREATE TABLE marts.dim_matches (
            match_sk bigint PRIMARY KEY,
            event_sk bigint NOT NULL,
            source_system text NOT NULL,
            source_event_id text NOT NULL,
            document_code text NOT NULL,
            source_match_id bigint,
            discipline text,
            is_team_rubber boolean NOT NULL DEFAULT FALSE,
            round_code text,
            is_youth boolean NOT NULL DEFAULT FALSE,
            start_date_local timestamp,
            result_status text
        );
        CREATE TABLE marts.fct_senior_singles_matches (
            match_sk bigint PRIMARY KEY,
            source_system text NOT NULL,
            p1_player_sk bigint NOT NULL,
            p2_player_sk bigint NOT NULL,
            p1_player_name text,
            p2_player_name text,
            overall_score_raw text
        );
        """
    )
    conn.execute("INSERT INTO marts.mart_metadata VALUES (%s);", (built_at,))
    conn.execute(
        """
        INSERT INTO marts_wtt.dim_events VALUES
            (1, 5001, 'WTT Contender Test 2026', '2026-02-01', 'DHS', NULL),
            (2, 5002, 'WTT Smash Covered 2026', '2026-03-01', 'DHS', 'Butterfly');
        INSERT INTO staging_wtt.stg_match_details VALUES
            (
                5001,
                'TTEMSINGLES-----------FNL-000100----------',
                'Alice A',
                'Bob B',
                '3-1'
            ),
            (
                5002,
                'TTEMDOUBLES--------U19FNL-000100----------',
                'Youth Pair 1',
                'Youth Pair 2',
                '3-0'
            );
        INSERT INTO marts_wtt.fct_senior_singles_matches VALUES (1, 101);
        INSERT INTO marts.dim_events VALUES
            (
                1, 'wtt', '5001', 'WTT Contender Test 2026', 'Contender',
                2026, '2026-02-01', 'DHS', NULL, 12
            ),
            (
                2, 'wtt', '5002', 'WTT Smash Covered 2026', 'Smash',
                2026, '2026-03-01', 'DHS', 'Butterfly', 40
            );
        INSERT INTO marts.dim_matches VALUES
            (
                101, 1, 'wtt', '5001',
                'TTEMSINGLES-----------FNL-000100----------', 900101,
                'singles', FALSE, 'F', FALSE, '2026-02-02 12:00:00', 'OFFICIAL'
            ),
            (
                102, 2, 'wtt', '5002',
                'TTEMDOUBLES--------U19FNL-000100----------', 900102,
                'doubles', FALSE, 'F', TRUE, '2026-03-02 15:00:00', 'OFFICIAL'
            );
        INSERT INTO marts.fct_senior_singles_matches VALUES
            (101, 'wtt', 10, 11, 'Alice A', 'Bob B', '3-1');
        """
    )
    conn.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (
                10, '210921', 'Yuka Kaneyoshi', 'JPN', 'F', %s,
                'Right', 'Shakehand', NULL
            ),
            (11, NULL, 'League Only Player', 'GER', 'M', NULL, NULL, NULL, NULL);
        """,
        (sample_dob,),
    )
    conn.execute(
        """
        INSERT INTO intermediate.int_player_identity VALUES
            (11, 'ttbl', 1, 'ttbl-unmatched-1', 'ttbl', 'ttbl-unmatched-1', NULL,
             FALSE, NULL, 'League Only Player', 'League Only Player');
        """
    )


def _make_client(
    conn: Connection[Any],
    *,
    manifest_path: Path,
    run_results_path: Path,
    snapshot_path: Path,
) -> TestClient:
    @contextmanager
    def _conn_factory() -> Iterator[Connection[Any]]:
        yield conn

    sec = SecurityConfig(
        host="127.0.0.1",
        port=8505,
        require_token=True,
    )
    app = create_app(
        ReviewUIConfig(
            security=sec,
            manifest_path=manifest_path,
            run_results_path=run_results_path,
            snapshot_path=snapshot_path,
            connection_factory=_conn_factory,
        )
    )
    client = TestClient(app, base_url="http://127.0.0.1:8505")
    boot = client.get(f"/?token={sec.startup_token}", follow_redirects=False)
    assert boot.status_code == 303
    return client


@pytest.mark.usefixtures("_review_ui_schemas")
def test_review_ui_pages_freshness_xss_and_dob_redaction(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """All 4 read-only pages render live data, freshness, and redact DOB in logs."""
    sample_dob = date(1997, 9, 14)
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_warehouse(db_connection, built_at=built_at, sample_dob=sample_dob)

    snap = tmp_path / "snapshot.json"
    # Save corrections after built_at so freshness reports Needs rebuild + unfetched ID.
    save_correction(
        db_connection,
        "player_profile",
        {
            "ittf_id": "210921",
            "dob": sample_dob,
            "style": "Defender",
            "note": "<script>alert(1)</script> manual style",
        },
        snapshot_path=snap,
    )
    rev_res = save_correction(
        db_connection,
        "event_sponsor",
        {"event_id": 5002, "table_sponsor": "Butterfly", "note": "reverted sample"},
        snapshot_path=snap,
    )
    revert_correction(
        db_connection,
        "event_sponsor",
        rev_res.correction_id,
        snapshot_path=snap,
    )
    save_correction(
        db_connection,
        "player_identity",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-unmatched-1",
            "target_ittf_id": "999888",
            "note": "unfetched WTT ID",
        },
        snapshot_path=snap,
    )
    # Singles-only format override on event 5002 must NOT badge doubles match 102.
    save_correction(
        db_connection,
        "wtt_match_format",
        {
            "override_id": "test_5002_singles_bo7",
            "event_id": 5002,
            "discipline": "singles",
            "match_format": "best_of_7",
            "best_of": 7,
            "scoring_rule": "games_won",
            "note": "singles bo7 only",
        },
        snapshot_path=snap,
    )

    manifest = {
        "nodes": {
            "model.tt_stats.wtt__dim_players": {
                "resource_type": "model",
                "name": "wtt__dim_players",
                "schema": "marts_wtt",
            },
            "model.tt_stats.ttbl__dim_players": {
                "resource_type": "model",
                "name": "ttbl__dim_players",
                "schema": "marts_ttbl",
            },
            "test.tt_stats.warn_stg_ttbl_sets_non_standard_scores": {
                "resource_type": "test",
                "name": "warn_stg_ttbl_sets_non_standard_scores",
                "description": "Synthetic non-standard score row",
                "compiled_code": (
                    "SELECT 'rub-99' AS rubber_id, 1 AS set_number, "
                    "14 AS home_points, 11 AS away_points"
                ),
                "config": {
                    "meta": {
                        "review_ui": {
                            "tab": "scores",
                            "check_name": "non_standard_set_scores",
                            "source_system": "ttbl",
                            "key_columns": ["rubber_id", "set_number"],
                        }
                    }
                },
            },
        }
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    # Partial run_results (missing wtt__dim_events) tests partial-run detection.
    run_results = {
        "metadata": {"generated_at": built_at.isoformat()},
        "results": [
            {"unique_id": "model.tt_stats.ttbl__dim_players", "status": "success"},
            {"unique_id": "test.tt_stats.ok_test", "status": "pass"},
        ],
    }
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(json.dumps(run_results), encoding="utf-8")

    caplog.set_level(logging.INFO)
    client = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    # 1. To fix page renders live score warning, pending sponsor, profiles, and banner.
    r_fix = client.get("/")
    assert r_fix.status_code == 200
    assert r_fix.headers["content-security-policy"] == CSP_POLICY
    assert r_fix.headers["cache-control"] == "no-store, max-age=0"
    assert "Needs rebuild" in r_fix.text
    assert "make refresh-all" in r_fix.text
    assert "1 WTT ID(s) queued" in r_fix.text
    assert "rub-99" in r_fix.text
    assert "WTT Contender Test 2026" in r_fix.text
    assert "Yuka Kaneyoshi" in r_fix.text

    # 2. Done page shows active + reverted rows, escapes HTML, and shows rebuild state.
    r_done = client.get("/done?status=all")
    assert r_done.status_code == 200
    assert "Needs rebuild" in r_done.text
    assert "Reverted" in r_done.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r_done.text
    assert "<script>alert(1)</script>" not in r_done.text

    # 3. Log page shows append-only audit trail and NEVER renders raw DOB.
    r_log = client.get("/log")
    assert r_log.status_code == 200
    assert "[redacted]" in r_log.text
    assert sample_dob.isoformat() not in r_log.text

    # 4. Find page searches players, events, and matches (including youth doubles!).
    r_find_p = client.get("/find?scope=players&q=Kaneyoshi")
    assert r_find_p.status_code == 200
    assert "Yuka Kaneyoshi" in r_find_p.text
    assert "Profile override" in r_find_p.text

    r_find_e = client.get("/find?scope=events&q=Contender")
    assert r_find_e.status_code == 200
    assert "WTT Contender Test 2026" in r_find_e.text

    r_find_m = client.get("/find?scope=matches&q=Youth")
    assert r_find_m.status_code == 200
    assert "Youth Pair 1 vs Youth Pair 2" in r_find_m.text
    assert "TTEMDOUBLES--------U19FNL-000100----------" in r_find_m.text
    assert "youth" in r_find_m.text
    # Singles-only format override on event 5002 must not badge the doubles match.
    assert '<span class="pill pill-info">Format</span>' not in r_find_m.text

    # Numeric source_match_id search finds WTT match and returns document_code key.
    r_find_num = client.get("/find?scope=matches&q=900101")
    assert r_find_num.status_code == 200
    assert "TTEMSINGLES-----------FNL-000100----------" in r_find_num.text

    # Literal LIKE wildcards must not act as match-all wildcards.
    r_find_wild = client.get("/find?scope=players&q=%%")
    assert r_find_wild.status_code == 200
    assert "Yuka Kaneyoshi" not in r_find_wild.text

    # 5. Exact birth date must NEVER appear in application logs.
    assert sample_dob.isoformat() not in caplog.text
