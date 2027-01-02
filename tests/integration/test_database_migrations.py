"""Integration test: migrations create the ingestion-owned raw table.

Runs against the isolated ``tt_stats_test`` database. The schema is already
migrated by the session fixture, so the second ``apply_migrations`` call below
is the assertion: nothing is pending.
"""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import Connection

from tt_stats.core import migrations
from tt_stats.core.migrations import apply_migrations

pytestmark = pytest.mark.integration

EXPECTED_COLUMNS = {
    "year",
    "payload",
    "http_status",
    "source_final_count",
    "source_original_count",
    "received_count",
    "payload_sha256",
    "source",
    "fetched_at",
    "ingested_at",
}

EXPECTED_MATCH_ENTRY_RAW_COLUMNS = {
    "event_id",
    "payload",
    "http_status",
    "received_count",
    "payload_sha256",
    "source",
    "fetched_at",
    "ingested_at",
}

EXPECTED_MATCH_ENTRY_UNPACKED_COLUMNS = {
    "event_id",
    "document_code",
    "first_seen_at",
    "last_seen_at",
}

EXPECTED_EVENT_SPONSORS_RAW_COLUMNS = {
    "event_id",
    "payload",
    "http_status",
    "received_count",
    "payload_sha256",
    "source",
    "fetched_at",
    "ingested_at",
}


def test_migrations_create_the_raw_table(
    db_connection: Connection[Any],
) -> None:
    assert apply_migrations() == []

    columns = db_connection.execute(
        """
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'ingest_wtt'
          AND table_name = 'events_by_year_raw'
        ORDER BY ordinal_position;
        """
    ).fetchall()
    versions = db_connection.execute(
        "SELECT version FROM public.schema_version;"
    ).fetchall()
    schemas = db_connection.execute(
        """
        SELECT schema_name
        FROM information_schema.schemata
        WHERE schema_name IN (
            'ingest_china',
            'ingest_ettu',
            'ingest_germany_dm',
            'ingest_ittf',
            'ingest_jtta',
            'ingest_korea',
            'ingest_mltt',
            'ingest_multisport',
            'ingest_pl_superliga',
            'ingest_results_ittf',
            'ingest_russia',
            'ingest_spain',
            'ingest_sweden',
            'ingest_tleague',
            'ingest_ttbl',
            'ingest_ttbl_damen',
            'ingest_uk',
            'ingest_ukraine',
            'ingest_usa',
            'ingest_utt',
            'ingest_wtt'
        )
        ORDER BY schema_name;
        """
    ).fetchall()

    by_name = {row["column_name"]: row for row in columns}
    assert set(by_name) == EXPECTED_COLUMNS
    assert by_name["payload"]["data_type"] == "jsonb"
    assert by_name["year"]["is_nullable"] == "NO"
    assert by_name["payload_sha256"]["is_nullable"] == "NO"
    applied = {row["version"] for row in versions}
    assert applied == {
        "001_events_raw",
        "002_ingest_runs",
        "003_events_unpacked",
        "004_events_years_pending",
        "005_match_entries",
        "006_match_entries_pending",
        "007_event_sponsors_raw",
        "008_event_sponsors_pending",
        "009_match_details",
        "010_match_details_pending",
        "011_match_commentary",
        "012_match_commentary_pending",
        "013_player_details",
        "014_player_details_pending",
        "015_ittf_player_profiles",
        "016_ittf_player_profiles_pending",
        "017_backfill_team_rubber_players",
        "018_pending_views_refactor",
        "019_analytics_glicko2",
        "020_analytics_table_types",
        "021_butterfly_asian_table",
        "022_ingest_ttbl",
        "023_analytics_glicko2_sets",
        "024_analytics_glicko2_points",
        "025_ingest_ttbl_players",
        "026_analytics_glicko2_rating_seq",
        "027_ingest_ttbl_damen",
        "028_ingest_ttbl_pokal",
        "029_archived_results",
        "030_ingest_tleague",
        "031_wtt_polling_and_archive_polish",
        "032_corrections_schema",
        "033_wtt_player_directory",
        "034_ingest_ettu",
        "035_fuzzystrmatch_extension",
        "036_ingest_pl_superliga",
        "037_ingest_mltt",
        "038_ingest_jtta",
        "039_wtt_match_corrections",
        "040_ingest_uk",
        "041_ingest_china",
        "042_ingest_sweden",
        "043_ingest_china_jp_sources",
        "044_ingest_results_ittf",
        "045_ingest_utt",
        "046_ingest_ukraine",
        "047_ingest_russia",
        "048_russia_game_pages_skip_team_wo",
        "049_russia_meetings_requeue_truncated",
        "050_ingest_korea",
        "051_korea_alphanumeric_to_cd",
        "052_ingest_spain",
        "053_ingest_ttbl_clicktt_fallback",
        "054_ingest_multisport",
        "055_wtt_player_alias",
        "056_wtt_player_alias_change_log",
        "057_wtt_player_alias_pending",
        "058_ingest_germany_dm",
        "059_ingest_usa",
        "060_analytics_category_glicko",
        "061_ingest_uk_nationals",
        "062_player_profile_country_code",
        "063_ingest_china_eleven",
        "064_ingest_ttbl_damen_clicktt",
    }
    assert [row["schema_name"] for row in schemas] == [
        "ingest_china",
        "ingest_ettu",
        "ingest_germany_dm",
        "ingest_ittf",
        "ingest_jtta",
        "ingest_korea",
        "ingest_mltt",
        "ingest_multisport",
        "ingest_pl_superliga",
        "ingest_results_ittf",
        "ingest_russia",
        "ingest_spain",
        "ingest_sweden",
        "ingest_tleague",
        "ingest_ttbl",
        "ingest_ttbl_damen",
        "ingest_uk",
        "ingest_ukraine",
        "ingest_usa",
        "ingest_utt",
        "ingest_wtt",
    ]
    for glicko_table in (
        "fct_glicko_match_ratings",
        "fct_table_type_glicko_match_ratings",
        "fct_glicko_set_ratings",
        "fct_glicko_point_ratings",
        "fct_category_glicko_ratings",
    ):
        g_cols = _columns(db_connection, glicko_table, schema="analytics")
        assert "rating_seq" in g_cols
        assert g_cols["rating_seq"]["data_type"] == "integer"
        assert g_cols["rating_seq"]["is_nullable"] == "NO"


def _columns(
    connection: Connection[Any], table: str, *, schema: str = "ingest_wtt"
) -> dict[str, Any]:
    """Return ``column_name -> row`` for one table in ``schema``."""
    rows = connection.execute(
        """
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position;
        """,
        (schema, table),
    ).fetchall()
    return {row["column_name"]: row for row in rows}


def test_migrations_create_the_match_entries_tables(
    db_connection: Connection[Any],
) -> None:
    """The match-entries pair exists with the grain each table is named for."""
    raw = _columns(db_connection, "match_entries_payloads_raw")
    unpacked = _columns(db_connection, "match_entries_unpacked")

    assert set(raw) == EXPECTED_MATCH_ENTRY_RAW_COLUMNS
    assert set(unpacked) == EXPECTED_MATCH_ENTRY_UNPACKED_COLUMNS

    # The raw table is one row per event, so event_id is the key. The unpacked
    # table is one row per match, identified by the event plus the document code.
    raw_key = db_connection.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints AS tc
        JOIN information_schema.key_column_usage AS kcu
          ON kcu.constraint_name = tc.constraint_name
         AND kcu.table_schema = tc.table_schema
        WHERE tc.table_schema = 'ingest_wtt'
          AND tc.table_name = 'match_entries_payloads_raw'
          AND tc.constraint_type = 'PRIMARY KEY';
        """
    ).fetchall()
    assert [row["column_name"] for row in raw_key] == ["event_id"]

    unpacked_key = db_connection.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints AS tc
        JOIN information_schema.key_column_usage AS kcu
          ON kcu.constraint_name = tc.constraint_name
         AND kcu.table_schema = tc.table_schema
        WHERE tc.table_schema = 'ingest_wtt'
          AND tc.table_name = 'match_entries_unpacked'
          AND tc.constraint_type = 'PRIMARY KEY'
        ORDER BY kcu.ordinal_position;
        """
    ).fetchall()
    # The upstream match id repeats inside one event and across events, so the
    # identity is the event plus the document code (ADR 0010).
    assert [row["column_name"] for row in unpacked_key] == [
        "event_id",
        "document_code",
    ]

    assert raw["payload"]["data_type"] == "jsonb"
    assert raw["event_id"]["data_type"] == "bigint"
    assert raw["event_id"]["is_nullable"] == "NO"

    assert unpacked["event_id"]["data_type"] == "bigint"
    assert unpacked["event_id"]["is_nullable"] == "NO"
    assert unpacked["document_code"]["is_nullable"] == "NO"


def test_migrations_create_the_event_sponsors_table(
    db_connection: Connection[Any],
) -> None:
    """The event_sponsors_raw table exists with event_id as its primary key."""
    raw = _columns(db_connection, "event_sponsors_raw")

    assert set(raw) == EXPECTED_EVENT_SPONSORS_RAW_COLUMNS
    assert raw["payload"]["data_type"] == "jsonb"
    assert raw["event_id"]["data_type"] == "bigint"
    assert raw["event_id"]["is_nullable"] == "NO"

    raw_key = db_connection.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints AS tc
        JOIN information_schema.key_column_usage AS kcu
          ON kcu.constraint_name = tc.constraint_name
         AND kcu.table_schema = tc.table_schema
        WHERE tc.table_schema = 'ingest_wtt'
          AND tc.table_name = 'event_sponsors_raw'
          AND tc.constraint_type = 'PRIMARY KEY';
        """
    ).fetchall()
    assert [row["column_name"] for row in raw_key] == ["event_id"]


def test_apply_migrations_executes_new_sql_rolls_back_bad_sql_and_detects_tamper(
    db_connection: Connection[Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """New migrations apply cleanly, tampered checksums fail, bad SQL rolls back."""
    good_sql = "CREATE TABLE public._test_migration_probe (id integer PRIMARY KEY);\n"
    probe_file = tmp_path / "999_test_probe.sql"
    probe_file.write_text(good_sql, encoding="utf-8")

    try:
        assert apply_migrations(tmp_path) == ["999_test_probe"]
        assert apply_migrations(tmp_path) == []
        exists_row = db_connection.execute(
            "SELECT to_regclass('public._test_migration_probe') AS reg;"
        ).fetchone()
        assert exists_row == {"reg": "_test_migration_probe"}

        # Checksum tamper detection
        probe_file.write_text("-- tampered\n" + good_sql, encoding="utf-8")
        with pytest.raises(RuntimeError, match="changed after it was applied"):
            apply_migrations(tmp_path)

        # Restore original good migration and add a failing migration
        probe_file.write_text(good_sql, encoding="utf-8")
        bad_file = tmp_path / "999_test_broken.sql"
        bad_file.write_text(
            "CREATE TABLE public._broken_tbl (bad syntax;", encoding="utf-8"
        )
        with pytest.raises(psycopg.Error):
            apply_migrations(tmp_path)

        recorded_bad = db_connection.execute(
            "SELECT 1 FROM public.schema_version WHERE version = '999_test_broken';"
        ).fetchone()
        assert recorded_bad is None

        # CLI main exit codes
        monkeypatch.setattr(migrations, "configure_logging", lambda: None)
        monkeypatch.setattr(migrations, "apply_migrations", lambda: ["999_test_probe"])
        assert migrations.main() == 0
        assert "1 applied" in capsys.readouterr().out

        def _boom() -> list[str]:
            raise RuntimeError("migration failed")

        monkeypatch.setattr(migrations, "apply_migrations", _boom)
        assert migrations.main() == 1
    finally:
        db_connection.execute("DROP TABLE IF EXISTS public._test_migration_probe;")
        db_connection.execute(
            "DELETE FROM public.schema_version WHERE version LIKE '999_test_%';"
        )


def _primary_key(connection: Connection[Any], schema: str, table: str) -> list[str]:
    rows = connection.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints AS tc
        JOIN information_schema.key_column_usage AS kcu
          ON kcu.constraint_name = tc.constraint_name
         AND kcu.table_schema = tc.table_schema
        WHERE tc.table_schema = %s
          AND tc.table_name = %s
          AND tc.constraint_type = 'PRIMARY KEY'
        ORDER BY kcu.ordinal_position;
        """,
        (schema, table),
    ).fetchall()
    return [row["column_name"] for row in rows]


def test_migrations_create_the_ttbl_tables(
    db_connection: Connection[Any],
) -> None:
    """The ``ingest_ttbl`` tables exist with expected columns and primary keys."""
    targets = _columns(db_connection, "gameday_targets", schema="ingest_ttbl")
    gamedays = _columns(db_connection, "gamedays_raw", schema="ingest_ttbl")
    matches = _columns(db_connection, "matches_raw", schema="ingest_ttbl")
    players = _columns(db_connection, "players_raw", schema="ingest_ttbl")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_ttbl")

    assert set(targets) == {
        "competition",
        "season",
        "gameday_index",
        "gameday_name",
        "gameday_type",
        "is_current_season",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(gamedays) == {
        "competition",
        "season",
        "gameday_index",
        "payload",
        "build_id",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "match_id",
        "competition",
        "season",
        "gameday_index",
        "match_state",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(players) == {
        "league_player_id",
        "season",
        "payload",
        "build_id",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["competition"]["data_type"] == "text"
    assert targets["competition"]["is_nullable"] == "NO"
    assert targets["gameday_index"]["data_type"] == "integer"
    assert gamedays["competition"]["data_type"] == "text"
    assert gamedays["competition"]["is_nullable"] == "NO"
    assert gamedays["payload"]["data_type"] == "jsonb"
    assert matches["competition"]["data_type"] == "text"
    assert matches["competition"]["is_nullable"] == "NO"
    assert matches["payload"]["data_type"] == "jsonb"
    assert _primary_key(db_connection, "ingest_ttbl", "gameday_targets") == [
        "competition",
        "season",
        "gameday_index",
    ]
    assert _primary_key(db_connection, "ingest_ttbl", "gamedays_raw") == [
        "competition",
        "season",
        "gameday_index",
    ]
    assert _primary_key(db_connection, "ingest_ttbl", "matches_raw") == ["match_id"]
    assert _primary_key(db_connection, "ingest_ttbl", "players_raw") == [
        "league_player_id"
    ]
    assert _primary_key(db_connection, "ingest_ttbl", "ingest_runs") == ["run_id"]

    indexes = db_connection.execute(
        """
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'ingest_ttbl'
          AND tablename = 'matches_raw';
        """
    ).fetchall()
    assert "matches_raw_competition_season_gameday_idx" in {
        row["indexname"] for row in indexes
    }
    assert "competition" in _columns(
        db_connection, "gamedays_pending", schema="ingest_ttbl"
    )
    assert "competition" in _columns(
        db_connection, "matches_pending", schema="ingest_ttbl"
    )

    clicktt = _columns(db_connection, "clicktt_matches_raw", schema="ingest_ttbl")
    assert set(clicktt) == {
        "meeting_id",
        "ttbl_match_id",
        "competition",
        "season",
        "gameday_index",
        "group_id",
        "group_path",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert clicktt["payload"]["data_type"] == "jsonb"
    assert clicktt["ttbl_match_id"]["is_nullable"] == "NO"
    assert clicktt["gameday_index"]["data_type"] == "integer"
    assert _primary_key(db_connection, "ingest_ttbl", "clicktt_matches_raw") == [
        "meeting_id"
    ]
    clicktt_indexes = db_connection.execute(
        """
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'ingest_ttbl'
          AND tablename = 'clicktt_matches_raw';
        """
    ).fetchall()
    assert {
        "clicktt_matches_raw_season_idx",
        "clicktt_matches_raw_ttbl_match_id_key",
    } <= {row["indexname"] for row in clicktt_indexes}
    assert set(
        _columns(db_connection, "clicktt_matches_pending", schema="ingest_ttbl")
    ) == {
        "match_id",
        "competition",
        "season",
        "gameday_index",
        "home_team_name",
        "away_team_name",
        "start_unix_seconds",
        "reason",
    }


def test_migrations_create_the_ttbl_damen_tables(
    db_connection: Connection[Any],
) -> None:
    """The ``ingest_ttbl_damen`` tables and views exist with expected keys."""
    targets = _columns(db_connection, "group_targets", schema="ingest_ttbl_damen")
    groups = _columns(db_connection, "groups_raw", schema="ingest_ttbl_damen")
    matches = _columns(db_connection, "matches_raw", schema="ingest_ttbl_damen")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_ttbl_damen")

    assert set(targets) == {
        "season",
        "group_id",
        "season_slug",
        "competition_type",
        "group_slug",
        "group_name",
        "group_type",
        "is_current_season",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(groups) == {
        "season",
        "group_id",
        "competition_type",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "meeting_id",
        "season",
        "group_id",
        "competition_type",
        "meeting_state",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["is_current_season"]["data_type"] == "boolean"
    assert groups["payload"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"
    assert _primary_key(db_connection, "ingest_ttbl_damen", "group_targets") == [
        "season",
        "group_id",
    ]
    assert _primary_key(db_connection, "ingest_ttbl_damen", "groups_raw") == [
        "season",
        "group_id",
    ]
    assert _primary_key(db_connection, "ingest_ttbl_damen", "matches_raw") == [
        "meeting_id"
    ]
    assert _primary_key(db_connection, "ingest_ttbl_damen", "ingest_runs") == ["run_id"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_ttbl_damen'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "clicktt_groups_pending",
        "clicktt_matches_pending",
        "groups_pending",
        "ingest_run_cooldowns",
        "matches_pending",
    ]

    clicktt_groups = _columns(
        db_connection, "clicktt_groups_raw", schema="ingest_ttbl_damen"
    )
    clicktt_matches = _columns(
        db_connection, "clicktt_matches_raw", schema="ingest_ttbl_damen"
    )
    assert set(clicktt_groups) == {
        "season",
        "group_id",
        "competition_type",
        "championship",
        "payload",
        "raw_html",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(clicktt_matches) == {
        "meeting_id",
        "season",
        "group_id",
        "competition_type",
        "championship",
        "meeting_state",
        "payload",
        "raw_html",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert clicktt_groups["payload"]["data_type"] == "jsonb"
    assert clicktt_groups["raw_html"]["data_type"] == "text"
    assert clicktt_groups["raw_html"]["is_nullable"] == "NO"
    assert clicktt_matches["payload"]["data_type"] == "jsonb"
    assert clicktt_matches["raw_html"]["data_type"] == "text"
    assert clicktt_matches["raw_html"]["is_nullable"] == "NO"
    assert _primary_key(db_connection, "ingest_ttbl_damen", "clicktt_groups_raw") == [
        "season",
        "group_id",
    ]
    assert _primary_key(db_connection, "ingest_ttbl_damen", "clicktt_matches_raw") == [
        "meeting_id"
    ]
    clicktt_indexes = db_connection.execute(
        """
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'ingest_ttbl_damen'
          AND tablename = 'clicktt_matches_raw';
        """
    ).fetchall()
    assert "clicktt_matches_raw_season_group_idx" in {
        row["indexname"] for row in clicktt_indexes
    }
    assert set(
        _columns(db_connection, "clicktt_groups_pending", schema="ingest_ttbl_damen")
    ) == {
        "season",
        "group_id",
        "competition_type",
        "championship",
        "group_name",
        "group_type",
        "reason",
        "fetched_at",
    }
    assert set(
        _columns(db_connection, "clicktt_matches_pending", schema="ingest_ttbl_damen")
    ) == {
        "meeting_id",
        "season",
        "group_id",
        "competition_type",
        "championship",
        "group_type",
        "meeting_state",
        "reason",
    }


def test_migrations_create_the_archived_results_objects(
    db_connection: Connection[Any],
) -> None:
    """Migration 029 creates the archived-results table, 404 index, and pending view."""
    fetches = _columns(db_connection, "archived_results_fetches")
    assert set(fetches) == {
        "event_id",
        "http_status",
        "rows_total",
        "match_cards_found",
        "match_cards_landed",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert fetches["event_id"]["data_type"] == "bigint"
    assert fetches["event_id"]["is_nullable"] == "NO"
    assert fetches["http_status"]["data_type"] == "integer"
    assert fetches["rows_total"]["data_type"] == "integer"
    assert fetches["match_cards_found"]["data_type"] == "integer"
    assert fetches["match_cards_landed"]["data_type"] == "integer"
    assert fetches["payload_sha256"]["data_type"] == "text"
    assert fetches["fetched_at"]["data_type"] == "timestamp with time zone"
    assert fetches["ingested_at"]["data_type"] == "timestamp with time zone"
    assert _primary_key(db_connection, "ingest_wtt", "archived_results_fetches") == [
        "event_id"
    ]

    index_row = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_wtt'
          AND tablename = 'match_details_raw'
          AND indexname = 'match_details_raw_event_404_idx';
        """
    ).fetchone()
    assert index_row is not None
    assert "WHERE (http_status = 404)" in index_row["indexdef"]

    non_official_idx = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_wtt'
          AND tablename = 'match_details_raw'
          AND indexname = 'match_details_raw_non_official_idx';
        """
    ).fetchone()
    assert non_official_idx is not None
    assert "resultStatus" in non_official_idx["indexdef"]

    pending_view = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_wtt'
          AND table_name = 'archived_results_pending';
        """
    ).fetchone()
    assert pending_view == {"table_name": "archived_results_pending"}

    pending_cols = _columns(db_connection, "archived_results_pending")
    assert set(pending_cols) == {
        "event_id",
        "event_name",
        "start_date",
        "end_date",
        "missing_details_count",
        "has_senior_missing",
        "reason",
        "fetched_at",
    }
    assert pending_cols["missing_details_count"]["data_type"] == "integer"
    assert pending_cols["has_senior_missing"]["data_type"] == "boolean"
    assert pending_cols["reason"]["data_type"] == "text"


def test_migrations_create_the_tleague_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 030 creates ``ingest_tleague`` tables, indexes, and pending views."""
    targets = _columns(db_connection, "season_targets", schema="ingest_tleague")
    schedules = _columns(db_connection, "schedules_raw", schema="ingest_tleague")
    matches = _columns(db_connection, "matches_raw", schema="ingest_tleague")
    players = _columns(db_connection, "players_raw", schema="ingest_tleague")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_tleague")

    assert set(targets) == {
        "season",
        "season_start_year",
        "is_current_season",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(schedules) == {
        "season",
        "season_start_year",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "tie_id",
        "season",
        "season_start_year",
        "gender",
        "stage",
        "payload",
        "raw_html",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(players) == {
        "player_id",
        "season",
        "season_start_year",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["season_start_year"]["data_type"] == "integer"
    assert targets["is_current_season"]["data_type"] == "boolean"
    assert schedules["payload"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"
    assert matches["raw_html"]["data_type"] == "text"
    assert matches["raw_html"]["is_nullable"] == "YES"
    assert players["payload"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_tleague", "season_targets") == ["season"]
    assert _primary_key(db_connection, "ingest_tleague", "schedules_raw") == ["season"]
    assert _primary_key(db_connection, "ingest_tleague", "matches_raw") == ["tie_id"]
    assert _primary_key(db_connection, "ingest_tleague", "players_raw") == ["player_id"]
    assert _primary_key(db_connection, "ingest_tleague", "ingest_runs") == ["run_id"]

    indexes = db_connection.execute(
        """
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'ingest_tleague';
        """
    ).fetchall()
    index_names = {row["indexname"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "matches_raw_season_gender_idx",
        "players_raw_season_idx",
    }.issubset(index_names)

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_tleague'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "matches_pending",
        "players_pending",
        "schedules_pending",
    ]


def test_migrations_create_the_corrections_schema_objects(
    db_connection: Connection[Any],
) -> None:
    """Migration 032 creates the corrections schema, tables, indexes, and triggers."""
    tables = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'corrections'
          AND table_type = 'BASE TABLE'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in tables] == [
        "change_log",
        "dismissal",
        "event_sponsor",
        "league_match_score",
        "player_identity",
        "player_profile",
        "wtt_deduced_match",
        "wtt_match_format",
        "wtt_match_player",
        "wtt_match_score",
        "wtt_player_alias",
    ]

    for tbl in (
        "dismissal",
        "event_sponsor",
        "league_match_score",
        "player_identity",
        "player_profile",
        "wtt_deduced_match",
        "wtt_match_format",
        "wtt_match_player",
        "wtt_match_score",
        "wtt_player_alias",
    ):
        assert _primary_key(db_connection, "corrections", tbl) == ["correction_id"]
    assert _primary_key(db_connection, "corrections", "change_log") == ["log_id"]

    indexes = db_connection.execute(
        """
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'corrections';
        """
    ).fetchall()
    index_names = {row["indexname"] for row in indexes}
    assert {
        "player_identity_active_key_uidx",
        "player_identity_active_ittf_idx",
        "player_profile_active_ittf_uidx",
        "player_profile_active_source_uidx",
        "event_sponsor_active_event_uidx",
        "league_match_score_active_key_uidx",
        "wtt_match_score_active_key_uidx",
        "wtt_match_format_active_id_uidx",
        "wtt_match_format_active_doc_uidx",
        "wtt_match_format_active_scope_uidx",
        "wtt_match_player_active_key_uidx",
        "wtt_deduced_match_active_key_uidx",
        "wtt_player_alias_active_key_uidx",
        "dismissal_active_key_uidx",
        "change_log_changed_at_idx",
        "change_log_table_key_idx",
    }.issubset(index_names)

    triggers = db_connection.execute(
        """
        SELECT trigger_name
        FROM information_schema.triggers
        WHERE trigger_schema = 'corrections';
        """
    ).fetchall()
    trigger_names = {row["trigger_name"] for row in triggers}
    assert {
        "trg_change_log_immutable",
        "trg_player_identity_touch_updated_at",
        "trg_player_identity_audit",
        "trg_player_profile_touch_updated_at",
        "trg_player_profile_audit",
        "trg_event_sponsor_touch_updated_at",
        "trg_event_sponsor_audit",
        "trg_league_match_score_touch_updated_at",
        "trg_league_match_score_audit",
        "trg_wtt_match_score_touch_updated_at",
        "trg_wtt_match_score_audit",
        "trg_wtt_match_format_touch_updated_at",
        "trg_wtt_match_format_audit",
        "trg_wtt_match_player_touch_updated_at",
        "trg_wtt_match_player_audit",
        "trg_wtt_deduced_match_touch_updated_at",
        "trg_wtt_deduced_match_audit",
        "trg_wtt_player_alias_touch_updated_at",
        "trg_wtt_player_alias_audit",
        "trg_dismissal_touch_updated_at",
        "trg_dismissal_audit",
    }.issubset(trigger_names)


def test_migrations_create_the_ettu_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 034 creates ``ingest_ettu`` tables, indexes, and pending views."""
    events = _columns(db_connection, "event_targets", schema="ingest_ettu")
    categories = _columns(db_connection, "category_targets", schema="ingest_ettu")
    matches = _columns(db_connection, "category_matches_raw", schema="ingest_ettu")
    participants = _columns(
        db_connection, "event_participants_raw", schema="ingest_ettu"
    )
    runs = _columns(db_connection, "ingest_runs", schema="ingest_ettu")

    assert set(events) == {
        "event_id",
        "competition_family",
        "event_name",
        "event_type",
        "event_status",
        "start_date",
        "end_date",
        "raw_event",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(categories) == {
        "event_category_id",
        "event_id",
        "category_abbr",
        "category_name",
        "participant_type_id",
        "gender_id",
        "raw_category",
        "stages_json",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(matches) == {
        "event_category_id",
        "event_id",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(participants) == {
        "event_id",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert events["event_id"]["data_type"] == "bigint"
    assert events["event_id"]["is_nullable"] == "NO"
    assert events["start_date"]["data_type"] == "date"
    assert events["end_date"]["data_type"] == "date"
    assert events["event_type"]["is_nullable"] == "YES"
    assert events["raw_event"]["data_type"] == "jsonb"
    assert events["first_seen_at"]["data_type"] == "timestamp with time zone"
    assert categories["event_category_id"]["data_type"] == "bigint"
    assert categories["category_abbr"]["is_nullable"] == "YES"
    assert categories["raw_category"]["data_type"] == "jsonb"
    assert categories["stages_json"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"
    assert matches["fetched_at"]["data_type"] == "timestamp with time zone"
    assert participants["payload"]["data_type"] == "jsonb"
    assert participants["fetched_at"]["data_type"] == "timestamp with time zone"

    assert _primary_key(db_connection, "ingest_ettu", "event_targets") == ["event_id"]
    assert _primary_key(db_connection, "ingest_ettu", "category_targets") == [
        "event_category_id"
    ]
    assert _primary_key(db_connection, "ingest_ettu", "category_matches_raw") == [
        "event_category_id"
    ]
    assert _primary_key(db_connection, "ingest_ettu", "event_participants_raw") == [
        "event_id"
    ]
    assert _primary_key(db_connection, "ingest_ettu", "ingest_runs") == ["run_id"]

    fk_row = db_connection.execute(
        """
        SELECT constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_ettu'
          AND table_name = 'category_targets'
          AND constraint_type = 'FOREIGN KEY';
        """
    ).fetchone()
    assert fk_row == {"constraint_name": "category_targets_event_fk"}

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_ettu';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "category_targets_event_idx",
        "category_matches_raw_event_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_ettu'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "category_matches_pending",
        "event_participants_pending",
        "ingest_run_cooldowns",
    ]

    assert set(
        _columns(db_connection, "category_matches_pending", schema="ingest_ettu")
    ) == {
        "event_category_id",
        "event_id",
        "competition_family",
        "event_name",
        "category_abbr",
        "category_name",
        "event_status",
        "start_date",
        "end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "event_participants_pending", schema="ingest_ettu")
    ) == {
        "event_id",
        "competition_family",
        "event_name",
        "event_status",
        "start_date",
        "end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_ettu")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_pl_superliga_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 036 creates ``ingest_pl_superliga`` tables, indexes, and views."""
    targets = _columns(db_connection, "league_targets", schema="ingest_pl_superliga")
    schedules = _columns(db_connection, "schedules_raw", schema="ingest_pl_superliga")
    matches = _columns(db_connection, "matches_raw", schema="ingest_pl_superliga")
    teams = _columns(db_connection, "teams_raw", schema="ingest_pl_superliga")
    players = _columns(db_connection, "players_raw", schema="ingest_pl_superliga")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_pl_superliga")

    assert set(targets) == {
        "league_id",
        "season_id",
        "season",
        "season_start_year",
        "division",
        "league_name",
        "is_current_season",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(schedules) == {
        "league_id",
        "season",
        "season_start_year",
        "division",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "match_id",
        "league_id",
        "season",
        "season_start_year",
        "division",
        "is_verified",
        "schedule_is_verified_badge",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(teams) == {
        "team_id",
        "league_id",
        "season",
        "season_start_year",
        "division",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(players) == {
        "player_id",
        "league_id",
        "season",
        "season_start_year",
        "division",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["league_id"]["data_type"] == "bigint"
    assert targets["season_id"]["is_nullable"] == "YES"
    assert targets["is_current_season"]["data_type"] == "boolean"
    assert schedules["payload"]["data_type"] == "jsonb"
    assert matches["is_verified"]["data_type"] == "boolean"
    assert matches["is_verified"]["is_nullable"] == "YES"
    assert matches["schedule_is_verified_badge"]["data_type"] == "boolean"
    assert matches["schedule_is_verified_badge"]["is_nullable"] == "NO"
    assert matches["payload"]["data_type"] == "jsonb"
    assert teams["payload"]["data_type"] == "jsonb"
    assert players["payload"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_pl_superliga", "league_targets") == [
        "league_id"
    ]
    assert _primary_key(db_connection, "ingest_pl_superliga", "schedules_raw") == [
        "league_id"
    ]
    assert _primary_key(db_connection, "ingest_pl_superliga", "matches_raw") == [
        "match_id"
    ]
    assert _primary_key(db_connection, "ingest_pl_superliga", "teams_raw") == [
        "team_id"
    ]
    assert _primary_key(db_connection, "ingest_pl_superliga", "players_raw") == [
        "player_id"
    ]
    assert _primary_key(db_connection, "ingest_pl_superliga", "ingest_runs") == [
        "run_id"
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_pl_superliga';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "league_targets_season_division_idx",
        "schedules_raw_season_division_idx",
        "matches_raw_league_idx",
        "matches_raw_season_division_idx",
        "teams_raw_league_idx",
        "teams_raw_season_division_idx",
        "players_raw_league_idx",
        "players_raw_season_division_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_pl_superliga'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "matches_pending",
        "players_pending",
        "schedules_pending",
        "teams_pending",
    ]

    assert set(
        _columns(db_connection, "schedules_pending", schema="ingest_pl_superliga")
    ) == {
        "league_id",
        "season_id",
        "season",
        "season_start_year",
        "division",
        "league_name",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "matches_pending", schema="ingest_pl_superliga")
    ) == {
        "match_id",
        "league_id",
        "season",
        "season_start_year",
        "division",
        "match_date",
        "is_verified_badge",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "teams_pending", schema="ingest_pl_superliga")
    ) == {
        "team_id",
        "league_id",
        "season",
        "season_start_year",
        "division",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "players_pending", schema="ingest_pl_superliga")
    ) == {
        "player_id",
        "league_id",
        "season",
        "season_start_year",
        "division",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_pl_superliga")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_mltt_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 037 creates ``ingest_mltt`` tables, FKs, indexes, and views."""
    seasons = _columns(db_connection, "season_targets", schema="ingest_mltt")
    schedules = _columns(db_connection, "schedule_targets", schema="ingest_mltt")
    sched_raw = _columns(db_connection, "schedule_matches_raw", schema="ingest_mltt")
    matches = _columns(db_connection, "matches_raw", schema="ingest_mltt")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_mltt")

    assert set(seasons) == {
        "season_id",
        "season_number",
        "season",
        "season_start_year",
        "season_name",
        "start_date",
        "end_date",
        "is_current_season",
        "raw_season",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(schedules) == {
        "schedule_id",
        "season_id",
        "venue",
        "city",
        "state",
        "start_date",
        "end_date",
        "raw_schedule",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(sched_raw) == {
        "schedule_id",
        "season_id",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "match_id",
        "schedule_id",
        "season_id",
        "team1_id",
        "team2_id",
        "schedule_team1_points",
        "schedule_team2_points",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert seasons["season_id"]["data_type"] == "text"
    assert seasons["season_number"]["data_type"] == "integer"
    assert seasons["start_date"]["is_nullable"] == "YES"
    assert seasons["end_date"]["is_nullable"] == "YES"
    assert seasons["is_current_season"]["data_type"] == "boolean"
    assert seasons["raw_season"]["data_type"] == "jsonb"
    assert schedules["start_date"]["data_type"] == "date"
    assert schedules["end_date"]["data_type"] == "date"
    assert schedules["venue"]["is_nullable"] == "YES"
    assert schedules["raw_schedule"]["data_type"] == "jsonb"
    assert sched_raw["payload"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"
    assert matches["schedule_team1_points"]["is_nullable"] == "YES"
    assert matches["schedule_team2_points"]["is_nullable"] == "YES"

    assert _primary_key(db_connection, "ingest_mltt", "season_targets") == ["season_id"]
    assert _primary_key(db_connection, "ingest_mltt", "schedule_targets") == [
        "schedule_id"
    ]
    assert _primary_key(db_connection, "ingest_mltt", "schedule_matches_raw") == [
        "schedule_id"
    ]
    assert _primary_key(db_connection, "ingest_mltt", "matches_raw") == ["match_id"]
    assert _primary_key(db_connection, "ingest_mltt", "ingest_runs") == ["run_id"]

    fk_row = db_connection.execute(
        """
        SELECT constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_mltt'
          AND table_name = 'schedule_targets'
          AND constraint_type = 'FOREIGN KEY';
        """
    ).fetchone()
    assert fk_row == {"constraint_name": "schedule_targets_season_fk"}

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_mltt';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "season_targets_season_idx",
        "season_targets_season_number_key",
        "schedule_targets_season_idx",
        "schedule_matches_raw_season_idx",
        "matches_raw_schedule_idx",
        "matches_raw_season_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_mltt'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "matches_pending",
        "schedules_pending",
    ]

    assert set(_columns(db_connection, "schedules_pending", schema="ingest_mltt")) == {
        "schedule_id",
        "season_id",
        "season_number",
        "season",
        "season_start_year",
        "venue",
        "city",
        "state",
        "start_date",
        "end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "matches_pending", schema="ingest_mltt")) == {
        "match_id",
        "schedule_id",
        "season_id",
        "team1_id",
        "team2_id",
        "match_date",
        "schedule_team1_points",
        "schedule_team2_points",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_mltt")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_jtta_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 038 creates ``ingest_jtta`` tables, constraints, and views."""
    editions = _columns(db_connection, "edition_targets", schema="ingest_jtta")
    tt_targets = _columns(db_connection, "timetable_targets", schema="ingest_jtta")
    tt_raw = _columns(db_connection, "timetables_raw", schema="ingest_jtta")
    matches = _columns(db_connection, "matches_raw", schema="ingest_jtta")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_jtta")

    assert set(editions) == {
        "fiscal_year",
        "event_year",
        "edition_label",
        "start_date",
        "end_date",
        "is_current_edition",
        "raw_edition",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(tt_targets) == {
        "fiscal_year",
        "timetable_file",
        "day_label",
        "first_date",
        "last_date",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(tt_raw) == {
        "fiscal_year",
        "timetable_file",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "fiscal_year",
        "category",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert editions["fiscal_year"]["data_type"] == "integer"
    assert editions["fiscal_year"]["is_nullable"] == "NO"
    assert editions["event_year"]["data_type"] == "integer"
    assert editions["event_year"]["is_nullable"] == "NO"
    assert editions["start_date"]["data_type"] == "date"
    assert editions["start_date"]["is_nullable"] == "NO"
    assert editions["end_date"]["data_type"] == "date"
    assert editions["end_date"]["is_nullable"] == "NO"
    assert editions["is_current_edition"]["data_type"] == "boolean"
    assert editions["raw_edition"]["data_type"] == "jsonb"
    assert tt_targets["first_date"]["data_type"] == "date"
    assert tt_targets["first_date"]["is_nullable"] == "NO"
    assert tt_targets["last_date"]["data_type"] == "date"
    assert tt_targets["last_date"]["is_nullable"] == "NO"
    assert tt_raw["payload"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_jtta", "edition_targets") == [
        "fiscal_year"
    ]
    assert _primary_key(db_connection, "ingest_jtta", "timetable_targets") == [
        "fiscal_year",
        "timetable_file",
    ]
    assert _primary_key(db_connection, "ingest_jtta", "timetables_raw") == [
        "fiscal_year",
        "timetable_file",
    ]
    assert _primary_key(db_connection, "ingest_jtta", "matches_raw") == [
        "fiscal_year",
        "category",
    ]
    assert _primary_key(db_connection, "ingest_jtta", "ingest_runs") == ["run_id"]

    fk_row = db_connection.execute(
        """
        SELECT constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_jtta'
          AND table_name = 'timetable_targets'
          AND constraint_type = 'FOREIGN KEY';
        """
    ).fetchone()
    assert fk_row == {"constraint_name": "timetable_targets_edition_fk"}

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_jtta';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "edition_targets_event_year_key",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_jtta'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "matches_pending",
        "timetables_pending",
    ]

    assert set(_columns(db_connection, "timetables_pending", schema="ingest_jtta")) == {
        "fiscal_year",
        "event_year",
        "timetable_file",
        "day_label",
        "first_date",
        "last_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "matches_pending", schema="ingest_jtta")) == {
        "fiscal_year",
        "event_year",
        "category",
        "edition_label",
        "start_date",
        "end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_jtta")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_uk_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 040 creates ``ingest_uk`` tables, constraints, and views."""
    targets = _columns(db_connection, "division_targets", schema="ingest_uk")
    div_raw = _columns(db_connection, "division_matches_raw", schema="ingest_uk")
    matches = _columns(db_connection, "matches_raw", schema="ingest_uk")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_uk")

    assert set(targets) == {
        "division_id",
        "competition_id",
        "competition_group",
        "season",
        "season_start_year",
        "competition_name",
        "division_name",
        "division_stage",
        "is_archived",
        "is_current_season",
        "raw_competition",
        "raw_division",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(div_raw) == {
        "division_id",
        "competition_id",
        "competition_group",
        "season",
        "season_start_year",
        "payload",
        "http_status",
        "received_count",
        "results_count",
        "upcoming_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(matches) == {
        "match_id",
        "division_id",
        "competition_id",
        "competition_group",
        "season",
        "season_start_year",
        "division_home_score",
        "division_away_score",
        "division_updated_at",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["division_id"]["data_type"] == "integer"
    assert targets["is_archived"]["data_type"] == "boolean"
    assert targets["is_current_season"]["data_type"] == "boolean"
    assert targets["raw_competition"]["data_type"] == "jsonb"
    assert targets["raw_division"]["data_type"] == "jsonb"
    assert div_raw["payload"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_uk", "division_targets") == [
        "division_id"
    ]
    assert _primary_key(db_connection, "ingest_uk", "division_matches_raw") == [
        "division_id"
    ]
    assert _primary_key(db_connection, "ingest_uk", "matches_raw") == ["match_id"]
    assert _primary_key(db_connection, "ingest_uk", "ingest_runs") == ["run_id"]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_uk';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "division_targets_season_group_idx",
        "division_matches_raw_season_group_idx",
        "matches_raw_division_idx",
        "matches_raw_season_group_idx",
        "nationals_match_cards_raw_event_idx",
        "nationals_match_cards_raw_year_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    nat_targets = _columns(db_connection, "nationals_event_targets", schema="ingest_uk")
    nat_events = _columns(db_connection, "nationals_events_raw", schema="ingest_uk")
    nat_results = _columns(
        db_connection, "nationals_official_results_raw", schema="ingest_uk"
    )
    nat_cards = _columns(db_connection, "nationals_match_cards_raw", schema="ingest_uk")

    assert set(nat_targets) == {
        "event_id",
        "event_year",
        "event_label",
        "is_active",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(nat_events) == {
        "event_id",
        "event_year",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(nat_results) == {
        "event_id",
        "event_year",
        "payload",
        "http_status",
        "received_count",
        "unique_document_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(nat_cards) == {
        "event_id",
        "document_code",
        "event_year",
        "official_result_id",
        "sub_event_type",
        "result_status",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert nat_events["payload"]["data_type"] == "jsonb"
    assert nat_results["payload"]["data_type"] == "jsonb"
    assert nat_cards["payload"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_uk", "nationals_event_targets") == [
        "event_id"
    ]
    assert _primary_key(db_connection, "ingest_uk", "nationals_events_raw") == [
        "event_id"
    ]
    assert _primary_key(
        db_connection, "ingest_uk", "nationals_official_results_raw"
    ) == ["event_id"]
    assert _primary_key(db_connection, "ingest_uk", "nationals_match_cards_raw") == [
        "event_id",
        "document_code",
    ]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_uk'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "divisions_pending",
        "ingest_run_cooldowns",
        "matches_pending",
        "nationals_events_pending",
        "nationals_match_cards_pending",
        "nationals_official_results_pending",
    ]

    assert set(
        _columns(db_connection, "nationals_events_pending", schema="ingest_uk")
    ) == {
        "event_id",
        "event_year",
        "event_label",
        "is_active",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(
            db_connection, "nationals_official_results_pending", schema="ingest_uk"
        )
    ) == {
        "event_id",
        "event_year",
        "event_label",
        "is_active",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "nationals_match_cards_pending", schema="ingest_uk")
    ) == {
        "event_id",
        "document_code",
        "event_year",
        "official_result_id",
        "sub_event_type",
        "full_results",
        "reason",
        "fetched_at",
        "previous_received_count",
    }

    assert set(_columns(db_connection, "divisions_pending", schema="ingest_uk")) == {
        "division_id",
        "competition_id",
        "competition_group",
        "season",
        "season_start_year",
        "competition_name",
        "division_name",
        "division_stage",
        "is_archived",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "matches_pending", schema="ingest_uk")) == {
        "match_id",
        "division_id",
        "competition_id",
        "competition_group",
        "season",
        "season_start_year",
        "match_date",
        "division_home_score",
        "division_away_score",
        "division_updated_at",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "ingest_run_cooldowns", schema="ingest_uk")) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_china_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 041 creates ingest_china tables, FKs, indexes, and pending views."""
    targets = _columns(db_connection, "event_targets", schema="ingest_china")
    events_raw = _columns(db_connection, "events_raw", schema="ingest_china")
    players_raw = _columns(db_connection, "players_raw", schema="ingest_china")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_china")

    assert set(targets) == {
        "event_key",
        "upstream_source",
        "competition_type",
        "season",
        "event_name",
        "gender_scope",
        "source_identifier",
        "start_date",
        "end_date",
        "country",
        "city",
        "is_first_to_8_games",
        "is_current_season",
        "is_active",
        "stage_dates",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(events_raw) == {
        "event_key",
        "upstream_source",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(players_raw) == {
        "player_slug",
        "upstream_source",
        "payload",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["stage_dates"]["data_type"] == "jsonb"
    assert events_raw["payload"]["data_type"] == "jsonb"
    assert players_raw["payload"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_china", "event_targets") == ["event_key"]
    assert _primary_key(db_connection, "ingest_china", "events_raw") == ["event_key"]
    assert _primary_key(db_connection, "ingest_china", "players_raw") == ["player_slug"]
    assert _primary_key(db_connection, "ingest_china", "ingest_runs") == ["run_id"]

    fk_row = db_connection.execute(
        """
        SELECT constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_china'
          AND table_name = 'events_raw'
          AND constraint_type = 'FOREIGN KEY';
        """
    ).fetchone()
    assert fk_row == {"constraint_name": "events_raw_event_fk"}

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_china';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "event_targets_season_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_china'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "events_pending",
        "ingest_run_cooldowns",
        "players_pending",
    ]

    assert set(_columns(db_connection, "events_pending", schema="ingest_china")) == {
        "event_key",
        "upstream_source",
        "competition_type",
        "season",
        "event_name",
        "gender_scope",
        "source_identifier",
        "start_date",
        "end_date",
        "is_first_to_8_games",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "players_pending", schema="ingest_china")) == {
        "player_slug",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_china")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_sweden_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 042 creates ``ingest_sweden`` tables, FKs, indexes, and views."""
    expected_tables = {
        "ingest_runs": ["run_id"],
        "ttstat_season_targets": ["season_id"],
        "ttstat_schedules_raw": ["season_id"],
        "ttstat_matches_raw": ["tie_id"],
        "ttstat_players_raw": ["player_id"],
        "sbtf_event_targets": ["event_id"],
        "sbtf_category_targets": ["event_category_id"],
        "sbtf_category_matches_raw": ["event_category_id"],
        "sbtf_event_participants_raw": ["event_id"],
    }
    for tbl, pk in expected_tables.items():
        assert _primary_key(db_connection, "ingest_sweden", tbl) == pk

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_sweden'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "sbtf_category_matches_pending",
        "sbtf_event_participants_pending",
        "ttstat_matches_pending",
        "ttstat_players_pending",
        "ttstat_schedules_pending",
    ]
    assert "previous_received_count" in _columns(
        db_connection, "ttstat_schedules_pending", schema="ingest_sweden"
    )
    assert "previous_received_count" in _columns(
        db_connection, "ttstat_matches_pending", schema="ingest_sweden"
    )
    assert "previous_received_count" in _columns(
        db_connection, "ttstat_players_pending", schema="ingest_sweden"
    )
    assert "previous_received_count" in _columns(
        db_connection, "sbtf_category_matches_pending", schema="ingest_sweden"
    )
    assert "previous_received_count" in _columns(
        db_connection, "sbtf_event_participants_pending", schema="ingest_sweden"
    )


def test_migrations_create_the_results_ittf_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 044 creates ``ingest_results_ittf`` tables, FKs, indexes, and views."""
    expected_tables = {
        "ingest_runs": ["run_id"],
        "event_targets": ["champ_code"],
        "champs_raw": ["champ_code"],
        "day_matches_raw": ["champ_code", "match_date"],
    }
    for tbl, pk in expected_tables.items():
        assert _primary_key(db_connection, "ingest_results_ittf", tbl) == pk

    fk_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_results_ittf'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in fk_rows] == [
        ("champs_raw", "champs_raw_event_fk"),
        ("day_matches_raw", "day_matches_raw_event_fk"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_results_ittf';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "event_targets_year_idx",
        "day_matches_raw_champ_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_results_ittf'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "champs_pending",
        "day_matches_pending",
        "ingest_run_cooldowns",
    ]
    assert "previous_received_count" in _columns(
        db_connection, "champs_pending", schema="ingest_results_ittf"
    )
    assert "previous_received_count" in _columns(
        db_connection, "day_matches_pending", schema="ingest_results_ittf"
    )


def test_migrations_create_the_utt_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 045 creates ``ingest_utt`` tables, FKs, indexes, and views."""
    seasons = _columns(db_connection, "season_targets", schema="ingest_utt")
    fixtures = _columns(db_connection, "fixtures_raw", schema="ingest_utt")
    matches = _columns(db_connection, "matches_raw", schema="ingest_utt")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_utt")

    assert set(seasons) == {
        "season_number",
        "season_document_id",
        "season_api_id",
        "published_at",
        "is_active_upstream",
        "is_current_season",
        "raw_season",
        "discovered_at",
        "updated_at",
    }
    assert set(fixtures) == {
        "season_number",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(matches) == {
        "tie_slug",
        "season_number",
        "schedule_team1_score",
        "schedule_team2_score",
        "schedule_event_status",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert seasons["season_number"]["data_type"] == "smallint"
    assert seasons["raw_season"]["data_type"] == "jsonb"
    assert fixtures["payload"]["data_type"] == "jsonb"
    assert matches["payload"]["data_type"] == "jsonb"
    assert matches["schedule_team1_score"]["data_type"] == "smallint"
    assert matches["schedule_team2_score"]["data_type"] == "smallint"

    expected_tables = {
        "ingest_runs": ["run_id"],
        "season_targets": ["season_number"],
        "fixtures_raw": ["season_number"],
        "matches_raw": ["tie_slug"],
    }
    for tbl, pk in expected_tables.items():
        assert _primary_key(db_connection, "ingest_utt", tbl) == pk

    fk_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_utt'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in fk_rows] == [
        ("fixtures_raw", "fixtures_raw_season_fk"),
        ("matches_raw", "matches_raw_season_fk"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_utt';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "matches_raw_season_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_utt'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "fixtures_pending",
        "ingest_run_cooldowns",
        "matches_pending",
    ]
    assert set(_columns(db_connection, "fixtures_pending", schema="ingest_utt")) == {
        "season_number",
        "season_document_id",
        "is_active_upstream",
        "is_current_season",
        "max_tie_date",
        "has_uncompleted_tie",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "matches_pending", schema="ingest_utt")) == {
        "tie_slug",
        "season_number",
        "tie_date",
        "schedule_team1_score",
        "schedule_team2_score",
        "schedule_event_status",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_utt")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_ukraine_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 046 creates ``ingest_ukraine`` tables, FKs, indexes, and views."""
    targets = _columns(db_connection, "tournament_targets", schema="ingest_ukraine")
    tournaments = _columns(db_connection, "tournaments_raw", schema="ingest_ukraine")
    players = _columns(db_connection, "players_raw", schema="ingest_ukraine")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_ukraine")

    assert set(targets) == {
        "tournament_slug",
        "is_active",
        "exclusion_reason",
        "discovered_at",
        "updated_at",
    }
    assert set(tournaments) == {
        "tournament_slug",
        "tournament_id",
        "series_slug",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(players) == {
        "player_id",
        "player_slug",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["is_active"]["data_type"] == "boolean"
    assert tournaments["payload"]["data_type"] == "jsonb"
    assert players["payload"]["data_type"] == "jsonb"

    expected_tables = {
        "ingest_runs": ["run_id"],
        "tournament_targets": ["tournament_slug"],
        "tournaments_raw": ["tournament_slug"],
        "players_raw": ["player_id"],
    }
    for tbl, pk in expected_tables.items():
        assert _primary_key(db_connection, "ingest_ukraine", tbl) == pk

    fk_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_ukraine'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in fk_rows] == [
        ("tournaments_raw", "tournaments_raw_target_fk"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_ukraine';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "tournaments_raw_series_idx",
        "players_raw_slug_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_ukraine'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "players_pending",
        "tournaments_pending",
    ]
    assert set(
        _columns(db_connection, "tournaments_pending", schema="ingest_ukraine")
    ) == {
        "tournament_slug",
        "series_slug",
        "start_date",
        "end_date",
        "effective_end",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "players_pending", schema="ingest_ukraine")) == {
        "player_id",
        "player_slug",
        "latest_tournament_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_ukraine")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_russia_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 047 creates ``ingest_russia`` tables, FKs, indexes, and views."""
    plnt_targets = _columns(db_connection, "plnt_targets", schema="ingest_russia")
    plnt_results = _columns(db_connection, "plnt_results_raw", schema="ingest_russia")
    championships = _columns(
        db_connection, "fntr_championships_raw", schema="ingest_russia"
    )
    events = _columns(db_connection, "fntr_event_targets", schema="ingest_russia")
    details = _columns(
        db_connection, "fntr_championship_details_raw", schema="ingest_russia"
    )
    disciplines = _columns(
        db_connection, "fntr_discipline_targets", schema="ingest_russia"
    )
    participants = _columns(
        db_connection, "fntr_participants_raw", schema="ingest_russia"
    )
    schedules = _columns(db_connection, "fntr_schedules_raw", schema="ingest_russia")
    game_pages = _columns(db_connection, "fntr_game_pages_raw", schema="ingest_russia")
    meetings = _columns(
        db_connection, "fntr_player_meetings_raw", schema="ingest_russia"
    )
    players = _columns(db_connection, "fntr_players_raw", schema="ingest_russia")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_russia")

    assert set(plnt_targets) == {
        "season_id",
        "league_id",
        "sex_id",
        "season_name",
        "season_start_year",
        "season_end_year",
        "league_name",
        "sex_name",
        "is_current_season",
        "is_active",
        "exclusion_reason",
        "discovered_at",
        "updated_at",
        "raw_filter_meta",
    }
    assert set(plnt_results) == {
        "season_id",
        "league_id",
        "sex_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(championships) == {
        "snapshot_key",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(events) == {
        "championship_id",
        "title",
        "short_title",
        "event_family",
        "arrival_date",
        "start_date",
        "finish_date",
        "city",
        "region",
        "is_active",
        "exclusion_reason",
        "discovered_at",
        "updated_at",
        "raw_catalog_item",
    }
    assert set(details) == {
        "championship_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(disciplines) == {
        "championship_id",
        "discipline_id",
        "discipline_name",
        "discipline_kind",
        "has_group_stage",
        "final_stages",
        "is_active",
        "exclusion_reason",
        "discovered_at",
        "updated_at",
    }
    assert set(participants) == {
        "championship_id",
        "discipline_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(schedules) == {
        "championship_id",
        "discipline_id",
        "stage_type",
        "stage_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(game_pages) == {
        "game_id",
        "championship_id",
        "discipline_id",
        "stage_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(meetings) == {
        "player_id",
        "year",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(players) == {
        "player_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    expected_tables = {
        "ingest_runs": ["run_id"],
        "plnt_targets": ["season_id", "league_id", "sex_id"],
        "plnt_results_raw": ["season_id", "league_id", "sex_id"],
        "fntr_championships_raw": ["snapshot_key"],
        "fntr_event_targets": ["championship_id"],
        "fntr_championship_details_raw": ["championship_id"],
        "fntr_discipline_targets": ["championship_id", "discipline_id"],
        "fntr_participants_raw": ["championship_id", "discipline_id"],
        "fntr_schedules_raw": [
            "championship_id",
            "discipline_id",
            "stage_type",
            "stage_id",
        ],
        "fntr_game_pages_raw": ["game_id"],
        "fntr_player_meetings_raw": ["player_id", "year"],
        "fntr_players_raw": ["player_id"],
    }
    for tbl, pk in expected_tables.items():
        assert _primary_key(db_connection, "ingest_russia", tbl) == pk

    fk_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_russia'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name, constraint_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in fk_rows] == [
        ("fntr_championship_details_raw", "fntr_championship_details_raw_event_fk"),
        ("fntr_discipline_targets", "fntr_discipline_targets_event_fk"),
        ("fntr_game_pages_raw", "fntr_game_pages_raw_discipline_fk"),
        ("fntr_participants_raw", "fntr_participants_raw_discipline_fk"),
        ("fntr_schedules_raw", "fntr_schedules_raw_discipline_fk"),
        ("plnt_results_raw", "plnt_results_raw_target_fk"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_russia';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "plnt_targets_season_year_idx",
        "fntr_event_targets_family_idx",
        "fntr_discipline_targets_active_idx",
        "fntr_schedules_raw_stage_type_idx",
        "fntr_game_pages_raw_champ_disc_idx",
        "fntr_player_meetings_raw_year_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]
    assert (
        "WHERE is_active" in index_defs["fntr_discipline_targets_active_idx"]
        or "WHERE (is_active)" in index_defs["fntr_discipline_targets_active_idx"]
    )

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_russia'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "fntr_championship_details_pending",
        "fntr_game_pages_pending",
        "fntr_participants_pending",
        "fntr_player_meetings_pending",
        "fntr_players_pending",
        "fntr_schedules_pending",
        "ingest_run_cooldowns",
        "plnt_results_pending",
    ]
    assert set(
        _columns(db_connection, "plnt_results_pending", schema="ingest_russia")
    ) == {
        "season_id",
        "league_id",
        "sex_id",
        "season_name",
        "season_start_year",
        "season_end_year",
        "league_name",
        "sex_name",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(
            db_connection, "fntr_championship_details_pending", schema="ingest_russia"
        )
    ) == {
        "championship_id",
        "title",
        "event_family",
        "start_date",
        "finish_date",
        "effective_start_date",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "fntr_participants_pending", schema="ingest_russia")
    ) == {
        "championship_id",
        "discipline_id",
        "discipline_name",
        "discipline_kind",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "fntr_schedules_pending", schema="ingest_russia")
    ) == {
        "championship_id",
        "discipline_id",
        "discipline_kind",
        "stage_type",
        "stage_id",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "fntr_game_pages_pending", schema="ingest_russia")
    ) == {
        "game_id",
        "championship_id",
        "discipline_id",
        "stage_id",
        "discipline_kind",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "fntr_player_meetings_pending", schema="ingest_russia")
    ) == {
        "player_id",
        "year",
        "max_effective_end_date",
        "group_event_count",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "fntr_players_pending", schema="ingest_russia")
    ) == {
        "player_id",
        "latest_activity_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_russia")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_korea_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 050 creates ``ingest_korea`` tables, FKs, indexes, and views."""
    ksoc_events = _columns(db_connection, "ksoc_event_targets", schema="ingest_korea")
    ksoc_divs = _columns(db_connection, "ksoc_division_targets", schema="ingest_korea")
    ksoc_sched = _columns(db_connection, "ksoc_schedules_raw", schema="ingest_korea")
    ksoc_matches = _columns(db_connection, "ksoc_matches_raw", schema="ingest_korea")
    ksoc_rosters = _columns(db_connection, "ksoc_rosters_raw", schema="ingest_korea")
    kttp_comps = _columns(
        db_connection, "kttp_competition_targets", schema="ingest_korea"
    )
    kttp_results = _columns(db_connection, "kttp_results_raw", schema="ingest_korea")
    kttp_rosters = _columns(
        db_connection, "kttp_team_rosters_raw", schema="ingest_korea"
    )
    kttp_players = _columns(db_connection, "kttp_players_raw", schema="ingest_korea")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_korea")

    assert set(ksoc_events) == {
        "to_cd",
        "event_name_ko",
        "competition_family",
        "edition_number",
        "is_finals_split",
        "start_date",
        "end_date",
        "venue_ko",
        "is_active",
        "exclusion_reason",
        "raw_row",
        "discovered_at",
        "updated_at",
    }
    assert set(ksoc_divs) == {
        "to_cd",
        "kind_cd",
        "detail_class_cd",
        "division_name_ko",
        "gender",
        "is_active",
        "exclusion_reason",
        "raw_division",
        "discovered_at",
        "updated_at",
    }
    assert set(ksoc_sched) == {
        "to_cd",
        "kind_cd",
        "detail_class_cd",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(ksoc_matches) == {
        "to_cd",
        "detail_class_cd",
        "gubun",
        "match_slot_key",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(ksoc_rosters) == {
        "to_cd",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(kttp_comps) == {
        "competition_key",
        "competition_num",
        "competition_type",
        "competition_year",
        "competition_name_ko",
        "is_active",
        "exclusion_reason",
        "raw_competition",
        "discovered_at",
        "updated_at",
    }
    assert set(kttp_results) == {
        "competition_key",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(kttp_rosters) == {
        "snapshot_year",
        "team_id",
        "gender",
        "team_name_ko",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(kttp_players) == {
        "wr_id",
        "team_id",
        "gender",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    expected_tables = {
        "ingest_runs": ["run_id"],
        "ksoc_event_targets": ["to_cd"],
        "ksoc_division_targets": ["to_cd", "kind_cd", "detail_class_cd"],
        "ksoc_schedules_raw": ["to_cd", "kind_cd", "detail_class_cd"],
        "ksoc_matches_raw": ["to_cd", "detail_class_cd", "gubun", "match_slot_key"],
        "ksoc_rosters_raw": ["to_cd"],
        "kttp_competition_targets": ["competition_key"],
        "kttp_results_raw": ["competition_key"],
        "kttp_team_rosters_raw": ["snapshot_year", "team_id"],
        "kttp_players_raw": ["wr_id"],
    }
    for tbl, pk in expected_tables.items():
        assert _primary_key(db_connection, "ingest_korea", tbl) == pk

    fk_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_korea'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name, constraint_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in fk_rows] == [
        ("ksoc_division_targets", "ksoc_division_targets_event_fk"),
        ("ksoc_matches_raw", "ksoc_matches_raw_event_fk"),
        ("ksoc_rosters_raw", "ksoc_rosters_raw_event_fk"),
        ("ksoc_schedules_raw", "ksoc_schedules_raw_division_fk"),
        ("kttp_results_raw", "kttp_results_raw_comp_fk"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_korea';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "ksoc_event_targets_family_idx",
        "ksoc_division_targets_active_idx",
        "ksoc_matches_raw_event_div_idx",
        "kttp_competition_targets_year_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]
    assert (
        "WHERE is_active" in index_defs["ksoc_division_targets_active_idx"]
        or "WHERE (is_active)" in index_defs["ksoc_division_targets_active_idx"]
    )

    # DB-level CHECK constraint rejects activating non-senior-singles divisions.
    db_connection.execute(
        """
        INSERT INTO ingest_korea.ksoc_event_targets (
            to_cd, event_name_ko, competition_family
        )
        VALUES ('202599999', '테스트대회', 'nationals');
        """
    )
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_korea.ksoc_division_targets (
                to_cd, kind_cd, detail_class_cd, division_name_ko, gender, is_active
            )
            VALUES ('202599999', 'A', '09A12', '개인복식', 'M', TRUE);
            """
        )

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_korea'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "ksoc_divisions_pending",
        "ksoc_matches_pending",
        "ksoc_rosters_pending",
        "ksoc_schedules_pending",
        "kttp_players_pending",
        "kttp_results_pending",
    ]
    assert set(
        _columns(db_connection, "ksoc_divisions_pending", schema="ingest_korea")
    ) == {
        "to_cd",
        "event_name_ko",
        "competition_family",
        "effective_start_date",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ksoc_schedules_pending", schema="ingest_korea")
    ) == {
        "to_cd",
        "kind_cd",
        "detail_class_cd",
        "division_name_ko",
        "gender",
        "effective_start_date",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ksoc_matches_pending", schema="ingest_korea")
    ) == {
        "to_cd",
        "kind_cd",
        "detail_class_cd",
        "gubun",
        "match_slot_key",
        "pcnt_gbn",
        "rh_cd",
        "nsl_round",
        "group_cd",
        "game_cd",
        "round_label_ko",
        "search_vo",
        "effective_start_date",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ksoc_rosters_pending", schema="ingest_korea")
    ) == {
        "to_cd",
        "event_name_ko",
        "competition_family",
        "effective_start_date",
        "effective_end_date",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "kttp_results_pending", schema="ingest_korea")
    ) == {
        "competition_key",
        "competition_num",
        "competition_type",
        "competition_year",
        "competition_name_ko",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "kttp_players_pending", schema="ingest_korea")
    ) == {
        "wr_id",
        "team_id",
        "gender",
        "latest_snapshot_year",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_korea")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_spain_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 052 creates ``ingest_spain`` tables, FKs, indexes, and views."""
    divisions = _columns(db_connection, "division_targets", schema="ingest_spain")
    standings = _columns(db_connection, "standings_raw", schema="ingest_spain")
    jornadas = _columns(db_connection, "jornadas_raw", schema="ingest_spain")
    team_targets = _columns(db_connection, "team_targets", schema="ingest_spain")
    teams = _columns(db_connection, "teams_raw", schema="ingest_spain")
    rankings = _columns(db_connection, "rankings_raw", schema="ingest_spain")
    listapar_targets = _columns(
        db_connection, "listapar_week_targets", schema="ingest_spain"
    )
    listapar = _columns(db_connection, "listapar_weeks_raw", schema="ingest_spain")
    histories = _columns(db_connection, "player_histories_raw", schema="ingest_spain")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_spain")

    assert set(divisions) == {
        "season",
        "liga_id",
        "grupo",
        "subgrupo",
        "sexo",
        "liga_code",
        "season_start_year",
        "tempo_b64",
        "division_name",
        "collection_mode",
        "jornada_numbers",
        "is_current_season",
        "is_active",
        "discovered_at",
        "updated_at",
    }
    assert set(standings) == {
        "season",
        "liga_id",
        "grupo",
        "subgrupo",
        "sexo",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(jornadas) == {
        "season",
        "liga_id",
        "grupo",
        "subgrupo",
        "sexo",
        "jornada",
        "payload",
        "payload_sha256",
        "received_count",
        "played_rubbers_count",
        "unplayed_ties_count",
        "min_unplayed_tie_date",
        "max_tie_date",
        "fetched_at",
    }
    assert set(team_targets) == {
        "season",
        "team_id",
        "season_start_year",
        "tempo_b64",
        "team_name",
        "is_current_season",
        "is_active",
        "discovered_at",
        "updated_at",
    }
    assert set(teams) == {
        "season",
        "team_id",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(rankings) == {
        "season",
        "liga_id",
        "grupo",
        "subgrupo",
        "sexo",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(listapar_targets) == {
        "season",
        "lunes_semana",
        "season_start_year",
        "is_current_season",
        "is_active",
        "discovered_at",
        "updated_at",
    }
    assert set(listapar) == {
        "season",
        "lunes_semana",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(histories) == {
        "season",
        "lic",
        "season_start_year",
        "tempo_b64",
        "payload",
        "payload_sha256",
        "received_count",
        "fetched_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    expected_pks = {
        "ingest_runs": ["run_id"],
        "division_targets": ["season", "liga_id", "grupo", "subgrupo", "sexo"],
        "standings_raw": ["season", "liga_id", "grupo", "subgrupo", "sexo"],
        "jornadas_raw": ["season", "liga_id", "grupo", "subgrupo", "sexo", "jornada"],
        "team_targets": ["season", "team_id"],
        "teams_raw": ["season", "team_id"],
        "rankings_raw": ["season", "liga_id", "grupo", "subgrupo", "sexo"],
        "listapar_week_targets": ["season", "lunes_semana"],
        "listapar_weeks_raw": ["season", "lunes_semana"],
        "player_histories_raw": ["season", "lic"],
    }
    for tbl, pk in expected_pks.items():
        assert _primary_key(db_connection, "ingest_spain", tbl) == pk

    fk_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_spain'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name, constraint_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in fk_rows] == [
        ("jornadas_raw", "jornadas_raw_division_fk"),
        ("listapar_weeks_raw", "listapar_weeks_raw_week_fk"),
        ("rankings_raw", "rankings_raw_division_fk"),
        ("standings_raw", "standings_raw_division_fk"),
        ("teams_raw", "teams_raw_team_fk"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_spain';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "division_targets_season_idx",
        "jornadas_raw_season_idx",
        "team_targets_season_idx",
    }.issubset(index_defs)
    assert "player_histories_raw_season_idx" not in index_defs
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    # DB-level CHECK rejects out-of-scope liga_id (e.g. 2 = Division de Honor).
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_spain.division_targets (
                season, liga_id, grupo, subgrupo, sexo, liga_code,
                season_start_year, tempo_b64, division_name,
                collection_mode, jornada_numbers
            )
            VALUES (
                '2026-2027', 2, 1, 'S', 'M', 'Mg==',
                2026, 'MTI=', 'Division de Honor', 'jornada', ARRAY[1]::smallint[]
            );
            """
        )

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_spain'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "jornadas_pending",
        "listapar_weeks_pending",
        "player_histories_pending",
        "rankings_pending",
        "teams_pending",
    ]
    assert set(_columns(db_connection, "jornadas_pending", schema="ingest_spain")) == {
        "season",
        "liga_id",
        "liga_code",
        "grupo",
        "subgrupo",
        "sexo",
        "jornada",
        "season_start_year",
        "tempo_b64",
        "division_name",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "teams_pending", schema="ingest_spain")) == {
        "season",
        "team_id",
        "season_start_year",
        "tempo_b64",
        "team_name",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(_columns(db_connection, "rankings_pending", schema="ingest_spain")) == {
        "season",
        "liga_id",
        "liga_code",
        "grupo",
        "subgrupo",
        "sexo",
        "season_start_year",
        "tempo_b64",
        "division_name",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "listapar_weeks_pending", schema="ingest_spain")
    ) == {
        "season",
        "lunes_semana",
        "season_start_year",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "player_histories_pending", schema="ingest_spain")
    ) == {
        "season",
        "lic",
        "season_start_year",
        "tempo_b64",
        "is_current_season",
        "reason",
        "fetched_at",
        "previous_received_count",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_spain")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_migrations_create_the_multisport_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 054 creates ``ingest_multisport`` tables, constraints, and views."""
    targets = _columns(db_connection, "event_targets", schema="ingest_multisport")
    pages = _columns(db_connection, "pages_raw", schema="ingest_multisport")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_multisport")

    assert set(targets) == {
        "page_key",
        "event_key",
        "event_name",
        "event_type",
        "lang",
        "page_title",
        "page_role",
        "city",
        "country",
        "continent_code",
        "timezone",
        "event_start_date",
        "event_end_date",
        "round_dates",
        "is_active",
        "superseded_by",
        "first_seen_at",
        "last_seen_at",
    }
    assert set(pages) == {
        "page_key",
        "event_key",
        "lang",
        "page_id",
        "revid",
        "canonical_title",
        "raw_wikitext",
        "title_resolutions",
        "parsed_payload",
        "diagnostics",
        "parser_version",
        "http_status",
        "received_count",
        "payload_sha256",
        "fetched_at",
        "ingested_at",
    }
    assert set(runs) == {
        "run_id",
        "endpoint",
        "entity_key",
        "status",
        "started_at",
        "finished_at",
        "http_status",
        "received_count",
        "payload_sha256",
        "error",
    }

    assert targets["round_dates"]["data_type"] == "jsonb"
    assert targets["is_active"]["data_type"] == "boolean"
    assert targets["superseded_by"]["is_nullable"] == "YES"
    assert pages["page_id"]["data_type"] == "bigint"
    assert pages["revid"]["data_type"] == "bigint"
    assert pages["title_resolutions"]["data_type"] == "jsonb"
    assert pages["parsed_payload"]["data_type"] == "jsonb"
    assert pages["diagnostics"]["data_type"] == "jsonb"

    assert _primary_key(db_connection, "ingest_multisport", "event_targets") == [
        "page_key"
    ]
    assert _primary_key(db_connection, "ingest_multisport", "pages_raw") == ["page_key"]
    assert _primary_key(db_connection, "ingest_multisport", "ingest_runs") == ["run_id"]

    unique_rows = db_connection.execute(
        """
        SELECT table_name, constraint_name
        FROM information_schema.table_constraints
        WHERE table_schema = 'ingest_multisport'
          AND constraint_type = 'UNIQUE'
        ORDER BY table_name, constraint_name;
        """
    ).fetchall()
    assert [(row["table_name"], row["constraint_name"]) for row in unique_rows] == [
        ("event_targets", "event_targets_lang_title_key"),
        ("pages_raw", "pages_raw_lang_page_id_key"),
    ]

    indexes = db_connection.execute(
        """
        SELECT indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'ingest_multisport';
        """
    ).fetchall()
    index_defs = {row["indexname"]: row["indexdef"] for row in indexes}
    assert {
        "ingest_runs_entity_idx",
        "ingest_runs_failures_idx",
        "pages_raw_event_key_idx",
    }.issubset(index_defs)
    assert "WHERE (status = 'failed'::text)" in index_defs["ingest_runs_failures_idx"]

    # DB-level CHECK rejects unsupported lang.
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_multisport.event_targets (
                page_key, event_key, event_name, event_type, lang, page_title,
                page_role, city, country, continent_code, timezone,
                event_start_date, event_end_date, round_dates
            )
            VALUES (
                'bad_lang', 'evt_1', 'Event', 'olympics', 'fr', 'Title',
                'ms', 'Paris', 'FRA', 'EUR', 'Europe/Paris',
                DATE '2024-07-27', DATE '2024-08-10', '{}'::jsonb
            );
            """
        )

    # DB-level CHECK rejects inverted date range.
    with pytest.raises(psycopg.errors.CheckViolation):
        db_connection.execute(
            """
            INSERT INTO ingest_multisport.event_targets (
                page_key, event_key, event_name, event_type, lang, page_title,
                page_role, city, country, continent_code, timezone,
                event_start_date, event_end_date, round_dates
            )
            VALUES (
                'bad_dates', 'evt_1', 'Event', 'olympics', 'en', 'Title',
                'ms', 'Paris', 'FRA', 'EUR', 'Europe/Paris',
                DATE '2024-08-10', DATE '2024-07-27', '{}'::jsonb
            );
            """
        )

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_multisport'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "ingest_run_cooldowns",
        "pages_pending",
    ]
    assert set(
        _columns(db_connection, "pages_pending", schema="ingest_multisport")
    ) == {
        "page_key",
        "event_key",
        "lang",
        "page_title",
        "page_role",
        "reason",
        "fetched_at",
    }
    assert set(
        _columns(db_connection, "ingest_run_cooldowns", schema="ingest_multisport")
    ) == {
        "endpoint",
        "entity_key",
        "failure_count",
        "last_failed_at",
        "retry_after",
    }


def test_wtt_player_alias_queues_both_ids_for_scraping(
    db_connection: psycopg.Connection[Any],
) -> None:
    """Active wtt_player_alias rows queue both alias and canonical IDs."""
    db_connection.execute(
        """
        INSERT INTO corrections.wtt_player_alias (
            alias_ittf_id, canonical_ittf_id, status, note
        )
        VALUES
            (990001, 990002, 'active', 'test dual-id scrape'),
            (990003, 990004, 'reverted', 'reverted should not queue');
        """
    )

    wtt_pending = {
        int(row["player_id"])
        for row in db_connection.execute(
            "SELECT player_id FROM ingest_wtt.player_details_pending;"
        ).fetchall()
    }
    ittf_pending = {
        int(row["player_id"])
        for row in db_connection.execute(
            "SELECT player_id FROM ingest_ittf.ittf_player_profiles_pending;"
        ).fetchall()
    }

    assert {990001, 990002}.issubset(wtt_pending)
    assert {990001, 990002}.issubset(ittf_pending)
    assert 990003 not in wtt_pending
    assert 990004 not in wtt_pending
    assert 990003 not in ittf_pending
    assert 990004 not in ittf_pending


def test_migrations_create_the_germany_dm_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 058 creates ``ingest_germany_dm`` tables, constraints, and views."""
    editions = _columns(db_connection, "edition_targets", schema="ingest_germany_dm")
    draws = _columns(db_connection, "draw_targets", schema="ingest_germany_dm")
    starters = _columns(db_connection, "starters_raw", schema="ingest_germany_dm")
    schedules = _columns(db_connection, "schedules_raw", schema="ingest_germany_dm")
    draws_raw = _columns(db_connection, "draws_raw", schema="ingest_germany_dm")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_germany_dm")

    assert {"event_year", "mktt_id", "subdir", "city", "start_date", "end_date"} <= set(
        editions
    )
    assert {"event_year", "draw_file", "category", "stage", "group_label"} <= set(draws)
    assert {"event_year", "payload", "received_count", "payload_sha256"} <= set(
        starters
    )
    assert {"event_year", "payload", "received_count", "payload_sha256"} <= set(
        schedules
    )
    assert {
        "event_year",
        "draw_file",
        "category",
        "stage",
        "payload",
        "received_count",
        "payload_sha256",
    } <= set(draws_raw)
    assert {"run_id", "endpoint", "entity_key", "status"} <= set(runs)

    assert _primary_key(db_connection, "ingest_germany_dm", "edition_targets") == [
        "event_year"
    ]
    assert _primary_key(db_connection, "ingest_germany_dm", "draw_targets") == [
        "event_year",
        "draw_file",
    ]
    assert _primary_key(db_connection, "ingest_germany_dm", "starters_raw") == [
        "event_year"
    ]
    assert _primary_key(db_connection, "ingest_germany_dm", "schedules_raw") == [
        "event_year"
    ]
    assert _primary_key(db_connection, "ingest_germany_dm", "draws_raw") == [
        "event_year",
        "draw_file",
    ]
    assert _primary_key(db_connection, "ingest_germany_dm", "ingest_runs") == ["run_id"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_germany_dm'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "draws_pending",
        "ingest_run_cooldowns",
        "schedules_pending",
        "starters_pending",
    ]


def test_migrations_create_the_usa_tables(
    db_connection: Connection[Any],
) -> None:
    """Migration 059 creates ``ingest_usa`` tables, constraints, and views."""
    tournaments = _columns(db_connection, "tournament_targets", schema="ingest_usa")
    draw_targets = _columns(db_connection, "draw_targets", schema="ingest_usa")
    summaries = _columns(db_connection, "summaries_raw", schema="ingest_usa")
    rosters = _columns(db_connection, "rosters_raw", schema="ingest_usa")
    draws_raw = _columns(db_connection, "draws_raw", schema="ingest_usa")
    runs = _columns(db_connection, "ingest_runs", schema="ingest_usa")

    assert {
        "tournament_id",
        "event_family",
        "event_year",
        "tournament_name",
        "start_date",
        "end_date",
    } <= set(tournaments)
    assert {"tournament_id", "ev", "st", "category", "stage_order"} <= set(draw_targets)
    assert {"tournament_id", "payload", "received_count", "payload_sha256"} <= set(
        summaries
    )
    assert {"tournament_id", "payload", "received_count", "payload_sha256"} <= set(
        rosters
    )
    assert {
        "tournament_id",
        "ev",
        "st",
        "category",
        "payload",
        "received_count",
        "finished_matches_count",
        "payload_sha256",
    } <= set(draws_raw)
    assert {"run_id", "endpoint", "entity_key", "status"} <= set(runs)

    assert _primary_key(db_connection, "ingest_usa", "tournament_targets") == [
        "tournament_id"
    ]
    assert _primary_key(db_connection, "ingest_usa", "draw_targets") == [
        "tournament_id",
        "ev",
        "st",
    ]
    assert _primary_key(db_connection, "ingest_usa", "summaries_raw") == [
        "tournament_id"
    ]
    assert _primary_key(db_connection, "ingest_usa", "rosters_raw") == ["tournament_id"]
    assert _primary_key(db_connection, "ingest_usa", "draws_raw") == [
        "tournament_id",
        "ev",
        "st",
    ]
    assert _primary_key(db_connection, "ingest_usa", "ingest_runs") == ["run_id"]

    views = db_connection.execute(
        """
        SELECT table_name
        FROM information_schema.views
        WHERE table_schema = 'ingest_usa'
        ORDER BY table_name;
        """
    ).fetchall()
    assert [row["table_name"] for row in views] == [
        "draws_pending",
        "ingest_run_cooldowns",
        "rosters_pending",
        "summaries_pending",
    ]
