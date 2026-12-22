"""Integration tests for WTT player directory search & validation in Review UI."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection
from starlette.testclient import TestClient

from tt_stats.core.config import Settings
from tt_stats.core.db import get_connection
from tt_stats.review_ui.app import ReviewUIConfig, create_app
from tt_stats.review_ui.security import SecurityConfig

pytestmark = pytest.mark.integration

_CSRF_HEADERS = {
    "Origin": "http://127.0.0.1:8505",
    "Host": "127.0.0.1:8505",
}


def _seed_directory_row(
    conn: Connection[Any],
    *,
    player_id: int,
    name: str,
    country_code: str,
    country_name: str,
    gender: str,
    dob: str | None = None,
    hand: str | None = None,
    grip: str | None = None,
) -> None:
    payload: dict[str, Any] = {
        "IttfId": str(player_id),
        "PlayerName": name,
        "CountryCode": country_code,
        "CountryName": country_name,
        "OrganizationCode": country_code,
        "Gender": gender,
        "DOB": dob,
        "Handedness": hand,
        "Grip": grip,
    }
    sha = hashlib.sha256(json.dumps(payload).encode("utf-8")).hexdigest()
    conn.execute(
        """
        INSERT INTO ingest_wtt.player_directory_raw (
            player_id,
            payload,
            page_number,
            http_status,
            payload_sha256,
            fetched_at
        )
        VALUES (%s, %s::jsonb, 1, 200, %s, %s);
        """,
        (player_id, json.dumps(payload), sha, datetime.now(tz=UTC)),
    )


def _drop_minimal_warehouse(conn: Connection[Any]) -> None:
    conn.execute("DROP TABLE IF EXISTS marts.dim_players CASCADE;")
    conn.execute("DROP TABLE IF EXISTS marts_wtt.dim_players CASCADE;")
    conn.execute("DROP TABLE IF EXISTS intermediate.int_player_identity CASCADE;")
    conn.execute(
        "DROP TABLE IF EXISTS intermediate_wtt.int_wtt_player_catalog CASCADE;"
    )
    conn.execute("DROP TABLE IF EXISTS staging_wtt.stg_wtt_player_directory CASCADE;")


@pytest.fixture
def _directory_schemas(db_connection: Connection[Any]) -> Iterator[None]:
    db_connection.execute("CREATE SCHEMA IF NOT EXISTS marts;")
    db_connection.execute("CREATE SCHEMA IF NOT EXISTS marts_wtt;")
    db_connection.execute("CREATE SCHEMA IF NOT EXISTS intermediate;")
    db_connection.execute("CREATE SCHEMA IF NOT EXISTS intermediate_wtt;")
    db_connection.execute("CREATE SCHEMA IF NOT EXISTS staging_wtt;")
    _drop_minimal_warehouse(db_connection)
    db_connection.execute(
        """
        CREATE TABLE marts.dim_players (
            player_sk bigint PRIMARY KEY,
            ittf_id text,
            player_name text,
            country_code text,
            gender text,
            dob date,
            hand text,
            grip text,
            style text
        );
        CREATE TABLE marts_wtt.dim_players (
            ittf_id text PRIMARY KEY,
            gender text
        );
        CREATE TABLE intermediate_wtt.int_wtt_player_catalog (
            ittf_id text PRIMARY KEY,
            gender text
        );
        CREATE TABLE staging_wtt.stg_wtt_player_directory (
            player_id bigint PRIMARY KEY,
            ittf_id text,
            player_name text,
            country_code text,
            country_name text,
            gender text,
            dob date,
            handedness text,
            grip text,
            normalized_hand text,
            normalized_grip text
        );
        CREATE TABLE intermediate.int_player_identity (
            source_system text,
            source_priority integer,
            canonical_source_player_id text,
            player_sk bigint,
            ittf_id text,
            own_ittf_id text,
            anchor_source_system text,
            anchor_source_player_id text,
            match_method text,
            is_wtt_matched boolean,
            is_wtt_blocked boolean,
            is_cross_league_linked boolean,
            source_full_name text,
            gender text,
            source_dob date,
            source_country_code_ioc text
        );
        """
    )
    try:
        yield
    finally:
        _drop_minimal_warehouse(db_connection)


def _client(test_settings: Settings, tmp_path: Path) -> tuple[TestClient, str]:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps({"metadata": {}, "results": []}), encoding="utf-8"
    )
    sec = SecurityConfig(host="127.0.0.1", port=8505)
    app = create_app(
        ReviewUIConfig(
            security=sec,
            manifest_path=manifest_path,
            run_results_path=run_results_path,
            snapshot_path=tmp_path / "snapshot.json",
            connection_factory=lambda: get_connection(
                settings=test_settings, autocommit=True
            ),
        )
    )
    client = TestClient(app, base_url="http://127.0.0.1:8505")
    boot = client.get(f"/?token={sec.startup_token}", follow_redirects=False)
    assert boot.status_code == 303
    return client, sec.csrf_token


@pytest.mark.usefixtures("_directory_schemas")
def test_find_directory_searches_all_ittf_ids_and_marks_warehouse_status(
    db_connection: Connection[Any],
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    db_connection.execute(
        """
        INSERT INTO staging_wtt.stg_wtt_player_directory (
            player_id, ittf_id, player_name, country_code, country_name,
            gender, dob, normalized_hand, normalized_grip
        )
        VALUES
            (102937, '102937', 'Svetlana GANINA', 'RUS', 'Russia', 'F',
             DATE '1978-07-11', NULL, NULL),
            (121558, '121558', 'WANG Chuqin', 'CHN', 'China', 'M',
             DATE '2000-05-11', 'Left', 'Shakehand');
        INSERT INTO marts.dim_players (
            player_sk, ittf_id, player_name, country_code, gender
        )
        VALUES (1001, '121558', 'WANG Chuqin', 'CHN', 'M');
        """
    )

    client, _csrf = _client(test_settings, tmp_path)
    r_name = client.get("/find?scope=directory&q=Ganina")
    assert r_name.status_code == 200
    assert "102937" in r_name.text
    assert "Svetlana GANINA" in r_name.text
    assert "Directory only" in r_name.text

    r_wh = client.get("/find?scope=directory&q=121558")
    assert r_wh.status_code == 200
    assert "WANG Chuqin" in r_wh.text
    assert "In warehouse" in r_wh.text


@pytest.mark.usefixtures("_directory_schemas")
def test_saving_directory_ittf_id_validates_gender_and_is_not_unfetched(
    db_connection: Connection[Any],
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    _seed_directory_row(
        db_connection,
        player_id=102937,
        name="Svetlana GANINA",
        country_code="RUS",
        country_name="Russia",
        gender="F",
    )
    db_connection.execute(
        """
        INSERT INTO intermediate_wtt.int_wtt_player_catalog (ittf_id, gender)
        VALUES ('102937', 'F');
        INSERT INTO intermediate.int_player_identity (
            source_system, source_priority, canonical_source_player_id,
            player_sk, ittf_id, own_ittf_id,
            anchor_source_system, anchor_source_player_id,
            match_method, is_wtt_matched, is_wtt_blocked, is_cross_league_linked,
            source_full_name, gender
        )
        VALUES
            ('ttbl_damen', 2, 'NU999001', 2001, NULL, NULL,
             'ttbl_damen', 'NU999001', 'source_only', FALSE, FALSE, FALSE,
             'Svetlana Ganina', 'F'),
            ('ttbl', 1, 'ttbl-m-1', 2002, NULL, NULL,
             'ttbl', 'ttbl-m-1', 'source_only', FALSE, FALSE, FALSE,
             'Wrong Gender Test', 'M');
        """
    )

    client, csrf = _client(test_settings, tmp_path)

    # Matching gender against directory ID saves cleanly with no "waiting for fetch".
    r_ok = client.post(
        "/actions/identity/save",
        data={
            "_csrf": csrf,
            "next": "/find",
            "action_type": "manual_ittf",
            "source_system": "ttbl_damen",
            "source_player_id": "NU999001",
            "target_ittf_id": "102937",
            "note": "verified in WTT directory",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_ok.status_code == 200
    assert "Waiting for fetch" not in r_ok.text
    assert "not fetched yet" not in r_ok.text

    # Mismatched gender against directory ID is rejected.
    r_bad = client.post(
        "/actions/identity/save",
        data={
            "_csrf": csrf,
            "next": "/find",
            "action_type": "manual_ittf",
            "source_system": "ttbl",
            "source_player_id": "ttbl-m-1",
            "target_ittf_id": "102937",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_bad.status_code == 200
    assert "Gender mismatch" in r_bad.text


@pytest.mark.usefixtures("_directory_schemas")
def test_find_directory_handles_empty_table_raw_fallback_and_wildcards(
    db_connection: Connection[Any],
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    client, _csrf = _client(test_settings, tmp_path)

    # Empty staging and raw tables -> helpful not-loaded notice.
    r_empty = client.get("/find?scope=directory&q=Ganina")
    assert r_empty.status_code == 200
    assert "not loaded yet" in r_empty.text

    # Populate only raw table (staging stays empty) -> fallback works.
    _seed_directory_row(
        db_connection,
        player_id=102937,
        name="Svetlana GANINA",
        country_code="RUS",
        country_name="Russia",
        gender="F",
        dob="07/11/1978 00:00:00",
    )
    r_raw = client.get("/find?scope=directory&q=Ganina")
    assert r_raw.status_code == 200
    assert "102937" in r_raw.text
    assert "Svetlana GANINA" in r_raw.text

    # LIKE wildcards must be escaped so %% does not match everyone.
    r_wild = client.get("/find?scope=directory&q=%%")
    assert r_wild.status_code == 200
    assert "102937" not in r_wild.text


@pytest.mark.usefixtures("_directory_schemas")
def test_identity_save_all_batch_approves_blocks_and_rejects_conflicts(
    db_connection: Connection[Any],
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    _seed_directory_row(
        db_connection,
        player_id=102937,
        name="Svetlana GANINA",
        country_code="RUS",
        country_name="Russia",
        gender="F",
    )
    _seed_directory_row(
        db_connection,
        player_id=114106,
        name="CHENG Jingqi",
        country_code="CHN",
        country_name="China",
        gender="M",
    )
    db_connection.execute(
        """
        INSERT INTO intermediate_wtt.int_wtt_player_catalog (ittf_id, gender)
        VALUES ('102937', 'F'), ('114106', 'M');
        INSERT INTO intermediate.int_player_identity (
            source_system, source_priority, canonical_source_player_id,
            player_sk, ittf_id, own_ittf_id,
            anchor_source_system, anchor_source_player_id,
            match_method, is_wtt_matched, is_wtt_blocked, is_cross_league_linked,
            source_full_name, gender
        )
        VALUES
            ('ttbl_damen', 2, 'NU999001', 2001, NULL, NULL,
             'ttbl_damen', 'NU999001', 'source_only', FALSE, FALSE, FALSE,
             'Svetlana Ganina', 'F'),
            ('tleague', 3, '10138', 2002, NULL, NULL,
             'tleague', '10138', 'source_only', FALSE, FALSE, FALSE,
             'Cheng Jing Qi', 'M');
        """
    )

    client, csrf = _client(test_settings, tmp_path)

    # Conflicting batch (two actions for same player) writes nothing.
    r_conflict = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_approve",
            "i0-source_system": "ttbl_damen",
            "i0-source_player_id": "NU999001",
            "i0-target_ittf_id": "102937",
            "i0-source_name": "Svetlana Ganina",
            "i0-target_name": "Svetlana GANINA",
            "i1-action_type": "wtt_block",
            "i1-source_system": "ttbl_damen",
            "i1-source_player_id": "NU999001",
            "i1-target_ittf_id": "102937",
            "i1-source_name": "Svetlana Ganina",
            "i1-target_name": "Svetlana GANINA",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_conflict.status_code == 200
    assert "Nothing was saved" in r_conflict.text
    cnt = db_connection.execute(
        "SELECT COUNT(*) AS n FROM corrections.player_identity;"
    ).fetchone()
    assert cnt is not None
    assert cnt["n"] == 0

    # Valid batch: 1 approved, 1 marked Not in WTT, 1 skipped.
    r_ok = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_approve",
            "i0-source_system": "ttbl_damen",
            "i0-source_player_id": "NU999001",
            "i0-target_ittf_id": "102937",
            "i0-source_name": "Svetlana Ganina",
            "i0-target_name": "Svetlana GANINA",
            "i1-action_type": "wtt_block",
            "i1-source_system": "tleague",
            "i1-source_player_id": "10138",
            "i1-target_ittf_id": "114106",
            "i1-source_name": "Cheng Jing Qi",
            "i1-target_name": "CHENG Jingqi",
            "i2-action_type": "",
            "i2-source_system": "ttbl",
            "i2-source_player_id": "skip-me",
            "i2-target_ittf_id": "999999",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_ok.status_code == 200
    assert "Updated database with 2 player links" in r_ok.text
    saved = db_connection.execute(
        """
        SELECT source_system, source_player_id, target_ittf_id
        FROM corrections.player_identity
        WHERE status = 'active'
        ORDER BY source_system, source_player_id;
        """
    ).fetchall()
    assert saved == [
        {
            "source_system": "tleague",
            "source_player_id": "10138",
            "target_ittf_id": "NONE",
        },
        {
            "source_system": "ttbl_damen",
            "source_player_id": "NU999001",
            "target_ittf_id": "102937",
        },
    ]

    # Partial batch: 1 independent valid row + 1 failing row saves the valid
    # row and reports only the failing row (with only the failing row restored).
    db_connection.execute("TRUNCATE corrections.player_identity RESTART IDENTITY;")
    r_partial = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_approve",
            "i0-source_system": "ttbl_damen",
            "i0-source_player_id": "NU999001",
            "i0-target_ittf_id": "102937",
            "i0-source_name": "Svetlana Ganina",
            "i0-target_name": "Svetlana GANINA",
            "i1-action_type": "wtt_approve",
            "i1-source_system": "tleague",
            "i1-source_player_id": "10138",
            "i1-target_ittf_id": "",
            "i1-source_name": "Cheng Jing Qi",
            "i1-target_name": "CHENG Jingqi",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_partial.status_code == 200
    assert "Updated database with 1 player link (1 approved)" in r_partial.text
    assert "1 row could not be saved" in r_partial.text
    assert "Cheng Jing Qi: missing target ITTF ID." in r_partial.text
    assert 'data-name="i1-action_type"' in r_partial.text
    assert 'data-name="i0-action_type"' not in r_partial.text
    partial_saved = db_connection.execute(
        """
        SELECT source_system, source_player_id, target_ittf_id
        FROM corrections.player_identity
        WHERE status = 'active'
        ORDER BY source_system, source_player_id;
        """
    ).fetchall()
    assert partial_saved == [
        {
            "source_system": "ttbl_damen",
            "source_player_id": "NU999001",
            "target_ittf_id": "102937",
        },
    ]

    # Partial batch with intra-batch conflict: 2 conflicting rows for one player
    # are both skipped (reported as "2 rows could not be saved") while an
    # independent valid row for another player still saves cleanly.
    db_connection.execute("TRUNCATE corrections.player_identity RESTART IDENTITY;")
    r_conflict_partial = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_approve",
            "i0-source_system": "ttbl_damen",
            "i0-source_player_id": "NU999001",
            "i0-target_ittf_id": "102937",
            "i0-source_name": "Svetlana Ganina",
            "i0-target_name": "Svetlana GANINA",
            "i1-action_type": "wtt_block",
            "i1-source_system": "ttbl_damen",
            "i1-source_player_id": "NU999001",
            "i1-target_ittf_id": "102937",
            "i1-source_name": "Svetlana Ganina",
            "i1-target_name": "Svetlana GANINA",
            "i2-action_type": "wtt_block",
            "i2-source_system": "tleague",
            "i2-source_player_id": "10138",
            "i2-target_ittf_id": "114106",
            "i2-source_name": "Cheng Jing Qi",
            "i2-target_name": "CHENG Jingqi",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_conflict_partial.status_code == 200
    assert (
        "Updated database with 1 player link (1 marked Not in WTT)"
        in r_conflict_partial.text
    )
    assert "2 rows could not be saved" in r_conflict_partial.text
    assert 'data-name="i0-action_type"' in r_conflict_partial.text
    assert 'data-name="i1-action_type"' in r_conflict_partial.text
    assert 'data-name="i2-action_type"' not in r_conflict_partial.text
    saved_after_conflict = db_connection.execute(
        """
        SELECT source_system, source_player_id, target_ittf_id
        FROM corrections.player_identity
        WHERE status = 'active';
        """
    ).fetchall()
    assert saved_after_conflict == [
        {
            "source_system": "tleague",
            "source_player_id": "10138",
            "target_ittf_id": "NONE",
        }
    ]

    # Full success with a warning (unfetched WTT ID -> kind='warn') must still
    # render as saved (not an error claiming skipped players).
    r_warn = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_approve",
            "i0-source_system": "ttbl_damen",
            "i0-source_player_id": "NU999001",
            "i0-target_ittf_id": "999998",
            "i0-source_name": "Svetlana Ganina",
            "i0-target_name": "Unfetched Player",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_warn.status_code == 200
    assert "Updated database with 1 player link (1 approved)." in r_warn.text
    assert "fix the skipped player" not in r_warn.text
