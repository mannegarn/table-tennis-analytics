"""Integration tests for Step 3 cutover helpers against ``tt_stats_test``.

Covers:
- ``sync_profile_override_keys`` (WTT, cross-league, and intra-league promotion
  and merge without DOB leaks).
- ``video_identify`` Postgres mode reading/writing ``corrections.event_sponsor``.
- ``health_report`` Postgres-backed pending sponsor and profile summaries.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from psycopg import Connection

from tt_stats.corrections import (
    list_change_log,
    list_corrections,
    save_correction,
    sync_profile_override_keys,
)
from tt_stats.event_sponsors.video_identify import (
    AUTO_SOURCE_TAG,
    PendingEvent,
    ResolvedVideo,
    TableIdentification,
    fetch_pending_events_from_db,
    identify_missing_sponsors,
)
from tt_stats.health_report import (
    collect_health_report_data,
    render_health_report,
)
from tt_stats.players.identity_review import (
    REVIEW_FIELDNAMES,
    apply_identity_review_csv,
    render_review_csv,
)

pytestmark = pytest.mark.integration

_TEMP_SCHEMAS = (
    "intermediate",
    "intermediate_ttbl",
    "staging_wtt",
    "marts_wtt",
    "marts",
)


@pytest.fixture
def _step3_warehouse_schemas(db_connection: Connection[Any]) -> Iterator[None]:
    """Create and clean up minimal dbt-like schemas for Step 3 tests."""
    for schema in _TEMP_SCHEMAS:
        db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")
        db_connection.execute(f"CREATE SCHEMA {schema};")
    try:
        yield
    finally:
        for schema in _TEMP_SCHEMAS:
            db_connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE;")


@pytest.mark.usefixtures("_step3_warehouse_schemas")
def test_sync_profile_override_keys_promotes_merges_and_hides_dob(
    db_connection: Connection[Any],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Profile overrides follow players across WTT, cross-league, and dup merges."""
    db_connection.execute(
        """
        CREATE TABLE intermediate.int_player_identity (
            source_system text NOT NULL,
            source_priority integer NOT NULL,
            canonical_source_player_id text NOT NULL,
            anchor_source_system text NOT NULL,
            anchor_source_player_id text NOT NULL,
            ittf_id text
        );
        CREATE TABLE intermediate_ttbl.int_ttbl_player_id_map (
            league_player_id text NOT NULL,
            resolved_league_player_id text NOT NULL,
            season_player_id text NOT NULL,
            permanent_player_id text NOT NULL,
            canonical_ttbl_player_id text NOT NULL
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO intermediate.int_player_identity VALUES
            ('ttbl', 1, 't-wtt', 'ttbl', 't-wtt', '200555'),
            ('tleague', 3, 'tl-merge', 'ttbl', 't-anchor', NULL),
            ('ttbl', 1, 't-anchor', 'ttbl', 't-anchor', NULL),
            ('ttbl', 1, 't-canon', 'ttbl', 't-canon', NULL),
            ('ttbl', 1, 'z-canon', 'ttbl', 'z-canon', '200999'),
            ('ttbl', 1, 't-stay', 'ttbl', 't-stay', NULL);
        INSERT INTO intermediate_ttbl.int_ttbl_player_id_map VALUES
            ('lp-1', 'lp-1', 'sp-1', 't-raw-dup', 't-canon'),
            ('lp-2', 'lp-2', 'sp-2', 't-canon', 't-canon'),
            ('lp-3', 'lp-3', 'sp-3', 'a-raw-dup', 'z-canon'),
            ('lp-4', 'lp-4', 'sp-4', 'z-canon', 'z-canon'),
            ('lp-5', 'lp-5', 'sp-5', 't-stay', 't-stay');
        """
    )

    snap = tmp_path / "snapshot.json"
    dob_target = date(1998, 4, 10)
    dob_source = date(1998, 5, 11)

    # 1. League player later matched to WTT -> promotes to ittf:200555.
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "t-wtt",
            "style": "Defender",
            "note": "manual style",
        },
        snapshot_path=snap,
    )
    # 2. Target anchor already has DOB + hand; cross-league source has conflicting
    #    DOB + new style -> target DOB/hand preserved, style filled, DOB not logged.
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "t-anchor",
            "dob": dob_target,
            "hand": "Right",
            "note": "anchor note",
        },
        snapshot_path=snap,
    )
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "tleague",
            "source_player_id": "tl-merge",
            "dob": dob_source,
            "style": "Attacker",
            "note": "tleague note",
        },
        snapshot_path=snap,
    )
    # 3. Intra-league raw duplicate (distinct permanent_player_id vs league_player_id)
    #    -> promotes to canonical ttbl:t-canon.
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "t-raw-dup",
            "grip": "Penhold",
        },
        snapshot_path=snap,
    )
    # 4. Both merged-away raw duplicate ('a-raw-dup') and surviving canonical ID
    #    ('z-canon') redirect to ittf:200999 -> canonical must win ties despite
    #    lexicographically larger ID, while raw duplicate fills missing fields.
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "a-raw-dup",
            "hand": "Left",
            "style": "Defender",
        },
        snapshot_path=snap,
    )
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "z-canon",
            "hand": "Right",
        },
        snapshot_path=snap,
    )
    # 5. Already canonical -> untouched.
    save_correction(
        db_connection,
        "player_profile",
        {
            "source_system": "ttbl",
            "source_player_id": "t-stay",
            "hand": "Left",
        },
        snapshot_path=snap,
    )

    caplog.set_level(logging.WARNING)
    res = sync_profile_override_keys(db_connection, snapshot_path=snap)
    assert res.checked_rows == 7
    assert res.promoted_rows == 5
    assert res.merged_rows == 2
    assert res.wrote_snapshot is True
    assert res.skipped_reason is None

    # Conflict warning mentions field name 'dob' but NEVER raw birth dates.
    assert "dob" in caplog.text
    assert dob_target.isoformat() not in caplog.text
    assert dob_source.isoformat() not in caplog.text

    active = list_corrections(db_connection, "player_profile", status="active")
    by_key = {
        (
            ("ittf", r["ittf_id"])
            if r["ittf_id"] is not None
            else (r["source_system"], r["source_player_id"])
        ): r
        for r in active
    }
    assert set(by_key) == {
        ("ittf", "200555"),
        ("ittf", "200999"),
        ("ttbl", "t-anchor"),
        ("ttbl", "t-canon"),
        ("ttbl", "t-stay"),
    }
    assert by_key[("ittf", "200555")]["style"] == "Defender"
    assert by_key[("ittf", "200555")]["note"] == "manual style"
    assert by_key[("ittf", "200999")]["hand"] == "Right"
    assert by_key[("ittf", "200999")]["style"] == "Defender"
    assert by_key[("ttbl", "t-anchor")]["dob"] == dob_target
    assert by_key[("ttbl", "t-anchor")]["hand"] == "Right"
    assert by_key[("ttbl", "t-anchor")]["style"] == "Attacker"
    assert by_key[("ttbl", "t-anchor")]["note"] == "anchor note"
    assert by_key[("ttbl", "t-canon")]["grip"] == "Penhold"
    assert by_key[("ttbl", "t-stay")]["hand"] == "Left"

    # Change log records 5 promotes + 7 reverts (5 source rows + 2 replaced targets)
    # and still redacts DOBs.
    logs = list_change_log(db_connection, table_name="player_profile", limit=50)
    actions = [entry["action"] for entry in logs]
    assert actions.count("promote") == 5
    assert actions.count("revert") == 7
    for entry in logs:
        assert dob_target.isoformat() not in str(entry)
        assert dob_source.isoformat() not in str(entry)

    # Idempotent on second run.
    res2 = sync_profile_override_keys(db_connection, snapshot_path=snap)
    assert res2.promoted_rows == 0
    assert res2.wrote_snapshot is False


@pytest.mark.usefixtures("_step3_warehouse_schemas")
def test_video_identify_postgres_mode_preserves_ball_and_never_overwrites(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Postgres mode selects pending senior events and preserves ball_sponsor."""
    db_connection.execute(
        """
        CREATE TABLE marts_wtt.dim_events (
            event_sk bigint PRIMARY KEY,
            source_event_id bigint NOT NULL,
            event_name text NOT NULL,
            start_date date,
            table_sponsor text
        );
        CREATE TABLE staging_wtt.stg_match_details (
            event_id bigint NOT NULL,
            document_code text NOT NULL
        );
        CREATE TABLE marts_wtt.fct_senior_singles_matches (
            event_sk bigint NOT NULL,
            match_sk bigint NOT NULL
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts_wtt.dim_events VALUES
            (1, 3001, 'WTT Feeder Partial 2026', '2026-02-01', NULL),
            (2, 3002, 'WTT Feeder Missing 2026', '2026-03-01', NULL),
            (3, 3003, 'WTT Already Overridden 2026', '2026-01-15', 'Butterfly'),
            (4, 3004, 'WTT Sponsor Link Event 2026', '2026-01-20', 'Stiga'),
            (5, 3005, 'WTT Youth Contender 2026', '2026-02-10', NULL),
            (6, 3006, 'WTT Future Event 2026', '2026-12-25', NULL);
        INSERT INTO staging_wtt.stg_match_details VALUES
            (3001, 'TTEMSINGLES-----------RND1000100----------'),
            (3002, 'TTEWDOUBLES-----------RND1000100----------'),
            (3003, 'TTEMSINGLES-----------RND1000100----------'),
            (3004, 'TTEMSINGLES-----------RND1000100----------'),
            (3005, 'TTEMSINGLES-U19-------RND1000100----------'),
            (3006, 'TTEMSINGLES-----------RND1000100----------');
        INSERT INTO marts_wtt.fct_senior_singles_matches VALUES (1, 1001);
        """
    )

    snap = tmp_path / "snapshot.json"
    # Event 3001 has a manual ball_sponsor and note, table_sponsor NULL.
    save_correction(
        db_connection,
        "event_sponsor",
        {
            "event_id": 3001,
            "ball_sponsor": "DHS",
            "note": "keep this note",
        },
        snapshot_path=snap,
    )
    # Event 3003 already has a manual table_sponsor.
    save_correction(
        db_connection,
        "event_sponsor",
        {
            "event_id": 3003,
            "table_sponsor": "Butterfly",
            "table_sponsor_source": "manual",
        },
        snapshot_path=snap,
    )

    today = date(2026, 11, 20)
    pending = fetch_pending_events_from_db(db_connection, today=today)
    assert pending is not None
    assert [e.event_id for e in pending] == [3001, 3002]

    def fake_search(event: PendingEvent) -> ResolvedVideo:
        return ResolvedVideo(
            video_id=f"vid_{event.event_id}",
            webpage_url=f"https://www.youtube.com/watch?v=vid_{event.event_id}",
            stream_url=f"https://cdn.example/{event.event_id}.mp4",
            title=event.event_name,
            channel="World Table Tennis",
            duration=1200.0,
            upload_date=event.start_date,
            http_headers={},
        )

    def fake_extract(
        video: ResolvedVideo,
        output_dir: Path,
        *,
        num_frames: int = 6,
    ) -> list[Path]:
        output_dir.mkdir(parents=True, exist_ok=True)
        frame = output_dir / "frame_01.jpg"
        frame.write_bytes(b"\xff\xd8\xffframe")
        return [frame]

    def fake_identify(
        frame_paths: Sequence[Path],
        *,
        event: PendingEvent,
        api_key: str,
        model: str,
    ) -> TableIdentification:
        brand = "Donic" if event.event_id == 3001 else "Tibhar"
        return TableIdentification(
            table_manufacturer=brand,
            confidence="high",
            evidence=f"Clear {brand} logo.",
        )

    # Dry run does not mutate DB or overwrite snapshot.
    snap_before = snap.read_bytes()
    dry = identify_missing_sponsors(
        conn=db_connection,
        snapshot_path=snap,
        api_key="test-key",
        dry_run=True,
        sleep_seconds=0.0,
        today=today,
        search_fn=fake_search,
        extract_fn=fake_extract,
        identify_fn=fake_identify,
    )
    assert dry.csv_path is None
    assert dry.candidates == 2
    assert dry.updated == 2
    assert dry.wrote_file is False
    assert snap.read_bytes() == snap_before

    # Live run writes 3001 + 3002 and exports snapshot.
    live = identify_missing_sponsors(
        conn=db_connection,
        snapshot_path=snap,
        api_key="test-key",
        dry_run=False,
        sleep_seconds=0.0,
        today=today,
        search_fn=fake_search,
        extract_fn=fake_extract,
        identify_fn=fake_identify,
    )
    assert live.candidates == 2
    assert live.updated == 2
    assert live.errors == 0
    assert live.wrote_file is True

    active = {
        int(r["event_id"]): r
        for r in list_corrections(db_connection, "event_sponsor", status="active")
    }
    assert active[3001]["ball_sponsor"] == "DHS"
    assert active[3001]["table_sponsor"] == "Donic"
    assert active[3001]["table_sponsor_source"] == AUTO_SOURCE_TAG
    assert active[3001]["note"] == "keep this note"
    assert active[3002]["table_sponsor"] == "Tibhar"
    assert active[3002]["table_sponsor_source"] == AUTO_SOURCE_TAG
    assert active[3003]["table_sponsor"] == "Butterfly"
    assert active[3003]["table_sponsor_source"] == "manual"

    # Targeting an already-filled event_id=3003 must NEVER overwrite Butterfly.
    overwrite_attempt = identify_missing_sponsors(
        conn=db_connection,
        snapshot_path=snap,
        api_key="test-key",
        event_ids=[3003],
        dry_run=False,
        sleep_seconds=0.0,
        today=today,
        search_fn=fake_search,
        extract_fn=fake_extract,
        identify_fn=fake_identify,
    )
    assert overwrite_attempt.candidates == 1
    assert overwrite_attempt.updated == 0
    assert overwrite_attempt.wrote_file is False
    after = {
        int(r["event_id"]): r
        for r in list_corrections(db_connection, "event_sponsor", status="active")
    }
    assert after[3003]["table_sponsor"] == "Butterfly"
    assert after[3003]["table_sponsor_source"] == "manual"


@pytest.mark.usefixtures("_step3_warehouse_schemas")
def test_health_report_uses_postgres_corrections_and_redacts_dob(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """Health report reads pending sponsor and profile stats from Postgres cleanly."""
    sample_dob = "1995-07-19"
    db_connection.execute(
        """
        CREATE TABLE marts_wtt.dim_events (
            event_sk bigint PRIMARY KEY,
            source_event_id bigint NOT NULL,
            event_name text NOT NULL,
            start_date date,
            table_sponsor text
        );
        CREATE TABLE staging_wtt.stg_match_details (
            event_id bigint NOT NULL,
            document_code text NOT NULL
        );
        CREATE TABLE marts_wtt.fct_senior_singles_matches (
            event_sk bigint NOT NULL,
            match_sk bigint NOT NULL
        );
        CREATE TABLE marts.dim_players (
            player_sk bigint PRIMARY KEY,
            dob date,
            hand text,
            grip text,
            style text
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts_wtt.dim_events VALUES
            (1, 4001, 'WTT Covered 2026', '2026-01-10', 'DHS'),
            (2, 4002, 'WTT Missing Table 2026', '2026-02-15', NULL),
            (3, 4003, 'WTT Ball Override Sponsor Link 2026', '2026-02-20', 'Stiga');
        INSERT INTO staging_wtt.stg_match_details VALUES
            (4001, 'TTEMSINGLES-----------RND1000100----------'),
            (4002, 'TTEMSINGLES-----------RND1000100----------'),
            (4003, 'TTEMSINGLES-----------RND1000100----------');
        INSERT INTO marts_wtt.fct_senior_singles_matches VALUES
            (1, 10), (2, 20), (3, 30);
        """
    )
    db_connection.execute(
        """
        INSERT INTO marts.dim_players VALUES
            (1, %s::date, 'Right', 'Shakehand', 'Attacker'),
            (2, %s::date, 'Left', NULL, 'Defender');
        """,
        (sample_dob, sample_dob),
    )

    snap = tmp_path / "snapshot.json"
    save_correction(
        db_connection,
        "event_sponsor",
        {"event_id": 4001, "table_sponsor": "DHS"},
        snapshot_path=snap,
    )
    # Ball-only override where dim_events.table_sponsor is populated via sponsor_link
    # must NOT be flagged as missing table_sponsor.
    save_correction(
        db_connection,
        "event_sponsor",
        {"event_id": 4003, "ball_sponsor": "DHS"},
        snapshot_path=snap,
    )

    data = collect_health_report_data(
        db_connection,
        run_results_path=tmp_path / "missing_run_results.json",
        manifest_path=tmp_path / "missing_manifest.json",
        identity_review_csv_path=tmp_path / "missing_review.csv",
    )
    assert data.seed_summary.source == "postgres"
    assert data.seed_summary.sponsors_lock_present is False
    assert data.seed_summary.sponsors_total == 2
    assert len(data.seed_summary.sponsors_blank_rows) == 1
    assert data.seed_summary.sponsors_blank_rows[0].event_id == "4002"
    assert data.seed_summary.profiles_total == 2
    assert data.seed_summary.profiles_missing_any == 1

    md = render_health_report(data)
    assert "### Event Sponsor Overrides (`corrections.event_sponsor`)" in md
    assert "### Player Profile Coverage (`marts.dim_players`" in md
    assert "1 of 2 players still missing `hand`, `grip`, or `style`." in md
    assert "4002" in md
    assert "4003" not in md
    assert sample_dob not in md
    assert "\u2014" not in md


@pytest.mark.usefixtures("_step3_warehouse_schemas")
def test_identity_review_apply_postgres_mode_writes_corrections_and_snapshot(
    db_connection: Connection[Any],
    tmp_path: Path,
) -> None:
    """apply_identity_review_csv defaults to Postgres corrections.player_identity."""
    db_connection.execute(
        """
        CREATE TABLE intermediate.int_player_identity (
            source_system text NOT NULL,
            source_priority integer NOT NULL,
            canonical_source_player_id text NOT NULL,
            ittf_id text,
            gender text,
            is_wtt_blocked boolean NOT NULL,
            is_cross_league_linked boolean NOT NULL,
            anchor_source_system text NOT NULL,
            anchor_source_player_id text NOT NULL
        );
        CREATE TABLE marts_wtt.dim_players (
            ittf_id text PRIMARY KEY,
            gender text
        );
        """
    )
    db_connection.execute(
        """
        INSERT INTO intermediate.int_player_identity VALUES
            ('ttbl', 1, 't-100', NULL, 'M', FALSE, FALSE, 'ttbl', 't-100'),
            ('ttbl', 1, 't-200', NULL, 'M', FALSE, FALSE, 'ttbl', 't-200');
        INSERT INTO marts_wtt.dim_players VALUES
            ('123456', 'M'),
            ('654321', 'M');
        """
    )

    review_csv = tmp_path / "player_identity_review.csv"
    base_yes = dict.fromkeys(REVIEW_FIELDNAMES, "")
    base_yes.update(
        {
            "review_type": "wtt_match",
            "decision": "yes",
            "source_system": "ttbl",
            "source_id": "t-100",
            "target_system": "wtt",
            "target_id": "123456",
            "notes": "confirmed in review",
        }
    )
    base_no = dict.fromkeys(REVIEW_FIELDNAMES, "")
    base_no.update(
        {
            "review_type": "wtt_match",
            "decision": "no",
            "source_system": "ttbl",
            "source_id": "t-200",
            "target_system": "wtt",
            "target_id": "654321",
            "notes": "different person",
        }
    )
    review_csv.write_bytes(render_review_csv([base_yes, base_no]))

    snap = tmp_path / "snapshot.json"
    res = apply_identity_review_csv(
        review_csv_path=review_csv,
        snapshot_path=snap,
        conn=db_connection,
    )
    assert res.overrides_path is None
    assert res.added_rows == 2
    assert res.wrote_file is True
    assert snap.exists()

    active = {
        (r["source_system"], r["source_player_id"]): r
        for r in list_corrections(db_connection, "player_identity", status="active")
    }
    assert active[("ttbl", "t-100")]["target_ittf_id"] == "123456"
    assert active[("ttbl", "t-100")]["note"] == "confirmed in review"
    assert active[("ttbl", "t-200")]["target_ittf_id"] == "NONE"
    assert active[("ttbl", "t-200")]["note"] == "different person"

    # Re-applying is a clean no-op because Postgres already has both rows.
    res2 = apply_identity_review_csv(
        review_csv_path=review_csv,
        snapshot_path=snap,
        conn=db_connection,
    )
    assert res2.added_rows == 0
    assert res2.skipped_existing == 2
    assert res2.wrote_file is False
