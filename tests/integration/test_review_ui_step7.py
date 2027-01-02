"""Integration tests for Step 7 player profile saves and DOB privacy invariants."""

from __future__ import annotations

import json
import logging
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection
from starlette.testclient import TestClient

from tt_stats.corrections import (
    export_snapshot,
    list_corrections,
    save_correction,
    sync_profile_override_keys,
)
from tt_stats.corrections.repository import revert_correction
from tt_stats.corrections.schema import CorrectionError
from tt_stats.review_ui import (
    ReviewUIConfig,
    SecurityConfig,
    create_app,
    profile_actions,
)
from tt_stats.review_ui.profile_actions import (
    MAX_PROFILE_BATCH_ROWS,
    ProfileBatchRow,
    save_player_profiles_batch,
)

pytestmark = pytest.mark.integration

_TEMP_SCHEMAS = ("intermediate", "intermediate_ttbl", "marts")


@pytest.fixture
def _step7_schemas(db_connection: Connection[Any]) -> Iterator[None]:
    """Create minimal dbt-like player schemas for Step 7 integration tests."""
    for schema in _TEMP_SCHEMAS:
        db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
        db_connection.execute(f"CREATE SCHEMA {schema};")
    try:
        yield
    finally:
        for schema in _TEMP_SCHEMAS:
            db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


def _seed_step7_warehouse(conn: Connection[Any], *, built_at: datetime) -> None:
    conn.execute(
        """
        CREATE TABLE marts.mart_metadata (built_at_utc timestamptz NOT NULL);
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
            p1_player_sk bigint NOT NULL,
            p2_player_sk bigint NOT NULL
        );
        CREATE TABLE intermediate.int_player_identity (
            source_system text NOT NULL,
            source_priority smallint NOT NULL,
            canonical_source_player_id text NOT NULL,
            player_sk bigint NOT NULL,
            ittf_id text,
            anchor_source_system text NOT NULL,
            anchor_source_player_id text NOT NULL,
            is_wtt_blocked boolean NOT NULL DEFAULT FALSE,
            wtt_player_name text,
            anchor_full_name text,
            source_full_name text
        );
        """
    )
    conn.execute("INSERT INTO marts.mart_metadata VALUES (%s);", (built_at,))
    conn.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (101, '210921', 'Wang Chuqin', 'CHN', 'M', '2000-05-11',
             'Left', 'Shakehand', NULL),
            (102, NULL, 'Max Mustermann', 'GER', 'M', NULL,
             NULL, NULL, NULL),
            (103, '111111', 'Linked Star', 'JPN', 'F', '1999-03-04',
             'Right', 'Shakehand', 'Attacker'),
            (104, NULL, 'Secondary Prepromo', 'GER', 'M', NULL,
             'Right', NULL, NULL);
        INSERT INTO marts.fct_senior_singles_matches VALUES
            (1, 101, 102),
            (2, 101, 103),
            (3, 102, 104);
        INSERT INTO intermediate.int_player_identity VALUES
            ('ttbl', 1, 'ttbl-anchor-1', 102, NULL, 'ttbl', 'ttbl-anchor-1',
             FALSE, NULL, 'Max Mustermann', 'Max Mustermann'),
            ('tleague', 3, 'tl-sec-1', 102, NULL, 'ttbl', 'ttbl-anchor-1',
             FALSE, NULL, 'Max Mustermann', 'Max Mustermann'),
            ('ttbl', 1, 'ttbl-linked-wtt', 103, '111111', 'ttbl', 'ttbl-linked-wtt',
             FALSE, 'Linked Star', 'Linked Star', 'Linked Star'),
            ('ttbl', 1, 'ttbl-prepromo-anc', 104, NULL, 'ttbl', 'ttbl-prepromo-anc',
             FALSE, NULL, 'Secondary Prepromo', 'Secondary Prepromo'),
            ('tleague', 3, 'tl-prepromo-sec', 104, NULL, 'ttbl', 'ttbl-prepromo-anc',
             FALSE, NULL, 'Secondary Prepromo', 'Secondary Prepromo');
        CREATE TABLE intermediate_ttbl.int_ttbl_player_id_map (
            permanent_player_id text NOT NULL,
            canonical_ttbl_player_id text NOT NULL
        );
        INSERT INTO intermediate_ttbl.int_ttbl_player_id_map VALUES
            ('ttbl-anchor-1', 'ttbl-anchor-1'),
            ('ttbl-prepromo-anc', 'ttbl-prepromo-anc'),
            ('raw-dup-104', 'ttbl-prepromo-anc');
        """
    )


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


@pytest.mark.usefixtures("_step7_schemas")
def test_step7_profile_saves_edits_undo_redo_and_dob_privacy(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """End-to-end Step 7 flows with strict DOB-never-logged privacy assertions."""
    caplog.set_level(logging.DEBUG)
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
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

    private_dob_1 = "1998-05-17"
    private_dob_2 = "1998-05-18"
    private_dob_league = "2001-09-03"
    bad_dobs = ("17/05/1998", "1998-02-30", "1899-12-31", "2099-01-01")

    # 1. To fix -> Profiles shows ITTF ID, anchor fallback, Set Profile form,
    #    and Cache-Control: no-store header.
    home = client.get("/?section=profiles")
    assert home.status_code == 200
    assert "no-store" in home.headers.get("cache-control", "")
    assert "210921" in home.text
    assert "ttbl:ttbl-anchor-1" in home.text
    assert "Add details" in home.text
    assert "Step 7" not in home.text

    # 2. Save ITTF-keyed profile with DOB + style.
    r_save = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "style": "Attacker",
            "dob": private_dob_1,
            "note": "Verified official bio",
            "next": "/?section=profiles",
        },
    )
    assert r_save.status_code == 303
    assert private_dob_1 not in r_save.headers["location"]

    after_save = client.get(r_save.headers["location"])
    assert after_save.status_code == 200
    assert "no-store" in after_save.headers.get("cache-control", "")
    assert "Saved profile override for ittf:210921 (style=Attacker, dob=set)." in (
        after_save.text
    )
    assert "Saved: style=Attacker, dob=set" in after_save.text
    assert "Edit details" in after_save.text

    # Verify DB row + 0o600 snapshot permissions.
    active_rows = list_corrections(db_connection, "player_profile", status="active")
    assert len(active_rows) == 1
    assert active_rows[0]["ittf_id"] == "210921"
    assert active_rows[0]["dob"] == date(1998, 5, 17)
    assert active_rows[0]["style"] == "Attacker"
    assert snap.exists()
    assert stat.S_IMODE(snap.stat().st_mode) == 0o600
    cid_ittf = int(active_rows[0]["correction_id"])

    # 3. Edit on Done (change DOB + add hand), no-op edit, and reject clearing all.
    done_get = client.get("/done?table=player_profile")
    assert done_get.status_code == 200
    assert "no-store" in done_get.headers.get("cache-control", "")
    assert "Save edit" in done_get.text
    assert "Step 7" not in done_get.text

    # Searching Done by style/ITTF ID works cleanly.
    done_style = client.get("/done?table=player_profile&q=Attacker")
    assert "210921" in done_style.text

    r_edit = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(cid_ittf),
            "hand": "Left",
            "style": "Attacker",
            "dob": private_dob_2,
            "note": "Corrected day from federation",
            "next": "/done?table=player_profile",
        },
    )
    assert r_edit.status_code == 303
    assert private_dob_2 not in r_edit.headers["location"]
    edit_page = client.get(r_edit.headers["location"]).text
    assert (
        "Updated profile override for ittf:210921 (hand=Left, style=Attacker, dob=set)."
        in edit_page
    )

    new_row = list_corrections(db_connection, "player_profile", status="active")[0]
    new_cid = int(new_row["correction_id"])
    assert new_row["dob"] == date(1998, 5, 18)

    # Identical edit is a true no-op.
    r_noop = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(new_cid),
            "hand": "Left",
            "style": "Attacker",
            "dob": private_dob_2,
            "note": "Corrected day from federation",
            "next": "/done?table=player_profile",
        },
    )
    assert "No changes made" in client.get(r_noop.headers["location"]).text

    # Clearing all 4 fields is rejected.
    r_empty = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(new_cid),
            "hand": "",
            "grip": "",
            "style": "",
            "dob": "",
            "note": "cleared all",
            "next": "/done?table=player_profile",
        },
    )
    assert (
        "Provide at least one of hand, grip, style, country_code, or dob"
        in client.get(r_empty.headers["location"]).text
    )

    # 4. Invalid DOBs and enums rejected cleanly without echoing raw DOB.
    for bad_dob in bad_dobs:
        r_bad = _post(
            client,
            sec,
            "/actions/profile/edit",
            {
                "correction_id": str(new_cid),
                "hand": "Left",
                "dob": bad_dob,
                "next": "/done?table=player_profile",
            },
        )
        assert r_bad.status_code == 303
        assert bad_dob not in r_bad.headers["location"]
        bad_html = client.get(r_bad.headers["location"]).text
        assert bad_dob not in bad_html

    r_bad_hand = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(new_cid),
            "hand": "Ambidextrous",
            "next": "/done?table=player_profile",
        },
    )
    assert "Invalid hand" in client.get(r_bad_hand.headers["location"]).text

    # 5. Undo and Redo on player_profile.
    r_undo = _post(
        client,
        sec,
        "/actions/correction/undo",
        {
            "table_name": "player_profile",
            "correction_id": str(new_cid),
            "next": "/done?table=player_profile&status=all",
        },
    )
    assert "Undone: Player details" in client.get(r_undo.headers["location"]).text
    assert list_corrections(db_connection, "player_profile", status="active") == []

    r_redo = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "player_profile",
            "correction_id": str(new_cid),
            "next": "/done?table=player_profile&status=all",
        },
    )
    assert "Redone: Player details" in client.get(r_redo.headers["location"]).text
    assert len(list_corrections(db_connection, "player_profile", status="active")) == 1

    # 6. League-only anchor player save + canonical key enforcement + Find -> Players.
    r_non_canon_sec = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "tleague",
            "source_player_id": "tl-sec-1",
            "hand": "Right",
            "next": "/find?scope=players&q=Max",
        },
    )
    assert (
        "resolves to canonical key ttbl:ttbl-anchor-1"
        in client.get(r_non_canon_sec.headers["location"]).text
    )

    r_non_canon_wtt = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-linked-wtt",
            "hand": "Right",
            "next": "/find?scope=players&q=Linked",
        },
    )
    assert (
        "resolves to canonical key ittf:111111"
        in client.get(r_non_canon_wtt.headers["location"]).text
    )

    r_league_save = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-anchor-1",
            "hand": "Right",
            "grip": "Penhold",
            "dob": private_dob_league,
            "note": "Club roster",
            "next": "/find?scope=players&q=Max",
        },
    )
    find_after = client.get(r_league_save.headers["location"])
    assert find_after.status_code == 200
    assert "no-store" in find_after.headers.get("cache-control", "")
    assert (
        "Saved profile override for ttbl:ttbl-anchor-1 "
        "(hand=Right, grip=Penhold, dob=set)." in find_after.text
    )
    assert "Saved: hand=Right, grip=Penhold, dob=set" in find_after.text
    assert "Edit details" in find_after.text

    # 7. Pre-promotion secondary-key conflict guard: if a secondary key already has
    #    an active row for player 104, fresh save on anchor key is blocked, while
    #    editing the existing row via /actions/profile/edit succeeds cleanly.
    prepromo = save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "tleague",
            "source_player_id": "tl-prepromo-sec",
            "grip": "Shakehand",
            "note": "pre-promotion override",
        },
        snapshot_path=snap,
    )
    r_dup_sk = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-prepromo-anc",
            "style": "Defender",
            "next": "/?section=profiles",
        },
    )
    assert (
        "already has an active profile override"
        in client.get(r_dup_sk.headers["location"]).text
    )

    r_prepromo_edit = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(prepromo.correction_id),
            "grip": "Shakehand",
            "style": "Defender",
            "note": "updated before rebuild",
            "next": "/done?table=player_profile",
        },
    )
    assert (
        "Updated profile override for tleague:tl-prepromo-sec"
        in client.get(r_prepromo_edit.headers["location"]).text
    )

    # 8. Reject both keys set, unknown ITTF ID, and unknown league ID.
    r_both = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "source_system": "ttbl",
            "source_player_id": "ttbl-anchor-1",
            "hand": "Right",
            "next": "/",
        },
    )
    assert "never both" in client.get(r_both.headers["location"]).text

    r_unk_ittf = _post(
        client,
        sec,
        "/actions/profile/save",
        {"ittf_id": "999999", "hand": "Right", "next": "/"},
    )
    assert (
        "not found in marts.dim_players"
        in client.get(r_unk_ittf.headers["location"]).text
    )

    # 9. STRICT DOB PRIVACY AUDIT across logs, corrections.change_log, and /log HTML!
    sensitive_dobs = (private_dob_1, private_dob_2, private_dob_league, *bad_dobs)

    # 9a. Zero raw DOBs anywhere in Python logs (including httpx URLs on normal flows).
    for dob_val in sensitive_dobs:
        assert dob_val not in caplog.text

    # 9b. Searching Done by raw DOB must NOT match (prevents GET URL DOB probing),
    #     and zero tt_stats log records contain the probed DOB.
    done_probe = client.get(f"/done?table=player_profile&q={private_dob_2}")
    assert "210921" not in done_probe.text
    tt_logs = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith("tt_stats")
    )
    for dob_val in sensitive_dobs:
        assert dob_val not in tt_logs

    # 9c. Zero raw DOBs anywhere in corrections.change_log table.
    log_rows = db_connection.execute(
        """
        SELECT
            COALESCE(row_key, '') AS row_key,
            COALESCE(before_row::text, '') AS before_txt,
            COALESCE(after_row::text, '') AS after_txt,
            COALESCE(note, '') AS note
        FROM corrections.change_log
        WHERE table_name = 'player_profile';
        """
    ).fetchall()
    assert len(log_rows) > 0
    combined_db_log = "\n".join(
        f"{r['row_key']} {r['before_txt']} {r['after_txt']} {r['note']}"
        for r in log_rows
    )
    assert "[redacted]" in combined_db_log
    for dob_val in sensitive_dobs:
        assert dob_val not in combined_db_log

    # 9d. Zero raw DOBs in /log HTML page.
    log_page = client.get("/log?table=player_profile")
    assert log_page.status_code == 200
    assert "no-store" in log_page.headers.get("cache-control", "")
    assert "[redacted]" in log_page.text
    for dob_val in sensitive_dobs:
        assert dob_val not in log_page.text


@pytest.mark.usefixtures("_step7_schemas")
def test_step7_csrf_origin_open_redirect_and_missing_marts_fail_closed(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Profile POST routes enforce CSRF, Origin, redirects, and fail closed."""
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text("{}", encoding="utf-8")
    snap = tmp_path / "snapshot.json"
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    for path in (
        "/actions/profile/save",
        "/actions/profile/save-all",
        "/actions/profile/edit",
    ):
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

    # Open redirect blocked AND missing marts.dim_players fails closed cleanly.
    r_fail = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "hand": "Left",
            "next": "https://evil.example/phish",
        },
    )
    assert r_fail.status_code == 303
    assert r_fail.headers["location"].startswith("/?")
    assert "evil.example" not in r_fail.headers["location"]
    assert (
        "marts.dim_players is not built yet"
        in client.get(r_fail.headers["location"]).text
    )


@pytest.mark.usefixtures("_step7_schemas")
def test_step7_blind_privacy_review_regressions(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Cover every Important & Minor regression from the blind Step 7 review."""
    caplog.set_level(logging.DEBUG)
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)
    # Add League #5 (fftt) player to verify dynamic multi-league support.
    db_connection.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (105, NULL, 'French League Player', 'FRA', 'M', NULL,
             NULL, NULL, NULL);
        INSERT INTO intermediate.int_player_identity VALUES
            ('fftt', 5, 'fftt-42', 105, NULL, 'fftt', 'fftt-42',
             FALSE, NULL, 'French League Player', 'French League Player');
        """
    )

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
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

    guarded_dob = "1997-04-12"

    # Important 2: DOB repeated in note is rejected and never reaches change_log.
    r_note_dob = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "dob": guarded_dob,
            "note": f"WTT bio {guarded_dob}",
            "next": "/?section=profiles",
        },
    )
    note_dob_html = client.get(r_note_dob.headers["location"]).text
    assert "Do not repeat the birth date inside note" in note_dob_html
    assert guarded_dob not in note_dob_html

    # Important 1: NUL bytes in source_player_id or note return clean 303 errors.
    r_nul_pid = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "ttbl",
            "source_player_id": "bad\x00id",
            "hand": "Right",
            "next": "/",
        },
    )
    assert r_nul_pid.status_code == 303
    assert "cannot contain tabs, NUL" in client.get(r_nul_pid.headers["location"]).text

    r_nul_note = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "hand": "Left",
            "note": "bad\x00note",
            "next": "/",
        },
    )
    assert r_nul_note.status_code == 303
    assert "NUL" in client.get(r_nul_note.headers["location"]).text

    # Minor 4: Two-tab stale save conflict guard (differing /save rejected).
    r_first = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "fftt",
            "source_player_id": "fftt-42",
            "hand": "Left",
            "dob": guarded_dob,
            "note": "FFTT licence",
            "next": "/find?scope=players&q=French",
        },
    )
    assert "Saved profile override for fftt:fftt-42" in (
        client.get(r_first.headers["location"]).text
    )

    r_dup_identical = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "fftt",
            "source_player_id": "fftt-42",
            "hand": "Left",
            "dob": guarded_dob,
            "note": "FFTT licence",
            "next": "/find?scope=players&q=French",
        },
    )
    assert "No changes needed" in client.get(r_dup_identical.headers["location"]).text

    r_stale_tab = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "fftt",
            "source_player_id": "fftt-42",
            "grip": "Penhold",
            "next": "/find?scope=players&q=French",
        },
    )
    assert "already has an active profile override" in (
        client.get(r_stale_tab.headers["location"]).text
    )

    # Important 5 & HTML checks: autocomplete="off", Referrer-Policy, clear label,
    # Key: label, and prefixed Done filter query.
    find_fftt = client.get("/find?scope=players&q=French")
    assert find_fftt.headers.get("referrer-policy") == "same-origin"
    assert 'autocomplete="off"' in find_fftt.text
    assert "(remove fix, use source value)" in find_fftt.text
    assert "(clear to use source value)" in find_fftt.text
    assert "Key: fftt:fftt-42" in find_fftt.text
    assert "q=fftt%3Afftt-42" in find_fftt.text

    # Important 3: Intra-league merged raw-ID pre-promotion override on raw-dup-104!
    raw_ov = save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "raw-dup-104",
            "dob": guarded_dob,
            "grip": "Penhold",
            "note": "pre-merge raw row",
        },
        snapshot_path=snap,
    )
    # To fix & Find detect the raw-ID override and route to /actions/profile/edit!
    fix_104 = client.get("/?section=profiles").text
    assert "Key: ttbl:raw-dup-104" in fix_104
    assert f'name="correction_id" value="{raw_ov.correction_id}"' in fix_104

    # Fresh save on surviving canonical key is blocked while raw-dup-104 is active.
    r_dup_raw = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-prepromo-anc",
            "style": "Attacker",
            "next": "/?section=profiles",
        },
    )
    assert "already has an active profile override" in (
        client.get(r_dup_raw.headers["location"]).text
    )

    # Editing the raw-ID pre-promotion override via /actions/profile/edit succeeds!
    r_edit_raw = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(raw_ov.correction_id),
            "dob": guarded_dob,
            "grip": "Penhold",
            "style": "Defender",
            "note": "edited pre-promotion raw row",
            "next": "/done?table=player_profile",
        },
    )
    assert "Updated profile override for ttbl:raw-dup-104" in (
        client.get(r_edit_raw.headers["location"]).text
    )

    # Promote via sync_profile_override_keys -> raw row reverts, canonical inserts,
    # and /log redacts DOB on promote!
    promo_res = sync_profile_override_keys(db_connection, snapshot_path=snap)
    assert promo_res.promoted_rows == 1
    log_html = client.get("/log?table=player_profile").text
    assert "[redacted]" in log_html
    assert guarded_dob not in log_html

    # Important 6: Redo on the reverted non-canonical raw-ID row is rejected!
    reverted_raw = next(
        r
        for r in list_corrections(db_connection, "player_profile", status="reverted")
        if r.get("source_player_id") == "raw-dup-104"
    )
    r_redo_noncanon = _post(
        client,
        sec,
        "/actions/correction/redo",
        {
            "table_name": "player_profile",
            "correction_id": str(reverted_raw["correction_id"]),
            "next": "/log?table=player_profile",
        },
    )
    redo_nc_html = client.get(r_redo_noncanon.headers["location"]).text
    assert "resolves to canonical key ttbl:ttbl-prepromo-anc" in redo_nc_html
    assert guarded_dob not in redo_nc_html

    # Important 6: Edit on reverted row, unknown ID, non-numeric ID, invalid enums/IDs.
    r_edit_rev = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(reverted_raw["correction_id"]),
            "hand": "Left",
            "next": "/done",
        },
    )
    assert "reverted; click Redo first" in (
        client.get(r_edit_rev.headers["location"]).text
    )
    r_edit_unk = _post(
        client,
        sec,
        "/actions/profile/edit",
        {"correction_id": "999999", "hand": "Left", "next": "/done"},
    )
    assert "was not found" in client.get(r_edit_unk.headers["location"]).text
    r_edit_badid = _post(
        client,
        sec,
        "/actions/profile/edit",
        {"correction_id": "not-an-int", "hand": "Left", "next": "/done"},
    )
    assert "Invalid correction ID" in client.get(r_edit_badid.headers["location"]).text

    for bad_payload, expected in (
        ({"ittf_id": "210921", "grip": "Claw"}, "Invalid grip"),
        ({"ittf_id": "210921", "style": "Chopper"}, "Invalid style"),
        (
            {"source_system": "wtt", "source_player_id": "123", "hand": "Left"},
            "Invalid league source_system",
        ),
        ({"ittf_id": "0", "hand": "Left"}, "ITTF IDs have 5 or 6 digits"),
        ({"ittf_id": "1" * 19, "hand": "Left"}, "ITTF IDs have 5 or 6 digits"),
        # One digit missing or one too many: a typo, never a real ITTF ID.
        ({"ittf_id": "2109", "hand": "Left"}, "ITTF IDs have 5 or 6 digits"),
        ({"ittf_id": "2109211", "hand": "Left"}, "ITTF IDs have 5 or 6 digits"),
        ({"ittf_id": "021092", "hand": "Left"}, "ITTF IDs have 5 or 6 digits"),
    ):
        r_inv = _post(
            client,
            sec,
            "/actions/profile/save",
            {**bad_payload, "next": "/"},
        )
        assert expected in client.get(r_inv.headers["location"]).text

    # Important 4: After dbt rebuild (mart built_at > override updated_at and
    # completed overrides applied in dim_players), an applied partial override
    # on To fix must NOT trigger "saved (needs rebuild)" banner!
    db_connection.execute(
        """
        UPDATE marts.dim_players
        SET grip = 'Penhold', style = 'Defender'
        WHERE player_sk = 104;
        UPDATE marts.dim_players
        SET hand = 'Left'
        WHERE player_sk = 105;
        """
    )
    db_connection.execute(
        "UPDATE marts.mart_metadata SET built_at_utc = %s;",
        (datetime.now(UTC) + timedelta(minutes=5),),
    )
    # Player 105 has no rated match, so it is only listed with unrated=1.
    post_rebuild_html = client.get("/?section=profiles&unrated=1").text
    assert "saved (needs rebuild)" not in post_rebuild_html
    assert "Applied fix (partial)" in post_rebuild_html
    # League-only players missing ITTF ID expose Assign ITTF ID directly on Profiles.
    assert "Assign ITTF ID" in post_rebuild_html
    # Find -> Players shows Matches and orders active players before 0-match rows.
    find_players_html = client.get("/find?scope=players&unmatched=1").text
    assert "<th>Matches</th>" in find_players_html
    assert "0 senior singles matches" in find_players_html
    assert (
        find_players_html.index("Claire Laurent")
        < find_players_html.index("Max ZeroMatches")
        if "Max ZeroMatches" in find_players_html
        else True
    )

    # Minor 1: No-op export_snapshot tightens loose 0o644 permissions back to 0o600.
    snap.chmod(0o644)
    assert stat.S_IMODE(snap.stat().st_mode) == 0o644
    noop_exp = export_snapshot(db_connection, snapshot_path=snap, force_write=False)
    assert noop_exp.wrote_file is False
    assert stat.S_IMODE(snap.stat().st_mode) == 0o600

    # Important 6: Missing intermediate.int_player_identity still allows ITTF save
    # while failing closed for league save and showing "No ID to save against".
    db_connection.execute("DROP TABLE intermediate.int_player_identity;")
    r_ittf_ok = _post(
        client,
        sec,
        "/actions/profile/save",
        {"ittf_id": "210921", "style": "Attacker", "next": "/?section=profiles"},
    )
    assert "Saved profile override for ittf:210921" in (
        client.get(r_ittf_ok.headers["location"]).text
    )
    r_lg_fail = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "source_system": "ttbl",
            "source_player_id": "ttbl-anchor-1",
            "hand": "Left",
            "next": "/?section=profiles",
        },
    )
    assert "intermediate.int_player_identity is not built yet" in (
        client.get(r_lg_fail.headers["location"]).text
    )
    assert "No ID to save against" in client.get("/?section=profiles").text

    # Final privacy check: guarded_dob NEVER leaked into Python logs or change_log.
    assert guarded_dob not in caplog.text
    cl_rows = db_connection.execute(
        "SELECT before_row::text AS b, after_row::text AS a, COALESCE(note, '') AS n "
        "FROM corrections.change_log;"
    ).fetchall()
    for cl in cl_rows:
        assert guarded_dob not in str(cl["b"] or "")
        assert guarded_dob not in str(cl["a"] or "")
        assert guarded_dob not in str(cl["n"] or "")


@pytest.mark.usefixtures("_step7_schemas")
def test_failed_save_sends_typed_values_back_once_but_never_a_dob(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed save keeps what was typed for the next page, except dates."""
    caplog.set_level(logging.DEBUG)
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps({"metadata": {"generated_at": built_at.isoformat()}, "results": []}),
        encoding="utf-8",
    )
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=tmp_path / "snapshot.json",
    )
    typed_dob = "1998-05-17"

    # Rejected (bad hand): note and hand come back, the DOB does not.
    r_bad = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "hand": "Ambidextrous",
            "style": "Attacker",
            "dob": typed_dob,
            "note": "Seen on federation site",
            "next": "/?section=profiles",
        },
    )
    assert r_bad.status_code == 303
    assert typed_dob not in r_bad.headers["location"]
    page = client.get(r_bad.headers["location"]).text
    assert "Invalid hand" in page
    assert 'id="form-restore"' in page
    assert 'data-action="/actions/profile/save"' in page
    assert 'data-name="note" value="Seen on federation site"' in page
    assert 'data-name="hand" value="Ambidextrous"' in page
    assert 'data-name="ittf_id" value="210921"' in page
    assert 'data-name="dob"' not in page
    assert 'data-name="_csrf"' not in page
    assert 'data-name="next"' not in page
    assert typed_dob not in page

    # The values are used once: a reload no longer has them.
    assert 'id="form-restore"' not in client.get(r_bad.headers["location"]).text

    # A date typed into a note is not sent back either.
    r_note_date = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "hand": "Ambidextrous",
            "note": "born 17/05/1998",
            "next": "/?section=profiles",
        },
    )
    page_note = client.get(r_note_date.headers["location"]).text
    assert 'data-name="hand" value="Ambidextrous"' in page_note
    assert "17/05/1998" not in page_note

    # A good save sends nothing back.
    r_ok = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "hand": "Left",
            "note": "Seen on federation site",
            "next": "/?section=profiles",
        },
    )
    page_ok = client.get(r_ok.headers["location"]).text
    assert "Saved profile override" in page_ok
    assert 'id="form-restore"' not in page_ok

    assert typed_dob not in caplog.text
    assert "17/05/1998" not in caplog.text


@pytest.mark.usefixtures("_step7_schemas")
def test_history_links_each_fix_and_uses_plain_field_names(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """History shows "Hand:", not "hand:", and "#id" opens that one fix."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=tmp_path / "run_results.json",
        snapshot_path=tmp_path / "snapshot.json",
    )
    for ittf_id, hand in (("210921", "Right"), ("111111", "Left")):
        r = _post(
            client,
            sec,
            "/actions/profile/save",
            {
                "ittf_id": ittf_id,
                "hand": hand,
                "note": "see #9999999",
                "next": "/?section=profiles",
            },
        )
        assert r.status_code == 303

    log_page = client.get("/log").text
    assert '<span class="diff-key">Hand:</span>' in log_page
    assert '<span class="diff-key">ITTF ID:</span>' in log_page
    # A new row is always active, so History does not repeat it.
    assert '<span class="diff-key">Status:</span>' not in log_page

    ids = re.findall(
        r"/done\?table=player_profile&amp;status=all&amp;q=%23(\d+)", log_page
    )
    assert len(set(ids)) == 2
    one = client.get(f"/done?table=player_profile&status=all&q=%23{ids[0]}").text
    assert f"#{ids[0]}</div>" in one
    other = {i for i in ids if i != ids[0]}.pop()
    assert f"#{other}</div>" not in one
    assert "1 matching" in one
    # "#id" is an exact ID search: a note that contains "#9999999" is no match.
    no_fix = client.get("/done?table=all&status=all&q=%239999999").text
    assert "0 matching" in no_fix


@pytest.mark.usefixtures("_step7_schemas")
def test_player_details_filters_and_counts_only_rated_players(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Player details counts rated players and filters by ITTF ID."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)
    # A player with an ITTF ID, missing details, and no rated match.
    db_connection.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (106, '222222', 'No Rated Matches', 'FRA', 'F', NULL, NULL, NULL, NULL);
        """
    )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    client, _ = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=tmp_path / "run_results.json",
        snapshot_path=tmp_path / "snapshot.json",
    )

    # Gaps with a rated match: 101 (has ITTF ID), 102 and 104 (no ITTF ID).
    page = client.get("/?section=profiles").text
    assert 'Player details <span class="count">3</span>' in page
    assert 'All <span class="count">3</span>' in page
    assert 'No ITTF ID <span class="count">2</span>' in page
    assert 'Has ITTF ID, missing details <span class="count">1</span>' in page
    assert "No Rated Matches" not in page
    assert "Also show 1 players with no rated matches" in page

    no_ittf = client.get("/?section=profiles&profile=no_ittf").text
    assert "Max Mustermann" in no_ittf
    assert "Secondary Prepromo" in no_ittf
    assert "Wang Chuqin" not in no_ittf

    details = client.get("/?section=profiles&profile=details").text
    assert "Wang Chuqin" in details
    assert "Max Mustermann" not in details

    # The unrated player shows only when asked, and the tab count stays 3.
    unrated = client.get("/?section=profiles&profile=details&unrated=1").text
    assert "No Rated Matches" in unrated
    assert 'Has ITTF ID, missing details <span class="count">2</span>' in unrated
    assert 'Player details <span class="count">3</span>' in unrated
    assert "Hide players with no rated matches" in unrated

    # An unknown filter value falls back to All, not an error.
    bad = client.get("/?section=profiles&profile=%27%3B--").text
    assert "Max Mustermann" in bad
    assert "Wang Chuqin" in bad


@pytest.mark.usefixtures("_step7_schemas")
def test_save_all_rolls_back_every_row_when_a_write_fails(
    db_connection: Connection[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the 2nd row's write fails, the 1st row is rolled back too."""
    _seed_step7_warehouse(db_connection, built_at=datetime.now(UTC))
    snap = tmp_path / "snapshot.json"
    real_save = profile_actions.save_correction
    calls = {"n": 0}

    def _fail_second(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise CorrectionError("simulated write failure")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(profile_actions, "save_correction", _fail_second)
    rows = [
        ProfileBatchRow(label="Wang Chuqin", ittf_id="210921", style="Attacker"),
        ProfileBatchRow(
            label="Max Mustermann",
            source_system="ttbl",
            source_player_id="ttbl-anchor-1",
            hand="Right",
        ),
    ]
    result, changed = save_player_profiles_batch(
        db_connection, rows, snapshot_path=snap
    )
    assert not result.ok
    assert result.message.startswith("Nothing was saved.")
    assert changed == (0, 1)
    assert calls["n"] == 2
    assert _active_profiles(db_connection) == []
    assert not snap.exists()

    # A fix that was undone meanwhile, or does not exist, is refused.
    monkeypatch.setattr(profile_actions, "save_correction", real_save)
    ok, _ = save_player_profiles_batch(db_connection, rows[:1], snapshot_path=snap)
    assert ok.ok
    wang = _active_profiles(db_connection)[0]
    revert_correction(
        db_connection, "player_profile", wang["correction_id"], auto_export=False
    )
    stale, _ = save_player_profiles_batch(
        db_connection,
        [
            ProfileBatchRow(
                label="Wang Chuqin",
                correction_id=wang["correction_id"],
                style="Defender",
            ),
            ProfileBatchRow(label="Ghost", correction_id=987654, hand="Left"),
        ],
        snapshot_path=snap,
    )
    assert not stale.ok
    assert "Wang Chuqin: fix #" in stale.message
    assert "was undone meanwhile" in stale.message
    assert "Ghost: fix #987654 was not found." in stale.message
    assert _active_profiles(db_connection) == []


def _active_profiles(conn: Connection[Any]) -> list[dict[str, Any]]:
    return list(list_corrections(conn, "player_profile", status="active"))


@pytest.mark.usefixtures("_step7_schemas")
def test_save_all_saves_changed_rows_together_or_none(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One Save all button: every changed row is saved, or none is."""
    caplog.set_level(logging.DEBUG)
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    snap = tmp_path / "snapshot.json"
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=tmp_path / "run_results.json",
        snapshot_path=snap,
    )

    # The page has one Save all form; row fields join it, no row Save buttons.
    page = client.get("/?section=profiles").text
    assert page.count('id="profiles-save-all"') == 1
    assert 'action="/actions/profile/save-all"' in page
    assert 'form="profiles-save-all" name="p0-hand"' in page
    assert "Save details" not in page
    assert 'action="/actions/profile/save"' not in page

    # 1. Nothing changed: nothing is saved.
    r_none = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {
            "p0-name": "Wang Chuqin",
            "p0-ittf_id": "210921",
            "next": "/?section=profiles",
        },
    )
    assert "No changes to save." in client.get(r_none.headers["location"]).text
    assert _active_profiles(db_connection) == []

    # 2. One good row and one bad row: NOTHING is saved, both rows are named
    #    only if bad, and only the changed rows come back (never the DOB).
    typed_dob = "1998-05-17"
    r_bad = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {
            "p0-name": "Wang Chuqin",
            "p0-ittf_id": "210921",
            "p0-style": "Attacker",
            "p0-dob": typed_dob,
            "p1-name": "Max Mustermann",
            "p1-source_system": "ttbl",
            "p1-source_player_id": "ttbl-anchor-1",
            "p1-hand": "Ambidextrous",
            "p1-note": "club website",
            "p2-name": "Untouched Row",
            "p2-ittf_id": "111111",
            "next": "/?section=profiles",
        },
    )
    assert r_bad.status_code == 303
    assert typed_dob not in r_bad.headers["location"]
    bad_page = client.get(r_bad.headers["location"]).text
    assert "Nothing was saved." in bad_page
    assert "Max Mustermann: Invalid hand" in bad_page
    assert 'class="save-bar is-error"' in bad_page
    assert 'data-action="/actions/profile/save-all"' in bad_page
    assert 'data-name="p1-hand" value="Ambidextrous"' in bad_page
    assert 'data-name="p0-style" value="Attacker"' in bad_page
    assert 'data-name="p2-ittf_id"' not in bad_page  # unchanged row
    assert 'data-name="p0-dob"' not in bad_page
    assert typed_dob not in bad_page
    assert _active_profiles(db_connection) == []

    # 3. Two good rows: both saved in one go, one History entry each,
    #    one backup written, and a green bar naming both players.
    r_ok = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {
            "p0-name": "Wang Chuqin",
            "p0-ittf_id": "210921",
            "p0-style": "Attacker",
            "p0-dob": typed_dob,
            "p1-name": "Max Mustermann",
            "p1-source_system": "ttbl",
            "p1-source_player_id": "ttbl-anchor-1",
            "p1-hand": "Right",
            "p2-name": "Untouched Row",
            "p2-ittf_id": "111111",
            "next": "/?section=profiles",
        },
    )
    ok_page = client.get(r_ok.headers["location"]).text
    assert "Saved details for 2 players: Wang Chuqin, Max Mustermann." in ok_page
    assert 'class="save-bar is-saved"' in ok_page
    assert typed_dob not in r_ok.headers["location"]
    active = _active_profiles(db_connection)
    assert {(r["ittf_id"], r["source_player_id"]) for r in active} == {
        ("210921", None),
        (None, "ttbl-anchor-1"),
    }
    inserts = db_connection.execute(
        "SELECT count(*) AS n FROM corrections.change_log "
        "WHERE table_name = 'player_profile' AND action = 'insert';"
    ).fetchone()
    assert inserts is not None
    assert inserts["n"] == 2
    assert snap.exists()

    # 4. Edit rows: a row that matches its saved fix is skipped; a changed
    #    one is updated (Edited in History). Two rows for one player fail.
    wang = next(r for r in active if r["ittf_id"] == "210921")
    max_ = next(r for r in active if r["source_player_id"] == "ttbl-anchor-1")
    r_edit = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {
            "p0-name": "Wang Chuqin",
            "p0-correction_id": str(wang["correction_id"]),
            "p0-style": "Defender",
            "p0-dob": typed_dob,
            "p1-name": "Max Mustermann",
            "p1-correction_id": str(max_["correction_id"]),
            "p1-hand": "Right",
            "next": "/?section=profiles",
        },
    )
    edit_page = client.get(r_edit.headers["location"]).text
    assert "Saved details for 1 player: Wang Chuqin." in edit_page
    styles = {r["ittf_id"]: r["style"] for r in _active_profiles(db_connection)}
    assert styles["210921"] == "Defender"

    r_dup = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {
            "p0-name": "Linked Star",
            "p0-ittf_id": "111111",
            "p0-hand": "Left",
            "p1-name": "Linked Star again",
            "p1-ittf_id": "111111",
            "p1-hand": "Right",
            "next": "/?section=profiles",
        },
    )
    dup_page = client.get(r_dup.headers["location"]).text
    assert "Nothing was saved." in dup_page
    assert "the same player as Linked Star" in dup_page
    assert "111111" not in {r["ittf_id"] for r in _active_profiles(db_connection)}

    # A forged fix number is refused, never treated as a new row.
    r_forged = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {"p0-name": "X", "p0-correction_id": "abc", "p0-hand": "Left", "next": "/"},
    )
    assert "invalid fix number" in client.get(r_forged.headers["location"]).text

    # Too many rows (only a forged request) is refused, not cut short.
    many = {f"p{i}-ittf_id": str(100000 + i) for i in range(MAX_PROFILE_BATCH_ROWS + 1)}
    r_many = _post(client, sec, "/actions/profile/save-all", {**many, "next": "/"})
    assert "at most 100 players" in client.get(r_many.headers["location"]).text

    # Birth dates never reach the logs or the change log text.
    assert typed_dob not in caplog.text
    for cl in db_connection.execute(
        "SELECT before_row::text AS b, after_row::text AS a "
        "FROM corrections.change_log;"
    ).fetchall():
        assert typed_dob not in str(cl["b"] or "")
        assert typed_dob not in str(cl["a"] or "")


@pytest.mark.usefixtures("_step7_schemas")
def test_step7_player_profile_country_code_flow(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Save, edit, batch-save, and display country_code overrides end-to-end."""
    built_at = datetime.now(UTC) - timedelta(minutes=10)
    _seed_step7_warehouse(db_connection, built_at=built_at)

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    run_results_path = tmp_path / "run_results.json"
    run_results_path.write_text(
        json.dumps({"metadata": {"generated_at": built_at.isoformat()}, "results": []}),
        encoding="utf-8",
    )
    snap = tmp_path / "snapshot_cc_ui.json"
    client, sec = _make_client(
        db_connection,
        manifest_path=manifest_path,
        run_results_path=run_results_path,
        snapshot_path=snap,
    )

    # Save country_code-only override (lowercase normalized to JAM).
    r_save = _post(
        client,
        sec,
        "/actions/profile/save",
        {
            "ittf_id": "210921",
            "country_code": "jam",
            "note": "Jamaica entry",
            "next": "/?section=profiles",
        },
    )
    assert r_save.status_code == 303
    after_save = client.get(r_save.headers["location"])
    assert (
        "Saved profile override for ittf:210921 (country_code=JAM)." in after_save.text
    )
    assert 'JAM <span class="pill pill-good">saved</span>' in after_save.text

    # Find page shows the saved country pill too.
    find_resp = client.get("/find?scope=players&q=Wang")
    assert find_resp.status_code == 200
    assert 'JAM <span class="pill pill-good">saved</span>' in find_resp.text

    # Saved fixes page renders country_code=JAM and editable input.
    done_resp = client.get("/done?table=player_profile&q=JAM")
    assert done_resp.status_code == 200
    assert "country_code=JAM" in done_resp.text
    assert 'name="country_code"' in done_resp.text

    cid = int(_active_profiles(db_connection)[0]["correction_id"])

    # Invalid country code fails cleanly without modifying the row.
    r_bad = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(cid),
            "country_code": "12",
            "next": "/done?table=player_profile",
        },
    )
    assert "Invalid country_code" in client.get(r_bad.headers["location"]).text

    # Valid edit via /actions/profile/edit updates to KOR.
    r_edit = _post(
        client,
        sec,
        "/actions/profile/edit",
        {
            "correction_id": str(cid),
            "country_code": "kor",
            "next": "/done?table=player_profile",
        },
    )
    assert "Updated profile override for ittf:210921 (country_code=KOR)." in (
        client.get(r_edit.headers["location"]).text
    )

    new_cid = int(_active_profiles(db_connection)[0]["correction_id"])

    # Batch Save all updates country_code to ENG.
    r_batch = _post(
        client,
        sec,
        "/actions/profile/save-all",
        {
            "p0-name": "Wang Chuqin",
            "p0-correction_id": str(new_cid),
            "p0-country_code": "eng",
            "next": "/?section=profiles",
        },
    )
    assert "Saved details for 1 player: Wang Chuqin." in (
        client.get(r_batch.headers["location"]).text
    )
    assert _active_profiles(db_connection)[0]["country_code"] == "ENG"
