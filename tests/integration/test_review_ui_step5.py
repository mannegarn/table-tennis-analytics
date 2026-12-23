"""Integration tests for Step 5 identity saves, edits, undo/redo, and security."""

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

from tt_stats.corrections import list_corrections
from tt_stats.review_ui import ReviewUIConfig, SecurityConfig, create_app

pytestmark = pytest.mark.integration

_TEMP_SCHEMAS = (
    "intermediate",
    "intermediate_ttbl",
    "staging_wtt",
    "marts_wtt",
    "marts",
)


@pytest.fixture
def _step5_schemas(db_connection: Connection[Any]) -> Iterator[None]:
    """Create minimal multi-league dbt-like schemas in tt_stats_test."""
    for schema in _TEMP_SCHEMAS:
        db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
        db_connection.execute(f"CREATE SCHEMA {schema};")
    try:
        yield
    finally:
        for schema in _TEMP_SCHEMAS:
            db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def _seed_step5_warehouse(
    conn: Connection[Any],
    *,
    built_at: datetime,
    sample_dob: date,
) -> None:
    conn.execute(
        """
        CREATE TABLE marts.mart_metadata (built_at_utc timestamptz NOT NULL);
        CREATE TABLE marts_wtt.dim_players (
            ittf_id text PRIMARY KEY,
            player_name text NOT NULL,
            gender text,
            country_code text,
            dob date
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
        CREATE TABLE marts.fct_senior_singles_matches (
            match_sk bigint PRIMARY KEY,
            source_system text NOT NULL,
            p1_player_sk bigint NOT NULL,
            p2_player_sk bigint NOT NULL,
            p1_player_name text,
            p2_player_name text,
            overall_score_raw text
        );
        CREATE TABLE intermediate_ttbl.int_ttbl_player_id_map (
            permanent_player_id text NOT NULL,
            canonical_ttbl_player_id text NOT NULL
        );
        CREATE TABLE intermediate_ttbl.int_ttbl_players (
            canonical_ttbl_player_id text PRIMARY KEY,
            full_name text,
            nationality text,
            dob date,
            gender text
        );
        CREATE TABLE intermediate.int_player_identity (
            player_sk bigint NOT NULL,
            source_system text NOT NULL,
            source_priority integer NOT NULL,
            canonical_source_player_id text NOT NULL,
            anchor_source_system text NOT NULL,
            anchor_source_player_id text NOT NULL,
            ittf_id text,
            own_ittf_id text,
            gender text,
            match_method text,
            is_wtt_blocked boolean NOT NULL DEFAULT FALSE,
            is_cross_league_linked boolean NOT NULL DEFAULT FALSE,
            wtt_player_name text,
            anchor_full_name text,
            source_full_name text
        );
        """
    )
    conn.execute("INSERT INTO marts.mart_metadata VALUES (%s);", (built_at,))
    conn.execute(
        """
        INSERT INTO marts_wtt.dim_players VALUES
            ('100001', 'Max Mustermann', 'M', 'GER', %s),
            ('100002', 'Lukas Weber', 'M', 'GER', '1999-05-05'),
            ('200001', 'Hana Sato', 'F', 'JPN', '2001-03-10');
        """,
        (sample_dob,),
    )
    conn.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (100, '100001', 'Max Mustermann', 'GER', 'M', %s, NULL, NULL, NULL),
            (101, NULL, 'Max Mustermann', 'GER', 'M', %s, NULL, NULL, NULL),
            (102, NULL, 'Lukas Weber', 'GER', 'M', '1999-05-05', NULL, NULL, NULL),
            (103, NULL, 'Lukas Weber Dup', 'GER', 'M', NULL, NULL, NULL, NULL),
            (104, NULL, 'Hana Sato', 'JPN', 'F', '2001-03-10', NULL, NULL, NULL),
            (105, NULL, 'Hana Sato TL', 'JPN', 'F', '2001-03-10', NULL, NULL, NULL),
            (106, NULL, 'Unmatched Anchor', 'GER', 'M', NULL, NULL, NULL, NULL);
        """,
        (sample_dob, sample_dob),
    )
    conn.execute(
        """
        INSERT INTO marts.fct_senior_singles_matches VALUES
            (1, 'wtt', 100, 102, 'Max Mustermann', 'Lukas Weber', '3-1');
        INSERT INTO intermediate_ttbl.int_ttbl_player_id_map VALUES
            ('ttbl-max', 'ttbl-max'),
            ('ttbl-lukas', 'ttbl-lukas'),
            ('ttbl-lukas-dup', 'ttbl-lukas-dup'),
            ('ttbl-unmatched', 'ttbl-unmatched');
        """
    )
    conn.execute(
        """
        INSERT INTO intermediate_ttbl.int_ttbl_players VALUES
            ('ttbl-max', 'Max Mustermann', 'GER', %s, 'M'),
            ('ttbl-lukas', 'Lukas Weber', 'GER', '1999-05-05', 'M'),
            ('ttbl-lukas-dup', 'Lukas Weber Dup', 'GER', NULL, 'M'),
            ('ttbl-unmatched', 'Unmatched Anchor', 'GER', NULL, 'M');
        """,
        (sample_dob,),
    )
    conn.execute(
        """
        INSERT INTO intermediate.int_player_identity VALUES
            (101, 'ttbl', 1, 'ttbl-max', 'ttbl', 'ttbl-max', NULL, NULL,
             'M', 'unmatched', FALSE, FALSE, NULL, 'Max Mustermann', 'Max Mustermann'),
            (102, 'ttbl', 1, 'ttbl-lukas', 'ttbl', 'ttbl-lukas', NULL, NULL,
             'M', 'unmatched', FALSE, FALSE, NULL, 'Lukas Weber', 'Lukas Weber'),
            (103, 'ttbl', 1, 'ttbl-lukas-dup', 'ttbl', 'ttbl-lukas-dup', NULL, NULL,
             'M', 'unmatched', FALSE, FALSE, NULL,
             'Lukas Weber Dup', 'Lukas Weber Dup'),
            (106, 'ttbl', 1, 'ttbl-unmatched', 'ttbl', 'ttbl-unmatched', NULL, NULL,
             'M', 'unmatched', FALSE, FALSE, NULL,
             'Unmatched Anchor', 'Unmatched Anchor'),
            (104, 'ttbl_damen', 2, 'damen-hana', 'ttbl_damen', 'damen-hana', NULL, NULL,
             'F', 'unmatched', FALSE, FALSE, NULL, 'Hana Sato', 'Hana Sato'),
            (105, 'tleague', 3, 'tl-hana', 'tleague', 'tl-hana', NULL, NULL,
             'F', 'unmatched', FALSE, FALSE, NULL, 'Hana Sato TL', 'Hana Sato TL');
        """
    )


def _write_step5_manifest(tmp_path: Path) -> Path:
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
            "model.tt_stats.ttbl_damen__dim_players": {
                "resource_type": "model",
                "name": "ttbl_damen__dim_players",
                "schema": "marts_ttbl_damen",
            },
            "model.tt_stats.tleague__dim_players": {
                "resource_type": "model",
                "name": "tleague__dim_players",
                "schema": "marts_tleague",
            },
            "model.tt_stats.int_ttbl_players": {
                "resource_type": "model",
                "name": "int_ttbl_players",
                "schema": "intermediate_ttbl",
            },
            "test.tt_stats.warn_int_player_identity_unmatched_candidates": {
                "resource_type": "test",
                "name": "warn_int_player_identity_unmatched_candidates",
                "compiled_code": (
                    "SELECT 'ttbl' AS source_system, 'ttbl-max' AS "
                    "canonical_source_player_id, 'Max Mustermann' AS "
                    "source_full_name, 'GER' AS source_country_code_ioc, "
                    "DATE '1997-09-14' AS source_dob, "
                    "'100001' AS candidate_ittf_id, 'Max Mustermann' AS "
                    "candidate_wtt_name, 'GER' AS candidate_wtt_country, "
                    "DATE '1997-09-14' AS candidate_wtt_dob, 'M' AS gender, "
                    "'name_country' AS match_reason, TRUE AS same_country"
                ),
            },
            "test.tt_stats.warn_int_player_identity_cross_league_candidates": {
                "resource_type": "test",
                "name": "warn_int_player_identity_cross_league_candidates",
                "compiled_code": (
                    "SELECT 'ttbl_damen' AS higher_source_system, 'damen-hana' AS "
                    "higher_player_id, 'Hana Sato' AS higher_full_name, "
                    "DATE '2001-03-10' AS higher_dob, 'JPN' AS higher_country_ioc, "
                    "NULL::text AS higher_ittf_id, 'tleague' AS lower_source_system, "
                    "'tl-hana' AS lower_player_id, 'Hana Sato TL' AS lower_full_name, "
                    "DATE '2001-03-10' AS lower_dob, 'JPN' AS lower_country_ioc, "
                    "NULL::text AS lower_ittf_id, 1 AS lower_cluster_size, "
                    "'F' AS gender, 'folded_name' AS match_reason, "
                    "'link_lower_to_higher' AS suggested_action"
                ),
            },
            "test.tt_stats.players_possible_duplicates_int_ttbl_players": {
                "resource_type": "test",
                "name": "players_possible_duplicates_int_ttbl_players",
                "attached_node": "model.tt_stats.int_ttbl_players",
                "test_metadata": {"name": "players_possible_duplicates"},
                "compiled_code": (
                    "SELECT 'ttbl-lukas' AS player_1_id, 'Lukas Weber' AS "
                    "player_1_name, DATE '1999-05-05' AS player_1_dob, "
                    "'GER' AS player_1_country, 'ttbl-lukas-dup' AS player_2_id, "
                    "'Lukas Weber Dup' AS player_2_name, NULL::date AS player_2_dob, "
                    "'GER' AS player_2_country, 'M' AS gender "
                    "WHERE NOT EXISTS ("
                    "  SELECT 1 FROM corrections.dismissal AS d "
                    "  WHERE d.status = 'active' "
                    "    AND d.check_name = 'players_possible_duplicates' "
                    "    AND d.source_system = 'ttbl' "
                    "    AND d.item_key = 'ttbl-lukas|ttbl-lukas-dup'"
                    ")"
                ),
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
    payload = {"_csrf": sec.csrf_token, **data}
    return client.post(
        path,
        data=payload,
        headers={"Origin": "http://127.0.0.1:8505"},
        follow_redirects=False,
    )


@pytest.mark.usefixtures("_step5_schemas")
def test_step5_identity_saves_edit_undo_redo_and_pending_queue(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """End-to-end Step 5 flows: Profiles ITTF ID, approve/block/dual/merge/dismiss,
    manual unfetched WTT ID queuing, edit/undo/redo, and DOB privacy."""
    sample_dob = date(1997, 9, 14)
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step5_warehouse(db_connection, built_at=built_at, sample_dob=sample_dob)

    manifest_path = _write_step5_manifest(tmp_path)
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps({"metadata": {"generated_at": built_at.isoformat()}, "results": []}),
        encoding="utf-8",
    )
    snap = tmp_path / "snapshot.json"
    caplog.set_level(logging.INFO)
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    # 1. Player Profiles shows dedicated ITTF ID column alongside sk:<player_sk>.
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "<th>ITTF ID</th>" in r_home.text
    assert "sk:100" in r_home.text
    assert "100001" in r_home.text
    assert "Same as a WTT player? (1)" in r_home.text
    assert "Same player in two leagues? (1)" in r_home.text
    assert "Listed twice in one league? (1)" in r_home.text
    assert r_home.text.count('id="identity-save-all"') == 1
    assert (
        'form="identity-save-all" name="i0-action_type" value="wtt_approve"'
        in r_home.text
    )
    assert (
        'form="identity-save-all" name="i1-action_type" value="cross_link"'
        in r_home.text
    )
    assert (
        'form="identity-save-all" name="i2-action_type" value="intra_merge"'
        in r_home.text
    )
    assert (
        'form="identity-save-all" name="i2-action_type" value="intra_merge_reverse"'
        in r_home.text
    )
    assert (
        'form="identity-save-all" name="i2-action_type" value="intra_dismiss"'
        in r_home.text
    )
    assert "Keep top" in r_home.text
    r_identity_tab = client.get("/?section=identity")
    assert r_identity_tab.status_code == 200
    assert 'action="/actions/identity/save"' not in r_identity_tab.text

    # 2. Approve WTT candidate -> saves player_identity + snapshot + Saved badge.
    r_approve = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "wtt_approve",
            "source_system": "ttbl",
            "source_player_id": "ttbl-max",
            "target_ittf_id": "100001",
            "source_name": "Max Mustermann",
            "target_name": "Max Mustermann",
            "next": "/?section=identity",
        },
    )
    assert r_approve.status_code == 303
    assert sample_dob.isoformat() not in r_approve.headers["location"]
    r_after = client.get(r_approve.headers["location"])
    assert "Saved WTT link ttbl:ttbl-max -&gt; ittf:100001" in r_after.text
    assert "Saved: ittf:100001" in r_after.text
    assert snap.exists()

    # 3. Cross-league link (tleague:tl-hana -> ttbl_damen:damen-hana).
    r_cross = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "cross_link",
            "source_system": "tleague",
            "source_player_id": "tl-hana",
            "target_source_system": "ttbl_damen",
            "target_source_player_id": "damen-hana",
            "source_name": "Hana Sato TL",
            "target_name": "Hana Sato",
            "suggested_action": "link_lower_to_higher",
            "next": "/?section=identity",
        },
    )
    assert r_cross.status_code == 303
    r_cross_page = client.get(r_cross.headers["location"])
    assert "ttbl_damen:damen-hana" in r_cross_page.text

    # Reject multi-member cluster auto-link and cross-block on set_target_ittf_id_on_*.
    r_bad_cluster = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "cross_link",
            "source_system": "tleague",
            "source_player_id": "tl-hana",
            "target_source_system": "ttbl_damen",
            "target_source_player_id": "damen-hana",
            "suggested_action": "repoint_lower_cluster_members_to_higher",
            "next": "/?section=identity",
        },
    )
    assert r_bad_cluster.status_code == 303
    assert "multi-member cluster" in client.get(r_bad_cluster.headers["location"]).text

    r_bad_blk = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "cross_block",
            "source_system": "tleague",
            "source_player_id": "tl-hana",
            "suggested_action": "set_target_ittf_id_on_lower",
            "next": "/?section=identity",
        },
    )
    assert r_bad_blk.status_code == 303
    assert (
        "Cannot apply cross-league NONE/NONE block"
        in client.get(r_bad_blk.headers["location"]).text
    )

    # 4. Manual unfetched ITTF ID via Find -> Players (?unmatched=1 works w/ empty q!)
    r_unmatched = client.get("/find?scope=players&unmatched=1")
    assert r_unmatched.status_code == 200
    assert "Unmatched Anchor" in r_unmatched.text
    assert "ttbl:ttbl-unmatched" in r_unmatched.text

    r_manual = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "manual_ittf",
            "source_system": "ttbl",
            "source_player_id": "ttbl-unmatched",
            "target_ittf_id": "888777",
            "source_name": "Unmatched Anchor",
            "note": "looked up on wtt website",
            "next": "/find?scope=players&unmatched=1",
        },
    )
    assert r_manual.status_code == 303
    r_manual_page = client.get(r_manual.headers["location"])
    assert "the player stays unlinked until your next" in r_manual_page.text
    assert "Waiting for fetch" in r_manual_page.text
    assert "make refresh-all" in r_manual_page.text

    # Confirm unfetched numeric target_ittf_id is queued in player_details_pending!
    pending_rows = db_connection.execute(
        "SELECT player_id FROM ingest_wtt.player_details_pending "
        "WHERE player_id = 888777;"
    ).fetchall()
    assert len(pending_rows) == 1

    # 5. Intra-league dismissal -> writes sorted key to corrections.dismissal
    #    and immediately clears live players_possible_duplicates warning.
    r_dismiss = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "intra_dismiss",
            "source_system": "ttbl",
            "source_player_id": "ttbl-lukas-dup",
            "target_source_system": "ttbl",
            "target_source_player_id": "ttbl-lukas",
            "source_name": "Lukas Weber Dup",
            "target_name": "Lukas Weber",
            "note": "Different clubs and ages",
            "next": "/?section=identity",
        },
    )
    assert r_dismiss.status_code == 303
    r_after_dis = client.get(r_dismiss.headers["location"])
    assert (
        "Dismissed distinct ttbl pair (ttbl-lukas|ttbl-lukas-dup)" in r_after_dis.text
    )
    assert "Listed twice in one league?" not in r_after_dis.text

    dismissals = list_corrections(db_connection, "dismissal", status="active")
    assert len(dismissals) == 1
    dis_id = int(dismissals[0]["correction_id"])
    assert dismissals[0]["item_key"] == "ttbl-lukas|ttbl-lukas-dup"

    # Edit dismissal note (and reject blank note).
    r_dis_blank = _post(
        client,
        sec,
        "/actions/dismissal/edit",
        {"correction_id": str(dis_id), "note": "   ", "next": "/done?table=dismissal"},
    )
    assert (
        "non-empty note is required" in client.get(r_dis_blank.headers["location"]).text
    )

    r_dis_edit = _post(
        client,
        sec,
        "/actions/dismissal/edit",
        {
            "correction_id": str(dis_id),
            "note": "Verified distinct players",
            "next": "/done?table=dismissal",
        },
    )
    assert r_dis_edit.status_code == 303
    assert (
        "Updated note on dismissal" in client.get(r_dis_edit.headers["location"]).text
    )

    # Trying to merge while dismissal is active must be rejected (symmetric guard)!
    r_merge_blocked = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "intra_merge",
            "source_system": "ttbl",
            "source_player_id": "ttbl-lukas-dup",
            "target_source_system": "ttbl",
            "target_source_player_id": "ttbl-lukas",
            "next": "/?section=identity",
        },
    )
    assert (
        "active dismissal marks this pair as distinct"
        in client.get(r_merge_blocked.headers["location"]).text
    )

    # Undo dismissal, then save intra-league merge!
    active_dis_id = int(
        list_corrections(db_connection, "dismissal", status="active")[0][
            "correction_id"
        ]
    )
    r_dis_undo = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "dismissal",
            "correction_id": str(active_dis_id),
            "next": "/done?table=dismissal&status=all",
        },
    )
    undone_page = client.get(r_dis_undo.headers["location"]).text
    assert "Undone: Dismissed warning" in undone_page

    r_merge = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "intra_merge",
            "source_system": "ttbl",
            "source_player_id": "ttbl-lukas-dup",
            "target_source_system": "ttbl",
            "target_source_player_id": "ttbl-lukas",
            "next": "/?section=identity",
        },
    )
    assert "Saved intra-league merge" in client.get(r_merge.headers["location"]).text

    # Trying to Redo the dismissal while the active merge exists must be rejected!
    r_dis_redo_blocked = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "dismissal",
            "correction_id": str(active_dis_id),
            "next": "/done?table=dismissal&status=all",
        },
    )
    assert (
        "active intra-league merge links this pair"
        in client.get(r_dis_redo_blocked.headers["location"]).text
    )

    # 6. Dual-block upgrade: wtt_block + cross_block -> dual_block on damen-hana.
    r_wb = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "wtt_block",
            "source_system": "ttbl_damen",
            "source_player_id": "damen-hana",
            "note": "no wtt profile",
            "next": "/done?table=player_identity",
        },
    )
    assert "Saved WTT block" in client.get(r_wb.headers["location"]).text

    r_cb = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "cross_block",
            "source_system": "ttbl_damen",
            "source_player_id": "damen-hana",
            "note": "no cross match",
            "next": "/done?table=player_identity",
        },
    )
    assert (
        "Upgraded ttbl_damen:damen-hana to a dual block"
        in client.get(r_cb.headers["location"]).text
    )

    # 7. Edit, Undo, and Redo conflict detection on Done.
    pi_rows = {
        (r["source_system"], r["source_player_id"]): r
        for r in list_corrections(db_connection, "player_identity", status="active")
    }
    max_cid = int(pi_rows[("ttbl", "ttbl-max")]["correction_id"])

    # Edit ttbl:ttbl-max from 100001 -> 100002.
    r_edit = _post(
        client,
        sec,
        "/actions/identity/edit",
        {
            "correction_id": str(max_cid),
            "target_ittf_id": "100002",
            "note": "corrected to 100002",
            "next": "/done?table=player_identity",
        },
    )
    assert (
        "Updated WTT link ttbl:ttbl-max -&gt; ittf:100002"
        in client.get(r_edit.headers["location"]).text
    )

    # Undo new ttbl-max row, assign 100002 to ttbl-lukas, then try Redo on ttbl-max
    # -> MUST fail due to same-league ITTF collision!
    new_max_cid = int(
        next(
            r["correction_id"]
            for r in list_corrections(db_connection, "player_identity", status="active")
            if r["source_player_id"] == "ttbl-max"
        )
    )
    r_undo = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "player_identity",
            "correction_id": str(new_max_cid),
            "next": "/done?table=player_identity&status=all",
        },
    )
    assert "Undone: Player link" in client.get(r_undo.headers["location"]).text

    r_claim = _post(
        client,
        sec,
        "/actions/identity/save",
        {
            "action_type": "manual_ittf",
            "source_system": "ttbl",
            "source_player_id": "ttbl-lukas",
            "target_ittf_id": "100002",
            "next": "/done?table=player_identity&status=all",
        },
    )
    assert (
        "Saved WTT link ttbl:ttbl-lukas -&gt; ittf:100002"
        in client.get(r_claim.headers["location"]).text
    )

    r_redo_fail = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "player_identity",
            "correction_id": str(new_max_cid),
            "next": "/done?table=player_identity&status=all",
        },
    )
    redo_html = client.get(r_redo_fail.headers["location"]).text
    assert "Cannot reactivate" in redo_html
    assert "Same-league ITTF collision" in redo_html

    # Redo the earlier ttbl-max -> 100001 row (no conflict!) succeeds cleanly!
    r_redo_ok = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "player_identity",
            "correction_id": str(max_cid),
            "next": "/done?table=player_identity&status=all",
        },
    )
    assert "Redone: Player link" in client.get(r_redo_ok.headers["location"]).text

    # 8. Exact DOB never leaks into logs, notes, or change_log!
    assert sample_dob.isoformat() not in caplog.text
    log_text = json.dumps(
        [
            dict(r)
            for r in db_connection.execute(
                "SELECT row_key, before_row::text AS b, after_row::text AS a, note "
                "FROM corrections.change_log;"
            ).fetchall()
        ]
    )
    assert sample_dob.isoformat() not in log_text


@pytest.mark.usefixtures("_step5_schemas")
def test_step5_post_csrf_origin_and_open_redirect_guards(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Every Step 5 POST endpoint enforces CSRF + Origin and blocks open redirects."""
    built_at = datetime.now(UTC) - timedelta(minutes=5)
    _seed_step5_warehouse(db_connection, built_at=built_at, sample_dob=date(1998, 1, 2))
    manifest_path = _write_step5_manifest(tmp_path)
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text("{}", encoding="utf-8")
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=tmp_path / "snapshot.json",
    )

    post_paths = (
        "/actions/identity/save",
        "/actions/identity/save-all",
        "/actions/identity/edit",
        "/actions/dismissal/edit",
        "/actions/correction/undo",
        "/actions/correction/redo",
    )
    for path in post_paths:
        # Missing CSRF -> 403.
        no_csrf = client.post(
            path,
            data={"next": "/"},
            headers={"Origin": "http://127.0.0.1:8505"},
            follow_redirects=False,
        )
        assert no_csrf.status_code == 403

        # Evil Origin -> 403.
        bad_origin = client.post(
            path,
            data={"_csrf": sec.csrf_token, "next": "/"},
            headers={"Origin": "https://evil.example"},
            follow_redirects=False,
        )
        assert bad_origin.status_code == 403

    # Open redirect attempt in `next` is neutralized to local fallback.
    redir = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "player_identity",
            "correction_id": "999999",
            "next": "https://evil.example/phish",
        },
    )
    assert redir.status_code == 303
    assert redir.headers["location"].startswith("/done?")
    assert "evil.example" not in redir.headers["location"]
