"""Generate a Markdown summary of all data currently stored in PostgreSQL."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import Connection, sql
from psycopg.abc import Query

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger

logger = get_logger(__name__)

DEFAULT_OUTPUT_PATH = project_root() / "docs" / "data-summary.md"

WAREHOUSE_SCHEMAS: tuple[str, ...] = (
    "ingest_wtt",
    "ingest_ittf",
    "ingest_ttbl",
    "ingest_ttbl_damen",
    "ingest_tleague",
    "ingest_ettu",
    "ingest_pl_superliga",
    "ingest_mltt",
    "ingest_jtta",
    "ingest_uk",
    "ingest_china",
    "ingest_sweden",
    "ingest_results_ittf",
    "ingest_utt",
    "ingest_ukraine",
    "ingest_russia",
    "ingest_korea",
    "ingest_spain",
    "ingest_multisport",
    "ingest_germany_dm",
    "ingest_usa",
    "corrections",
    "staging_corrections",
    "staging_wtt",
    "staging_ittf",
    "staging_ttbl",
    "staging_ttbl_damen",
    "staging_tleague",
    "staging_ettu",
    "staging_pl_superliga",
    "staging_mltt",
    "staging_jtta",
    "staging_uk",
    "staging_china",
    "staging_sweden",
    "staging_results_ittf",
    "staging_utt",
    "staging_ukraine",
    "staging_russia",
    "staging_korea",
    "staging_spain",
    "staging_multisport",
    "staging_germany_dm",
    "staging_usa",
    "intermediate_wtt",
    "intermediate_ttbl",
    "intermediate_ttbl_damen",
    "intermediate_tleague",
    "intermediate_ettu",
    "intermediate_pl_superliga",
    "intermediate_mltt",
    "intermediate_jtta",
    "intermediate_uk",
    "intermediate_china",
    "intermediate_sweden",
    "intermediate_results_ittf",
    "intermediate_utt",
    "intermediate_ukraine",
    "intermediate_russia",
    "intermediate_korea",
    "intermediate_spain",
    "intermediate_multisport",
    "intermediate_germany_dm",
    "intermediate_usa",
    "intermediate",
    "marts_wtt",
    "marts_ittf",
    "marts_ttbl",
    "marts_ttbl_damen",
    "marts_tleague",
    "marts_ettu",
    "marts_pl_superliga",
    "marts_mltt",
    "marts_jtta",
    "marts_uk",
    "marts_china",
    "marts_sweden",
    "marts_results_ittf",
    "marts_utt",
    "marts_ukraine",
    "marts_russia",
    "marts_korea",
    "marts_spain",
    "marts_multisport",
    "marts_germany_dm",
    "marts_usa",
    "marts",
    "analytics",
    "seeds",
)


def _fmt_int(value: int | None) -> str:
    """Format an integer with thousands separators, or '-' if None."""
    if value is None:
        return "-"
    return f"{value:,}"


def _fmt_pct(part: int, total: int) -> str:
    """Format part/total as a percentage string."""
    if total <= 0:
        return "0.0%"
    return f"{(part / total) * 100:.1f}%"


def _fmt_pair(has_count: int, total: int) -> tuple[str, str]:
    """Return formatted 'has' and 'does not have' strings with percentages."""
    missing = max(total - has_count, 0)
    return (
        f"{_fmt_int(has_count)} ({_fmt_pct(has_count, total)})",
        f"{_fmt_int(missing)} ({_fmt_pct(missing, total)})",
    )


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Render a GitHub-flavored Markdown table."""
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in headers) + " |"
    body_lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([header_line, sep_line, *body_lines])


def _fetch_one(conn: Connection[Any], query: Query) -> dict[str, Any]:
    """Execute a query expected to return one row."""
    row = conn.execute(query).fetchone()
    if row is None:
        return {}
    return dict(row)


def _fetch_all(conn: Connection[Any], query: Query) -> list[dict[str, Any]]:
    """Execute a query returning zero or more rows."""
    return [dict(row) for row in conn.execute(query).fetchall()]


def _coverage_row(
    label: str,
    total: int,
    with_data: int,
    *,
    notes: str = "",
) -> list[str]:
    """Build a standard 'Total / With Data / Without Data' table row."""
    has_str, missing_str = _fmt_pair(with_data, total)
    return [label, _fmt_int(total), has_str, missing_str, notes]


def _field_completeness_rows(
    conn: Connection[Any],
    table: str,
    columns: Sequence[tuple[str, str]],
) -> list[list[str]]:
    """Compute non-null, non-blank counts for each column in a table."""
    # Identifiers are composed, never formatted into the string, so a table or
    # column name can never be read as SQL.
    table_ident = sql.Identifier(*table.split("."))
    total_row = _fetch_one(
        conn, sql.SQL("SELECT COUNT(*) AS total FROM {};").format(table_ident)
    )
    total = int(total_row.get("total", 0))
    if total == 0:
        return [[label, "0", "0 (0.0%)", "0 (0.0%)"] for _, label in columns]

    exprs = [
        sql.SQL(
            "COUNT(*) FILTER (WHERE {col} IS NOT NULL AND btrim({col}::text) <> '') "
            "AS {alias}"
        ).format(col=sql.Identifier(col), alias=sql.Identifier(f"{col}_filled"))
        for col, _ in columns
    ]
    counts = _fetch_one(
        conn,
        sql.SQL("SELECT {} FROM {};").format(sql.SQL(", ").join(exprs), table_ident),
    )
    rows: list[list[str]] = []
    for col, label in columns:
        filled = int(counts.get(f"{col}_filled", 0))
        has_str, missing_str = _fmt_pair(filled, total)
        rows.append([label, _fmt_int(total), has_str, missing_str])
    return rows


def _format_ingest_run_rows(runs: Sequence[dict[str, Any]]) -> list[list[str]]:
    """Format ingest_runs rows into Markdown table cells."""
    run_rows: list[list[str]] = []
    for r in runs:
        total = int(r["total_runs"])
        succ = int(r["succeeded"])
        fail = int(r["failed"])
        last_ts = r["last_finished_at"]
        last_str = (
            last_ts.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
            if last_ts is not None
            else "-"
        )
        run_rows.append(
            [
                str(r["endpoint"]),
                _fmt_int(total),
                f"{_fmt_int(succ)} ({_fmt_pct(succ, total)})",
                f"{_fmt_int(fail)} ({_fmt_pct(fail, total)})",
                last_str,
            ]
        )
    return run_rows


def _regclass_exists(conn: Connection[Any], qualified_name: str) -> bool:
    """Return True when the named relation exists in PostgreSQL."""
    row = _fetch_one(
        conn,
        sql.SQL("SELECT to_regclass({}) IS NOT NULL AS exists;").format(
            sql.Literal(qualified_name)
        ),
    )
    return bool(row.get("exists"))


def build_summary_markdown(conn: Connection[Any]) -> str:
    """Query PostgreSQL and build the full Markdown data summary."""
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    db_meta = _fetch_one(
        conn,
        """
        SELECT
            current_database() AS db_name,
            pg_size_pretty(pg_database_size(current_database())) AS db_size,
            (SELECT COUNT(*) FROM public.schema_version) AS migrations_applied
        ;
        """,
    )

    schema_literals = sql.SQL(", ").join(
        sql.Literal(schema) for schema in WAREHOUSE_SCHEMAS
    )
    table_stats = _fetch_all(
        conn,
        sql.SQL(
            """
            SELECT
                n.nspname AS schema_name,
                c.relname AS table_name,
                pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size
            FROM pg_class AS c
            JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE c.relkind = 'r'
              AND n.nspname IN ({schemas})
            ORDER BY n.nspname, pg_total_relation_size(c.oid) DESC, c.relname;
            """
        ).format(schemas=schema_literals),
    )
    for table_row in table_stats:
        schema_name = str(table_row["schema_name"])
        table_name = str(table_row["table_name"])
        count_row = _fetch_one(
            conn,
            sql.SQL("SELECT COUNT(*) AS exact_rows FROM {};").format(
                sql.Identifier(schema_name, table_name)
            ),
        )
        table_row["exact_rows"] = int(count_row.get("exact_rows", 0))

    # Calendar years
    years_stats = _fetch_one(
        conn,
        """
        SELECT
            COUNT(*) AS fetched_years,
            MIN(year) AS min_year,
            MAX(year) AS max_year,
            COUNT(*) FILTER (WHERE received_count > 0) AS years_with_events,
            COUNT(*) FILTER (WHERE received_count = 0) AS empty_years,
            COALESCE(SUM(received_count), 0) AS raw_event_rows,
            (SELECT COUNT(*) FROM ingest_wtt.events_years_pending) AS pending_years
        FROM ingest_wtt.events_by_year_raw;
        """,
    )

    # Events / Tournaments
    events_stats = _fetch_one(
        conn,
        """
        WITH distinct_events AS (
            SELECT DISTINCT event_id
            FROM ingest_wtt.events_unpacked
        )
        SELECT
            (SELECT COUNT(*) FROM ingest_wtt.events_unpacked) AS calendar_rows,
            (SELECT COUNT(*) FROM distinct_events) AS distinct_events,
            (SELECT MIN(start_date) FROM ingest_wtt.events_unpacked) AS min_start_date,
            (SELECT MAX(end_date) FROM ingest_wtt.events_unpacked) AS max_end_date,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.match_entries_payloads_raw AS m
                  ON m.event_id = e.event_id
            ) AS events_match_fetched,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.match_entries_payloads_raw AS m
                  ON m.event_id = e.event_id
                WHERE m.received_count > 0
            ) AS events_with_matches,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_entries_pending
            ) AS events_match_pending,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.event_sponsors_raw AS s
                  ON s.event_id = e.event_id
            ) AS events_sponsor_fetched,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.event_sponsors_raw AS s
                  ON s.event_id = e.event_id
                WHERE s.received_count > 0
            ) AS events_with_sponsors,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.event_sponsors_pending
            ) AS events_sponsor_pending
        ;
        """,
    )

    # Matches
    matches_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_wtt.match_entries_unpacked) AS total_matches,
            (
                SELECT COUNT(DISTINCT event_id)
                FROM ingest_wtt.match_entries_unpacked
            ) AS events_with_matches,
            (SELECT COUNT(*) FROM ingest_wtt.match_details_raw) AS details_fetched,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_details_raw
                WHERE payload <> '{}'::jsonb
                  AND payload <> '[]'::jsonb
                  AND payload <> 'null'::jsonb
            ) AS details_non_empty,
            (
                SELECT COUNT(DISTINCT (event_id, document_code))
                FROM ingest_wtt.match_details_players_unpacked
            ) AS details_with_players,
            (SELECT COUNT(*) FROM ingest_wtt.match_details_pending) AS details_pending,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_commentary_raw
            ) AS commentary_fetched,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_commentary_raw
                WHERE received_count > 0
            ) AS commentary_with_rows,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_commentary_pending
            ) AS commentary_pending,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_wtt.match_commentary_raw
            ) AS commentary_total_rows
        ;
        """,
    )

    # Players
    players_stats = _fetch_one(
        conn,
        """
        WITH seen_players AS (
            SELECT DISTINCT player_id
            FROM ingest_wtt.match_details_players_unpacked
        )
        SELECT
            (SELECT COUNT(*) FROM seen_players) AS seen_players,
            (
                SELECT COUNT(*)
                FROM seen_players AS sp
                JOIN ingest_wtt.player_details_raw AS r
                  ON r.player_id = sp.player_id
            ) AS seen_with_raw_details,
            (
                SELECT COUNT(*)
                FROM seen_players AS sp
                JOIN ingest_wtt.player_details_raw AS r
                  ON r.player_id = sp.player_id
                WHERE r.received_count > 0
            ) AS seen_with_unpacked_details,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.player_details_pending
            ) AS details_pending,
            (SELECT COUNT(*) FROM ingest_wtt.player_details_raw) AS total_raw_details,
            (
                SELECT COUNT(*) FILTER (WHERE received_count > 0)
                FROM ingest_wtt.player_details_raw
            ) AS total_unpacked_details,
            (
                SELECT COUNT(*)
                FROM seen_players AS sp
                JOIN ingest_ittf.ittf_player_profiles AS i
                  ON i.player_id = sp.player_id
            ) AS seen_with_ittf_profile,
            (
                SELECT COUNT(*)
                FROM ingest_ittf.ittf_player_profiles_pending
            ) AS ittf_pending,
            (
                SELECT COUNT(*)
                FROM ingest_ittf.ittf_player_profiles
            ) AS total_ittf_profiles
        ;
        """,
    )

    ittf_sources = _fetch_all(
        conn,
        """
        SELECT
            source,
            COUNT(*) AS row_count,
            COUNT(*) FILTER (
                WHERE style IS NOT NULL AND btrim(style) <> ''
            ) AS with_style,
            COUNT(*) FILTER (
                WHERE grip IS NOT NULL AND btrim(grip) <> ''
            ) AS with_grip,
            COUNT(*) FILTER (
                WHERE hand IS NOT NULL AND btrim(hand) <> ''
            ) AS with_hand
        FROM ingest_ittf.ittf_player_profiles
        GROUP BY source
        ORDER BY row_count DESC, source;
        """,
    )

    ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_wtt.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    ttbl_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(DISTINCT season) FROM ingest_ttbl.gameday_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_ttbl.gameday_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_ttbl.gameday_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_ttbl.gameday_targets) AS gameday_targets,
            (SELECT COUNT(*) FROM ingest_ttbl.gameday_targets
             WHERE competition = 'bundesliga') AS bundesliga_gameday_targets,
            (SELECT COUNT(*) FROM ingest_ttbl.gameday_targets
             WHERE competition = 'pokal') AS pokal_gameday_targets,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_raw) AS gamedays_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_raw
             WHERE competition = 'bundesliga') AS bundesliga_gamedays_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_raw
             WHERE competition = 'pokal') AS pokal_gamedays_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_pending) AS gamedays_pending,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_raw) AS matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_raw
             WHERE competition = 'bundesliga') AS bundesliga_matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_raw
             WHERE competition = 'pokal') AS pokal_matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_pending) AS matches_pending,
            (SELECT COUNT(*) FROM ingest_ttbl.players_raw) AS players_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.players_pending) AS players_pending
        ;
        """,
    )

    ttbl_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_ttbl.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    ttbl_damen_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(DISTINCT season) FROM ingest_ttbl_damen.group_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_ttbl_damen.group_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_ttbl_damen.group_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.group_targets) AS group_targets,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.groups_raw) AS groups_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.groups_pending) AS groups_pending,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.matches_raw) AS matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.matches_pending) AS matches_pending
        ;
        """,
    )

    ttbl_damen_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_ttbl_damen.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    tleague_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_tleague.season_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_tleague.season_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_tleague.season_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_tleague.schedules_raw) AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_tleague.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_tleague.matches_raw) AS matches_fetched,
            (SELECT COUNT(*) FROM ingest_tleague.matches_pending) AS matches_pending,
            (
                SELECT COUNT(*)
                FROM ingest_tleague.players_raw
                WHERE received_count > 0
            ) AS players_fetched,
            (
                SELECT COUNT(*)
                FROM ingest_tleague.players_raw
                WHERE received_count = 0
            ) AS players_not_found,
            (SELECT COUNT(*) FROM ingest_tleague.players_pending) AS players_pending
        ;
        """,
    )

    tleague_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_tleague.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    ettu_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_ettu.event_targets)
                AS events_discovered,
            (SELECT MIN(start_date) FROM ingest_ettu.event_targets) AS min_start_date,
            (SELECT MAX(end_date) FROM ingest_ettu.event_targets) AS max_end_date,
            (SELECT COUNT(*) FROM ingest_ettu.category_targets)
                AS category_targets,
            (SELECT COUNT(*) FROM ingest_ettu.category_matches_raw)
                AS categories_matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_ettu.category_matches_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_ettu.category_matches_pending)
                AS categories_matches_pending,
            (SELECT COUNT(*) FROM ingest_ettu.event_participants_raw)
                AS events_participants_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_ettu.event_participants_raw
            ) AS raw_participant_records,
            (SELECT COUNT(*) FROM ingest_ettu.event_participants_pending)
                AS events_participants_pending
        ;
        """,
    )

    ettu_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_ettu.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    pl_superliga_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_pl_superliga.league_targets)
                AS leagues_discovered,
            (SELECT MIN(season) FROM ingest_pl_superliga.league_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_pl_superliga.league_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_pl_superliga.schedules_raw)
                AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_pl_superliga.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_pl_superliga.matches_raw)
                AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_pl_superliga.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_pl_superliga.matches_pending)
                AS matches_pending,
            (SELECT COUNT(*) FROM ingest_pl_superliga.teams_raw) AS teams_fetched,
            (SELECT COUNT(*) FROM ingest_pl_superliga.teams_pending) AS teams_pending,
            (SELECT COUNT(*) FROM ingest_pl_superliga.players_raw) AS players_fetched,
            (SELECT COUNT(*) FROM ingest_pl_superliga.players_pending)
                AS players_pending
        ;
        """,
    )

    pl_superliga_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_pl_superliga.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    mltt_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_mltt.season_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_mltt.season_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_mltt.season_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_mltt.schedule_targets)
                AS schedules_discovered,
            (SELECT COUNT(*) FROM ingest_mltt.schedule_matches_raw)
                AS schedules_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_mltt.schedule_matches_raw
            ) AS scheduled_ties,
            (SELECT COUNT(*) FROM ingest_mltt.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_mltt.matches_raw)
                AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_mltt.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_mltt.matches_pending)
                AS matches_pending
        ;
        """,
    )

    mltt_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_mltt.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    jtta_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_jtta.edition_targets)
                AS editions_discovered,
            (SELECT MIN(event_year) FROM ingest_jtta.edition_targets)
                AS min_event_year,
            (SELECT MAX(event_year) FROM ingest_jtta.edition_targets)
                AS max_event_year,
            (SELECT COUNT(*) FROM ingest_jtta.timetable_targets)
                AS timetables_discovered,
            (SELECT COUNT(*) FROM ingest_jtta.timetables_raw)
                AS timetables_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_jtta.timetables_raw
            ) AS timetable_slots,
            (SELECT COUNT(*) FROM ingest_jtta.timetables_pending)
                AS timetables_pending,
            (SELECT COUNT(*) FROM ingest_jtta.matches_raw)
                AS match_sheets_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_jtta.matches_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_jtta.matches_pending)
                AS matches_pending
        ;
        """,
    )

    jtta_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_jtta.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    uk_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(DISTINCT season) FROM ingest_uk.division_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_uk.division_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_uk.division_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_uk.division_targets)
                AS divisions_discovered,
            (SELECT COUNT(*) FROM ingest_uk.division_matches_raw)
                AS divisions_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_uk.division_matches_raw
            ) AS scheduled_ties,
            (SELECT COUNT(*) FROM ingest_uk.divisions_pending)
                AS divisions_pending,
            (SELECT COUNT(*) FROM ingest_uk.matches_raw) AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_uk.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_uk.matches_pending) AS matches_pending,
            (SELECT COUNT(*) FROM ingest_uk.nationals_event_targets)
                AS nationals_editions_discovered,
            (SELECT MIN(event_year) FROM ingest_uk.nationals_event_targets)
                AS nationals_min_year,
            (SELECT MAX(event_year) FROM ingest_uk.nationals_event_targets)
                AS nationals_max_year,
            (SELECT COUNT(*) FROM ingest_uk.nationals_events_raw)
                AS nationals_events_fetched,
            (SELECT COUNT(*) FROM ingest_uk.nationals_events_pending)
                AS nationals_events_pending,
            (SELECT COUNT(*) FROM ingest_uk.nationals_official_results_raw)
                AS nationals_results_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_uk.nationals_official_results_raw
            ) AS nationals_raw_doc_rows,
            (
                SELECT COALESCE(SUM(unique_document_count), 0)
                FROM ingest_uk.nationals_official_results_raw
            ) AS nationals_unique_docs,
            (SELECT COUNT(*) FROM ingest_uk.nationals_official_results_pending)
                AS nationals_results_pending,
            (SELECT COUNT(*) FROM ingest_uk.nationals_match_cards_raw)
                AS nationals_match_cards_fetched,
            (SELECT COUNT(*) FROM ingest_uk.nationals_match_cards_pending)
                AS nationals_match_cards_pending
        ;
        """,
    )

    uk_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_uk.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    china_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_china.event_targets WHERE is_active)
                AS events_discovered,
            (SELECT MIN(season) FROM ingest_china.event_targets WHERE is_active)
                AS min_season,
            (SELECT MAX(season) FROM ingest_china.event_targets WHERE is_active)
                AS max_season,
            (SELECT COUNT(*) FROM ingest_china.events_raw)
                AS events_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_china.events_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_china.events_pending)
                AS events_pending,
            (SELECT COUNT(*) FROM ingest_china.players_raw)
                AS player_profiles_fetched,
            (SELECT COUNT(*) FROM ingest_china.players_pending)
                AS players_pending
        ;
        """,
    )

    china_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_china.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    sweden_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_season_targets)
                AS season_phases_discovered,
            (SELECT MIN(season) FROM ingest_sweden.ttstat_season_targets)
                AS min_season,
            (SELECT MAX(season) FROM ingest_sweden.ttstat_season_targets)
                AS max_season,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_schedules_raw)
                AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_matches_raw)
                AS ties_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_sweden.ttstat_matches_raw
            ) AS ttstat_rubbers_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_matches_pending)
                AS ties_pending,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_players_raw)
                AS ttstat_players_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_players_pending)
                AS ttstat_players_pending,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_event_targets)
                AS sm_events_discovered,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_category_targets)
                AS sm_categories_discovered,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_category_matches_raw)
                AS sm_categories_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_sweden.sbtf_category_matches_raw
            ) AS sm_matches_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_category_matches_pending)
                AS sm_categories_pending,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_event_participants_raw)
                AS sm_participants_events_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_sweden.sbtf_event_participants_raw
            ) AS sm_participants_rows,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_event_participants_pending)
                AS sm_participants_pending
        ;
        """,
    )

    sweden_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_sweden.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    results_ittf_stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_results_ittf.event_targets
                WHERE is_active
            ) AS events_discovered,
            (
                SELECT MIN(event_year)
                FROM ingest_results_ittf.event_targets
                WHERE is_active
            ) AS min_year,
            (
                SELECT MAX(event_year)
                FROM ingest_results_ittf.event_targets
                WHERE is_active
            ) AS max_year,
            (SELECT COUNT(*) FROM ingest_results_ittf.champs_raw)
                AS champs_fetched,
            (SELECT COUNT(*) FROM ingest_results_ittf.champs_pending)
                AS champs_pending,
            (SELECT COUNT(*) FROM ingest_results_ittf.day_matches_raw)
                AS day_files_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_results_ittf.day_matches_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_results_ittf.day_matches_pending)
                AS day_files_pending
        ;
        """,
    )

    results_ittf_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_results_ittf.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    utt_stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_utt.season_targets)
                AS seasons_discovered,
            (SELECT MIN(season_number) FROM ingest_utt.season_targets)
                AS min_season,
            (SELECT MAX(season_number) FROM ingest_utt.season_targets)
                AS max_season,
            (SELECT COUNT(*) FROM ingest_utt.fixtures_raw)
                AS fixtures_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_utt.fixtures_raw
            ) AS scheduled_ties,
            (SELECT COUNT(*) FROM ingest_utt.fixtures_pending)
                AS fixtures_pending,
            (SELECT COUNT(*) FROM ingest_utt.matches_raw)
                AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_utt.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_utt.matches_pending)
                AS matches_pending
        ;
        """,
    )

    utt_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_utt.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    ukraine_stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_ukraine.tournament_targets
                WHERE is_active
            ) AS active_targets,
            (
                SELECT COUNT(*)
                FROM ingest_ukraine.tournament_targets
                WHERE NOT is_active
            ) AS inactive_targets,
            (
                SELECT COUNT(*)
                FROM ingest_ukraine.tournaments_raw AS tr
                INNER JOIN ingest_ukraine.tournament_targets AS tt
                    ON tr.tournament_slug = tt.tournament_slug
                WHERE tt.is_active
            ) AS tournaments_fetched,
            (
                SELECT COALESCE(SUM(tr.received_count), 0)
                FROM ingest_ukraine.tournaments_raw AS tr
                INNER JOIN ingest_ukraine.tournament_targets AS tt
                    ON tr.tournament_slug = tt.tournament_slug
                WHERE tt.is_active
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_ukraine.tournaments_pending)
                AS tournaments_pending,
            (SELECT COUNT(*) FROM ingest_ukraine.players_raw)
                AS players_fetched,
            (SELECT COUNT(*) FROM ingest_ukraine.players_pending)
                AS players_pending
        ;
        """,
    )

    ukraine_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_ukraine.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    russia_stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_russia.plnt_targets
                WHERE is_active
            ) AS plnt_targets_active,
            (
                SELECT MIN(season_name)
                FROM ingest_russia.plnt_targets
                WHERE is_active
            ) AS plnt_min_season,
            (
                SELECT MAX(season_name)
                FROM ingest_russia.plnt_targets
                WHERE is_active
            ) AS plnt_max_season,
            (
                SELECT COUNT(*)
                FROM ingest_russia.plnt_results_raw AS pr
                INNER JOIN ingest_russia.plnt_targets AS pt
                    ON pr.season_id = pt.season_id
                   AND pr.league_id = pt.league_id
                   AND pr.sex_id = pt.sex_id
                WHERE pt.is_active
            ) AS plnt_results_fetched,
            (
                SELECT COALESCE(SUM(pr.received_count), 0)
                FROM ingest_russia.plnt_results_raw AS pr
                INNER JOIN ingest_russia.plnt_targets AS pt
                    ON pr.season_id = pt.season_id
                   AND pr.league_id = pt.league_id
                   AND pr.sex_id = pt.sex_id
                WHERE pt.is_active
            ) AS plnt_raw_records,
            (SELECT COUNT(*) FROM ingest_russia.plnt_results_pending)
                AS plnt_results_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_event_targets
                WHERE is_active
            ) AS fntr_events_active,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_event_targets
                WHERE NOT is_active
            ) AS fntr_events_inactive,
            (
                SELECT MIN(COALESCE(start_date, arrival_date, finish_date))
                FROM ingest_russia.fntr_event_targets
                WHERE is_active
            ) AS fntr_min_date,
            (
                SELECT MAX(COALESCE(finish_date, start_date, arrival_date))
                FROM ingest_russia.fntr_event_targets
                WHERE is_active
            ) AS fntr_max_date,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_championship_details_raw AS dr
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dr.championship_id = et.championship_id
                WHERE et.is_active
            ) AS fntr_details_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_championship_details_pending)
                AS fntr_details_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_discipline_targets AS dt
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active
                  AND et.is_active
            ) AS fntr_disciplines_active,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_participants_raw AS p
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON p.championship_id = dt.championship_id
                   AND p.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active
                  AND et.is_active
            ) AS fntr_participants_fetched,
            (
                SELECT COALESCE(SUM(p.received_count), 0)
                FROM ingest_russia.fntr_participants_raw AS p
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON p.championship_id = dt.championship_id
                   AND p.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active
                  AND et.is_active
            ) AS fntr_participant_rows,
            (SELECT COUNT(*) FROM ingest_russia.fntr_participants_pending)
                AS fntr_participants_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_schedules_raw AS s
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON s.championship_id = dt.championship_id
                   AND s.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active
                  AND et.is_active
            ) AS fntr_schedules_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_schedules_pending)
                AS fntr_schedules_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_game_pages_raw AS g
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON g.championship_id = dt.championship_id
                   AND g.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active
                  AND et.is_active
            ) AS fntr_game_pages_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_game_pages_pending)
                AS fntr_game_pages_pending,
            (SELECT COUNT(*) FROM ingest_russia.fntr_player_meetings_raw)
                AS fntr_meetings_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_player_meetings_pending)
                AS fntr_meetings_pending,
            (SELECT COUNT(*) FROM ingest_russia.fntr_players_raw)
                AS fntr_players_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_players_pending)
                AS fntr_players_pending
        ;
        """,
    )

    russia_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_russia.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    korea_stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_event_targets
                WHERE is_active
            ) AS ksoc_events_active,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_event_targets
                WHERE NOT is_active
            ) AS ksoc_events_inactive,
            (
                SELECT MIN(COALESCE(start_date, end_date))
                FROM ingest_korea.ksoc_event_targets
                WHERE is_active
            ) AS ksoc_min_date,
            (
                SELECT MAX(COALESCE(end_date, start_date))
                FROM ingest_korea.ksoc_event_targets
                WHERE is_active
            ) AS ksoc_max_date,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_division_targets AS dt
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON dt.to_cd = et.to_cd
                WHERE dt.is_active
                  AND et.is_active
            ) AS ksoc_divisions_active,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_divisions_pending)
                AS ksoc_divisions_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_schedules_raw AS s
                INNER JOIN ingest_korea.ksoc_division_targets AS dt
                    ON s.to_cd = dt.to_cd
                   AND s.kind_cd = dt.kind_cd
                   AND s.detail_class_cd = dt.detail_class_cd
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON dt.to_cd = et.to_cd
                WHERE dt.is_active
                  AND et.is_active
            ) AS ksoc_schedules_fetched,
            (
                SELECT COALESCE(SUM(s.received_count), 0)
                FROM ingest_korea.ksoc_schedules_raw AS s
                INNER JOIN ingest_korea.ksoc_division_targets AS dt
                    ON s.to_cd = dt.to_cd
                   AND s.kind_cd = dt.kind_cd
                   AND s.detail_class_cd = dt.detail_class_cd
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON dt.to_cd = et.to_cd
                WHERE dt.is_active
                  AND et.is_active
            ) AS ksoc_schedule_matches,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_schedules_pending)
                AS ksoc_schedules_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_matches_raw AS m
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON m.to_cd = et.to_cd
                WHERE et.is_active
            ) AS ksoc_matches_fetched,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_matches_pending)
                AS ksoc_matches_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_rosters_raw AS r
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON r.to_cd = et.to_cd
                WHERE et.is_active
            ) AS ksoc_rosters_fetched,
            (
                SELECT COALESCE(SUM(r.received_count), 0)
                FROM ingest_korea.ksoc_rosters_raw AS r
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON r.to_cd = et.to_cd
                WHERE et.is_active
            ) AS ksoc_roster_athletes,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_rosters_pending)
                AS ksoc_rosters_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.kttp_competition_targets
                WHERE is_active
            ) AS kttp_comps_active,
            (
                SELECT COUNT(*)
                FROM ingest_korea.kttp_competition_targets
                WHERE NOT is_active
            ) AS kttp_comps_inactive,
            (
                SELECT MIN(competition_year)
                FROM ingest_korea.kttp_competition_targets
                WHERE is_active
            ) AS kttp_min_year,
            (
                SELECT MAX(competition_year)
                FROM ingest_korea.kttp_competition_targets
                WHERE is_active
            ) AS kttp_max_year,
            (
                SELECT COUNT(*)
                FROM ingest_korea.kttp_results_raw AS rr
                INNER JOIN ingest_korea.kttp_competition_targets AS ct
                    ON rr.competition_key = ct.competition_key
                WHERE ct.is_active
            ) AS kttp_results_fetched,
            (
                SELECT COALESCE(SUM(rr.received_count), 0)
                FROM ingest_korea.kttp_results_raw AS rr
                INNER JOIN ingest_korea.kttp_competition_targets AS ct
                    ON rr.competition_key = ct.competition_key
                WHERE ct.is_active
            ) AS kttp_result_cards,
            (SELECT COUNT(*) FROM ingest_korea.kttp_results_pending)
                AS kttp_results_pending,
            (SELECT COUNT(*) FROM ingest_korea.kttp_team_rosters_raw)
                AS kttp_team_rosters_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_korea.kttp_team_rosters_raw
            ) AS kttp_team_roster_players,
            (SELECT COUNT(*) FROM ingest_korea.kttp_players_raw)
                AS kttp_players_fetched,
            (SELECT COUNT(*) FROM ingest_korea.kttp_players_pending)
                AS kttp_players_pending
        ;
        """,
    )

    korea_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_korea.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    spain_stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_spain.division_targets
                WHERE is_active
            ) AS divisions_active,
            (
                SELECT COUNT(*)
                FROM ingest_spain.division_targets
                WHERE NOT is_active
            ) AS divisions_inactive,
            (
                SELECT COUNT(*)
                FROM ingest_spain.division_targets
                WHERE is_active
                  AND collection_mode = 'jornada'
            ) AS divisions_jornada_mode,
            (
                SELECT COUNT(*)
                FROM ingest_spain.division_targets
                WHERE is_active
                  AND collection_mode = 'player_reconstruct'
            ) AS divisions_reconstruct_mode,
            (
                SELECT MIN(season)
                FROM ingest_spain.division_targets
                WHERE is_active
            ) AS min_season,
            (
                SELECT MAX(season)
                FROM ingest_spain.division_targets
                WHERE is_active
            ) AS max_season,
            (
                SELECT COUNT(*)
                FROM ingest_spain.standings_raw AS s
                INNER JOIN ingest_spain.division_targets AS dt
                    ON s.season = dt.season
                   AND s.liga_id = dt.liga_id
                   AND s.grupo = dt.grupo
                   AND s.subgrupo = dt.subgrupo
                   AND s.sexo = dt.sexo
                WHERE dt.is_active
            ) AS standings_fetched,
            (
                SELECT COALESCE(SUM(s.received_count), 0)
                FROM ingest_spain.standings_raw AS s
                INNER JOIN ingest_spain.division_targets AS dt
                    ON s.season = dt.season
                   AND s.liga_id = dt.liga_id
                   AND s.grupo = dt.grupo
                   AND s.subgrupo = dt.subgrupo
                   AND s.sexo = dt.sexo
                WHERE dt.is_active
            ) AS standings_teams,
            (
                SELECT COUNT(*)
                FROM ingest_spain.jornadas_raw AS j
                INNER JOIN ingest_spain.division_targets AS dt
                    ON j.season = dt.season
                   AND j.liga_id = dt.liga_id
                   AND j.grupo = dt.grupo
                   AND j.subgrupo = dt.subgrupo
                   AND j.sexo = dt.sexo
                WHERE dt.is_active
            ) AS jornadas_fetched,
            (
                SELECT COALESCE(SUM(j.received_count), 0)
                FROM ingest_spain.jornadas_raw AS j
                INNER JOIN ingest_spain.division_targets AS dt
                    ON j.season = dt.season
                   AND j.liga_id = dt.liga_id
                   AND j.grupo = dt.grupo
                   AND j.subgrupo = dt.subgrupo
                   AND j.sexo = dt.sexo
                WHERE dt.is_active
            ) AS jornada_ties,
            (
                SELECT COALESCE(SUM(j.played_rubbers_count), 0)
                FROM ingest_spain.jornadas_raw AS j
                INNER JOIN ingest_spain.division_targets AS dt
                    ON j.season = dt.season
                   AND j.liga_id = dt.liga_id
                   AND j.grupo = dt.grupo
                   AND j.subgrupo = dt.subgrupo
                   AND j.sexo = dt.sexo
                WHERE dt.is_active
            ) AS jornada_rubbers,
            (SELECT COUNT(*) FROM ingest_spain.jornadas_pending)
                AS jornadas_pending,
            (
                SELECT COUNT(*)
                FROM ingest_spain.team_targets
                WHERE is_active
            ) AS teams_active,
            (
                SELECT COUNT(*)
                FROM ingest_spain.teams_raw AS t
                INNER JOIN ingest_spain.team_targets AS tt
                    ON t.season = tt.season
                   AND t.team_id = tt.team_id
                WHERE tt.is_active
            ) AS teams_fetched,
            (
                SELECT COALESCE(SUM(t.received_count), 0)
                FROM ingest_spain.teams_raw AS t
                INNER JOIN ingest_spain.team_targets AS tt
                    ON t.season = tt.season
                   AND t.team_id = tt.team_id
                WHERE tt.is_active
            ) AS team_licenses,
            (SELECT COUNT(*) FROM ingest_spain.teams_pending)
                AS teams_pending,
            (
                SELECT COUNT(*)
                FROM ingest_spain.rankings_raw AS r
                INNER JOIN ingest_spain.division_targets AS dt
                    ON r.season = dt.season
                   AND r.liga_id = dt.liga_id
                   AND r.grupo = dt.grupo
                   AND r.subgrupo = dt.subgrupo
                   AND r.sexo = dt.sexo
                WHERE dt.is_active
            ) AS rankings_fetched,
            (
                SELECT COALESCE(SUM(r.received_count), 0)
                FROM ingest_spain.rankings_raw AS r
                INNER JOIN ingest_spain.division_targets AS dt
                    ON r.season = dt.season
                   AND r.liga_id = dt.liga_id
                   AND r.grupo = dt.grupo
                   AND r.subgrupo = dt.subgrupo
                   AND r.sexo = dt.sexo
                WHERE dt.is_active
            ) AS ranking_players,
            (SELECT COUNT(*) FROM ingest_spain.rankings_pending)
                AS rankings_pending,
            (
                SELECT COUNT(*)
                FROM ingest_spain.listapar_week_targets
                WHERE is_active
            ) AS listapar_weeks_active,
            (
                SELECT COUNT(*)
                FROM ingest_spain.listapar_weeks_raw AS lw
                INNER JOIN ingest_spain.listapar_week_targets AS lwt
                    ON lw.season = lwt.season
                   AND lw.lunes_semana = lwt.lunes_semana
                WHERE lwt.is_active
            ) AS listapar_weeks_fetched,
            (
                SELECT COALESCE(SUM(lw.received_count), 0)
                FROM ingest_spain.listapar_weeks_raw AS lw
                INNER JOIN ingest_spain.listapar_week_targets AS lwt
                    ON lw.season = lwt.season
                   AND lw.lunes_semana = lwt.lunes_semana
                WHERE lwt.is_active
            ) AS listapar_ties,
            (SELECT COUNT(*) FROM ingest_spain.listapar_weeks_pending)
                AS listapar_weeks_pending,
            (SELECT COUNT(*) FROM ingest_spain.player_histories_raw)
                AS player_histories_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_spain.player_histories_raw
            ) AS player_history_rubbers,
            (SELECT COUNT(*) FROM ingest_spain.player_histories_pending)
                AS player_histories_pending
        ;
        """,
    )

    spain_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_spain.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    multisport_stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(DISTINCT event_key)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS events_active,
            (
                SELECT COUNT(*)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS pages_active,
            (
                SELECT COUNT(*)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL AND lang = 'en'
            ) AS pages_en,
            (
                SELECT COUNT(*)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL AND lang = 'de'
            ) AS pages_de,
            (
                SELECT MIN(event_start_date)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS min_start_date,
            (
                SELECT MAX(event_end_date)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS max_end_date,
            (SELECT COUNT(*) FROM ingest_multisport.pages_raw) AS pages_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_multisport.pages_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_multisport.pages_pending) AS pages_pending
        ;
        """,
    )

    multisport_ingest_runs = _fetch_all(
        conn,
        """
        SELECT
            endpoint,
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
            COUNT(*) FILTER (WHERE status = 'failed') AS failed,
            MAX(finished_at) AS last_finished_at
        FROM ingest_multisport.ingest_runs
        GROUP BY endpoint
        ORDER BY total_runs DESC, endpoint;
        """,
    )

    germany_dm_stats: dict[str, Any] = {}
    germany_dm_ingest_runs: list[dict[str, Any]] = []
    if _regclass_exists(conn, "ingest_germany_dm.edition_targets"):
        germany_dm_stats = _fetch_one(
            conn,
            """
            SELECT
                (SELECT COUNT(*) FROM ingest_germany_dm.edition_targets)
                    AS editions_discovered,
                (SELECT MIN(event_year) FROM ingest_germany_dm.edition_targets)
                    AS min_event_year,
                (SELECT MAX(event_year) FROM ingest_germany_dm.edition_targets)
                    AS max_event_year,
                (SELECT COUNT(*) FROM ingest_germany_dm.draw_targets)
                    AS draw_targets,
                (SELECT COUNT(*) FROM ingest_germany_dm.starters_raw)
                    AS starters_fetched,
                (SELECT COUNT(*) FROM ingest_germany_dm.starters_pending)
                    AS starters_pending,
                (SELECT COUNT(*) FROM ingest_germany_dm.schedules_raw)
                    AS schedules_fetched,
                (SELECT COUNT(*) FROM ingest_germany_dm.schedules_pending)
                    AS schedules_pending,
                (SELECT COUNT(*) FROM ingest_germany_dm.draws_raw)
                    AS draws_fetched,
                (
                    SELECT COALESCE(SUM(received_count), 0)
                    FROM ingest_germany_dm.draws_raw
                ) AS raw_match_records,
                (SELECT COUNT(*) FROM ingest_germany_dm.draws_pending)
                    AS draws_pending
            ;
            """,
        )
        germany_dm_ingest_runs = _fetch_all(
            conn,
            """
            SELECT
                endpoint,
                COUNT(*) AS total_runs,
                COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
                COUNT(*) FILTER (WHERE status = 'failed') AS failed,
                MAX(finished_at) AS last_finished_at
            FROM ingest_germany_dm.ingest_runs
            GROUP BY endpoint
            ORDER BY total_runs DESC, endpoint;
            """,
        )

    usa_stats: dict[str, Any] = {}
    usa_ingest_runs: list[dict[str, Any]] = []
    if _regclass_exists(conn, "ingest_usa.tournament_targets"):
        usa_stats = _fetch_one(
            conn,
            """
            SELECT
                (SELECT COUNT(*) FROM ingest_usa.tournament_targets)
                    AS tournaments_discovered,
                (SELECT MIN(event_year) FROM ingest_usa.tournament_targets)
                    AS min_event_year,
                (SELECT MAX(event_year) FROM ingest_usa.tournament_targets)
                    AS max_event_year,
                (SELECT COUNT(*) FROM ingest_usa.draw_targets)
                    AS draw_targets,
                (SELECT COUNT(*) FROM ingest_usa.summaries_raw)
                    AS summaries_fetched,
                (SELECT COUNT(*) FROM ingest_usa.summaries_pending)
                    AS summaries_pending,
                (SELECT COUNT(*) FROM ingest_usa.rosters_raw)
                    AS rosters_fetched,
                (SELECT COUNT(*) FROM ingest_usa.rosters_pending)
                    AS rosters_pending,
                (SELECT COUNT(*) FROM ingest_usa.draws_raw)
                    AS draws_fetched,
                (
                    SELECT COALESCE(SUM(received_count), 0)
                    FROM ingest_usa.draws_raw
                ) AS raw_match_records,
                (SELECT COUNT(*) FROM ingest_usa.draws_pending)
                    AS draws_pending
            ;
            """,
        )
        usa_ingest_runs = _fetch_all(
            conn,
            """
            SELECT
                endpoint,
                COUNT(*) AS total_runs,
                COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
                COUNT(*) FILTER (WHERE status = 'failed') AS failed,
                MAX(finished_at) AS last_finished_at
            FROM ingest_usa.ingest_runs
            GROUP BY endpoint
            ORDER BY total_runs DESC, endpoint;
            """,
        )

    marts_summary: dict[str, Any] = {}
    if _regclass_exists(conn, "marts.fct_senior_singles_matches"):
        marts_summary = _fetch_one(
            conn,
            """
            SELECT
                (SELECT COUNT(*) FROM marts.dim_events) AS dim_events,
                (SELECT COUNT(*) FROM marts.dim_players) AS dim_players,
                (SELECT COUNT(*) FROM marts.dim_matches) AS dim_matches,
                (SELECT COUNT(*) FROM marts.fct_senior_singles_matches)
                    AS senior_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'wtt'
                ) AS wtt_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'ttbl'
                ) AS ttbl_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'ttbl_damen'
                ) AS ttbl_damen_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'tleague'
                ) AS tleague_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'ettu'
                ) AS ettu_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'pl_superliga'
                ) AS pl_superliga_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'mltt'
                ) AS mltt_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'jtta'
                ) AS jtta_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'uk'
                ) AS uk_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'china'
                ) AS china_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'sweden'
                ) AS sweden_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'results_ittf'
                ) AS results_ittf_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'utt'
                ) AS utt_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'ukraine'
                ) AS ukraine_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'russia'
                ) AS russia_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'korea'
                ) AS korea_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'spain'
                ) AS spain_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'multisport'
                ) AS multisport_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'germany_dm'
                ) AS germany_dm_singles_matches,
                (
                    SELECT COUNT(*)
                    FROM marts.fct_senior_singles_matches
                    WHERE source_system = 'usa'
                ) AS usa_singles_matches,
                (SELECT COUNT(*) FROM marts.fct_senior_singles_games)
                    AS senior_singles_games
            ;
            """,
        )

    glicko_meta: dict[str, Any] = {}
    if _regclass_exists(conn, "analytics.glicko_run_metadata"):
        glicko_meta = _fetch_one(
            conn,
            """
            SELECT
                run_id,
                computed_at,
                matches_rated,
                players_rated,
                config
            FROM analytics.glicko_run_metadata
            ORDER BY run_id DESC
            LIMIT 1;
            """,
        )

    # Field completeness for flat ingest tables
    ittf_fields = _field_completeness_rows(
        conn,
        "ingest_ittf.ittf_player_profiles",
        [
            ("style", "style"),
            ("grip", "grip"),
            ("hand", "hand"),
        ],
    )

    # Build sections
    sections: list[str] = []

    sections.append(
        "\n".join(
            [
                "# Database Data Summary",
                "",
                f"- **Generated at**: {generated_at}",
                f"- **Database**: `{db_meta.get('db_name', 'unknown')}` "
                f"({db_meta.get('db_size', 'unknown')})",
                f"- **Applied migrations**: "
                f"{_fmt_int(db_meta.get('migrations_applied'))}",
            ]
        )
    )

    # High-level coverage comparison across core entities
    fetched_years = int(years_stats.get("fetched_years", 0))
    years_with_events = int(years_stats.get("years_with_events", 0))
    distinct_events = int(events_stats.get("distinct_events", 0))
    events_match_fetched = int(events_stats.get("events_match_fetched", 0))
    events_with_matches = int(events_stats.get("events_with_matches", 0))
    events_sponsor_fetched = int(events_stats.get("events_sponsor_fetched", 0))
    events_with_sponsors = int(events_stats.get("events_with_sponsors", 0))

    total_matches = int(matches_stats.get("total_matches", 0))
    details_fetched = int(matches_stats.get("details_fetched", 0))
    details_non_empty = int(matches_stats.get("details_non_empty", 0))
    details_empty = max(details_fetched - details_non_empty, 0)
    details_with_players = int(matches_stats.get("details_with_players", 0))
    commentary_fetched = int(matches_stats.get("commentary_fetched", 0))
    commentary_with_rows = int(matches_stats.get("commentary_with_rows", 0))

    seen_players = int(players_stats.get("seen_players", 0))
    seen_with_raw_details = int(players_stats.get("seen_with_raw_details", 0))
    seen_with_unpacked_details = int(players_stats.get("seen_with_unpacked_details", 0))
    seen_with_ittf = int(players_stats.get("seen_with_ittf_profile", 0))
    total_ittf_profiles = int(players_stats.get("total_ittf_profiles", 0))
    commentary_total_rows = int(matches_stats.get("commentary_total_rows", 0))

    snapshot_rows = [
        [
            "Tournaments",
            _fmt_int(distinct_events),
            f"{_fmt_int(events_with_matches)} with matches; "
            f"{_fmt_int(events_with_sponsors)} with sponsors",
        ],
        [
            "Matches",
            _fmt_int(total_matches),
            f"{_fmt_int(details_non_empty)} with non-empty details "
            f"({_fmt_int(details_with_players)} with players); "
            f"{_fmt_int(commentary_with_rows)} with commentary "
            f"({_fmt_int(commentary_total_rows)} rows)",
        ],
        [
            "Players",
            _fmt_int(seen_players),
            f"{_fmt_int(seen_with_unpacked_details)} with WTT profile; "
            f"{_fmt_int(seen_with_ittf)} with ITTF profile "
            f"({_fmt_int(total_ittf_profiles)} total ITTF rows)",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Executive Data Overview",
                "",
                _md_table(
                    ["Entity", "Actual Count", "Usable Data Snapshot"],
                    snapshot_rows,
                ),
            ]
        )
    )

    overview_rows = [
        _coverage_row(
            "Calendar years fetched -> have events",
            fetched_years,
            years_with_events,
            notes=f"range {years_stats.get('min_year')}-{years_stats.get('max_year')}, "
            f"{_fmt_int(years_stats.get('pending_years'))} pending",
        ),
        _coverage_row(
            "Tournaments -> match list fetched",
            distinct_events,
            events_match_fetched,
            notes=f"{_fmt_int(events_stats.get('events_match_pending'))} pending",
        ),
        _coverage_row(
            "Tournaments -> have matches (>0)",
            distinct_events,
            events_with_matches,
            notes="remaining fetched events returned [] or are pending",
        ),
        _coverage_row(
            "Tournaments -> sponsors fetched",
            distinct_events,
            events_sponsor_fetched,
            notes=f"{_fmt_int(events_stats.get('events_sponsor_pending'))} pending",
        ),
        _coverage_row(
            "Tournaments -> have sponsors (>0)",
            distinct_events,
            events_with_sponsors,
            notes="remaining fetched events had 0 sponsors or are pending",
        ),
        _coverage_row(
            "Matches -> match details fetched",
            total_matches,
            details_fetched,
            notes=f"{_fmt_int(matches_stats.get('details_pending'))} pending",
        ),
        _coverage_row(
            "Matches -> have non-empty details",
            total_matches,
            details_non_empty,
            notes=f"{_fmt_int(details_empty)} fetched rows returned empty {{}}",
        ),
        _coverage_row(
            "Matches -> have unpacked players",
            total_matches,
            details_with_players,
            notes="from match_details_players_unpacked",
        ),
        _coverage_row(
            "Matches -> commentary fetched",
            total_matches,
            commentary_fetched,
            notes=f"{_fmt_int(matches_stats.get('commentary_pending'))} pending",
        ),
        _coverage_row(
            "Matches -> have commentary (>0 rows)",
            total_matches,
            commentary_with_rows,
            notes=f"{_fmt_int(matches_stats.get('commentary_total_rows'))} total rows",
        ),
        _coverage_row(
            "Seen players -> WTT details fetched",
            seen_players,
            seen_with_raw_details,
            notes=f"{_fmt_int(players_stats.get('details_pending'))} pending",
        ),
        _coverage_row(
            "Seen players -> WTT profile unpacked",
            seen_players,
            seen_with_unpacked_details,
            notes="non-empty GetPlayers response",
        ),
        _coverage_row(
            "Seen players -> ITTF profile",
            seen_players,
            seen_with_ittf,
            notes=f"{_fmt_int(players_stats.get('ittf_pending'))} pending; "
            f"{_fmt_int(players_stats.get('total_ittf_profiles'))} total ITTF rows",
        ),
    ]
    sections.append(
        "\n".join(
            [
                "## High-Level Data Coverage (Has Data vs. Does Not Have Data)",
                "",
                _md_table(
                    ["Entity / Check", "Total", "Has Data", "No Data", "Notes"],
                    overview_rows,
                ),
            ]
        )
    )

    # Tournaments & Calendar details
    sections.append(
        "\n".join(
            [
                "## Tournaments & Calendar",
                "",
                f"- **Calendar years fetched**: {_fmt_int(fetched_years)} "
                f"({years_stats.get('min_year')}-{years_stats.get('max_year')}), "
                f"with **{_fmt_int(years_with_events)}** having events and "
                f"**{_fmt_int(years_stats.get('empty_years'))}** empty.",
                f"- **Calendar event rows**: "
                f"{_fmt_int(events_stats.get('calendar_rows'))} "
                f"unpacked from {_fmt_int(years_stats.get('raw_event_rows'))} "
                f"raw items.",
                f"- **Distinct tournaments (`event_id`)**: "
                f"{_fmt_int(distinct_events)} "
                f"(date span: {events_stats.get('min_start_date')} to "
                f"{events_stats.get('max_end_date')}).",
            ]
        )
    )

    # Players & ITTF enrichment
    ittf_extra = max(
        int(players_stats.get("total_ittf_profiles", 0)) - seen_with_ittf,
        0,
    )
    ittf_source_rows = [
        [
            str(r["source"]),
            _fmt_int(r["row_count"]),
            _fmt_int(r["with_style"]),
            _fmt_int(r["with_grip"]),
            _fmt_int(r["with_hand"]),
        ]
        for r in ittf_sources
    ]

    player_section = [
        "## Players & Profile Enrichment",
        "",
        f"- **Distinct players seen in matches**: {_fmt_int(seen_players)}",
        f"- **WTT `player_details_raw` rows**: "
        f"{_fmt_int(players_stats.get('total_raw_details'))} "
        f"(unpacked: {_fmt_int(players_stats.get('total_unpacked_details'))})",
        f"- **ITTF `ittf_player_profiles` rows**: "
        f"{_fmt_int(players_stats.get('total_ittf_profiles'))} "
        f"({_fmt_int(seen_with_ittf)} matched to seen players, "
        f"{_fmt_int(ittf_extra)} not yet seen in WTT matches)",
        "",
        "### ITTF Player Profiles Completeness (`ingest_ittf.ittf_player_profiles`)",
        "",
        _md_table(
            ["Field", "Total Rows", "Has Data", "Missing / Empty"],
            ittf_fields,
        ),
    ]
    if ittf_source_rows:
        player_section.extend(
            [
                "",
                "### ITTF Profiles by Source",
                "",
                _md_table(
                    ["Source", "Rows", "With Style", "With Grip", "With Hand"],
                    ittf_source_rows,
                ),
            ]
        )
    sections.append("\n".join(player_section))

    # TTBL Ingestion Coverage
    seasons_discovered = int(ttbl_stats.get("seasons_discovered", 0))
    gameday_targets = int(ttbl_stats.get("gameday_targets", 0))
    bundesliga_gameday_targets = int(ttbl_stats.get("bundesliga_gameday_targets", 0))
    pokal_gameday_targets = int(ttbl_stats.get("pokal_gameday_targets", 0))
    gamedays_fetched = int(ttbl_stats.get("gamedays_fetched", 0))
    bundesliga_gamedays_fetched = int(ttbl_stats.get("bundesliga_gamedays_fetched", 0))
    pokal_gamedays_fetched = int(ttbl_stats.get("pokal_gamedays_fetched", 0))
    matches_fetched_ttbl = int(ttbl_stats.get("matches_fetched", 0))
    bundesliga_matches_fetched = int(ttbl_stats.get("bundesliga_matches_fetched", 0))
    pokal_matches_fetched = int(ttbl_stats.get("pokal_matches_fetched", 0))
    players_fetched_ttbl = int(ttbl_stats.get("players_fetched", 0))
    min_season = ttbl_stats.get("min_season")
    max_season = ttbl_stats.get("max_season")
    season_span = (
        f"{min_season} to {max_season}" if min_season and max_season else "none"
    )
    ttbl_rows = [
        [
            "Seasons discovered",
            _fmt_int(seasons_discovered),
            f"span: {season_span}",
        ],
        [
            "Gameday targets -> schedule fetched",
            f"{_fmt_int(gamedays_fetched)} / {_fmt_int(gameday_targets)}",
            (
                f"{_fmt_int(ttbl_stats.get('gamedays_pending'))} pending "
                f"(Bundesliga {_fmt_int(bundesliga_gamedays_fetched)}/"
                f"{_fmt_int(bundesliga_gameday_targets)}, "
                f"Pokal {_fmt_int(pokal_gamedays_fetched)}/"
                f"{_fmt_int(pokal_gameday_targets)})"
            ),
        ],
        [
            "Finished ties -> matches fetched",
            _fmt_int(matches_fetched_ttbl),
            (
                f"{_fmt_int(ttbl_stats.get('matches_pending'))} pending "
                f"(Bundesliga {_fmt_int(bundesliga_matches_fetched)}, "
                f"Pokal {_fmt_int(pokal_matches_fetched)})"
            ),
        ],
        [
            "Seen league players -> profiles fetched",
            _fmt_int(players_fetched_ttbl),
            f"{_fmt_int(ttbl_stats.get('players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## TTBL Ingestion Coverage (`ingest_ttbl`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    ttbl_rows,
                ),
            ]
        )
    )

    # TTBL Damen Ingestion Coverage
    damen_seasons_discovered = int(ttbl_damen_stats.get("seasons_discovered", 0))
    damen_group_targets = int(ttbl_damen_stats.get("group_targets", 0))
    damen_groups_fetched = int(ttbl_damen_stats.get("groups_fetched", 0))
    damen_matches_fetched = int(ttbl_damen_stats.get("matches_fetched", 0))
    damen_min_season = ttbl_damen_stats.get("min_season")
    damen_max_season = ttbl_damen_stats.get("max_season")
    damen_season_span = (
        f"{damen_min_season} to {damen_max_season}"
        if damen_min_season and damen_max_season
        else "none"
    )
    ttbl_damen_rows = [
        [
            "Seasons discovered",
            _fmt_int(damen_seasons_discovered),
            f"span: {damen_season_span}",
        ],
        [
            "Group targets -> schedule fetched",
            f"{_fmt_int(damen_groups_fetched)} / {_fmt_int(damen_group_targets)}",
            f"{_fmt_int(ttbl_damen_stats.get('groups_pending'))} pending",
        ],
        [
            "Finished ties -> matches fetched",
            _fmt_int(damen_matches_fetched),
            f"{_fmt_int(ttbl_damen_stats.get('matches_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## TTBL Damen Ingestion Coverage (`ingest_ttbl_damen`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    ttbl_damen_rows,
                ),
            ]
        )
    )

    # T.League Ingestion Coverage
    tleague_seasons_discovered = int(tleague_stats.get("seasons_discovered", 0))
    tleague_schedules_fetched = int(tleague_stats.get("schedules_fetched", 0))
    tleague_matches_fetched = int(tleague_stats.get("matches_fetched", 0))
    tleague_players_fetched = int(tleague_stats.get("players_fetched", 0))
    tleague_players_not_found = int(tleague_stats.get("players_not_found", 0))
    tleague_min_season = tleague_stats.get("min_season")
    tleague_max_season = tleague_stats.get("max_season")
    tleague_season_span = (
        f"{tleague_min_season} to {tleague_max_season}"
        if tleague_min_season and tleague_max_season
        else "none"
    )
    tleague_rows = [
        [
            "Seasons discovered",
            _fmt_int(tleague_seasons_discovered),
            f"span: {tleague_season_span}",
        ],
        [
            "Season targets -> schedules fetched",
            f"{_fmt_int(tleague_schedules_fetched)} / "
            f"{_fmt_int(tleague_seasons_discovered)}",
            f"{_fmt_int(tleague_stats.get('schedules_pending'))} pending",
        ],
        [
            "Finished ties -> matches fetched",
            _fmt_int(tleague_matches_fetched),
            f"{_fmt_int(tleague_stats.get('matches_pending'))} pending",
        ],
        [
            "Player profiles fetched",
            _fmt_int(tleague_players_fetched),
            f"{_fmt_int(tleague_players_not_found)} not_found sentinels, "
            f"{_fmt_int(tleague_stats.get('players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Japan T.League Ingestion Coverage (`ingest_tleague`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    tleague_rows,
                ),
            ]
        )
    )

    # ETTU Ingestion Coverage
    ettu_events_discovered = int(ettu_stats.get("events_discovered", 0))
    ettu_category_targets = int(ettu_stats.get("category_targets", 0))
    ettu_categories_fetched = int(ettu_stats.get("categories_matches_fetched", 0))
    ettu_raw_matches = int(ettu_stats.get("raw_match_records", 0))
    ettu_participants_fetched = int(ettu_stats.get("events_participants_fetched", 0))
    ettu_raw_participants = int(ettu_stats.get("raw_participant_records", 0))
    ettu_min_date = ettu_stats.get("min_start_date")
    ettu_max_date = ettu_stats.get("max_end_date")
    ettu_date_span = (
        f"{ettu_min_date} to {ettu_max_date}"
        if ettu_min_date and ettu_max_date
        else "none"
    )
    ettu_rows = [
        [
            "In-scope senior events discovered",
            _fmt_int(ettu_events_discovered),
            f"dates: {ettu_date_span}",
        ],
        [
            "Category targets -> match payloads fetched",
            f"{_fmt_int(ettu_categories_fetched)} / {_fmt_int(ettu_category_targets)}",
            f"{_fmt_int(ettu_raw_matches)} raw fixtures, "
            f"{_fmt_int(ettu_stats.get('categories_matches_pending'))} pending",
        ],
        [
            "Event targets -> participant rosters fetched",
            f"{_fmt_int(ettu_participants_fetched)} / "
            f"{_fmt_int(ettu_events_discovered)}",
            f"{_fmt_int(ettu_raw_participants)} participant entries, "
            f"{_fmt_int(ettu_stats.get('events_participants_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## ETTU Ingestion Coverage (`ingest_ettu`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    ettu_rows,
                ),
            ]
        )
    )

    # Polish Superliga/Ekstraklasa Ingestion Coverage
    pl_leagues_discovered = int(pl_superliga_stats.get("leagues_discovered", 0))
    pl_schedules_fetched = int(pl_superliga_stats.get("schedules_fetched", 0))
    pl_matches_fetched = int(pl_superliga_stats.get("matches_fetched", 0))
    pl_raw_rubbers = int(pl_superliga_stats.get("raw_rubber_records", 0))
    pl_teams_fetched = int(pl_superliga_stats.get("teams_fetched", 0))
    pl_players_fetched = int(pl_superliga_stats.get("players_fetched", 0))
    pl_min_season = pl_superliga_stats.get("min_season")
    pl_max_season = pl_superliga_stats.get("max_season")
    pl_season_span = (
        f"{pl_min_season} to {pl_max_season}"
        if pl_min_season and pl_max_season
        else "none"
    )
    pl_rows = [
        [
            "In-scope leagues discovered (Superliga + Ekstraklasa)",
            _fmt_int(pl_leagues_discovered),
            f"seasons: {pl_season_span}",
        ],
        [
            "League schedules fetched",
            f"{_fmt_int(pl_schedules_fetched)} / {_fmt_int(pl_leagues_discovered)}",
            f"{_fmt_int(pl_superliga_stats.get('schedules_pending'))} pending",
        ],
        [
            "Team tie protocols fetched",
            _fmt_int(pl_matches_fetched),
            f"{_fmt_int(pl_raw_rubbers)} raw rubbers, "
            f"{_fmt_int(pl_superliga_stats.get('matches_pending'))} pending",
        ],
        [
            "Club pages fetched (equipment & rosters)",
            _fmt_int(pl_teams_fetched),
            f"{_fmt_int(pl_superliga_stats.get('teams_pending'))} pending",
        ],
        [
            "Per-season player profiles fetched",
            _fmt_int(pl_players_fetched),
            f"{_fmt_int(pl_superliga_stats.get('players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Polish Superliga/Ekstraklasa Ingestion Coverage "
                "(`ingest_pl_superliga`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    pl_rows,
                ),
            ]
        )
    )

    # Major League Table Tennis (MLTT) Ingestion Coverage
    mltt_seasons_discovered = int(mltt_stats.get("seasons_discovered", 0))
    mltt_schedules_discovered = int(mltt_stats.get("schedules_discovered", 0))
    mltt_schedules_fetched = int(mltt_stats.get("schedules_fetched", 0))
    mltt_scheduled_ties = int(mltt_stats.get("scheduled_ties", 0))
    mltt_matches_fetched = int(mltt_stats.get("matches_fetched", 0))
    mltt_raw_rubbers = int(mltt_stats.get("raw_rubber_records", 0))
    mltt_min_season = mltt_stats.get("min_season")
    mltt_max_season = mltt_stats.get("max_season")
    mltt_season_span = (
        f"{mltt_min_season} to {mltt_max_season}"
        if mltt_min_season and mltt_max_season
        else "none"
    )
    mltt_rows = [
        [
            "In-scope seasons discovered",
            _fmt_int(mltt_seasons_discovered),
            f"seasons: {mltt_season_span}",
        ],
        [
            "Weekend schedules fetched",
            f"{_fmt_int(mltt_schedules_fetched)} / "
            f"{_fmt_int(mltt_schedules_discovered)}",
            f"{_fmt_int(mltt_scheduled_ties)} scheduled ties, "
            f"{_fmt_int(mltt_stats.get('schedules_pending'))} pending",
        ],
        [
            "Team tie box scores fetched",
            _fmt_int(mltt_matches_fetched),
            f"{_fmt_int(mltt_raw_rubbers)} raw rubbers, "
            f"{_fmt_int(mltt_stats.get('matches_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Major League Table Tennis Ingestion Coverage (`ingest_mltt`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    mltt_rows,
                ),
            ]
        )
    )

    # All-Japan Table Tennis Championships (JTTA) Ingestion Coverage
    jtta_editions_discovered = int(jtta_stats.get("editions_discovered", 0))
    jtta_timetables_discovered = int(jtta_stats.get("timetables_discovered", 0))
    jtta_timetables_fetched = int(jtta_stats.get("timetables_fetched", 0))
    jtta_timetable_slots = int(jtta_stats.get("timetable_slots", 0))
    jtta_match_sheets_fetched = int(jtta_stats.get("match_sheets_fetched", 0))
    jtta_raw_matches = int(jtta_stats.get("raw_match_records", 0))
    jtta_min_year = jtta_stats.get("min_event_year")
    jtta_max_year = jtta_stats.get("max_event_year")
    jtta_year_span = (
        f"{jtta_min_year} to {jtta_max_year}"
        if jtta_min_year and jtta_max_year
        else "none"
    )
    jtta_rows = [
        [
            "In-scope editions discovered",
            _fmt_int(jtta_editions_discovered),
            f"years: {jtta_year_span}",
        ],
        [
            "Daily timetables fetched",
            f"{_fmt_int(jtta_timetables_fetched)} / "
            f"{_fmt_int(jtta_timetables_discovered)}",
            f"{_fmt_int(jtta_timetable_slots)} schedule slots, "
            f"{_fmt_int(jtta_stats.get('timetables_pending'))} pending",
        ],
        [
            "Senior singles match sheets fetched",
            _fmt_int(jtta_match_sheets_fetched),
            f"{_fmt_int(jtta_raw_matches)} raw matches, "
            f"{_fmt_int(jtta_stats.get('matches_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## All-Japan Championships Ingestion Coverage (`ingest_jtta`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    jtta_rows,
                ),
            ]
        )
    )

    # UK Competitions Ingestion Coverage (British League Premier + English Nationals)
    uk_seasons_discovered = int(uk_stats.get("seasons_discovered", 0))
    uk_divisions_discovered = int(uk_stats.get("divisions_discovered", 0))
    uk_divisions_fetched = int(uk_stats.get("divisions_fetched", 0))
    uk_scheduled_ties = int(uk_stats.get("scheduled_ties", 0))
    uk_matches_fetched = int(uk_stats.get("matches_fetched", 0))
    uk_raw_rubbers = int(uk_stats.get("raw_rubber_records", 0))
    uk_min_season = uk_stats.get("min_season")
    uk_max_season = uk_stats.get("max_season")
    uk_season_span = (
        f"{uk_min_season} to {uk_max_season}"
        if uk_min_season and uk_max_season
        else "none"
    )
    uk_nat_editions = int(uk_stats.get("nationals_editions_discovered", 0))
    uk_nat_events_fetched = int(uk_stats.get("nationals_events_fetched", 0))
    uk_nat_results_fetched = int(uk_stats.get("nationals_results_fetched", 0))
    uk_nat_raw_docs = int(uk_stats.get("nationals_raw_doc_rows", 0))
    uk_nat_unique_docs = int(uk_stats.get("nationals_unique_docs", 0))
    uk_nat_cards_fetched = int(uk_stats.get("nationals_match_cards_fetched", 0))
    uk_nat_min_year = uk_stats.get("nationals_min_year")
    uk_nat_max_year = uk_stats.get("nationals_max_year")
    uk_nat_year_span = (
        f"{uk_nat_min_year} to {uk_nat_max_year}"
        if uk_nat_min_year is not None and uk_nat_max_year is not None
        else "none"
    )
    uk_rows = [
        [
            "British League Premier seasons (`ingest_uk.division_targets`)",
            _fmt_int(uk_seasons_discovered),
            f"seasons: {uk_season_span}",
        ],
        [
            "British League Premier divisions (`ingest_uk.division_matches_raw`)",
            f"{_fmt_int(uk_divisions_fetched)} / {_fmt_int(uk_divisions_discovered)}",
            f"{_fmt_int(uk_scheduled_ties)} ties, "
            f"{_fmt_int(uk_stats.get('divisions_pending'))} pending",
        ],
        [
            "British League Premier match cards (`ingest_uk.matches_raw`)",
            _fmt_int(uk_matches_fetched),
            f"{_fmt_int(uk_raw_rubbers)} raw rubbers, "
            f"{_fmt_int(uk_stats.get('matches_pending'))} pending",
        ],
        [
            "English Nationals editions (`ingest_uk.nationals_event_targets`)",
            _fmt_int(uk_nat_editions),
            f"years: {uk_nat_year_span}, "
            f"{_fmt_int(uk_nat_events_fetched)} event names fetched "
            f"({_fmt_int(uk_stats.get('nationals_events_pending'))} pending)",
        ],
        [
            "English Nationals official results "
            "(`ingest_uk.nationals_official_results_raw`)",
            _fmt_int(uk_nat_results_fetched),
            f"{_fmt_int(uk_nat_unique_docs)} unique docs "
            f"({_fmt_int(uk_nat_raw_docs)} raw rows), "
            f"{_fmt_int(uk_stats.get('nationals_results_pending'))} pending",
        ],
        [
            "English Nationals match cards (`ingest_uk.nationals_match_cards_raw`)",
            _fmt_int(uk_nat_cards_fetched),
            f"{_fmt_int(uk_stats.get('nationals_match_cards_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## UK Competitions Ingestion Coverage (`ingest_uk`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    uk_rows,
                ),
            ]
        )
    )

    china_events_discovered = china_stats.get("events_discovered") or 0
    china_min_season = china_stats.get("min_season")
    china_max_season = china_stats.get("max_season")
    china_season_span = (
        f"{china_min_season}..{china_max_season}"
        if china_min_season is not None and china_max_season is not None
        else "-"
    )
    china_rows: list[list[str]] = [
        [
            "Active event targets (`ingest_china.event_targets`)",
            _fmt_int(china_events_discovered),
            f"Seasons {china_season_span}",
        ],
        [
            "Events fetched (`ingest_china.events_raw`)",
            _fmt_int(china_stats.get("events_fetched")),
            f"{_fmt_int(china_stats.get('raw_match_records'))} raw matches, "
            f"{_fmt_int(china_stats.get('events_pending'))} pending",
        ],
        [
            "Player profiles fetched (`ingest_china.players_raw`)",
            _fmt_int(china_stats.get("player_profiles_fetched")),
            f"{_fmt_int(china_stats.get('players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Chinese Domestic Ingestion Coverage (`ingest_china`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    china_rows,
                ),
            ]
        )
    )

    sweden_min_season = sweden_stats.get("min_season")
    sweden_max_season = sweden_stats.get("max_season")
    sweden_season_span = (
        f"{sweden_min_season} to {sweden_max_season}"
        if sweden_min_season is not None and sweden_max_season is not None
        else "-"
    )
    sweden_rows: list[list[str]] = [
        [
            "Pingisligan season-phases (`ingest_sweden.ttstat_season_targets`)",
            _fmt_int(sweden_stats.get("season_phases_discovered")),
            f"Seasons {sweden_season_span}",
        ],
        [
            "Pingisligan schedules fetched (`ingest_sweden.ttstat_schedules_raw`)",
            _fmt_int(sweden_stats.get("schedules_fetched")),
            f"{_fmt_int(sweden_stats.get('schedules_pending'))} pending",
        ],
        [
            "Pingisligan ties fetched (`ingest_sweden.ttstat_matches_raw`)",
            _fmt_int(sweden_stats.get("ties_fetched")),
            f"{_fmt_int(sweden_stats.get('ttstat_rubbers_fetched'))} raw rubbers, "
            f"{_fmt_int(sweden_stats.get('ties_pending'))} pending",
        ],
        [
            "Pingisligan player bios (`ingest_sweden.ttstat_players_raw`)",
            _fmt_int(sweden_stats.get("ttstat_players_fetched")),
            f"{_fmt_int(sweden_stats.get('ttstat_players_pending'))} pending",
        ],
        [
            "Bordtennis-SM categories (`ingest_sweden.sbtf_category_matches_raw`)",
            _fmt_int(sweden_stats.get("sm_categories_fetched")),
            f"{_fmt_int(sweden_stats.get('sm_events_discovered'))} events, "
            f"{_fmt_int(sweden_stats.get('sm_categories_discovered'))} categories, "
            f"{_fmt_int(sweden_stats.get('sm_matches_fetched'))} raw matches, "
            f"{_fmt_int(sweden_stats.get('sm_categories_pending'))} pending",
        ],
        [
            "Bordtennis-SM rosters (`ingest_sweden.sbtf_event_participants_raw`)",
            _fmt_int(sweden_stats.get("sm_participants_events_fetched")),
            f"{_fmt_int(sweden_stats.get('sm_participants_rows'))} participant rows, "
            f"{_fmt_int(sweden_stats.get('sm_participants_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Swedish Competitions Ingestion Coverage (`ingest_sweden`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    sweden_rows,
                ),
            ]
        )
    )

    ri_min_year = results_ittf_stats.get("min_year")
    ri_max_year = results_ittf_stats.get("max_year")
    ri_year_span = (
        f"{ri_min_year} to {ri_max_year}"
        if ri_min_year is not None and ri_max_year is not None
        else "-"
    )
    results_ittf_rows: list[list[str]] = [
        [
            "Active senior events (`ingest_results_ittf.event_targets`)",
            _fmt_int(results_ittf_stats.get("events_discovered")),
            f"Years {ri_year_span}",
        ],
        [
            "Event metadata (`ingest_results_ittf.champs_raw`)",
            _fmt_int(results_ittf_stats.get("champs_fetched")),
            f"{_fmt_int(results_ittf_stats.get('champs_pending'))} pending",
        ],
        [
            "Daily match files (`ingest_results_ittf.day_matches_raw`)",
            _fmt_int(results_ittf_stats.get("day_files_fetched")),
            f"{_fmt_int(results_ittf_stats.get('raw_match_records'))} "
            "top-level match/tie payloads, "
            f"{_fmt_int(results_ittf_stats.get('day_files_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## ITTF Results Ingestion Coverage (`ingest_results_ittf`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    results_ittf_rows,
                ),
            ]
        )
    )

    utt_min_season = utt_stats.get("min_season")
    utt_max_season = utt_stats.get("max_season")
    utt_season_span = (
        f"Season {utt_min_season} to Season {utt_max_season}"
        if utt_min_season is not None and utt_max_season is not None
        else "-"
    )
    utt_rows: list[list[str]] = [
        [
            "In-scope seasons (`ingest_utt.season_targets`)",
            _fmt_int(utt_stats.get("seasons_discovered")),
            utt_season_span,
        ],
        [
            "Season fixtures (`ingest_utt.fixtures_raw`)",
            _fmt_int(utt_stats.get("fixtures_fetched")),
            f"{_fmt_int(utt_stats.get('scheduled_ties'))} scheduled ties, "
            f"{_fmt_int(utt_stats.get('fixtures_pending'))} pending",
        ],
        [
            "Team tie match-centers (`ingest_utt.matches_raw`)",
            _fmt_int(utt_stats.get("matches_fetched")),
            f"{_fmt_int(utt_stats.get('raw_rubber_records'))} raw rubbers, "
            f"{_fmt_int(utt_stats.get('matches_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Ultimate Table Tennis Ingestion Coverage (`ingest_utt`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    utt_rows,
                ),
            ]
        )
    )

    ukraine_rows: list[list[str]] = [
        [
            "Active tournament targets (`ingest_ukraine.tournament_targets`)",
            _fmt_int(ukraine_stats.get("active_targets")),
            f"{_fmt_int(ukraine_stats.get('inactive_targets'))} deactivated",
        ],
        [
            "Active tournaments fetched (`ingest_ukraine.tournaments_raw`)",
            _fmt_int(ukraine_stats.get("tournaments_fetched")),
            f"{_fmt_int(ukraine_stats.get('raw_rubber_records'))} raw rubbers, "
            f"{_fmt_int(ukraine_stats.get('tournaments_pending'))} pending",
        ],
        [
            "Player overviews (`ingest_ukraine.players_raw`)",
            _fmt_int(ukraine_stats.get("players_fetched")),
            f"{_fmt_int(ukraine_stats.get('players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Ukrainian Competitions Ingestion Coverage (`ingest_ukraine`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    ukraine_rows,
                ),
            ]
        )
    )

    russia_plnt_min = russia_stats.get("plnt_min_season")
    russia_plnt_max = russia_stats.get("plnt_max_season")
    russia_plnt_span = (
        f"{russia_plnt_min} to {russia_plnt_max}"
        if russia_plnt_min is not None and russia_plnt_max is not None
        else "-"
    )
    russia_fntr_min = russia_stats.get("fntr_min_date")
    russia_fntr_max = russia_stats.get("fntr_max_date")
    russia_fntr_span = (
        f"{russia_fntr_min} to {russia_fntr_max}"
        if russia_fntr_min is not None and russia_fntr_max is not None
        else "-"
    )
    russia_rows: list[list[str]] = [
        [
            "Active PLNT targets (`ingest_russia.plnt_targets`)",
            _fmt_int(russia_stats.get("plnt_targets_active")),
            f"Seasons {russia_plnt_span}",
        ],
        [
            "PLNT results fetched (`ingest_russia.plnt_results_raw`)",
            _fmt_int(russia_stats.get("plnt_results_fetched")),
            f"{_fmt_int(russia_stats.get('plnt_raw_records'))} raw records, "
            f"{_fmt_int(russia_stats.get('plnt_results_pending'))} pending",
        ],
        [
            "Active FNTR flagship events (`ingest_russia.fntr_event_targets`)",
            _fmt_int(russia_stats.get("fntr_events_active")),
            f"Dates {russia_fntr_span}, "
            f"{_fmt_int(russia_stats.get('fntr_events_inactive'))} deactivated",
        ],
        [
            "FNTR event details (`ingest_russia.fntr_championship_details_raw`)",
            _fmt_int(russia_stats.get("fntr_details_fetched")),
            f"{_fmt_int(russia_stats.get('fntr_disciplines_active'))} "
            "active disciplines, "
            f"{_fmt_int(russia_stats.get('fntr_details_pending'))} pending",
        ],
        [
            "FNTR rosters (`ingest_russia.fntr_participants_raw`)",
            _fmt_int(russia_stats.get("fntr_participants_fetched")),
            f"{_fmt_int(russia_stats.get('fntr_participant_rows'))} "
            "participant entries, "
            f"{_fmt_int(russia_stats.get('fntr_participants_pending'))} pending",
        ],
        [
            "FNTR schedules (`ingest_russia.fntr_schedules_raw`)",
            _fmt_int(russia_stats.get("fntr_schedules_fetched")),
            f"{_fmt_int(russia_stats.get('fntr_schedules_pending'))} pending",
        ],
        [
            "FNTR knockout game pages (`ingest_russia.fntr_game_pages_raw`)",
            _fmt_int(russia_stats.get("fntr_game_pages_fetched")),
            f"{_fmt_int(russia_stats.get('fntr_game_pages_pending'))} pending",
        ],
        [
            "FNTR player meetings (`ingest_russia.fntr_player_meetings_raw`)",
            _fmt_int(russia_stats.get("fntr_meetings_fetched")),
            f"{_fmt_int(russia_stats.get('fntr_meetings_pending'))} pending",
        ],
        [
            "FNTR player profiles (`ingest_russia.fntr_players_raw`)",
            _fmt_int(russia_stats.get("fntr_players_fetched")),
            f"{_fmt_int(russia_stats.get('fntr_players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Russian Competitions Ingestion Coverage (`ingest_russia`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    russia_rows,
                ),
            ]
        )
    )

    korea_ksoc_min = korea_stats.get("ksoc_min_date")
    korea_ksoc_max = korea_stats.get("ksoc_max_date")
    korea_ksoc_span = (
        f"{korea_ksoc_min} to {korea_ksoc_max}"
        if korea_ksoc_min is not None and korea_ksoc_max is not None
        else "-"
    )
    korea_kttp_min = korea_stats.get("kttp_min_year")
    korea_kttp_max = korea_stats.get("kttp_max_year")
    korea_kttp_span = (
        f"{korea_kttp_min} to {korea_kttp_max}"
        if korea_kttp_min is not None and korea_kttp_max is not None
        else "-"
    )
    korea_rows: list[list[str]] = [
        [
            "Active KSOC events (`ingest_korea.ksoc_event_targets`)",
            _fmt_int(korea_stats.get("ksoc_events_active")),
            f"Dates {korea_ksoc_span}, "
            f"{_fmt_int(korea_stats.get('ksoc_events_inactive'))} excluded",
        ],
        [
            "Active KSOC divisions (`ingest_korea.ksoc_division_targets`)",
            _fmt_int(korea_stats.get("ksoc_divisions_active")),
            f"{_fmt_int(korea_stats.get('ksoc_divisions_pending'))} events pending",
        ],
        [
            "KSOC schedules fetched (`ingest_korea.ksoc_schedules_raw`)",
            _fmt_int(korea_stats.get("ksoc_schedules_fetched")),
            f"{_fmt_int(korea_stats.get('ksoc_schedule_matches'))} schedule rows, "
            f"{_fmt_int(korea_stats.get('ksoc_schedules_pending'))} pending",
        ],
        [
            "KSOC matches fetched (`ingest_korea.ksoc_matches_raw`)",
            _fmt_int(korea_stats.get("ksoc_matches_fetched")),
            f"{_fmt_int(korea_stats.get('ksoc_matches_pending'))} pending",
        ],
        [
            "KSOC rosters fetched (`ingest_korea.ksoc_rosters_raw`)",
            _fmt_int(korea_stats.get("ksoc_rosters_fetched")),
            f"{_fmt_int(korea_stats.get('ksoc_roster_athletes'))} athletes, "
            f"{_fmt_int(korea_stats.get('ksoc_rosters_pending'))} pending",
        ],
        [
            "Active KTTP competitions (`ingest_korea.kttp_competition_targets`)",
            _fmt_int(korea_stats.get("kttp_comps_active")),
            f"Years {korea_kttp_span}, "
            f"{_fmt_int(korea_stats.get('kttp_comps_inactive'))} excluded",
        ],
        [
            "KTTP results fetched (`ingest_korea.kttp_results_raw`)",
            _fmt_int(korea_stats.get("kttp_results_fetched")),
            f"{_fmt_int(korea_stats.get('kttp_result_cards'))} result cards, "
            f"{_fmt_int(korea_stats.get('kttp_results_pending'))} pending",
        ],
        [
            "KTTP team rosters (`ingest_korea.kttp_team_rosters_raw`)",
            _fmt_int(korea_stats.get("kttp_team_rosters_fetched")),
            f"{_fmt_int(korea_stats.get('kttp_team_roster_players'))} roster entries",
        ],
        [
            "KTTP player profiles (`ingest_korea.kttp_players_raw`)",
            _fmt_int(korea_stats.get("kttp_players_fetched")),
            f"{_fmt_int(korea_stats.get('kttp_players_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Korean Competitions Ingestion Coverage (`ingest_korea`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    korea_rows,
                ),
            ]
        )
    )

    spain_min_season = spain_stats.get("min_season")
    spain_max_season = spain_stats.get("max_season")
    spain_season_span = (
        f"{spain_min_season} to {spain_max_season}"
        if spain_min_season is not None and spain_max_season is not None
        else "-"
    )
    spain_rows: list[list[str]] = [
        [
            "Active Superdivisión divisions (`ingest_spain.division_targets`)",
            _fmt_int(spain_stats.get("divisions_active")),
            f"Seasons {spain_season_span}, "
            f"{_fmt_int(spain_stats.get('divisions_jornada_mode'))} jornada / "
            f"{_fmt_int(spain_stats.get('divisions_reconstruct_mode'))} "
            f"player_reconstruct, "
            f"{_fmt_int(spain_stats.get('divisions_inactive'))} excluded",
        ],
        [
            "Standings fetched (`ingest_spain.standings_raw`)",
            _fmt_int(spain_stats.get("standings_fetched")),
            f"{_fmt_int(spain_stats.get('standings_teams'))} team rows",
        ],
        [
            "Jornadas fetched (`ingest_spain.jornadas_raw`)",
            _fmt_int(spain_stats.get("jornadas_fetched")),
            f"{_fmt_int(spain_stats.get('jornada_ties'))} ties, "
            f"{_fmt_int(spain_stats.get('jornada_rubbers'))} played rubbers, "
            f"{_fmt_int(spain_stats.get('jornadas_pending'))} pending",
        ],
        [
            "Active team targets (`ingest_spain.team_targets`)",
            _fmt_int(spain_stats.get("teams_active")),
            f"{_fmt_int(spain_stats.get('teams_fetched'))} fetched, "
            f"{_fmt_int(spain_stats.get('team_licenses'))} active licenses, "
            f"{_fmt_int(spain_stats.get('teams_pending'))} pending",
        ],
        [
            "Rankings fetched (`ingest_spain.rankings_raw`)",
            _fmt_int(spain_stats.get("rankings_fetched")),
            f"{_fmt_int(spain_stats.get('ranking_players'))} player rows, "
            f"{_fmt_int(spain_stats.get('rankings_pending'))} pending",
        ],
        [
            "Weekly fixture lists (`ingest_spain.listapar_weeks_raw`)",
            _fmt_int(spain_stats.get("listapar_weeks_fetched")),
            f"{_fmt_int(spain_stats.get('listapar_weeks_active'))} target weeks, "
            f"{_fmt_int(spain_stats.get('listapar_ties'))} ties, "
            f"{_fmt_int(spain_stats.get('listapar_weeks_pending'))} pending",
        ],
        [
            "Player histories fetched (`ingest_spain.player_histories_raw`)",
            _fmt_int(spain_stats.get("player_histories_fetched")),
            f"{_fmt_int(spain_stats.get('player_history_rubbers'))} rubber rows, "
            f"{_fmt_int(spain_stats.get('player_histories_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Spanish Leagues Ingestion Coverage (`ingest_spain`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    spain_rows,
                ),
            ]
        )
    )

    ms_min_date = multisport_stats.get("min_start_date")
    ms_max_date = multisport_stats.get("max_end_date")
    ms_date_span = (
        f"{ms_min_date} to {ms_max_date}"
        if ms_min_date is not None and ms_max_date is not None
        else "-"
    )
    multisport_rows: list[list[str]] = [
        [
            "Active target pages (`ingest_multisport.event_targets`)",
            _fmt_int(multisport_stats.get("pages_active")),
            f"{_fmt_int(multisport_stats.get('events_active'))} events "
            f"({ms_date_span}), "
            f"{_fmt_int(multisport_stats.get('pages_en'))} en / "
            f"{_fmt_int(multisport_stats.get('pages_de'))} de",
        ],
        [
            "Wikipedia pages fetched (`ingest_multisport.pages_raw`)",
            _fmt_int(multisport_stats.get("pages_fetched")),
            f"{_fmt_int(multisport_stats.get('raw_match_records'))} "
            f"raw match rows, "
            f"{_fmt_int(multisport_stats.get('pages_pending'))} pending",
        ],
    ]
    sections.append(
        "\n".join(
            [
                "## Multi-Sport & Euro Majors Ingestion Coverage (`ingest_multisport`)",
                "",
                _md_table(
                    ["Entity / Check", "Count", "Notes"],
                    multisport_rows,
                ),
            ]
        )
    )

    if germany_dm_stats:
        gdm_min_year = germany_dm_stats.get("min_event_year")
        gdm_max_year = germany_dm_stats.get("max_event_year")
        gdm_year_span = (
            f"{gdm_min_year} to {gdm_max_year}"
            if gdm_min_year and gdm_max_year
            else "-"
        )
        gdm_rows: list[list[str]] = [
            [
                "Editions discovered (`ingest_germany_dm.edition_targets`)",
                _fmt_int(germany_dm_stats.get("editions_discovered")),
                f"years: {gdm_year_span}",
            ],
            [
                "Starters fetched (`ingest_germany_dm.starters_raw`)",
                _fmt_int(germany_dm_stats.get("starters_fetched")),
                f"{_fmt_int(germany_dm_stats.get('starters_pending'))} pending",
            ],
            [
                "Schedules fetched (`ingest_germany_dm.schedules_raw`)",
                _fmt_int(germany_dm_stats.get("schedules_fetched")),
                f"{_fmt_int(germany_dm_stats.get('schedules_pending'))} pending",
            ],
            [
                "Draws fetched (`ingest_germany_dm.draws_raw`)",
                f"{_fmt_int(germany_dm_stats.get('draws_fetched'))} / "
                f"{_fmt_int(germany_dm_stats.get('draw_targets'))}",
                f"{_fmt_int(germany_dm_stats.get('raw_match_records'))} "
                f"raw match rows, "
                f"{_fmt_int(germany_dm_stats.get('draws_pending'))} pending",
            ],
        ]
        sections.append(
            "\n".join(
                [
                    "## German National Championships Ingestion Coverage "
                    "(`ingest_germany_dm`)",
                    "",
                    _md_table(
                        ["Entity / Check", "Count", "Notes"],
                        gdm_rows,
                    ),
                ]
            )
        )

    if usa_stats:
        usa_min_year = usa_stats.get("min_event_year")
        usa_max_year = usa_stats.get("max_event_year")
        usa_year_span = (
            f"{usa_min_year} to {usa_max_year}"
            if usa_min_year and usa_max_year
            else "-"
        )
        usa_rows: list[list[str]] = [
            [
                "Tournaments discovered (`ingest_usa.tournament_targets`)",
                _fmt_int(usa_stats.get("tournaments_discovered")),
                f"years: {usa_year_span}",
            ],
            [
                "Summaries fetched (`ingest_usa.summaries_raw`)",
                _fmt_int(usa_stats.get("summaries_fetched")),
                f"{_fmt_int(usa_stats.get('summaries_pending'))} pending",
            ],
            [
                "Rosters fetched (`ingest_usa.rosters_raw`)",
                _fmt_int(usa_stats.get("rosters_fetched")),
                f"{_fmt_int(usa_stats.get('rosters_pending'))} pending",
            ],
            [
                "Draws fetched (`ingest_usa.draws_raw`)",
                f"{_fmt_int(usa_stats.get('draws_fetched'))} / "
                f"{_fmt_int(usa_stats.get('draw_targets'))}",
                f"{_fmt_int(usa_stats.get('raw_match_records'))} "
                f"raw match rows, "
                f"{_fmt_int(usa_stats.get('draws_pending'))} pending",
            ],
        ]
        sections.append(
            "\n".join(
                [
                    "## USA Nationals & US Open Ingestion Coverage (`ingest_usa`)",
                    "",
                    _md_table(
                        ["Entity / Check", "Count", "Notes"],
                        usa_rows,
                    ),
                ]
            )
        )

    # Ingestion runs
    if ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Ingestion Run History (`ingest_wtt.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(ingest_runs),
                    ),
                ]
            )
        )

    if ttbl_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## TTBL Ingestion Run History (`ingest_ttbl.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(ttbl_ingest_runs),
                    ),
                ]
            )
        )

    if ttbl_damen_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## TTBL Damen Ingestion Run History "
                    "(`ingest_ttbl_damen.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(ttbl_damen_ingest_runs),
                    ),
                ]
            )
        )

    if tleague_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Japan T.League Ingestion Run History "
                    "(`ingest_tleague.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(tleague_ingest_runs),
                    ),
                ]
            )
        )

    if ettu_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## ETTU Ingestion Run History (`ingest_ettu.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(ettu_ingest_runs),
                    ),
                ]
            )
        )

    if pl_superliga_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Polish Superliga/Ekstraklasa Ingestion Run History "
                    "(`ingest_pl_superliga.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(pl_superliga_ingest_runs),
                    ),
                ]
            )
        )

    if mltt_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## MLTT Ingestion Run History (`ingest_mltt.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(mltt_ingest_runs),
                    ),
                ]
            )
        )

    if jtta_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## All-Japan Championships Ingestion Run History "
                    "(`ingest_jtta.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(jtta_ingest_runs),
                    ),
                ]
            )
        )

    if uk_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## UK Competitions Ingestion Run History "
                    "(`ingest_uk.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(uk_ingest_runs),
                    ),
                ]
            )
        )

    if china_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Chinese Domestic Ingestion Run History "
                    "(`ingest_china.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(china_ingest_runs),
                    ),
                ]
            )
        )

    if sweden_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Swedish Competitions Ingestion Run History "
                    "(`ingest_sweden.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(sweden_ingest_runs),
                    ),
                ]
            )
        )

    if results_ittf_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## ITTF Results Ingestion Run History "
                    "(`ingest_results_ittf.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(results_ittf_ingest_runs),
                    ),
                ]
            )
        )

    if utt_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Ultimate Table Tennis Ingestion Run History "
                    "(`ingest_utt.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(utt_ingest_runs),
                    ),
                ]
            )
        )

    if ukraine_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Ukrainian Competitions Ingestion Run History "
                    "(`ingest_ukraine.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(ukraine_ingest_runs),
                    ),
                ]
            )
        )

    if russia_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Russian Competitions Ingestion Run History "
                    "(`ingest_russia.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(russia_ingest_runs),
                    ),
                ]
            )
        )

    if korea_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Korean Competitions Ingestion Run History "
                    "(`ingest_korea.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(korea_ingest_runs),
                    ),
                ]
            )
        )

    if spain_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Spanish Leagues Ingestion Run History "
                    "(`ingest_spain.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(spain_ingest_runs),
                    ),
                ]
            )
        )

    if multisport_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## Multi-Sport & Euro Majors Ingestion Run History "
                    "(`ingest_multisport.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(multisport_ingest_runs),
                    ),
                ]
            )
        )

    if germany_dm_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## German National Championships Ingestion Run History "
                    "(`ingest_germany_dm.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(germany_dm_ingest_runs),
                    ),
                ]
            )
        )

    if usa_ingest_runs:
        sections.append(
            "\n".join(
                [
                    "## USA Nationals & US Open Ingestion Run History "
                    "(`ingest_usa.ingest_runs`)",
                    "",
                    _md_table(
                        ["Endpoint", "Total Runs", "Succeeded", "Failed", "Last Run"],
                        _format_ingest_run_rows(usa_ingest_runs),
                    ),
                ]
            )
        )

    if marts_summary or glicko_meta:
        analytics_lines = ["## Unified Marts & Glicko-2 Ratings", ""]
        if marts_summary:
            analytics_lines.extend(
                [
                    f"- **Unified `marts.dim_events`:** "
                    f"{_fmt_int(marts_summary.get('dim_events'))}",
                    f"- **Unified `marts.dim_players`:** "
                    f"{_fmt_int(marts_summary.get('dim_players'))}",
                    f"- **Unified `marts.dim_matches`:** "
                    f"{_fmt_int(marts_summary.get('dim_matches'))}",
                    f"- **Unified `marts.fct_senior_singles_matches`:** "
                    f"{_fmt_int(marts_summary.get('senior_singles_matches'))} "
                    f"(WTT: {_fmt_int(marts_summary.get('wtt_singles_matches'))}, "
                    f"TTBL: {_fmt_int(marts_summary.get('ttbl_singles_matches'))}, "
                    f"TTBL Damen: "
                    f"{_fmt_int(marts_summary.get('ttbl_damen_singles_matches'))}, "
                    f"T.League: "
                    f"{_fmt_int(marts_summary.get('tleague_singles_matches'))}, "
                    f"ETTU: "
                    f"{_fmt_int(marts_summary.get('ettu_singles_matches'))}, "
                    f"PL Superliga: "
                    f"{_fmt_int(marts_summary.get('pl_superliga_singles_matches'))}, "
                    f"MLTT: "
                    f"{_fmt_int(marts_summary.get('mltt_singles_matches'))}, "
                    f"JTTA: "
                    f"{_fmt_int(marts_summary.get('jtta_singles_matches'))}, "
                    f"UK: "
                    f"{_fmt_int(marts_summary.get('uk_singles_matches'))}, "
                    f"China: "
                    f"{_fmt_int(marts_summary.get('china_singles_matches'))}, "
                    f"Sweden: "
                    f"{_fmt_int(marts_summary.get('sweden_singles_matches'))}, "
                    f"ITTF Results: "
                    f"{_fmt_int(marts_summary.get('results_ittf_singles_matches'))}, "
                    f"UTT: "
                    f"{_fmt_int(marts_summary.get('utt_singles_matches'))}, "
                    f"Ukraine: "
                    f"{_fmt_int(marts_summary.get('ukraine_singles_matches'))}, "
                    f"Russia: "
                    f"{_fmt_int(marts_summary.get('russia_singles_matches'))}, "
                    f"Korea: "
                    f"{_fmt_int(marts_summary.get('korea_singles_matches'))}, "
                    f"Spain: "
                    f"{_fmt_int(marts_summary.get('spain_singles_matches'))}, "
                    f"Multi-Sport: "
                    f"{_fmt_int(marts_summary.get('multisport_singles_matches'))}, "
                    f"Germany DM: "
                    f"{_fmt_int(marts_summary.get('germany_dm_singles_matches'))}, "
                    f"USA: "
                    f"{_fmt_int(marts_summary.get('usa_singles_matches'))})",
                    f"- **Unified `marts.fct_senior_singles_games`:** "
                    f"{_fmt_int(marts_summary.get('senior_singles_games'))}",
                ]
            )
        if glicko_meta:
            cfg = glicko_meta.get("config") or {}
            decay_val = cfg.get("rd_decay_days")
            decay_str = f"{decay_val} days" if decay_val is not None else "off"
            computed_at = glicko_meta.get("computed_at")
            computed_str = (
                computed_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
                if computed_at is not None
                else "-"
            )
            analytics_lines.extend(
                [
                    f"- **Latest Glicko-2 run (`run_id={glicko_meta.get('run_id')}` "
                    f"at {computed_str}):** "
                    f"{_fmt_int(glicko_meta.get('matches_rated'))} match ratings, "
                    f"{_fmt_int(glicko_meta.get('players_rated'))} players rated "
                    f"(mode=`{cfg.get('update_mode', '-')}`, "
                    f"rd_decay=`{decay_str}`)",
                ]
            )
        sections.append("\n".join(analytics_lines))

    # Physical table inventory
    inv_rows = [
        [
            f"`{r['schema_name']}.{r['table_name']}`",
            _fmt_int(r["exact_rows"]),
            str(r["total_size"]),
        ]
        for r in table_stats
    ]
    sections.append(
        "\n".join(
            [
                "## Table Inventory (Row Counts & Disk Size)",
                "",
                _md_table(
                    ["Table", "Rows", "Total Size"],
                    inv_rows,
                ),
            ]
        )
    )

    return "\n\n".join(sections) + "\n"


def write_summary(output_path: Path = DEFAULT_OUTPUT_PATH) -> Path:
    """Connect to PostgreSQL, generate the summary, and write it to disk."""
    with get_connection() as conn:
        markdown = build_summary_markdown(conn)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(markdown, encoding="utf-8")
    logger.info("Wrote database summary to %s", output_path)
    return output_path


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a Markdown summary of all data in PostgreSQL."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Output Markdown path (default: {DEFAULT_OUTPUT_PATH})",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-update-summary``."""
    configure_logging()
    args = _parse_args(argv)
    output_path = write_summary(args.output)
    print(f"Summary written to {output_path}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
