"""Integration tests for the Step 4 read-only Review UI shell against tt_stats_test."""

from __future__ import annotations

import json
import logging
import re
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
from tt_stats.review_ui import data as review_data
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
        CREATE TABLE marts.fct_senior_singles_games (match_sk bigint NOT NULL);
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
    assert "1 WTT ID(s) waiting for fetch" in r_fix.text
    assert "rub-99" in r_fix.text
    assert "WTT Contender Test 2026" in r_fix.text
    assert "Yuka Kaneyoshi" in r_fix.text

    # 2. Done page shows active + reverted rows, escapes HTML, and shows rebuild state.
    r_done = client.get("/done?status=all")
    assert r_done.status_code == 200
    assert "Needs rebuild" in r_done.text
    assert "Undone" in r_done.text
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
    assert 'pill-good">Saved: ' in r_find_p.text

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


@pytest.mark.usefixtures("_review_ui_schemas")
def test_review_ui_flags_failed_build_missing_views_and_wrong_ittf_id(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """A failed dbt run, a dropped view, and an empty WTT fetch all show in red."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_warehouse(db_connection, built_at=built_at, sample_dob=date(1997, 9, 14))
    # A failed build drops dependent views with CASCADE and skips recreating them.
    db_connection.execute("DROP TABLE marts.dim_players;")
    db_connection.execute("DROP TABLE staging_wtt.stg_match_details;")

    snap = tmp_path / "snapshot.json"
    # A wrong ID that was undone must not be flagged.
    old = save_correction(
        db_connection,
        "player_identity",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-unmatched-1",
            "target_ittf_id": "88888888",
            "note": "older typo, undone",
        },
        snapshot_path=snap,
    )
    revert_correction(
        db_connection, "player_identity", old.correction_id, snapshot_path=snap
    )
    save_correction(
        db_connection,
        "player_identity",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-unmatched-1",
            "target_ittf_id": "99999999",
            "note": "typo in manual lookup",
        },
        snapshot_path=snap,
    )
    # A second, genuinely unfetched ID makes the next command refresh-all.
    save_correction(
        db_connection,
        "player_identity",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-waiting-1",
            "target_ittf_id": "777777",
            "note": "looked up, not fetched yet",
        },
        snapshot_path=snap,
    )
    # The player-details fetch answered: WTT has no such player.
    for empty_id in (99999999, 88888888):
        db_connection.execute(
            """
            INSERT INTO ingest_wtt.player_details_raw (
                player_id, payload, http_status, received_count,
                payload_sha256, fetched_at
            )
            VALUES (%s, '{"Result": []}'::jsonb, 200, 0, %s, now());
            """,
            (empty_id, "0" * 64),
        )

    manifest = {
        "nodes": {
            "test.tt_stats.warn_broken_scores": {
                "resource_type": "test",
                "name": "warn_broken_scores",
                "compiled_code": "SELECT * FROM marts.this_view_was_dropped",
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
            }
        }
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    run_results = {
        "metadata": {"generated_at": "2026-12-20T00:36:40.123456Z"},
        "results": [
            {
                "unique_id": (
                    "test.tt_stats.assert_int_player_overrides_valid.5f1c2a3b"
                ),
                "status": "fail",
                "failures": 2,
            },
            {"unique_id": "model.tt_stats.int_player_identity", "status": "skipped"},
            {"unique_id": "model.tt_stats.dim_players", "status": "skipped"},
            {"unique_id": "test.tt_stats.warn_x.abc", "status": "warn", "failures": 3},
            {"unique_id": "model.tt_stats.ttbl__dim_players", "status": "success"},
        ],
    }
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(json.dumps(run_results), encoding="utf-8")

    client = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    for path in ("/", "/done", "/log", "/find"):
        page = client.get(path)
        assert page.status_code == 200
        # Only the freshness banner; the Health card may list warnings too.
        banner_start = page.text.index('<section class="freshness-bar')
        text = page.text[banner_start : page.text.index("</section>", banner_start)]
        # Red build banner on every page, naming the failed check, not the warning.
        assert "Last dbt build failed" in text
        assert "is-failed" in text
        assert "assert_int_player_overrides_valid" in text
        assert "2 row(s)" in text
        assert "warn_x" not in text
        assert "<strong>2</strong> step(s) were skipped" in text
        assert "2026-12-20 00:36 UTC" in text
        assert "marts.dim_players" in text
        # The wrong ID is called out by ID and player, not shown as "waiting";
        # the undone wrong ID is not flagged at all.
        assert "Wrong ITTF ID" in text
        assert "99999999" in text
        assert "ttbl:ttbl-unmatched-1" in text
        assert "88888888" not in text
        assert "1 WTT ID(s) waiting for fetch" in text
        # Text and copy button name the same command.
        assert "then run <code>make refresh-all</code>" in text
        assert 'data-copy="make refresh-all"' in text
        assert "make rebuild-all" not in text

    # Queues never show a calm green 0 when their data is missing.
    r_fix = client.get("/")
    assert "Not checked" in r_fix.text
    assert "Player link checks could not run because the last dbt build failed" in (
        r_fix.text
    )
    assert "Profiles could not be listed" in r_fix.text
    assert "No players missing hand, grip, or style." not in r_fix.text
    assert "1 check(s) could not run" in r_fix.text
    assert "0 flagged match score warnings" not in r_fix.text
    assert "Sponsors could not be checked because staging_wtt.stg_match_details" in (
        r_fix.text
    )
    assert "All senior WTT events have a table sponsor" not in r_fix.text

    # The Done row of the wrong ID carries its own red label.
    r_done = client.get("/done")
    assert "Wrong ITTF ID · WTT has no such player" in r_done.text
    assert "Waiting for fetch · make refresh-all" in r_done.text


@pytest.mark.usefixtures("_review_ui_schemas")
def test_review_ui_before_first_build_never_shows_a_green_zero(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """No mart_metadata yet: yellow "Not built yet", queues say Not checked."""
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    client = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=tmp_path / "absent_run_results.json",
        snapshot_path=tmp_path / "snapshot.json",
    )
    text = client.get("/").text
    assert "Not built yet" in text
    assert "Last dbt build failed" not in text
    assert "Profiles could not be listed" in text
    assert "No players missing hand, grip, or style." not in text
    assert "All senior WTT events have a table sponsor" not in text


@pytest.mark.usefixtures("_review_ui_schemas")
def test_review_ui_banner_stays_calm_after_a_clean_build(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """A clean run with all views present shows no failure banner or red notes."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_warehouse(db_connection, built_at=built_at, sample_dob=date(1997, 9, 14))
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps(
            {
                "metadata": {"generated_at": built_at.isoformat()},
                "results": [
                    {"unique_id": "test.tt_stats.ok.abc", "status": "pass"},
                    {"unique_id": "test.tt_stats.w.abc", "status": "warn"},
                ],
            }
        ),
        encoding="utf-8",
    )
    client = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=tmp_path / "snapshot.json",
    )
    text = client.get("/").text
    assert "Last dbt build failed" not in text
    assert "is-failed" not in text
    assert "Wrong ITTF ID" not in text
    assert "Profiles could not be listed" not in text


@pytest.mark.usefixtures("_review_ui_schemas")
def test_review_ui_loads_slow_health_queries_only_on_the_health_tab(
    db_connection: Connection[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """To fix skips the slow health queries; the Health tab runs them."""
    calls: list[str] = []
    real_live = review_data._fetch_live_matches
    real_failures = review_data._fetch_active_failures

    def _live(*a: Any, **k: Any) -> Any:
        calls.append("live")
        return real_live(*a, **k)

    def _failures(*a: Any, **k: Any) -> Any:
        calls.append("failures")
        return real_failures(*a, **k)

    monkeypatch.setattr(review_data, "_fetch_live_matches", _live)
    monkeypatch.setattr(review_data, "_fetch_active_failures", _failures)

    _seed_warehouse(
        db_connection,
        built_at=datetime.now(UTC) - timedelta(minutes=10),
        sample_dob=date(1997, 9, 14),
    )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    client = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=tmp_path / "absent_run_results.json",
        snapshot_path=tmp_path / "snapshot.json",
    )

    for url in ("/", "/?section=identity", "/?section=profiles"):
        page = client.get(url)
        assert page.status_code == 200
        assert "<h2>Pipeline (read only)</h2>" not in page.text
        # No fake count on the tab pill when health was not checked.
        assert re.search(r"Pipeline \(read only\)\s*</a>", page.text)
    assert calls == []

    health = client.get("/?section=health")
    assert health.status_code == 200
    assert "<h2>Pipeline (read only)</h2>" in health.text
    assert "live" in calls
    assert re.search(
        r'Pipeline \(read only\) <span class="count">\d+</span>', health.text
    )
