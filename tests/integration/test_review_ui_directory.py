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


@pytest.mark.usefixtures("_directory_schemas")
def test_identity_save_all_cross_and_intra_league_batch(
    db_connection: Connection[Any],
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    """Unified Player links batch saves cross-league & intra-league decisions."""
    db_connection.execute(
        """
        INSERT INTO intermediate_wtt.int_wtt_player_catalog (ittf_id, gender)
        VALUES ('100001', 'M'), ('100002', 'F');
        INSERT INTO intermediate.int_player_identity (
            source_system, source_priority, canonical_source_player_id,
            player_sk, ittf_id, own_ittf_id,
            anchor_source_system, anchor_source_player_id,
            match_method, is_wtt_matched, is_wtt_blocked, is_cross_league_linked,
            source_full_name, gender
        )
        VALUES
            ('ttbl', 1, 'ttbl-anchor', 3001, NULL, NULL,
             'ttbl', 'ttbl-anchor', 'source_only', FALSE, FALSE, FALSE,
             'Anchor Man', 'M'),
            ('ttbl', 1, 'ttbl-wtt', 3002, '100001', '100001',
             'ttbl', 'ttbl-wtt', 'exact_name_country_dob', TRUE, FALSE, FALSE,
             'Matched Man', 'M'),
            ('tleague', 3, 'tl-anchor', 3003, NULL, NULL,
             'tleague', 'tl-anchor', 'source_only', FALSE, FALSE, FALSE,
             'Anchor Woman', 'F'),
            ('pl_superliga', 5, 'pl-1', 3004, NULL, NULL,
             'pl_superliga', 'pl-1', 'source_only', FALSE, FALSE, FALSE,
             'Cross Link Man', 'M'),
            ('pl_superliga', 5, 'pl-2', 3005, NULL, NULL,
             'pl_superliga', 'pl-2', 'source_only', FALSE, FALSE, FALSE,
             'Cross Block Woman', 'F'),
            ('pl_superliga', 5, 'pl-dup-a', 3006, NULL, NULL,
             'pl_superliga', 'pl-dup-a', 'source_only', FALSE, FALSE, FALSE,
             'Dup A', 'M'),
            ('pl_superliga', 5, 'pl-keep-a', 3007, NULL, NULL,
             'pl_superliga', 'pl-keep-a', 'source_only', FALSE, FALSE, FALSE,
             'Keep A', 'M'),
            ('pl_superliga', 5, 'pl-rev-keep', 3008, NULL, NULL,
             'pl_superliga', 'pl-rev-keep', 'source_only', FALSE, FALSE, FALSE,
             'Rev Keep', 'F'),
            ('pl_superliga', 5, 'pl-rev-drop', 3009, NULL, NULL,
             'pl_superliga', 'pl-rev-drop', 'source_only', FALSE, FALSE, FALSE,
             'Rev Drop', 'F'),
            ('pl_superliga', 5, 'pl-dist-1', 3010, NULL, NULL,
             'pl_superliga', 'pl-dist-1', 'source_only', FALSE, FALSE, FALSE,
             'Distinct One', 'M'),
            ('pl_superliga', 5, 'pl-dist-2', 3011, NULL, NULL,
             'pl_superliga', 'pl-dist-2', 'source_only', FALSE, FALSE, FALSE,
             'Distinct Two', 'M'),
            ('pl_superliga', 5, 'pl-chain-3', 3012, NULL, NULL,
             'pl_superliga', 'pl-chain-3', 'source_only', FALSE, FALSE, FALSE,
             'Chain Three', 'M'),
            ('tleague', 3, 'tl-m1', 3013, NULL, NULL,
             'tleague', 'tl-m1', 'source_only', FALSE, FALSE, FALSE,
             'TL Man One', 'M'),
            ('tleague', 3, 'tl-linked', 3014, NULL, NULL,
             'ttbl', 'ttbl-anchor', 'exact_cross_league_name_country_dob',
             FALSE, FALSE, TRUE, 'TL Linked Man', 'M'),
            ('ettu', 4, 'ettu-dup', 3015, NULL, NULL,
             'ettu', 'ettu-dup', 'source_only', FALSE, FALSE, FALSE,
             'ETTU Dup', 'M'),
            ('ettu', 4, 'ettu-keep', 3016, NULL, NULL,
             'ettu', 'ettu-keep', 'source_only', FALSE, FALSE, FALSE,
             'ETTU Keep', 'M');
        """
    )

    client, csrf = _client(test_settings, tmp_path)

    # 1. Mixed valid batch: cross_link + cross_block + intra_merge +
    #    intra_merge_reverse + intra_dismiss all save in one atomic request.
    r_ok = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "cross_link",
            "i0-source_system": "pl_superliga",
            "i0-source_player_id": "pl-1",
            "i0-target_source_system": "ttbl",
            "i0-target_source_player_id": "ttbl-anchor",
            "i0-source_name": "Cross Link Man",
            "i0-target_name": "Anchor Man",
            "i0-suggested_action": "link_lower_to_higher",
            "i1-action_type": "cross_block",
            "i1-source_system": "pl_superliga",
            "i1-source_player_id": "pl-2",
            "i1-target_source_system": "tleague",
            "i1-target_source_player_id": "tl-anchor",
            "i1-source_name": "Cross Block Woman",
            "i1-target_name": "Anchor Woman",
            "i1-suggested_action": "link_lower_to_higher",
            "i2-action_type": "intra_merge",
            "i2-source_system": "pl_superliga",
            "i2-source_player_id": "pl-dup-a",
            "i2-target_source_system": "pl_superliga",
            "i2-target_source_player_id": "pl-keep-a",
            "i2-source_name": "Dup A",
            "i2-target_name": "Keep A",
            "i3-action_type": "intra_merge_reverse",
            "i3-source_system": "pl_superliga",
            "i3-source_player_id": "pl-rev-keep",
            "i3-target_source_system": "pl_superliga",
            "i3-target_source_player_id": "pl-rev-drop",
            "i3-source_name": "Rev Keep",
            "i3-target_name": "Rev Drop",
            "i4-action_type": "intra_dismiss",
            "i4-source_system": "pl_superliga",
            "i4-source_player_id": "pl-dist-1",
            "i4-target_source_system": "pl_superliga",
            "i4-target_source_player_id": "pl-dist-2",
            "i4-source_name": "Distinct One",
            "i4-target_name": "Distinct Two",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_ok.status_code == 200
    assert (
        "Updated database with 5 player links "
        "(1 linked, 2 merged, 1 marked not same, 1 dismissed)." in r_ok.text
    )

    pi_rows = db_connection.execute(
        """
        SELECT source_system, source_player_id,
               target_source_system, target_source_player_id
        FROM corrections.player_identity
        WHERE status = 'active'
        ORDER BY source_player_id;
        """
    ).fetchall()
    assert pi_rows == [
        {
            "source_system": "pl_superliga",
            "source_player_id": "pl-1",
            "target_source_system": "ttbl",
            "target_source_player_id": "ttbl-anchor",
        },
        {
            "source_system": "pl_superliga",
            "source_player_id": "pl-2",
            "target_source_system": "NONE",
            "target_source_player_id": "NONE",
        },
        {
            "source_system": "pl_superliga",
            "source_player_id": "pl-dup-a",
            "target_source_system": "pl_superliga",
            "target_source_player_id": "pl-keep-a",
        },
        {
            "source_system": "pl_superliga",
            "source_player_id": "pl-rev-drop",
            "target_source_system": "pl_superliga",
            "target_source_player_id": "pl-rev-keep",
        },
    ]
    dis_rows = db_connection.execute(
        """
        SELECT check_name, source_system, item_key
        FROM corrections.dismissal
        WHERE status = 'active';
        """
    ).fetchall()
    assert dis_rows == [
        {
            "check_name": "players_possible_duplicates",
            "source_system": "pl_superliga",
            "item_key": "pl-dist-1|pl-dist-2",
        }
    ]

    # 2. Dual-block upgrade via batch reports accurate action summary
    #    (existing cross_block on pl-2 + wtt_block -> "1 marked Not in WTT").
    r_dual = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_block",
            "i0-source_system": "pl_superliga",
            "i0-source_player_id": "pl-2",
            "i0-target_ittf_id": "100002",
            "i0-source_name": "Cross Block Woman",
            "i0-target_name": "WTT Woman",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_dual.status_code == 200
    assert "Updated database with 1 player link (1 marked Not in WTT)." in r_dual.text
    dual_row = db_connection.execute(
        """
        SELECT target_ittf_id, target_source_system, target_source_player_id, note
        FROM corrections.player_identity
        WHERE source_system = 'pl_superliga'
          AND source_player_id = 'pl-2'
          AND status = 'active';
        """
    ).fetchone()
    assert dual_row is not None
    assert dual_row["target_ittf_id"] == "NONE"
    assert dual_row["target_source_system"] == "NONE"
    assert dual_row["target_source_player_id"] == "NONE"
    assert "confirmed not tleague" in (dual_row["note"] or "")
    assert "confirmed not WTT" in (dual_row["note"] or "")

    # 2b. Same-batch wtt_block + cross_block on the same player upgrades
    #     cleanly to a single dual_block row instead of rejecting as conflict.
    db_connection.execute(
        "TRUNCATE corrections.player_identity, corrections.dismissal RESTART IDENTITY;"
    )
    r_same_dual = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "wtt_block",
            "i0-source_system": "pl_superliga",
            "i0-source_player_id": "pl-2",
            "i0-target_ittf_id": "100002",
            "i0-source_name": "Cross Block Woman",
            "i0-target_name": "WTT Woman",
            "i1-action_type": "cross_block",
            "i1-source_system": "pl_superliga",
            "i1-source_player_id": "pl-2",
            "i1-target_source_system": "tleague",
            "i1-target_source_player_id": "tl-anchor",
            "i1-source_name": "Cross Block Woman",
            "i1-target_name": "Anchor Woman",
            "i1-suggested_action": "link_lower_to_higher",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_same_dual.status_code == 200
    assert "Updated database with 1 player link (1 dual-blocked)." in r_same_dual.text
    same_dual_row = db_connection.execute(
        """
        SELECT target_ittf_id, target_source_system, target_source_player_id
        FROM corrections.player_identity
        WHERE source_system = 'pl_superliga'
          AND source_player_id = 'pl-2'
          AND status = 'active';
        """
    ).fetchone()
    assert same_dual_row == {
        "target_ittf_id": "NONE",
        "target_source_system": "NONE",
        "target_source_player_id": "NONE",
    }

    # 3. Intra-batch conflicts all rejected cleanly without saving either side:
    #    - merge + dismiss on same pair
    #    - chained intra-merge (pl-dup-a -> pl-keep-a and pl-keep-a -> pl-chain-3)
    #    - cross_link to WTT-matched anchor colliding with wtt_approve in same league
    #    - cross_link targeting an intra_merge source in same batch
    #    - chained cross_links in same batch
    #    - transitive root-anchor collision in same batch
    #    - opposite-gender claims on same unfetched WTT ID in same batch
    #    - cross_block on set_target_ittf_id_on_lower
    #    - cross_link on repoint_lower_cluster_members_to_higher
    db_connection.execute(
        "TRUNCATE corrections.player_identity, corrections.dismissal RESTART IDENTITY;"
    )
    r_bad = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "intra_merge",
            "i0-source_system": "pl_superliga",
            "i0-source_player_id": "pl-dist-1",
            "i0-target_source_system": "pl_superliga",
            "i0-target_source_player_id": "pl-dist-2",
            "i0-source_name": "Distinct One",
            "i0-target_name": "Distinct Two",
            "i1-action_type": "intra_dismiss",
            "i1-source_system": "pl_superliga",
            "i1-source_player_id": "pl-dist-1",
            "i1-target_source_system": "pl_superliga",
            "i1-target_source_player_id": "pl-dist-2",
            "i1-source_name": "Distinct One",
            "i1-target_name": "Distinct Two",
            "i2-action_type": "intra_merge",
            "i2-source_system": "pl_superliga",
            "i2-source_player_id": "pl-dup-a",
            "i2-target_source_system": "pl_superliga",
            "i2-target_source_player_id": "pl-keep-a",
            "i2-source_name": "Dup A",
            "i2-target_name": "Keep A",
            "i3-action_type": "intra_merge",
            "i3-source_system": "pl_superliga",
            "i3-source_player_id": "pl-keep-a",
            "i3-target_source_system": "pl_superliga",
            "i3-target_source_player_id": "pl-chain-3",
            "i3-source_name": "Keep A",
            "i3-target_name": "Chain Three",
            "i4-action_type": "cross_link",
            "i4-source_system": "pl_superliga",
            "i4-source_player_id": "pl-1",
            "i4-target_source_system": "ttbl",
            "i4-target_source_player_id": "ttbl-wtt",
            "i4-source_name": "Cross Link Man",
            "i4-target_name": "Matched Man",
            "i5-action_type": "wtt_approve",
            "i5-source_system": "pl_superliga",
            "i5-source_player_id": "pl-chain-3",
            "i5-target_ittf_id": "100001",
            "i5-source_name": "Chain Three",
            "i5-target_name": "Matched Man",
            "i6-action_type": "cross_block",
            "i6-source_system": "pl_superliga",
            "i6-source_player_id": "pl-2",
            "i6-suggested_action": "set_target_ittf_id_on_lower",
            "i6-source_name": "Cross Block Woman",
            "i7-action_type": "cross_link",
            "i7-source_system": "pl_superliga",
            "i7-source_player_id": "pl-rev-keep",
            "i7-target_source_system": "tleague",
            "i7-target_source_player_id": "tl-anchor",
            "i7-suggested_action": "repoint_lower_cluster_members_to_higher",
            "i7-source_name": "Rev Keep",
            "i8-action_type": "cross_link",
            "i8-source_system": "pl_superliga",
            "i8-source_player_id": "pl-rev-drop",
            "i8-target_source_system": "ettu",
            "i8-target_source_player_id": "ettu-dup",
            "i8-source_name": "Rev Drop",
            "i8-target_name": "ETTU Dup",
            "i9-action_type": "intra_merge",
            "i9-source_system": "ettu",
            "i9-source_player_id": "ettu-dup",
            "i9-target_source_system": "ettu",
            "i9-target_source_player_id": "ettu-keep",
            "i9-source_name": "ETTU Dup",
            "i9-target_name": "ETTU Keep",
            "i10-action_type": "cross_link",
            "i10-source_system": "tleague",
            "i10-source_player_id": "tl-m1",
            "i10-target_source_system": "ttbl",
            "i10-target_source_player_id": "ttbl-anchor",
            "i10-source_name": "TL Man One",
            "i10-target_name": "Anchor Man",
            "i11-action_type": "cross_link",
            "i11-source_system": "ettu",
            "i11-source_player_id": "ettu-keep",
            "i11-target_source_system": "tleague",
            "i11-target_source_player_id": "tl-m1",
            "i11-source_name": "ETTU Keep",
            "i11-target_name": "TL Man One",
            "i12-action_type": "wtt_approve",
            "i12-source_system": "ttbl",
            "i12-source_player_id": "ttbl-anchor",
            "i12-target_ittf_id": "999777",
            "i12-source_name": "Anchor Man",
            "i12-target_name": "Unfetched",
            "i13-action_type": "wtt_approve",
            "i13-source_system": "tleague",
            "i13-source_player_id": "tl-anchor",
            "i13-target_ittf_id": "999777",
            "i13-source_name": "Anchor Woman",
            "i13-target_name": "Unfetched",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_bad.status_code == 200
    assert "Nothing was saved" in r_bad.text
    assert "conflicting actions for the same duplicate pair" in r_bad.text
    assert "chained intra-league merge" in r_bad.text
    assert "claim the same ITTF ID 100001" in r_bad.text
    assert "cannot apply cross-league NONE/NONE block" in r_bad.text
    assert "multi-member cluster row" in r_bad.text
    assert "while also merging it away" in r_bad.text
    assert "chained cross-league redirect" in r_bad.text
    assert "opposite-gender players claim the same ITTF ID 999777" in r_bad.text
    pi_cnt = db_connection.execute(
        "SELECT COUNT(*) AS n FROM corrections.player_identity;"
    ).fetchone()
    dis_cnt = db_connection.execute(
        "SELECT COUNT(*) AS n FROM corrections.dismissal;"
    ).fetchone()
    assert pi_cnt is not None
    assert pi_cnt["n"] == 0
    assert dis_cnt is not None
    assert dis_cnt["n"] == 0

    # 3b. Transitive root-anchor collision in same batch (pl-1 -> ttbl-anchor
    #     and pl-dist-1 -> tl-linked whose root is ttbl-anchor) rejects both.
    r_root_col = client.post(
        "/actions/identity/save-all",
        data={
            "_csrf": csrf,
            "next": "/?section=identity",
            "i0-action_type": "cross_link",
            "i0-source_system": "pl_superliga",
            "i0-source_player_id": "pl-1",
            "i0-target_source_system": "ttbl",
            "i0-target_source_player_id": "ttbl-anchor",
            "i0-source_name": "Cross Link Man",
            "i0-target_name": "Anchor Man",
            "i1-action_type": "cross_link",
            "i1-source_system": "pl_superliga",
            "i1-source_player_id": "pl-dist-1",
            "i1-target_source_system": "tleague",
            "i1-target_source_player_id": "tl-linked",
            "i1-source_name": "Distinct One",
            "i1-target_name": "TL Linked Man",
        },
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_root_col.status_code == 200
    assert "Nothing was saved" in r_root_col.text
    assert "link to the same anchor ttbl:ttbl-anchor" in r_root_col.text
    pi_cnt2 = db_connection.execute(
        "SELECT COUNT(*) AS n FROM corrections.player_identity;"
    ).fetchone()
    assert pi_cnt2 is not None
    assert pi_cnt2["n"] == 0

    # 4. Large batch > Starlette default max_fields=1000 (150 rows x 8 fields =
    #    1,200+ fields) parses cleanly without HTTP 500 and saves the chosen row.
    large_payload: dict[str, str] = {"_csrf": csrf, "next": "/?section=identity"}
    for i in range(150):
        large_payload[f"i{i}-action_type"] = "cross_link" if i == 149 else ""
        large_payload[f"i{i}-source_system"] = "pl_superliga"
        large_payload[f"i{i}-source_player_id"] = "pl-1" if i == 149 else f"skip-{i}"
        large_payload[f"i{i}-target_source_system"] = "ttbl"
        large_payload[f"i{i}-target_source_player_id"] = "ttbl-anchor"
        large_payload[f"i{i}-source_name"] = f"Player {i}"
        large_payload[f"i{i}-target_name"] = "Anchor Man"
        large_payload[f"i{i}-note"] = ""
    r_large = client.post(
        "/actions/identity/save-all",
        data=large_payload,
        headers=_CSRF_HEADERS,
        follow_redirects=True,
    )
    assert r_large.status_code == 200
    assert "Updated database with 1 player link (1 linked)." in r_large.text
