"""Modular Markdown section builders for the PostgreSQL warehouse data summary.

``tt_stats.summary`` re-exports the public symbols and formatting helpers from
this package as the stable CLI and library facade for ``tt-update-summary``.
"""

from __future__ import annotations

from tt_stats.summary_sections.helpers import (
    _coverage_row,
    _fetch_all,
    _fetch_one,
    _field_completeness_rows,
    _fmt_int,
    _fmt_pair,
    _fmt_pct,
    _format_ingest_run_rows,
    _md_table,
    _regclass_exists,
    fetch_ingest_runs,
    format_span,
    render_ingest_run_history,
    render_source_coverage,
)
from tt_stats.summary_sections.marts_and_ratings import (
    INGEST_RUN_SOURCES,
    MART_SOURCE_LABELS,
    SOURCE_COVERAGE_BUILDERS,
    WAREHOUSE_SCHEMAS,
    build_ingest_run_sections,
    build_marts_and_ratings_section,
    build_summary_markdown,
    build_table_inventory_section,
)
from tt_stats.summary_sections.overview import (
    build_header_section,
    build_wtt_and_ittf_sections,
)

__all__ = [
    "INGEST_RUN_SOURCES",
    "MART_SOURCE_LABELS",
    "SOURCE_COVERAGE_BUILDERS",
    "WAREHOUSE_SCHEMAS",
    "_coverage_row",
    "_fetch_all",
    "_fetch_one",
    "_field_completeness_rows",
    "_fmt_int",
    "_fmt_pair",
    "_fmt_pct",
    "_format_ingest_run_rows",
    "_md_table",
    "_regclass_exists",
    "build_header_section",
    "build_ingest_run_sections",
    "build_marts_and_ratings_section",
    "build_summary_markdown",
    "build_table_inventory_section",
    "build_wtt_and_ittf_sections",
    "fetch_ingest_runs",
    "format_span",
    "render_ingest_run_history",
    "render_source_coverage",
]
