"""Integration tests for Step 6 score, format, sponsor, and dismissal actions."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection
from starlette.testclient import TestClient

from tt_stats.corrections import list_corrections, save_correction
from tt_stats.review_ui import ReviewUIConfig, SecurityConfig, create_app

pytestmark = pytest.mark.integration

_TEMP_SCHEMAS = (
    "staging_ttbl",
    "staging_ttbl_damen",
    "staging_tleague",
    "staging_ettu",
    "staging_wtt",
    "marts_wtt",
    "marts",
)


@pytest.fixture
def _step6_schemas(db_connection: Connection[Any]) -> Iterator[None]:
    """Create minimal dbt-like schemas for Step 6 integration testing."""
    for schema in _TEMP_SCHEMAS:
        db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
        db_connection.execute(f"CREATE SCHEMA {schema};")
    try:
        yield
    finally:
        for schema in _TEMP_SCHEMAS:
            db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def _seed_step6_warehouse(conn: Connection[Any], *, built_at: datetime) -> None:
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
        CREATE TABLE staging_ttbl.stg_ttbl__rubbers (
            rubber_id text PRIMARY KEY,
            match_id text NOT NULL,
            rubber_index integer NOT NULL,
            discipline text NOT NULL,
            game_state text NOT NULL,
            home_player_1_id text,
            away_player_1_id text
        );
        CREATE TABLE staging_ttbl_damen.stg_ttbl_damen__rubbers (
            rubber_id text PRIMARY KEY,
            meeting_id text NOT NULL,
            rubber_index integer NOT NULL,
            discipline text NOT NULL,
            game_state text NOT NULL,
            home_player_1_id text,
            away_player_1_id text,
            home_wo boolean NOT NULL DEFAULT FALSE,
            guest_wo boolean NOT NULL DEFAULT FALSE,
            home_penalty boolean NOT NULL DEFAULT FALSE,
            guest_penalty boolean NOT NULL DEFAULT FALSE
        );
        CREATE TABLE staging_tleague.stg_tleague__rubbers (
            rubber_id text PRIMARY KEY,
            tie_id text NOT NULL,
            rubber_number integer NOT NULL,
            discipline text NOT NULL,
            game_state text NOT NULL,
            home_player_1_id text,
            away_player_1_id text
        );
        CREATE TABLE staging_ettu.stg_ettu__rubbers (
            rubber_id text PRIMARY KEY,
            tie_id text NOT NULL,
            rubber_ordinal integer NOT NULL,
            discipline text NOT NULL,
            game_state text NOT NULL,
            home_player_1_id text,
            away_player_1_id text,
            is_walkover boolean NOT NULL DEFAULT FALSE
        );
        """
    )
    conn.execute("INSERT INTO marts.mart_metadata VALUES (%s);", (built_at,))
    conn.execute(
        """
        INSERT INTO marts_wtt.dim_events VALUES
            (1, 5001, 'WTT Contender Missing 2026', '2026-02-01', 'DHS', NULL),
            (2, 5002, 'WTT Smash Covered 2026', '2026-03-01', 'DHS', 'Butterfly');
        INSERT INTO staging_wtt.stg_match_details VALUES
            (5001, 'TTEMSINGLES-----------FNL-000100----------',
             'Alice A', 'Bob B', '3-1'),
            (5002, 'TTEWSINGLES-----------SFNL000100----------',
             'Cara C', 'Dana D', '3-2');
        INSERT INTO marts_wtt.fct_senior_singles_matches VALUES (1, 101), (2, 102);
        INSERT INTO marts.dim_events VALUES
            (1, 'wtt', '5001', 'WTT Contender Missing 2026', 'Contender',
             2026, '2026-02-01', 'DHS', NULL, 12),
            (2, 'wtt', '5002', 'WTT Smash Covered 2026', 'Smash',
             2026, '2026-03-01', 'DHS', 'Butterfly', 40);
        INSERT INTO marts.dim_matches VALUES
            (101, 1, 'wtt', '5001',
             'TTEMSINGLES-----------FNL-000100----------', 900101,
             'singles', FALSE, 'F', FALSE, '2026-02-02 12:00:00', 'OFFICIAL'),
            (102, 2, 'wtt', '5002',
             'TTEWSINGLES-----------SFNL000100----------', 900102,
             'singles', FALSE, 'SF', FALSE, '2026-03-02 14:00:00', 'OFFICIAL'),
            (103, 1, 'wtt', '5001',
             'TTEMTEAM--------------FNL-000100----------', 900103,
             'team', FALSE, 'F', FALSE, '2026-02-02 15:00:00', 'OFFICIAL'),
            (201, 1, 'ttbl', '2025-2026', 'ttbl-rub-1', NULL,
             'singles', TRUE, NULL, FALSE, '2026-02-03 18:00:00', 'Finished');
        INSERT INTO marts.fct_senior_singles_matches VALUES
            (101, 'wtt', 10, 11, 'Alice A', 'Bob B', '3-1'),
            (102, 'wtt', 12, 13, 'Cara C', 'Dana D', '3-2'),
            (201, 'ttbl', 20, 21, 'Max M', 'Lukas L', '3-0');
        INSERT INTO staging_ttbl.stg_ttbl__rubbers VALUES
            ('ttbl-rub-1', 'tie-100', 1, 'singles', 'Finished', 'p1', 'p2'),
            ('ttbl-rub-2', 'tie-100', 2, 'singles', 'Finished', 'p3', 'p4'),
            ('ttbl-rub-dbl', 'tie-100', 5, 'doubles', 'Finished', 'p1', 'p2'),
            ('ttbl-rub-sched', 'tie-101', 1, 'singles', 'Scheduled', 'p1', 'p2');
        INSERT INTO staging_ttbl_damen.stg_ttbl_damen__rubbers VALUES
            ('damen-rub-wo', 'meet-1', 1, 'singles', 'Finished', 'f1', 'f2',
             TRUE, FALSE, FALSE, FALSE),
            ('damen-rub-unassigned', 'meet-1', 2, 'singles', 'Finished', NULL, 'f2',
             FALSE, FALSE, FALSE, FALSE);
        INSERT INTO staging_tleague.stg_tleague__rubbers VALUES
            ('tl-tie-1:1', 'tl-tie-1', 1, 'singles', 'Finished', NULL, 't2');
        INSERT INTO staging_ettu.stg_ettu__rubbers VALUES
            ('ettu-wo', 'ettu-t1', 1, 'singles', 'Finished', 'e1', 'e2', TRUE),
            ('ettu-unassigned', 'ettu-t1', 2, 'singles', 'Finished', NULL, 'e2', FALSE);
        """
    )


def _write_step6_manifest(tmp_path: Path) -> Path:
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
            "model.tt_stats.stg_ttbl__rubbers": {
                "resource_type": "model",
                "name": "stg_ttbl__rubbers",
                "schema": "staging_ttbl",
            },
            "model.tt_stats.stg_ttbl_damen__rubbers": {
                "resource_type": "model",
                "name": "stg_ttbl_damen__rubbers",
                "schema": "staging_ttbl_damen",
            },
            "model.tt_stats.stg_tleague__rubbers": {
                "resource_type": "model",
                "name": "stg_tleague__rubbers",
                "schema": "staging_tleague",
            },
            "model.tt_stats.stg_ettu__rubbers": {
                "resource_type": "model",
                "name": "stg_ettu__rubbers",
                "schema": "staging_ettu",
            },
            "test.tt_stats.assert_ttbl_match_score_overrides_valid": {
                "resource_type": "test",
                "name": "assert_ttbl_match_score_overrides_valid",
                "test_metadata": {
                    "name": "match_score_overrides_valid",
                    "kwargs": {
                        "model": "ref('ttbl_match_score_overrides')",
                        "staging_rubbers_model": "stg_ttbl__rubbers",
                        "tie_id_column": "match_id",
                        "rubber_ordinal_column": "rubber_index",
                        "unassigned_player_policy": "ignore",
                        "check_finished": True,
                    },
                },
            },
            "test.tt_stats.assert_int_ttbl_senior_singles_result_consistency": {
                "resource_type": "test",
                "name": "assert_int_ttbl_senior_singles_result_consistency",
                "test_metadata": {
                    "name": "senior_singles_result_consistency",
                    "kwargs": {
                        "model": "ref('int_ttbl_senior_singles')",
                        "expected_winning_games": 3,
                    },
                },
            },
            "test.tt_stats.not_null_int_ttbl_senior_singles_winner_side": {
                "resource_type": "test",
                "name": "not_null_int_ttbl_senior_singles_winner_side",
                "test_metadata": {
                    "name": "not_null",
                    "kwargs": {
                        "model": "ref('int_ttbl_senior_singles')",
                        "column_name": "winner_side",
                    },
                },
            },
            "test.tt_stats.accepted_values_ttbl_games_valid": {
                "resource_type": "test",
                "name": "accepted_values_ttbl_games_valid",
                "test_metadata": {
                    "name": "accepted_values",
                    "kwargs": {
                        "model": "ref('int_ttbl_senior_singles_games')",
                        "column_name": "is_valid_game_score",
                        "values": [True],
                    },
                },
            },
            "test.tt_stats.assert_ttbl_damen_match_score_overrides_valid": {
                "resource_type": "test",
                "name": "assert_ttbl_damen_match_score_overrides_valid",
                "test_metadata": {
                    "name": "match_score_overrides_valid",
                    "kwargs": {
                        "model": "ref('ttbl_damen_match_score_overrides')",
                        "staging_rubbers_model": "stg_ttbl_damen__rubbers",
                        "tie_id_column": "meeting_id",
                        "rubber_ordinal_column": "rubber_index",
                        "unassigned_player_policy": "disallow_all",
                        "check_finished": True,
                        "default_result_code_sql": (
                            "case "
                            "when r.home_wo or r.guest_wo then 'WO' "
                            "when r.home_penalty or r.guest_penalty then 'DSQ' "
                            "else 'PLAYED' end"
                        ),
                    },
                },
            },
            "test.tt_stats.assert_tleague_match_score_overrides_valid": {
                "resource_type": "test",
                "name": "assert_tleague_match_score_overrides_valid",
                "test_metadata": {
                    "name": "match_score_overrides_valid",
                    "kwargs": {
                        "model": "ref('tleague_match_score_overrides')",
                        "staging_rubbers_model": "stg_tleague__rubbers",
                        "tie_id_column": "tie_id",
                        "rubber_ordinal_column": "rubber_number",
                        "unassigned_player_policy": "disallow_non_default",
                        "check_finished": True,
                    },
                },
            },
            "test.tt_stats.assert_int_tleague_senior_singles_result_consistency": {
                "resource_type": "test",
                "name": "assert_int_tleague_senior_singles_result_consistency",
                "test_metadata": {
                    "name": "senior_singles_result_consistency",
                    "kwargs": {
                        "model": "ref('int_tleague_senior_singles')",
                        "require_defaulting_side_without_winner": True,
                    },
                },
            },
            "test.tt_stats.assert_ettu_match_score_overrides_valid": {
                "resource_type": "test",
                "name": "assert_ettu_match_score_overrides_valid",
                "test_metadata": {
                    "name": "match_score_overrides_valid",
                    "kwargs": {
                        "model": "ref('ettu_match_score_overrides')",
                        "staging_rubbers_model": "stg_ettu__rubbers",
                        "tie_id_column": "tie_id",
                        "rubber_ordinal_column": "rubber_ordinal",
                        "default_result_code_sql": (
                            "case when r.is_walkover then 'WO' else 'PLAYED' end"
                        ),
                    },
                },
            },
            "test.tt_stats.warn_int_ttbl_senior_singles_suspected_defaults": {
                "resource_type": "test",
                "name": "warn_int_ttbl_senior_singles_suspected_defaults",
                "compiled_code": (
                    "SELECT 'ttbl-rub-1' AS rubber_id, 'tie-100' AS match_id, "
                    "'Max M' AS p1_player_name, 'Lukas L' AS p2_player_name, "
                    "'3-0' AS overall_score_raw "
                    "WHERE NOT EXISTS ("
                    "  SELECT 1 FROM corrections.dismissal AS d "
                    "  WHERE d.status = 'active' "
                    "    AND d.check_name = 'senior_singles_suspected_defaults' "
                    "    AND d.source_system = 'ttbl' "
                    "    AND d.item_key = 'ttbl-rub-1'"
                    ")"
                ),
                "config": {
                    "meta": {
                        "review_ui": {
                            "tab": "scores",
                            "check_name": "senior_singles_suspected_defaults",
                            "source_system": "ttbl",
                            "key_columns": ["rubber_id"],
                        }
                    }
                },
            },
            "test.tt_stats.warn_stg_ttbl_sets_non_standard_scores": {
                "resource_type": "test",
                "name": "warn_stg_ttbl_sets_non_standard_scores",
                "compiled_code": (
                    "SELECT 'ttbl-rub-dbl' AS rubber_id, 4 AS set_number, "
                    "11 AS home_points, 14 AS away_points "
                    "WHERE NOT EXISTS ("
                    "  SELECT 1 FROM corrections.dismissal AS d "
                    "  WHERE d.status = 'active' "
                    "    AND d.check_name = 'non_standard_set_scores' "
                    "    AND d.source_system = 'ttbl' "
                    "    AND d.item_key = 'ttbl-rub-dbl|4'"
                    ")"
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
    return manifest_path


def _make_client(
    conn: Connection[Any],
    *,
    manifest_path: Path,
    run_results_path: Path,
    snapshot_path: Path,
) -> tuple[TestClient, SecurityConfig]:
    @contextmanager
    def _conn_factory() -> Iterator[Connection[Any]]:
        yield conn

    sec = SecurityConfig(host="127.0.0.1", port=8505, require_token=True)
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
    return client, sec


def _post(
    client: TestClient,
    sec: SecurityConfig,
    path: str,
    data: dict[str, str],
) -> Any:
    return client.post(
        path,
        data={"_csrf": sec.csrf_token, **data},
        headers={"Origin": "http://127.0.0.1:8505"},
        follow_redirects=False,
    )


@pytest.mark.usefixtures("_step6_schemas")
def test_step6_sponsors_league_wtt_scores_formats_and_undo_redo(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """End-to-end Step 6 flows across To fix, Find, and Done."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step6_warehouse(db_connection, built_at=built_at)

    manifest_path = _write_step6_manifest(tmp_path)
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps({"metadata": {"generated_at": built_at.isoformat()}, "results": []}),
        encoding="utf-8",
    )
    snap = tmp_path / "snapshot.json"
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    # 1. To fix shows quick WO/RET/DSQ/INJ + Verified PLAYED on singles row,
    #    Doubles: not rated, dismiss only on doubles row, and inline Sponsor form!
    home = client.get("/")
    assert home.status_code == 200
    assert "Match was played" in home.text
    assert "Doubles: not rated, dismiss only" in home.text
    assert "WTT Contender Missing 2026" in home.text

    # 2. Event Sponsor save -> clears pending queue, supports edit/undo/redo,
    #    and preserves gemini_youtube provenance on ball/note-only edits.
    r_sp = _post(
        client,
        sec,
        "/actions/sponsor/save",
        {
            "event_id": "5001",
            "table_sponsor": "DHS",
            "ball_sponsor": "DHS",
            "note": "Checked broadcast",
            "next": "/?section=sponsors",
        },
    )
    assert r_sp.status_code == 303
    sp_page = client.get(r_sp.headers["location"]).text
    assert "Saved sponsors for WTT event 5001" in sp_page
    assert "WTT Contender Missing 2026" not in sp_page
    assert snap.exists()

    # Preserve gemini_youtube when editing only note on a gemini_youtube row.
    gem = save_correction(
        db_connection,
        "event_sponsor",
        {
            "event_id": 5002,
            "table_sponsor": "Butterfly",
            "table_sponsor_source": "gemini_youtube",
            "note": "auto",
        },
        snapshot_path=snap,
    )
    r_sp_edit = _post(
        client,
        sec,
        "/actions/sponsor/edit",
        {
            "correction_id": str(gem.correction_id),
            "table_sponsor": "Butterfly",
            "ball_sponsor": "DHS",
            "note": "added ball sponsor",
            "next": "/done?table=event_sponsor",
        },
    )
    assert (
        "Updated sponsors for WTT event 5002"
        in client.get(r_sp_edit.headers["location"]).text
    )
    sp5002 = next(
        r
        for r in list_corrections(db_connection, "event_sponsor", status="active")
        if int(r["event_id"]) == 5002
    )
    assert sp5002["table_sponsor_source"] == "gemini_youtube"

    # Reject unknown WTT event ID.
    r_sp_bad = _post(
        client,
        sec,
        "/actions/sponsor/save",
        {"event_id": "999999", "table_sponsor": "DHS", "next": "/"},
    )
    assert (
        "not found in marts_wtt.dim_events"
        in client.get(r_sp_bad.headers["location"]).text
    )

    # 3. League score override quick WO -> auto-populates tie_id & rubber_ordinal.
    r_wo = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-1",
            "result_code": "WO",
            "next": "/?section=scores",
        },
    )
    assert r_wo.status_code == 303
    wo_html = client.get(r_wo.headers["location"]).text
    assert "Saved score override for ttbl:ttbl-rub-1" in wo_html
    assert "Saved: WO" in wo_html
    lg_rows = list_corrections(db_connection, "league_match_score", status="active")
    assert len(lg_rows) == 1
    assert lg_rows[0]["tie_id"] == "tie-100"
    assert lg_rows[0]["rubber_ordinal"] == 1
    wo_cid = int(lg_rows[0]["correction_id"])

    # Symmetric guard: cannot dismiss suspected default while WO is active!
    r_sym_dis = _post(
        client,
        sec,
        "/actions/score/dismiss",
        {
            "check_name": "senior_singles_suspected_defaults",
            "source_system": "ttbl",
            "item_key": "ttbl-rub-1",
            "next": "/?section=scores",
        },
    )
    assert (
        "active default-result override exists"
        in client.get(r_sym_dis.headers["location"]).text
    )

    # Reject doubles rubber, Scheduled rubber, unassigned-player policies, and
    # TTBL Damen upstream WO + game_scores.
    r_dbl_err = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-dbl",
            "results_game_scores": "OMIT",
            "note": "try doubles override",
            "next": "/?section=scores",
        },
    )
    assert "Only singles rubbers" in client.get(r_dbl_err.headers["location"]).text

    r_sched_err = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-sched",
            "result_code": "WO",
            "next": "/?section=scores",
        },
    )
    assert "is not Finished" in client.get(r_sched_err.headers["location"]).text

    r_damen_un = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl_damen",
            "match_key": "damen-rub-unassigned",
            "result_code": "WO",
            "next": "/?section=scores",
        },
    )
    assert "unassigned player(s)" in client.get(r_damen_un.headers["location"]).text

    r_damen_wo_gs = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl_damen",
            "match_key": "damen-rub-wo",
            "results_game_scores": "11-5,11-6,11-7",
            "note": "forgot result_code",
            "next": "/?section=scores",
        },
    )
    assert (
        "must be blank for default result WO"
        in client.get(r_damen_wo_gs.headers["location"]).text
    )

    # T.League disallow_non_default: rejects PLAYED on unassigned, allows WO!
    r_tl_played = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "tleague",
            "match_key": "tl-tie-1:1",
            "result_code": "PLAYED",
            "note": "try played",
            "next": "/?section=scores",
        },
    )
    assert "Non-default override" in client.get(r_tl_played.headers["location"]).text

    r_tl_wo = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "tleague",
            "match_key": "tl-tie-1:1",
            "result_code": "WO",
            "next": "/?section=scores",
        },
    )
    assert (
        "Saved score override for tleague:tl-tie-1:1"
        in client.get(r_tl_wo.headers["location"]).text
    )

    # Dismiss the doubles non_standard_set_scores warning -> clears from To fix!
    r_dis_dbl = _post(
        client,
        sec,
        "/actions/score/dismiss",
        {
            "check_name": "non_standard_set_scores",
            "source_system": "ttbl",
            "item_key": "ttbl-rub-dbl|4",
            "note": "Verified doubles set score",
            "next": "/?section=scores",
        },
    )
    dis_html = client.get(r_dis_dbl.headers["location"]).text
    assert "Dismissed non_standard_set_scores for ttbl:ttbl-rub-dbl|4" in dis_html
    assert "Doubles: not rated, dismiss only" not in dis_html
    assert "ttbl-rub-dbl" not in client.get("/?section=scores").text

    # Edit league_match_score on Done (rejects blank note, accepts valid edit).
    r_lg_blank = _post(
        client,
        sec,
        "/actions/league-score/edit",
        {
            "correction_id": str(wo_cid),
            "result_code": "WO",
            "note": "  ",
            "next": "/done?table=league_match_score",
        },
    )
    assert (
        "non-empty note is required" in client.get(r_lg_blank.headers["location"]).text
    )

    r_lg_edit = _post(
        client,
        sec,
        "/actions/league-score/edit",
        {
            "correction_id": str(wo_cid),
            "result_code": "RET",
            "overall_scores": "2-1",
            "note": "Confirmed retirement in set 4",
            "next": "/done?table=league_match_score",
        },
    )
    assert (
        "Updated score override for ttbl:ttbl-rub-1"
        in client.get(r_lg_edit.headers["location"]).text
    )

    # Undo league_match_score, dismiss Verified PLAYED, then Redo must fail!
    active_rub1_cid = int(
        next(
            r["correction_id"]
            for r in list_corrections(
                db_connection, "league_match_score", status="active"
            )
            if r["match_key"] == "ttbl-rub-1"
        )
    )
    r_lg_undo = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "league_match_score",
            "correction_id": str(active_rub1_cid),
            "next": "/done?table=league_match_score&status=all",
        },
    )
    assert "Undone: League score" in client.get(r_lg_undo.headers["location"]).text

    r_vp = _post(
        client,
        sec,
        "/actions/score/dismiss",
        {
            "check_name": "senior_singles_suspected_defaults",
            "source_system": "ttbl",
            "item_key": "ttbl-rub-1",
            "next": "/?section=scores",
        },
    )
    assert (
        "Dismissed senior_singles_suspected_defaults"
        in client.get(r_vp.headers["location"]).text
    )

    r_lg_redo_blocked = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "league_match_score",
            "correction_id": str(active_rub1_cid),
            "next": "/done?table=league_match_score&status=all",
        },
    )
    assert (
        "is already marked as played"
        in client.get(r_lg_redo_blocked.headers["location"]).text
    )

    # 4. WTT match score save, edit, undo, redo (normalizes spaces, rejects OMIT).
    r_wtt_omit = _post(
        client,
        sec,
        "/actions/wtt-score/save",
        {
            "event_id": "5001",
            "document_code": "TTEMSINGLES-----------FNL-000100----------",
            "results_game_scores": "OMIT",
            "note": "bad omit",
            "next": "/find?scope=matches&q=Alice",
        },
    )
    assert "comma-separated scores" in client.get(r_wtt_omit.headers["location"]).text

    r_wtt_sc = _post(
        client,
        sec,
        "/actions/wtt-score/save",
        {
            "event_id": "5001",
            "document_code": "TTEMSINGLES-----------FNL-000100----------",
            "overall_scores": "3-1",
            "results_game_scores": "11-7, 9-11, 11-5, 11-8, 0-0",
            "note": "Verified box score",
            "next": "/find?scope=matches&q=Alice",
        },
    )
    assert "Saved WTT score override" in client.get(r_wtt_sc.headers["location"]).text
    wtt_sc_row = list_corrections(db_connection, "wtt_match_score", status="active")[0]
    assert wtt_sc_row["results_game_scores"] == "11-7,9-11,11-5,11-8,0-0"

    r_wtt_sc_edit = _post(
        client,
        sec,
        "/actions/wtt-score/edit",
        {
            "correction_id": str(wtt_sc_row["correction_id"]),
            "overall_scores": "0-3 wo",
            "results_game_scores": "",
            "note": "Actually walkover",
            "next": "/done?table=wtt_match_score",
        },
    )
    assert (
        "Updated WTT score override"
        in client.get(r_wtt_sc_edit.headers["location"]).text
    )
    updated_wtt_sc = list_corrections(
        db_connection, "wtt_match_score", status="active"
    )[0]
    assert updated_wtt_sc["overall_scores"] == "0-3 WO"

    # 5. WTT match format save, scope conflict detection, edit, undo, redo.
    r_fmt = _post(
        client,
        sec,
        "/actions/format/save",
        {
            "event_id": "5001",
            "discipline": "singles",
            "is_team_rubber": "false",
            "round_code": "F",
            "match_format": "best_of_7",
            "scoring_rule": "games_won",
            "note": "Final is Bo7",
            "next": "/find?scope=events&q=Contender",
        },
    )
    assert (
        "Saved WTT format override ev_5001_indiv_singles_f"
        in client.get(r_fmt.headers["location"]).text
    )
    fmt_row = list_corrections(db_connection, "wtt_match_format", status="active")[0]
    assert fmt_row["best_of"] == 7
    assert fmt_row["scheduled_games"] is None

    # Duplicate scope under a different override_id rejected cleanly.
    r_fmt_dup = _post(
        client,
        sec,
        "/actions/format/save",
        {
            "override_id": "custom_dup_scope",
            "event_id": "5001",
            "discipline": "singles",
            "is_team_rubber": "false",
            "round_code": "F",
            "match_format": "best_of_5",
            "scoring_rule": "games_won",
            "note": "duplicate scope",
            "next": "/done?table=wtt_match_format",
        },
    )
    assert (
        "already covers that exact scope"
        in client.get(r_fmt_dup.headers["location"]).text
    )

    # Edit format to fixed_4_games -> auto-switches best_of=None, scheduled_games=4.
    r_fmt_edit = _post(
        client,
        sec,
        "/actions/format/edit",
        {
            "correction_id": str(fmt_row["correction_id"]),
            "discipline": "singles",
            "is_team_rubber": "false",
            "round_code": "F",
            "match_format": "fixed_4_games",
            "scoring_rule": "points_won",
            "note": "Fixed 4 games test",
            "next": "/done?table=wtt_match_format",
        },
    )
    assert (
        "Updated WTT format override" in client.get(r_fmt_edit.headers["location"]).text
    )
    fmt_after = list_corrections(db_connection, "wtt_match_format", status="active")[0]
    assert fmt_after["best_of"] is None
    assert fmt_after["scheduled_games"] == 4
    assert fmt_after["scoring_rule"] == "points_won"

    # Undo then Redo on wtt_match_format succeeds cleanly!
    r_fmt_undo = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "wtt_match_format",
            "correction_id": str(fmt_after["correction_id"]),
            "next": "/done?table=wtt_match_format&status=all",
        },
    )
    assert "Undone: WTT format" in client.get(r_fmt_undo.headers["location"]).text
    r_fmt_redo = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "wtt_match_format",
            "correction_id": str(fmt_after["correction_id"]),
            "next": "/done?table=wtt_match_format&status=all",
        },
    )
    assert "Redone: WTT format" in client.get(r_fmt_redo.headers["location"]).text


@pytest.mark.usefixtures("_step6_schemas")
def test_step6_post_csrf_origin_and_open_redirect_guards(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Every Step 6 POST route enforces CSRF, Origin, and safe local redirects."""
    built_at = datetime.now(UTC) - timedelta(minutes=5)
    _seed_step6_warehouse(db_connection, built_at=built_at)
    manifest_path = _write_step6_manifest(tmp_path)
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text("{}", encoding="utf-8")
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=tmp_path / "snapshot.json",
    )

    step6_paths = (
        "/actions/sponsor/save",
        "/actions/sponsor/edit",
        "/actions/league-score/save",
        "/actions/league-score/edit",
        "/actions/wtt-score/save",
        "/actions/wtt-score/edit",
        "/actions/format/save",
        "/actions/format/edit",
        "/actions/score/dismiss",
        "/actions/score/save-all",
    )
    for path in step6_paths:
        no_csrf = client.post(
            path,
            data={"next": "/"},
            headers={"Origin": "http://127.0.0.1:8505"},
            follow_redirects=False,
        )
        assert no_csrf.status_code == 403

        bad_origin = client.post(
            path,
            data={"_csrf": sec.csrf_token, "next": "/"},
            headers={"Origin": "https://evil.example"},
            follow_redirects=False,
        )
        assert bad_origin.status_code == 403

    redir = _post(
        client,
        sec,
        "/actions/sponsor/save",
        {"event_id": "5001", "next": "https://evil.example/steal"},
    )
    assert redir.status_code == 303
    assert redir.headers["location"].startswith("/?")
    assert "evil.example" not in redir.headers["location"]


@pytest.mark.usefixtures("_step6_schemas")
def test_step6_blind_review_regressions(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Cover every blocker and important invariant from the blind Step 6 review."""
    built_at = datetime.now(UTC) - timedelta(minutes=5)
    _seed_step6_warehouse(db_connection, built_at=built_at)
    manifest_path = _write_step6_manifest(tmp_path)
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text("{}", encoding="utf-8")
    snap = tmp_path / "snapshot.json"
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    # Blocker 1: fresh wtt_match_format save MUST NOT overwrite another event's ID.
    r_f1 = _post(
        client,
        sec,
        "/actions/format/save",
        {
            "override_id": "shared_rule_id",
            "event_id": "5001",
            "discipline": "singles",
            "match_format": "best_of_7",
            "scoring_rule": "games_won",
            "note": "Event 5001 rule",
            "next": "/find?scope=events&q=Contender",
        },
    )
    assert "Saved WTT format override" in client.get(r_f1.headers["location"]).text

    r_f2 = _post(
        client,
        sec,
        "/actions/format/save",
        {
            "override_id": "shared_rule_id",
            "event_id": "5002",
            "discipline": "singles",
            "match_format": "best_of_5",
            "scoring_rule": "games_won",
            "note": "Attempt overwrite on 5002",
            "next": "/find?scope=events&q=Smash",
        },
    )
    assert "already uses override_id" in client.get(r_f2.headers["location"]).text
    active_fmts = list_corrections(db_connection, "wtt_match_format", status="active")
    assert len(active_fmts) == 1
    assert int(active_fmts[0]["event_id"]) == 5001

    # Important 6: Find -> Events displays active format override with Undo/Edit.
    ev_find_html = client.get("/find?scope=events&q=Contender").text
    assert "Undo format" in ev_find_html
    assert "best_of_7" in ev_find_html

    # Blocker 5: Find -> Matches hides WTT score/format forms on discipline='team'.
    team_html = client.get("/find?scope=matches&q=TTEMTEAM").text
    assert "Team tie (select individual rubber)" in team_html
    assert "Add format fix" not in team_html

    # Blocker 2: PLAYED override on suspected_defaults does NOT falsely hide actions.
    save_correction(
        db_connection,
        "league_match_score",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-1",
            "tie_id": "tie-100",
            "rubber_ordinal": 1,
            "overall_scores": "3-0",
            "results_game_scores": "11-5,11-0,11-0",
            "result_code": "PLAYED",
            "note": "Fixed set 1 typo",
        },
        snapshot_path=snap,
    )
    scores_html = client.get("/?section=scores").text
    assert "Match was played" in scores_html
    assert "Current fix:" in scores_html
    assert 'value="11-5,11-0,11-0"' in scores_html

    # Blocker 4: Redo rejects a reverted league_match_score with stale tie_id.
    stale = save_correction(
        db_connection,
        "league_match_score",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-2",
            "tie_id": "wrong-tie",
            "rubber_ordinal": 9,
            "result_code": "WO",
            "note": "stale row",
        },
        snapshot_path=snap,
    )
    _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "league_match_score",
            "correction_id": str(stale.correction_id),
            "next": "/done",
        },
    )
    r_stale_redo = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "league_match_score",
            "correction_id": str(stale.correction_id),
            "next": "/done",
        },
    )
    assert "does not match staging" in client.get(r_stale_redo.headers["location"]).text

    # Blocker 6: Future league #5 (ettu) defaults to disallow_all AND uses dynamic
    # default_result_code_sql (is_walkover -> WO) without hardcoding home_wo.
    r_ettu_un = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ettu",
            "match_key": "ettu-unassigned",
            "result_code": "WO",
            "note": "try unassigned on ettu",
            "next": "/?section=scores",
        },
    )
    assert "unassigned player(s)" in client.get(r_ettu_un.headers["location"]).text

    r_ettu_wo_gs = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ettu",
            "match_key": "ettu-wo",
            "results_game_scores": "11-5,11-6,11-7",
            "note": "should detect upstream WO",
            "next": "/?section=scores",
        },
    )
    assert (
        "must be blank for default result WO"
        in client.get(r_ettu_wo_gs.headers["location"]).text
    )

    # Important 1: Oversized ints & score tokens return 303 errors, never HTTP 500.
    r_big_ev = _post(
        client,
        sec,
        "/actions/sponsor/save",
        {"event_id": "9999999999999999999999", "table_sponsor": "DHS", "next": "/"},
    )
    assert r_big_ev.status_code == 303
    assert "between 1 and" in client.get(r_big_ev.headers["location"]).text

    r_big_cid = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "event_sponsor",
            "correction_id": "9999999999999999999999",
            "next": "/done",
        },
    )
    assert r_big_cid.status_code == 303
    assert "Invalid correction ID" in client.get(r_big_cid.headers["location"]).text

    r_big_sc = _post(
        client,
        sec,
        "/actions/wtt-score/save",
        {
            "event_id": "5001",
            "document_code": "TTEMSINGLES-----------FNL-000100----------",
            "overall_scores": "99999-0",
            "note": "too big",
            "next": "/find",
        },
    )
    assert r_big_sc.status_code == 303
    assert "32767" in client.get(r_big_sc.headers["location"]).text

    # Important 2: Downstream dbt rules block DRAW/NO_SCORE on TTBL, mismatched
    # PLAYED scores, invalid 11pt set scores, and tied 0-0 WO on T.League.
    r_draw = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-2",
            "result_code": "DRAW",
            "overall_scores": "2-2",
            "note": "try draw",
            "next": "/?section=scores",
        },
    )
    assert "DRAW is not allowed" in client.get(r_draw.headers["location"]).text

    r_bad_11pt = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-2",
            "result_code": "PLAYED",
            "overall_scores": "3-0",
            "results_game_scores": "11-10,11-5,11-6",
            "note": "invalid deuce",
            "next": "/?section=scores",
        },
    )
    assert "11-point win-by-2" in client.get(r_bad_11pt.headers["location"]).text

    r_mismatch = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-2",
            "result_code": "PLAYED",
            "overall_scores": "3-1",
            "results_game_scores": "11-5,11-6,11-7",
            "note": "mismatch",
            "next": "/?section=scores",
        },
    )
    assert (
        "does not match derived game" in client.get(r_mismatch.headers["location"]).text
    )

    r_tl_zero = _post(
        client,
        sec,
        "/actions/league-score/save",
        {
            "source_system": "tleague",
            "match_key": "tl-tie-1:1",
            "result_code": "WO",
            "overall_scores": "0-0",
            "note": "tied wo",
            "next": "/?section=scores",
        },
    )
    assert (
        "leaves winner_side/defaulting_side NULL"
        in client.get(r_tl_zero.headers["location"]).text
    )

    # Minor 1: Unchanged edit on legacy event_sponsor (table_sponsor_source=NULL)
    # is a true no-op (zero churn); invalid table_sponsor_source is rejected.
    legacy = save_correction(
        db_connection,
        "event_sponsor",
        {
            "event_id": 5002,
            "table_sponsor": "Butterfly",
            "ball_sponsor": "DHS",
            "table_sponsor_source": None,
            "note": "imported legacy",
        },
        snapshot_path=snap,
    )
    r_noop = _post(
        client,
        sec,
        "/actions/sponsor/edit",
        {
            "correction_id": str(legacy.correction_id),
            "table_sponsor": "Butterfly",
            "ball_sponsor": "DHS",
            "note": "imported legacy",
            "next": "/done?table=event_sponsor",
        },
    )
    assert "No changes needed" in client.get(r_noop.headers["location"]).text

    # Blocker 3: Missing manifest.json fails closed for league scores & dismissals.
    no_man_client, no_man_sec = _make_client(
        db_connection,
        manifest_path=tmp_path / "does_not_exist.json",
        run_results_path=run_results_path,
        snapshot_path=snap,
    )
    r_nm_lg = _post(
        no_man_client,
        no_man_sec,
        "/actions/league-score/save",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-2",
            "result_code": "WO",
            "note": "no manifest",
            "next": "/",
        },
    )
    assert (
        "manifest.json is required"
        in no_man_client.get(r_nm_lg.headers["location"]).text
    )

    r_nm_dis = _post(
        no_man_client,
        no_man_sec,
        "/actions/score/dismiss",
        {
            "check_name": "players_possible_duplicates",
            "source_system": "ttbl",
            "item_key": "unsorted|key",
            "next": "/",
        },
    )
    assert (
        "manifest.json is required"
        in no_man_client.get(r_nm_dis.headers["location"]).text
    )


@pytest.mark.usefixtures("_step6_schemas")
def test_step6_scores_save_all_batch_conflicts_and_large_form(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Scores sticky Update database bar batches WO/RET/dismiss cleanly."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step6_warehouse(db_connection, built_at=built_at)
    manifest_path = _write_step6_manifest(tmp_path)
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps({"metadata": {"generated_at": built_at.isoformat()}, "results": []}),
        encoding="utf-8",
    )
    snap = tmp_path / "snapshot.json"
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    # 1. GET /?section=scores wires radio decisions to #scores-save-all.
    scores_page = client.get("/?section=scores")
    assert scores_page.status_code == 200
    assert scores_page.text.count('id="scores-save-all"') == 1
    assert 'action="/actions/score/save-all"' in scores_page.text
    assert 'action="/actions/score/dismiss"' not in scores_page.text
    assert 'form="scores-save-all" name="s0-action_type"' in scores_page.text
    assert 'value="WO"' in scores_page.text
    assert 'value="RET"' in scores_page.text
    assert 'value="DSQ"' in scores_page.text
    assert 'value="INJ"' in scores_page.text
    assert 'value="dismiss"' in scores_page.text

    # 2. Mixed valid batch: WO + Match was played + non-standard Dismiss save
    #    atomically in one POST with one snapshot export.
    r_ok = _post(
        client,
        sec,
        "/actions/score/save-all",
        {
            "next": "/?section=scores",
            "s0-action_type": "WO",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
            "s0-note": "Confirmed WO",
            "s1-action_type": "dismiss",
            "s1-source_system": "ttbl",
            "s1-check_name": "senior_singles_suspected_defaults",
            "s1-match_key": "ttbl-rub-2",
            "s1-item_key": "ttbl-rub-2",
            "s1-note": "Watched video",
            "s2-action_type": "dismiss",
            "s2-source_system": "ttbl",
            "s2-check_name": "non_standard_set_scores",
            "s2-match_key": "ttbl-rub-2",
            "s2-item_key": "ttbl-rub-2",
            "s2-note": "",
            "s3-action_type": "",
            "s3-source_system": "ttbl",
            "s3-check_name": "senior_singles_suspected_defaults",
            "s3-match_key": "skip-me",
            "s3-item_key": "skip-me",
        },
    )
    assert r_ok.status_code == 303
    ok_html = client.get(r_ok.headers["location"]).text
    assert (
        "Updated database with 3 score checks "
        "(1 marked WO, 1 marked played, 1 dismissed)." in ok_html
    )
    assert snap.exists()
    lg_rows = db_connection.execute(
        """
        SELECT source_system, match_key, result_code, note
        FROM corrections.league_match_score
        WHERE status = 'active';
        """
    ).fetchall()
    assert lg_rows == [
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-1",
            "result_code": "WO",
            "note": "Confirmed WO",
        }
    ]
    dis_rows = db_connection.execute(
        """
        SELECT check_name, source_system, item_key
        FROM corrections.dismissal
        WHERE status = 'active'
        ORDER BY check_name, item_key;
        """
    ).fetchall()
    assert dis_rows == [
        {
            "check_name": "non_standard_set_scores",
            "source_system": "ttbl",
            "item_key": "ttbl-rub-2",
        },
        {
            "check_name": "senior_singles_suspected_defaults",
            "source_system": "ttbl",
            "item_key": "ttbl-rub-2",
        },
    ]

    # 3. Partial batch: valid RET saves while note-only row fails and is
    #    restored selectively (without restoring the saved row).
    db_connection.execute(
        "TRUNCATE corrections.league_match_score, corrections.dismissal "
        "RESTART IDENTITY;"
    )
    r_partial = _post(
        client,
        sec,
        "/actions/score/save-all",
        {
            "next": "/?section=scores",
            "s0-action_type": "RET",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
            "s0-note": "",
            "s1-action_type": "",
            "s1-source_system": "ttbl",
            "s1-check_name": "senior_singles_suspected_defaults",
            "s1-match_key": "ttbl-rub-2",
            "s1-item_key": "ttbl-rub-2",
            "s1-note": "forgot to click radio",
        },
    )
    partial_html = client.get(r_partial.headers["location"]).text
    assert "Updated database with 1 score check (1 marked RET)" in partial_html
    assert "1 row could not be saved" in partial_html
    assert "choose a decision (or clear the note)" in partial_html
    assert 'data-name="s1-note"' in partial_html
    assert 'data-name="s0-action_type"' not in partial_html

    # 4. Order-independent intra-batch conflicts reject BOTH sides cleanly:
    #    - WO + dismiss (Match was played) on ttbl-rub-1
    #    - WO + RET on ttbl-rub-2
    db_connection.execute(
        "TRUNCATE corrections.league_match_score, corrections.dismissal "
        "RESTART IDENTITY;"
    )
    r_conflict = _post(
        client,
        sec,
        "/actions/score/save-all",
        {
            "next": "/?section=scores",
            "s0-action_type": "WO",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
            "s1-action_type": "dismiss",
            "s1-source_system": "ttbl",
            "s1-check_name": "senior_singles_suspected_defaults",
            "s1-match_key": "ttbl-rub-1",
            "s1-item_key": "ttbl-rub-1",
            "s2-action_type": "WO",
            "s2-source_system": "ttbl",
            "s2-check_name": "senior_singles_suspected_defaults",
            "s2-match_key": "ttbl-rub-2",
            "s2-item_key": "ttbl-rub-2",
            "s3-action_type": "RET",
            "s3-source_system": "ttbl",
            "s3-check_name": "senior_singles_suspected_defaults",
            "s3-match_key": "ttbl-rub-2",
            "s3-item_key": "ttbl-rub-2",
        },
    )
    conflict_html = client.get(r_conflict.headers["location"]).text
    assert "Nothing was saved" in conflict_html
    assert "cannot both mark a default and mark Match was played" in conflict_html
    assert "picked conflicting default codes (RET, WO)" in conflict_html
    lg_cnt = db_connection.execute(
        "SELECT COUNT(*) AS n FROM corrections.league_match_score;"
    ).fetchone()
    dis_cnt = db_connection.execute(
        "SELECT COUNT(*) AS n FROM corrections.dismissal;"
    ).fetchone()
    assert lg_cnt is not None
    assert lg_cnt["n"] == 0
    assert dis_cnt is not None
    assert dis_cnt["n"] == 0

    # 5. Large form (>1000 fields: 180 rows x 6 fields) parses cleanly without
    #    tripping Starlette's default max_fields=1000.
    big_form: dict[str, str] = {"next": "/?section=scores"}
    for i in range(180):
        big_form[f"s{i}-action_type"] = "WO" if i == 179 else ""
        big_form[f"s{i}-source_system"] = "ttbl"
        big_form[f"s{i}-check_name"] = "senior_singles_suspected_defaults"
        big_form[f"s{i}-match_key"] = "ttbl-rub-1" if i == 179 else f"skip-{i}"
        big_form[f"s{i}-item_key"] = "ttbl-rub-1" if i == 179 else f"skip-{i}"
        big_form[f"s{i}-note"] = ""
    r_big = _post(client, sec, "/actions/score/save-all", big_form)
    assert r_big.status_code == 303
    big_html = client.get(r_big.headers["location"]).text
    assert "Updated database with 1 score check (1 marked WO)." in big_html

    # 6. Active override protection + DB conflict guards:
    #    - Batch WO must NOT silently overwrite an existing active PLAYED override.
    #    - Batch dismiss on suspected_defaults rejected if active WO exists.
    #    - Batch WO rejected if active suspected_defaults dismissal exists.
    db_connection.execute(
        "TRUNCATE corrections.league_match_score, corrections.dismissal "
        "RESTART IDENTITY;"
    )
    save_correction(
        db_connection,
        "league_match_score",
        {
            "source_system": "ttbl",
            "match_key": "ttbl-rub-1",
            "tie_id": "tie-100",
            "rubber_ordinal": 1,
            "overall_scores": "3-0",
            "results_game_scores": "11-5,11-0,11-0",
            "result_code": "PLAYED",
            "note": "Manual score fix",
        },
        snapshot_path=snap,
    )
    save_correction(
        db_connection,
        "dismissal",
        {
            "check_name": "senior_singles_suspected_defaults",
            "source_system": "ttbl",
            "item_key": "ttbl-rub-2",
            "note": "Already played",
        },
        snapshot_path=snap,
    )
    r_overwrite = _post(
        client,
        sec,
        "/actions/score/save-all",
        {
            "next": "/?section=scores",
            "s0-action_type": "WO",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
            "s1-action_type": "WO",
            "s1-source_system": "ttbl",
            "s1-check_name": "senior_singles_suspected_defaults",
            "s1-match_key": "ttbl-rub-2",
            "s1-item_key": "ttbl-rub-2",
        },
    )
    ow_html = client.get(r_overwrite.headers["location"]).text
    assert "already has an active score override" in ow_html
    assert "already marked as played (a dismissal)" in ow_html
    kept = db_connection.execute(
        """
        SELECT result_code, results_game_scores, note
        FROM corrections.league_match_score
        WHERE source_system = 'ttbl' AND match_key = 'ttbl-rub-1'
          AND status = 'active';
        """
    ).fetchone()
    assert kept == {
        "result_code": "PLAYED",
        "results_game_scores": "11-5,11-0,11-0",
        "note": "Manual score fix",
    }

    # 7. Reverse conflict order (dismiss before WO), cross-check note-only
    #    pre-error isolation (note-only on non_standard_set_scores does NOT
    #    block WO on senior_singles_suspected_defaults), duplicate identical
    #    rows merging notes, tampered payloads, all-skip noop, open redirect,
    #    and missing manifest.json.
    db_connection.execute(
        "TRUNCATE corrections.league_match_score, corrections.dismissal "
        "RESTART IDENTITY;"
    )
    r_rev = _post(
        client,
        sec,
        "/actions/score/save-all",
        {
            "next": "https://evil.example/steal",
            # Reversed conflict on ttbl-rub-1 (dismiss before WO) -> both fail.
            "s0-action_type": "dismiss",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
            "s1-action_type": "WO",
            "s1-source_system": "ttbl",
            "s1-check_name": "senior_singles_suspected_defaults",
            "s1-match_key": "ttbl-rub-1",
            "s1-item_key": "ttbl-rub-1",
            # Duplicate identical WO on ttbl-rub-2 merges notes & saves cleanly,
            # even though s4 has a note-only pre-error on non_standard_set_scores.
            "s2-action_type": "WO",
            "s2-source_system": "ttbl",
            "s2-check_name": "senior_singles_suspected_defaults",
            "s2-match_key": "ttbl-rub-2",
            "s2-item_key": "ttbl-rub-2",
            "s2-note": "Note A",
            "s3-action_type": "WO",
            "s3-source_system": "ttbl",
            "s3-check_name": "senior_singles_suspected_defaults",
            "s3-match_key": "ttbl-rub-2",
            "s3-item_key": "ttbl-rub-2",
            "s3-note": "Note B",
            "s4-action_type": "",
            "s4-source_system": "ttbl",
            "s4-check_name": "non_standard_set_scores",
            "s4-match_key": "ttbl-rub-2",
            "s4-item_key": "ttbl-rub-2",
            "s4-note": "forgot dismiss",
            # Tampered payloads: WO on WTT, unsupported action, blank match_key.
            "s5-action_type": "WO",
            "s5-source_system": "wtt",
            "s5-check_name": "non_standard_set_scores",
            "s5-match_key": "DOC1",
            "s5-item_key": "2400:DOC1",
            "s6-action_type": "INVALID_CODE",
            "s6-source_system": "ttbl",
            "s6-check_name": "senior_singles_suspected_defaults",
            "s6-match_key": "ttbl-rub-9",
            "s6-item_key": "ttbl-rub-9",
            "s7-action_type": "WO",
            "s7-source_system": "ttbl",
            "s7-check_name": "senior_singles_suspected_defaults",
            "s7-match_key": "",
            "s7-item_key": "",
        },
    )
    assert r_rev.status_code == 303
    assert r_rev.headers["location"].startswith("/?")
    assert "evil.example" not in r_rev.headers["location"]
    rev_html = client.get(r_rev.headers["location"]).text
    assert "Updated database with 1 score check (1 marked WO)" in rev_html
    assert "cannot both mark a default and mark Match was played" in rev_html
    assert "Invalid league source_system" in rev_html
    assert "unsupported score action" in rev_html
    assert "match_key (rubber_id) is required" in rev_html
    merged_wo = db_connection.execute(
        """
        SELECT result_code, note
        FROM corrections.league_match_score
        WHERE source_system = 'ttbl' AND match_key = 'ttbl-rub-2'
          AND status = 'active';
        """
    ).fetchone()
    assert merged_wo == {"result_code": "WO", "note": "Note A; Note B"}

    # All-skip batch is a clean no-op.
    r_noop = _post(
        client,
        sec,
        "/actions/score/save-all",
        {
            "next": "/?section=scores",
            "s0-action_type": "",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
        },
    )
    assert (
        "No score checks queued to save." in client.get(r_noop.headers["location"]).text
    )

    # Missing manifest.json fails closed on /actions/score/save-all.
    no_man_client, no_man_sec = _make_client(
        db_connection,
        manifest_path=tmp_path / "missing_manifest.json",
        run_results_path=run_results_path,
        snapshot_path=snap,
    )
    r_nm = _post(
        no_man_client,
        no_man_sec,
        "/actions/score/save-all",
        {
            "next": "/?section=scores",
            "s0-action_type": "WO",
            "s0-source_system": "ttbl",
            "s0-check_name": "senior_singles_suspected_defaults",
            "s0-match_key": "ttbl-rub-1",
            "s0-item_key": "ttbl-rub-1",
        },
    )
    assert (
        "manifest.json is required" in no_man_client.get(r_nm.headers["location"]).text
    )
