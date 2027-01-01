"""Read-only SQL and Markdown formatting helpers for the warehouse data summary.

Every section module in ``tt_stats.summary_sections`` uses these helpers so
numbers, percentages, date/season spans, GitHub-flavored Markdown tables, and
safe identifier queries stay uniform across all 20 data sources.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC
from typing import Any

from psycopg import Connection, sql
from psycopg.abc import Query

COVERAGE_TABLE_HEADERS: tuple[str, str, str] = ("Entity / Check", "Count", "Notes")
INGEST_RUN_HEADERS: tuple[str, str, str, str, str] = (
    "Endpoint",
    "Total Runs",
    "Succeeded",
    "Failed",
    "Last Run",
)


def _fmt_int(value: int | None) -> str:
    """Format an integer with thousands separators, or '-' if None."""
    if value is None:
        return "-"
    return f"{value:,}"


def _fmt_pct(part: int, total: int) -> str:
    """Format part/total as a one-decimal percentage string."""
    if total <= 0:
        return "0.0%"
    return f"{(part / total) * 100:.1f}%"


def _fmt_pair(has_count: int, total: int) -> tuple[str, str]:
    """Return formatted 'has data' and 'missing data' strings with percentages."""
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
    """Execute a read-only query expected to return one row."""
    row = conn.execute(query).fetchone()
    if row is None:
        return {}
    return dict(row)


def _fetch_all(conn: Connection[Any], query: Query) -> list[dict[str, Any]]:
    """Execute a read-only query returning zero or more rows."""
    return [dict(row) for row in conn.execute(query).fetchall()]


def _coverage_row(
    label: str,
    total: int,
    with_data: int,
    *,
    notes: str = "",
) -> list[str]:
    """Build a standard 'Total / Has Data / No Data' coverage table row."""
    has_str, missing_str = _fmt_pair(with_data, total)
    return [label, _fmt_int(total), has_str, missing_str, notes]


def _field_completeness_rows(
    conn: Connection[Any],
    table: str,
    columns: Sequence[tuple[str, str]],
) -> list[list[str]]:
    """Compute non-null, non-blank counts for each listed column in a table."""
    # Identifiers are composed via psycopg.sql, never interpolated into strings,
    # so table and column names cannot be interpreted as SQL syntax.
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
    """Format aggregated ``ingest_runs`` rows into Markdown table cells."""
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
    """Return True when the named schema-qualified relation exists in PostgreSQL."""
    row = _fetch_one(
        conn,
        sql.SQL("SELECT to_regclass({}) IS NOT NULL AS exists;").format(
            sql.Literal(qualified_name)
        ),
    )
    return bool(row.get("exists"))


def fetch_ingest_runs(conn: Connection[Any], schema: str) -> list[dict[str, Any]]:
    """Aggregate ``<schema>.ingest_runs`` totals, outcomes, and latest finish time."""
    return _fetch_all(
        conn,
        sql.SQL(
            """
            SELECT
                endpoint,
                COUNT(*) AS total_runs,
                COUNT(*) FILTER (WHERE status = 'succeeded') AS succeeded,
                COUNT(*) FILTER (WHERE status = 'failed') AS failed,
                MAX(finished_at) AS last_finished_at
            FROM {runs_table}
            GROUP BY endpoint
            ORDER BY total_runs DESC, endpoint;
            """
        ).format(runs_table=sql.Identifier(schema, "ingest_runs")),
    )


def format_span(
    start: Any,
    end: Any,
    *,
    sep: str = " to ",
    empty: str = "-",
    require_truthy: bool = False,
) -> str:
    """Format a min/max date, year, or season range, or return ``empty`` when absent."""
    has_bounds = (
        bool(start and end)
        if require_truthy
        else (start is not None and end is not None)
    )
    if not has_bounds:
        return empty
    return f"{start}{sep}{end}"


def render_source_coverage(
    label: str,
    schema: str,
    rows: Sequence[Sequence[str]],
) -> str:
    """Render a standard ``## <Label> Ingestion Coverage (`<schema>`)`` table."""
    return "\n".join(
        [
            f"## {label} Ingestion Coverage (`{schema}`)",
            "",
            _md_table(COVERAGE_TABLE_HEADERS, rows),
        ]
    )


def render_ingest_run_history(heading: str, runs: Sequence[dict[str, Any]]) -> str:
    """Render an ``ingest_runs`` history section for one source schema."""
    return "\n".join(
        [
            f"## {heading}",
            "",
            _md_table(INGEST_RUN_HEADERS, _format_ingest_run_rows(runs)),
        ]
    )
