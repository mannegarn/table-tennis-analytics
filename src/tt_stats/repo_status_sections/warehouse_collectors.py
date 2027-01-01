"""Read-only PostgreSQL catalog collectors for warehouse size and object counts.

Queries read ``pg_class``, ``pg_namespace``, and ``pg_stat_user_tables`` only so
generating the report stays instant and never scans user tables directly.
"""

from __future__ import annotations

import sys
from typing import Any

from psycopg import Connection

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import get_logger
from tt_stats.repo_status_sections.models import (
    SCHEMA_LAYERS,
    DbStats,
    SchemaDbStats,
    TableDbStats,
)

logger = get_logger("tt_stats.repo_status")


def _resolve(name: str, default: Any) -> Any:
    """Resolve ``name`` on ``tt_stats.repo_status`` when loaded for monkeypatches."""
    facade = sys.modules.get("tt_stats.repo_status")
    if facade is not None:
        return getattr(facade, name, default)
    return default


def _schema_layer(schema_name: str) -> str:
    """Classify a PostgreSQL schema name into its warehouse architecture layer."""
    for prefix, layer in SCHEMA_LAYERS.items():
        if schema_name.startswith(prefix):
            return layer
    return "other"


def collect_db_stats_from_connection(conn: Connection[Any]) -> DbStats:
    """Query read-only PostgreSQL catalog statistics."""
    info_row = conn.execute(
        """
        SELECT
            current_database() AS database_name,
            current_setting('server_version') AS server_version,
            pg_database_size(current_database())::bigint AS total_bytes
        """
    ).fetchone()
    if info_row is None:
        return DbStats(available=False, error="No database metadata returned")

    migrations_applied: int | None = None
    has_schema_version = conn.execute(
        """
        SELECT to_regclass('public.schema_version') IS NOT NULL AS exists
        """
    ).fetchone()
    if has_schema_version and has_schema_version["exists"]:
        mig_row = conn.execute(
            "SELECT count(*)::bigint AS cnt FROM public.schema_version"
        ).fetchone()
        if mig_row is not None:
            migrations_applied = int(mig_row["cnt"])

    schema_rows = conn.execute(
        """
        SELECT
            n.nspname AS schema_name,
            count(*) FILTER (WHERE c.relkind IN ('r', 'p'))::bigint AS tables,
            count(*) FILTER (WHERE c.relkind = 'v')::bigint AS views,
            count(*) FILTER (WHERE c.relkind = 'm')::bigint AS matviews,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm') THEN
                            COALESCE(
                                NULLIF(s.n_live_tup, 0),
                                GREATEST(c.reltuples, 0)::bigint
                            )
                        ELSE 0
                    END
                ),
                0
            )::bigint AS rows_est,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm')
                        THEN pg_total_relation_size(c.oid)
                        ELSE 0
                    END
                ),
                0
            )::bigint AS total_bytes,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm')
                        THEN pg_relation_size(c.oid)
                        ELSE 0
                    END
                ),
                0
            )::bigint AS table_bytes,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm')
                        THEN pg_indexes_size(c.oid)
                        ELSE 0
                    END
                ),
                0
            )::bigint AS index_bytes
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables AS s ON s.relid = c.oid
        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg_toast%'
          AND n.nspname NOT LIKE 'pg_temp%'
          AND c.relkind IN ('r', 'p', 'v', 'm')
        GROUP BY n.nspname
        ORDER BY total_bytes DESC, n.nspname ASC
        """
    ).fetchall()

    schemas = [
        SchemaDbStats(
            schema=str(r["schema_name"]),
            layer=_schema_layer(str(r["schema_name"])),
            tables=int(r["tables"]),
            views=int(r["views"]),
            matviews=int(r["matviews"]),
            rows_est=int(r["rows_est"]),
            total_bytes=int(r["total_bytes"]),
            table_bytes=int(r["table_bytes"]),
            index_bytes=int(r["index_bytes"]),
        )
        for r in schema_rows
    ]

    table_rows = conn.execute(
        """
        SELECT
            n.nspname AS schema_name,
            c.relname AS table_name,
            COALESCE(
                NULLIF(s.n_live_tup, 0),
                GREATEST(c.reltuples, 0)::bigint
            )::bigint AS rows_est,
            pg_total_relation_size(c.oid)::bigint AS total_bytes,
            pg_relation_size(c.oid)::bigint AS table_bytes,
            pg_indexes_size(c.oid)::bigint AS index_bytes,
            GREATEST(
                pg_total_relation_size(c.oid)
                - pg_relation_size(c.oid)
                - pg_indexes_size(c.oid),
                0
            )::bigint AS toast_bytes
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables AS s ON s.relid = c.oid
        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg_toast%'
          AND n.nspname NOT LIKE 'pg_temp%'
          AND c.relkind IN ('r', 'p', 'm')
        ORDER BY total_bytes DESC
        LIMIT 15
        """
    ).fetchall()

    largest_tables = [
        TableDbStats(
            schema=str(r["schema_name"]),
            table=str(r["table_name"]),
            rows_est=int(r["rows_est"]),
            total_bytes=int(r["total_bytes"]),
            table_bytes=int(r["table_bytes"]),
            index_bytes=int(r["index_bytes"]),
            toast_bytes=int(r["toast_bytes"]),
        )
        for r in table_rows
    ]

    return DbStats(
        available=True,
        database=str(info_row["database_name"]),
        version=str(info_row["server_version"]),
        total_bytes=int(info_row["total_bytes"]),
        total_tables=sum(s.tables for s in schemas),
        total_views=sum(s.views for s in schemas),
        total_matviews=sum(s.matviews for s in schemas),
        total_rows_est=sum(s.rows_est for s in schemas),
        migrations_applied=migrations_applied,
        schemas=schemas,
        largest_tables=largest_tables,
    )


def _collect_db_stats(*, skip_db: bool) -> DbStats:
    """Open a database connection unless ``skip_db`` is set and collect stats."""
    if skip_db:
        return DbStats(available=False, error="Skipped via --skip-db")
    conn_factory = _resolve("get_connection", get_connection)
    collect_fn = _resolve(
        "collect_db_stats_from_connection",
        collect_db_stats_from_connection,
    )
    try:
        with conn_factory() as conn:
            result: DbStats = collect_fn(conn)
            return result
    except Exception as exc:
        logger.warning("Database stats unavailable: %s", exc)
        return DbStats(available=False, error="PostgreSQL is not reachable")
