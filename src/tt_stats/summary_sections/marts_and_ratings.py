"""Unified marts, Glicko-2 ratings, ingestion run history, and full assembly.

Owns the warehouse schema registry (``WAREHOUSE_SCHEMAS``), the per-source
``ingest_runs`` history tables, the unified ``marts.*`` and ``analytics.*``
summary bullets, the physical table inventory, and ``build_summary_markdown``.

When adding a new data source, update four registries in this module (plus a
coverage builder in ``sources_europe``, ``sources_asia_americas``, or
``sources_international``):
1. ``WAREHOUSE_SCHEMAS`` (ingest, staging, intermediate, and marts schemas)
2. ``SOURCE_COVERAGE_BUILDERS``
3. ``INGEST_RUN_SOURCES``
4. ``MART_SOURCE_LABELS``
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from psycopg import Connection, sql

from tt_stats.summary_sections.helpers import (
    _fetch_all,
    _fetch_one,
    _fmt_int,
    _md_table,
    _regclass_exists,
    fetch_ingest_runs,
    render_ingest_run_history,
)
from tt_stats.summary_sections.overview import (
    build_header_section,
    build_wtt_and_ittf_sections,
)
from tt_stats.summary_sections.sources_asia_americas import (
    build_china_section,
    build_jtta_section,
    build_korea_section,
    build_mltt_section,
    build_tleague_section,
    build_usa_section,
    build_utt_section,
)
from tt_stats.summary_sections.sources_europe import (
    build_germany_dm_section,
    build_pl_superliga_section,
    build_russia_section,
    build_spain_section,
    build_sweden_section,
    build_ttbl_damen_section,
    build_ttbl_section,
    build_uk_section,
    build_ukraine_section,
)
from tt_stats.summary_sections.sources_international import (
    build_ettu_section,
    build_multisport_section,
    build_results_ittf_section,
)

# All PostgreSQL schemas inventoried in the bottom Table Inventory section.
WAREHOUSE_SCHEMAS: tuple[str, ...] = (
    # Raw ingestion schemas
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
    # Manual review overrides
    "corrections",
    # dbt staging schemas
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
    # dbt intermediate schemas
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
    # dbt source marts, unified marts, ratings, and seeds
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

# Non-WTT source coverage builders in exact report order.
SOURCE_COVERAGE_BUILDERS: tuple[Callable[[Connection[Any]], str | None], ...] = (
    build_ttbl_section,
    build_ttbl_damen_section,
    build_tleague_section,
    build_ettu_section,
    build_pl_superliga_section,
    build_mltt_section,
    build_jtta_section,
    build_uk_section,
    build_china_section,
    build_sweden_section,
    build_results_ittf_section,
    build_utt_section,
    build_ukraine_section,
    build_russia_section,
    build_korea_section,
    build_spain_section,
    build_multisport_section,
    build_germany_dm_section,
    build_usa_section,
)

# (schema, section_heading, optional_guard_relation) for ``ingest_runs`` tables.
INGEST_RUN_SOURCES: tuple[tuple[str, str, str | None], ...] = (
    ("ingest_wtt", "Ingestion Run History (`ingest_wtt.ingest_runs`)", None),
    ("ingest_ttbl", "TTBL Ingestion Run History (`ingest_ttbl.ingest_runs`)", None),
    (
        "ingest_ttbl_damen",
        "TTBL Damen Ingestion Run History (`ingest_ttbl_damen.ingest_runs`)",
        None,
    ),
    (
        "ingest_tleague",
        "Japan T.League Ingestion Run History (`ingest_tleague.ingest_runs`)",
        None,
    ),
    ("ingest_ettu", "ETTU Ingestion Run History (`ingest_ettu.ingest_runs`)", None),
    (
        "ingest_pl_superliga",
        "Polish Superliga/Ekstraklasa Ingestion Run History "
        "(`ingest_pl_superliga.ingest_runs`)",
        None,
    ),
    ("ingest_mltt", "MLTT Ingestion Run History (`ingest_mltt.ingest_runs`)", None),
    (
        "ingest_jtta",
        "All-Japan Championships Ingestion Run History (`ingest_jtta.ingest_runs`)",
        None,
    ),
    (
        "ingest_uk",
        "UK Competitions Ingestion Run History (`ingest_uk.ingest_runs`)",
        None,
    ),
    (
        "ingest_china",
        "Chinese Domestic Ingestion Run History (`ingest_china.ingest_runs`)",
        None,
    ),
    (
        "ingest_sweden",
        "Swedish Competitions Ingestion Run History (`ingest_sweden.ingest_runs`)",
        None,
    ),
    (
        "ingest_results_ittf",
        "ITTF Results Ingestion Run History (`ingest_results_ittf.ingest_runs`)",
        None,
    ),
    (
        "ingest_utt",
        "Ultimate Table Tennis Ingestion Run History (`ingest_utt.ingest_runs`)",
        None,
    ),
    (
        "ingest_ukraine",
        "Ukrainian Competitions Ingestion Run History (`ingest_ukraine.ingest_runs`)",
        None,
    ),
    (
        "ingest_russia",
        "Russian Competitions Ingestion Run History (`ingest_russia.ingest_runs`)",
        None,
    ),
    (
        "ingest_korea",
        "Korean Competitions Ingestion Run History (`ingest_korea.ingest_runs`)",
        None,
    ),
    (
        "ingest_spain",
        "Spanish Leagues Ingestion Run History (`ingest_spain.ingest_runs`)",
        None,
    ),
    (
        "ingest_multisport",
        "Multi-Sport & Euro Majors Ingestion Run History "
        "(`ingest_multisport.ingest_runs`)",
        None,
    ),
    (
        "ingest_germany_dm",
        "German National Championships Ingestion Run History "
        "(`ingest_germany_dm.ingest_runs`)",
        "ingest_germany_dm.edition_targets",
    ),
    (
        "ingest_usa",
        "USA Nationals & US Open Ingestion Run History (`ingest_usa.ingest_runs`)",
        "ingest_usa.tournament_targets",
    ),
)

# (source_system_code, display_label) for unified senior singles match breakdown.
MART_SOURCE_LABELS: tuple[tuple[str, str], ...] = (
    ("wtt", "WTT"),
    ("ttbl", "TTBL"),
    ("ttbl_damen", "TTBL Damen"),
    ("tleague", "T.League"),
    ("ettu", "ETTU"),
    ("pl_superliga", "PL Superliga"),
    ("mltt", "MLTT"),
    ("jtta", "JTTA"),
    ("uk", "UK"),
    ("china", "China"),
    ("sweden", "Sweden"),
    ("results_ittf", "ITTF Results"),
    ("utt", "UTT"),
    ("ukraine", "Ukraine"),
    ("russia", "Russia"),
    ("korea", "Korea"),
    ("spain", "Spain"),
    ("multisport", "Multi-Sport"),
    ("germany_dm", "Germany DM"),
    ("usa", "USA"),
)


def build_ingest_run_sections(conn: Connection[Any]) -> list[str]:
    """Render ``ingest_runs`` history sections for every source with recorded runs."""
    sections: list[str] = []
    for schema, heading, guard_relation in INGEST_RUN_SOURCES:
        if guard_relation is not None and not _regclass_exists(conn, guard_relation):
            continue
        runs = fetch_ingest_runs(conn, schema)
        if runs:
            sections.append(render_ingest_run_history(heading, runs))
    return sections


def build_marts_and_ratings_section(conn: Connection[Any]) -> str | None:
    """Render unified ``marts.*`` row counts and latest Glicko-2 run metadata."""
    has_marts = _regclass_exists(conn, "marts.fct_senior_singles_matches")
    has_glicko = _regclass_exists(conn, "analytics.glicko_run_metadata")

    marts_totals: dict[str, Any] = {}
    counts_by_source: dict[str, int] = {}
    if has_marts:
        marts_totals = _fetch_one(
            conn,
            """
            SELECT
                (SELECT COUNT(*) FROM marts.dim_events) AS dim_events,
                (SELECT COUNT(*) FROM marts.dim_players) AS dim_players,
                (SELECT COUNT(*) FROM marts.dim_matches) AS dim_matches,
                (SELECT COUNT(*) FROM marts.fct_senior_singles_matches)
                    AS senior_singles_matches,
                (SELECT COUNT(*) FROM marts.fct_senior_singles_games)
                    AS senior_singles_games
            ;
            """,
        )
        source_rows = _fetch_all(
            conn,
            """
            SELECT source_system, COUNT(*) AS match_count
            FROM marts.fct_senior_singles_matches
            GROUP BY source_system;
            """,
        )
        counts_by_source = {
            str(r["source_system"]): int(r["match_count"]) for r in source_rows
        }

    glicko_meta: dict[str, Any] = {}
    if has_glicko:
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

    if not marts_totals and not glicko_meta:
        return None

    lines = ["## Unified Marts & Glicko-2 Ratings", ""]
    if marts_totals:
        source_breakdown = ", ".join(
            f"{label}: {_fmt_int(counts_by_source.get(code, 0))}"
            for code, label in MART_SOURCE_LABELS
        )
        lines.extend(
            [
                f"- **Unified `marts.dim_events`:** "
                f"{_fmt_int(marts_totals.get('dim_events'))}",
                f"- **Unified `marts.dim_players`:** "
                f"{_fmt_int(marts_totals.get('dim_players'))}",
                f"- **Unified `marts.dim_matches`:** "
                f"{_fmt_int(marts_totals.get('dim_matches'))}",
                f"- **Unified `marts.fct_senior_singles_matches`:** "
                f"{_fmt_int(marts_totals.get('senior_singles_matches'))} "
                f"({source_breakdown})",
                f"- **Unified `marts.fct_senior_singles_games`:** "
                f"{_fmt_int(marts_totals.get('senior_singles_games'))}",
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
        lines.append(
            f"- **Latest Glicko-2 run (`run_id={glicko_meta.get('run_id')}` "
            f"at {computed_str}):** "
            f"{_fmt_int(glicko_meta.get('matches_rated'))} match ratings, "
            f"{_fmt_int(glicko_meta.get('players_rated'))} players rated "
            f"(mode=`{cfg.get('update_mode', '-')}`, rd_decay=`{decay_str}`)"
        )
    return "\n".join(lines)


def _active_warehouse_schemas() -> Sequence[str]:
    """Read ``WAREHOUSE_SCHEMAS`` via ``tt_stats.summary`` if patched in tests."""
    facade = sys.modules.get("tt_stats.summary")
    if facade is not None and hasattr(facade, "WAREHOUSE_SCHEMAS"):
        schemas: Sequence[str] = facade.WAREHOUSE_SCHEMAS
        return schemas
    return WAREHOUSE_SCHEMAS


def build_table_inventory_section(conn: Connection[Any]) -> str:
    """Inventory physical table row counts and disk sizes across all schemas."""
    schemas = _active_warehouse_schemas()
    schema_literals = sql.SQL(", ").join(sql.Literal(schema) for schema in schemas)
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
    inv_rows: list[list[str]] = []
    for table_row in table_stats:
        schema_name = str(table_row["schema_name"])
        table_name = str(table_row["table_name"])
        count_row = _fetch_one(
            conn,
            sql.SQL("SELECT COUNT(*) AS exact_rows FROM {};").format(
                sql.Identifier(schema_name, table_name)
            ),
        )
        exact_rows = int(count_row.get("exact_rows", 0))
        inv_rows.append(
            [
                f"`{schema_name}.{table_name}`",
                _fmt_int(exact_rows),
                str(table_row["total_size"]),
            ]
        )
    return "\n".join(
        [
            "## Table Inventory (Row Counts & Disk Size)",
            "",
            _md_table(["Table", "Rows", "Total Size"], inv_rows),
        ]
    )


def build_summary_markdown(conn: Connection[Any]) -> str:
    """Query PostgreSQL and assemble the complete Markdown warehouse summary."""
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    sections: list[str] = [build_header_section(conn, generated_at)]
    sections.extend(build_wtt_and_ittf_sections(conn))

    for build_source_section in SOURCE_COVERAGE_BUILDERS:
        rendered = build_source_section(conn)
        if rendered is not None:
            sections.append(rendered)

    sections.extend(build_ingest_run_sections(conn))

    analytics_section = build_marts_and_ratings_section(conn)
    if analytics_section is not None:
        sections.append(analytics_section)

    sections.append(build_table_inventory_section(conn))
    return "\n\n".join(sections) + "\n"
