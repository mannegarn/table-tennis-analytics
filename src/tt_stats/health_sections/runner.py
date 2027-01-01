"""Orchestration, atomic file output, and CLI parser for ``tt-health-report``.

Functions here resolve top-level collaborators on ``tt_stats.health_report`` via
``sys.modules`` when loaded so unit tests that monkeypatch ``get_connection`` or
``build_health_report_markdown`` on the facade module continue to work.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.health_sections.csv_checks import (
    read_identity_review_summary,
    read_seed_pending_summary,
)
from tt_stats.health_sections.dbt_checks import (
    _sample_dbt_test_rows,
    export_dbt_warnings_csv,
    load_dbt_run_results,
)
from tt_stats.health_sections.formatting import _as_utc
from tt_stats.health_sections.models import (
    DEFAULT_IDENTITY_REVIEW_CSV_PATH,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_MAX_ROWS,
    DEFAULT_MAX_SAMPLE_ROWS,
    DEFAULT_OUTPUT_PATH,
    DEFAULT_PROFILES_CSV_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    DEFAULT_SPONSORS_CSV_PATH,
    DEFAULT_WARNINGS_CSV_PATH,
    INGEST_SOURCES,
    DbtResultItem,
    FailedFetch,
    HealthReportData,
)
from tt_stats.health_sections.render import render_health_report
from tt_stats.health_sections.warehouse_checks import (
    _fetch_active_failures,
    _fetch_corrections_pending_summary,
    _fetch_live_matches,
    _fetch_missing_sponsor_events,
)

logger = get_logger("tt_stats.health_report")


def _resolve(name: str, default: Any) -> Any:
    """Look up ``name`` on ``tt_stats.health_report`` first for monkeypatch support."""
    facade = sys.modules.get("tt_stats.health_report")
    if facade is not None:
        return getattr(facade, name, default)
    return default


def collect_health_report_data(
    conn: Connection[Any],
    *,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    sponsors_csv_path: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv_path: Path = DEFAULT_PROFILES_CSV_PATH,
    identity_review_csv_path: Path = DEFAULT_IDENTITY_REVIEW_CSV_PATH,
    max_sample_rows: int = DEFAULT_MAX_SAMPLE_ROWS,
    now: datetime | None = None,
) -> HealthReportData:
    """Query Postgres and local files for all pipeline health checks."""
    generated_at = _as_utc(now) if now is not None else datetime.now(UTC)

    db_row = conn.execute("SELECT current_database() AS db_name;").fetchone()
    db_name = (
        str(db_row["db_name"])
        if db_row is not None and db_row["db_name"]
        else "unknown"
    )

    fetch_failures_fn = _resolve("_fetch_active_failures", _fetch_active_failures)
    ingest_sources = _resolve("INGEST_SOURCES", INGEST_SOURCES)
    all_failures: list[FailedFetch] = []
    historical_counts: dict[str, int] = {}
    for source_label, schema in ingest_sources:
        src_failures, hist_count = fetch_failures_fn(conn, source_label, schema)
        all_failures.extend(src_failures)
        historical_counts[source_label] = hist_count

    all_failures.sort(
        key=lambda f: (
            _as_utc(f.last_failed_at).timestamp()
            if f.last_failed_at is not None
            else float("-inf")
        ),
        reverse=True,
    )

    live_matches_fn = _resolve("_fetch_live_matches", _fetch_live_matches)
    load_dbt_fn = _resolve("load_dbt_run_results", load_dbt_run_results)
    sample_rows_fn = _resolve("_sample_dbt_test_rows", _sample_dbt_test_rows)

    live_matches = live_matches_fn(conn)
    dbt_summary = load_dbt_fn(run_results_path, manifest_path=manifest_path)
    if dbt_summary.state == "ok" and max_sample_rows > 0 and dbt_summary.items:
        enriched_items: list[DbtResultItem] = []
        for item in dbt_summary.items:
            if item.status in ("fail", "warn") and item.compiled_code:
                cols, rows, err = sample_rows_fn(
                    conn,
                    item.compiled_code,
                    sample_limit=max_sample_rows,
                )
                enriched_items.append(
                    replace(
                        item,
                        sample_columns=cols,
                        sample_rows=rows,
                        sample_error=err,
                    )
                )
            else:
                enriched_items.append(item)
        dbt_summary = replace(dbt_summary, items=tuple(enriched_items))

    use_postgres_summary = (
        sponsors_csv_path == DEFAULT_SPONSORS_CSV_PATH
        and profiles_csv_path == DEFAULT_PROFILES_CSV_PATH
    )
    corrections_fn = _resolve(
        "_fetch_corrections_pending_summary",
        _fetch_corrections_pending_summary,
    )
    seed_csv_fn = _resolve("read_seed_pending_summary", read_seed_pending_summary)
    identity_csv_fn = _resolve(
        "read_identity_review_summary",
        read_identity_review_summary,
    )
    missing_sponsors_fn = _resolve(
        "_fetch_missing_sponsor_events",
        _fetch_missing_sponsor_events,
    )

    seed_summary = corrections_fn(conn) if use_postgres_summary else None
    if seed_summary is None:
        seed_summary = seed_csv_fn(sponsors_csv_path, profiles_csv_path)
    identity_review = identity_csv_fn(identity_review_csv_path)
    manual_ids = (
        seed_summary.sponsors_event_ids if seed_summary.sponsors_csv_exists else None
    )
    marts_available, missing_sponsor_events = missing_sponsors_fn(conn, manual_ids)

    return HealthReportData(
        generated_at=generated_at,
        db_name=db_name,
        active_failures=tuple(all_failures),
        historical_failure_counts=historical_counts,
        live_matches=tuple(live_matches),
        dbt_summary=dbt_summary,
        marts_available=marts_available,
        missing_sponsor_events=tuple(missing_sponsor_events),
        seed_summary=seed_summary,
        identity_review=identity_review,
    )


def build_health_report_markdown(
    conn: Connection[Any],
    *,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    sponsors_csv_path: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv_path: Path = DEFAULT_PROFILES_CSV_PATH,
    identity_review_csv_path: Path = DEFAULT_IDENTITY_REVIEW_CSV_PATH,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_sample_rows: int = DEFAULT_MAX_SAMPLE_ROWS,
    now: datetime | None = None,
) -> str:
    """Query Postgres and local files and render the health report Markdown."""
    collect_fn = _resolve("collect_health_report_data", collect_health_report_data)
    render_fn = _resolve("render_health_report", render_health_report)
    data = collect_fn(
        conn,
        run_results_path=run_results_path,
        manifest_path=manifest_path,
        sponsors_csv_path=sponsors_csv_path,
        profiles_csv_path=profiles_csv_path,
        identity_review_csv_path=identity_review_csv_path,
        max_sample_rows=max_sample_rows,
        now=now,
    )
    return str(render_fn(data, max_rows=max_rows))


def _write_text_atomic(path: Path, content: str) -> None:
    """Write UTF-8 LF text atomically via a temp file in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        tmp_path.chmod(mode)
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def write_health_report(
    output_path: Path = DEFAULT_OUTPUT_PATH,
    *,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    sponsors_csv_path: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv_path: Path = DEFAULT_PROFILES_CSV_PATH,
    identity_review_csv_path: Path = DEFAULT_IDENTITY_REVIEW_CSV_PATH,
    warnings_csv_path: Path | None = None,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_sample_rows: int = DEFAULT_MAX_SAMPLE_ROWS,
    now: datetime | None = None,
) -> Path:
    """Build the pipeline health report and write it atomically to ``output_path``."""
    conn_factory = _resolve("get_connection", get_connection)
    build_md_fn = _resolve("build_health_report_markdown", build_health_report_markdown)
    load_dbt_fn = _resolve("load_dbt_run_results", load_dbt_run_results)
    export_csv_fn = _resolve("export_dbt_warnings_csv", export_dbt_warnings_csv)
    write_atomic_fn = _resolve("_write_text_atomic", _write_text_atomic)

    with conn_factory() as conn:
        markdown = build_md_fn(
            conn,
            run_results_path=run_results_path,
            manifest_path=manifest_path,
            sponsors_csv_path=sponsors_csv_path,
            profiles_csv_path=profiles_csv_path,
            identity_review_csv_path=identity_review_csv_path,
            max_rows=max_rows,
            max_sample_rows=max_sample_rows,
            now=now,
        )
        if warnings_csv_path is not None:
            dbt_summary = load_dbt_fn(run_results_path, manifest_path=manifest_path)
            export_csv_fn(conn, dbt_summary, warnings_csv_path)
    write_atomic_fn(output_path, markdown)
    logger.info("health_report_written", extra={"path": str(output_path)})
    return output_path


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for ``tt-health-report``."""
    parser = argparse.ArgumentParser(
        description=(
            "Generate a readable Markdown report of pipeline failures, LIVE "
            "matches, dbt warnings, and pending manual items."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Output Markdown path (default: {DEFAULT_OUTPUT_PATH})",
    )
    parser.add_argument(
        "--run-results",
        type=Path,
        default=DEFAULT_RUN_RESULTS_PATH,
        help=f"Path to dbt run_results.json (default: {DEFAULT_RUN_RESULTS_PATH})",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help=f"Path to dbt manifest.json (default: {DEFAULT_MANIFEST_PATH})",
    )
    parser.add_argument(
        "--sponsors-csv",
        type=Path,
        default=DEFAULT_SPONSORS_CSV_PATH,
        help=(
            "Legacy fallback CSV path for event sponsors when corrections.* is "
            f"unavailable (default: {DEFAULT_SPONSORS_CSV_PATH})"
        ),
    )
    parser.add_argument(
        "--profiles-csv",
        type=Path,
        default=DEFAULT_PROFILES_CSV_PATH,
        help=(
            "Legacy fallback CSV path for player profiles when corrections.* is "
            f"unavailable (default: {DEFAULT_PROFILES_CSV_PATH})"
        ),
    )
    parser.add_argument(
        "--identity-review-csv",
        type=Path,
        default=DEFAULT_IDENTITY_REVIEW_CSV_PATH,
        help=(
            f"Path to player_identity_review.csv "
            f"(default: {DEFAULT_IDENTITY_REVIEW_CSV_PATH})"
        ),
    )
    parser.add_argument(
        "--warnings-csv",
        type=Path,
        default=DEFAULT_WARNINGS_CSV_PATH,
        help=(
            f"Path to non-identity dbt warnings CSV "
            f"(default: {DEFAULT_WARNINGS_CSV_PATH})"
        ),
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=DEFAULT_MAX_ROWS,
        help=f"Maximum rows shown per detail table (default: {DEFAULT_MAX_ROWS})",
    )
    parser.add_argument(
        "--max-sample-rows",
        type=int,
        default=DEFAULT_MAX_SAMPLE_ROWS,
        help=(
            f"Maximum failing/warning rows sampled per dbt test "
            f"(default: {DEFAULT_MAX_SAMPLE_ROWS})"
        ),
    )
    args = parser.parse_args(argv)
    if args.max_rows < 1:
        parser.error("--max-rows must be a positive integer")
    if args.max_sample_rows < 0:
        parser.error("--max-sample-rows must be 0 or greater")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-health-report``."""
    configure_fn = _resolve("configure_logging", configure_logging)
    parse_fn = _resolve("_parse_args", _parse_args)
    write_fn = _resolve("write_health_report", write_health_report)

    configure_fn()
    args = parse_fn(argv)
    write_fn(
        args.output,
        run_results_path=args.run_results,
        manifest_path=args.manifest,
        sponsors_csv_path=args.sponsors_csv,
        profiles_csv_path=args.profiles_csv,
        identity_review_csv_path=args.identity_review_csv,
        warnings_csv_path=args.warnings_csv,
        max_rows=args.max_rows,
        max_sample_rows=args.max_sample_rows,
    )
    return 0
