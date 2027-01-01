"""Public facade for the pipeline health report generator (``logs/health-report.md``).

Implementation lives in focused modules under ``tt_stats.health_sections``:
- ``models``: default paths, source definitions, and frozen report dataclasses
- ``formatting``: UTC date formatting, Markdown cell escaping, and DOB checks
- ``csv_checks``: legacy seed CSV and player identity review CSV summaries
- ``dbt_checks``: dbt artifact readers, read-only test sampling, and warnings CSV
- ``warehouse_checks``: read-only Postgres ingest, LIVE match, and sponsor queries
- ``render``: section-by-section Markdown report builders
- ``runner``: data orchestration, atomic file writing, and CLI entry point

All public symbols and internal helpers imported or monkeypatched by callers
and tests remain re-exported here for backwards compatibility.
"""

from __future__ import annotations

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.health_sections.csv_checks import (
    read_identity_review_summary,
    read_seed_pending_summary,
)
from tt_stats.health_sections.dbt_checks import (
    _explain_dbt_item,
    _extract_leading_sql_comment,
    _extract_model_label,
    _fetch_dbt_test_rows_for_csv,
    _is_identity_warning_item,
    _sample_dbt_test_rows,
    _shorten_dbt_node,
    export_dbt_warnings_csv,
    load_dbt_manifest_info,
    load_dbt_run_results,
)
from tt_stats.health_sections.formatting import (
    _as_utc,
    _clean_readonly_select,
    _fmt_int,
    _fmt_retry_after,
    _fmt_ts,
    _is_sensitive_column,
    _md_cell,
    _md_table,
    _normalize_failure_reason,
)
from tt_stats.health_sections.models import (
    _IDENTITY_WARNING_NODES,
    _NODE_PREFIXES,
    _PIPE_ESCAPE_RE,
    _READONLY_SQL_START_RE,
    _REF_RE,
    _SENSITIVE_SAMPLE_COLUMNS,
    _SEVERITY_ORDER,
    _SOURCE_RE,
    _TRAILING_HASH_RE,
    _URL_RE,
    DEFAULT_ERROR_MAX_LEN,
    DEFAULT_IDENTITY_REVIEW_CSV_PATH,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_MAX_ROWS,
    DEFAULT_MAX_SAMPLE_ROWS,
    DEFAULT_OUTPUT_PATH,
    DEFAULT_PROFILES_CSV_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    DEFAULT_SPONSORS_CSV_PATH,
    DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST,
    DEFAULT_WARNINGS_CSV_PATH,
    INGEST_SOURCES,
    BlankManualSponsorRow,
    DbtResultItem,
    DbtRunSummary,
    FailedFetch,
    HealthReportData,
    IdentityReviewSummary,
    LiveMatch,
    MissingSponsorEvent,
    PendingIdentityReviewRow,
    SeedPendingSummary,
)
from tt_stats.health_sections.render import render_health_report
from tt_stats.health_sections.runner import (
    _parse_args,
    _write_text_atomic,
    build_health_report_markdown,
    collect_health_report_data,
    main,
    write_health_report,
)
from tt_stats.health_sections.warehouse_checks import (
    _HEALTH_PENDING_SPONSORS_DETAIL_QUERY,
    _HEALTH_PENDING_SPONSORS_WITH_MART_QUERY,
    _fetch_active_failures,
    _fetch_corrections_pending_summary,
    _fetch_live_matches,
    _fetch_missing_sponsor_events,
    _regclass_exists,
)

logger = get_logger(__name__)

__all__ = [
    "DEFAULT_ERROR_MAX_LEN",
    "DEFAULT_IDENTITY_REVIEW_CSV_PATH",
    "DEFAULT_MANIFEST_PATH",
    "DEFAULT_MAX_ROWS",
    "DEFAULT_MAX_SAMPLE_ROWS",
    "DEFAULT_OUTPUT_PATH",
    "DEFAULT_PROFILES_CSV_PATH",
    "DEFAULT_RUN_RESULTS_PATH",
    "DEFAULT_SPONSORS_CSV_PATH",
    "DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST",
    "DEFAULT_WARNINGS_CSV_PATH",
    "INGEST_SOURCES",
    "_HEALTH_PENDING_SPONSORS_DETAIL_QUERY",
    "_HEALTH_PENDING_SPONSORS_WITH_MART_QUERY",
    "_IDENTITY_WARNING_NODES",
    "_NODE_PREFIXES",
    "_PIPE_ESCAPE_RE",
    "_READONLY_SQL_START_RE",
    "_REF_RE",
    "_SENSITIVE_SAMPLE_COLUMNS",
    "_SEVERITY_ORDER",
    "_SOURCE_RE",
    "_TRAILING_HASH_RE",
    "_URL_RE",
    "BlankManualSponsorRow",
    "DbtResultItem",
    "DbtRunSummary",
    "FailedFetch",
    "HealthReportData",
    "IdentityReviewSummary",
    "LiveMatch",
    "MissingSponsorEvent",
    "PendingIdentityReviewRow",
    "SeedPendingSummary",
    "_as_utc",
    "_clean_readonly_select",
    "_explain_dbt_item",
    "_extract_leading_sql_comment",
    "_extract_model_label",
    "_fetch_active_failures",
    "_fetch_corrections_pending_summary",
    "_fetch_dbt_test_rows_for_csv",
    "_fetch_live_matches",
    "_fetch_missing_sponsor_events",
    "_fmt_int",
    "_fmt_retry_after",
    "_fmt_ts",
    "_is_identity_warning_item",
    "_is_sensitive_column",
    "_md_cell",
    "_md_table",
    "_normalize_failure_reason",
    "_parse_args",
    "_regclass_exists",
    "_sample_dbt_test_rows",
    "_shorten_dbt_node",
    "_write_text_atomic",
    "build_health_report_markdown",
    "collect_health_report_data",
    "configure_logging",
    "export_dbt_warnings_csv",
    "get_connection",
    "load_dbt_manifest_info",
    "load_dbt_run_results",
    "main",
    "project_root",
    "read_identity_review_summary",
    "read_seed_pending_summary",
    "render_health_report",
    "write_health_report",
]


if __name__ == "__main__":
    raise SystemExit(main())
