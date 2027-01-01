"""dbt ``manifest.json`` and ``run_results.json`` parsers and row samplers.

This module turns raw dbt target JSON files into plain-English failure and
warning summaries, samples up to N matching rows in read-only transactions with
birth dates redacted, and exports non-identity warning rows to
``logs/dbt_warnings.csv``.
"""

from __future__ import annotations

import csv
import io
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.health_sections.formatting import (
    _clean_readonly_select,
    _is_sensitive_column,
    _md_cell,
)
from tt_stats.health_sections.models import (
    _IDENTITY_WARNING_NODES,
    _NODE_PREFIXES,
    _REF_RE,
    _SEVERITY_ORDER,
    _SOURCE_RE,
    _TRAILING_HASH_RE,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST,
    DEFAULT_WARNINGS_CSV_PATH,
    DbtResultItem,
    DbtRunSummary,
)

logger = get_logger("tt_stats.health_report")


# --- Manifest and run_results.json parsing ---


def _shorten_dbt_node(unique_id: str) -> str:
    """Strip common dbt prefixes and trailing schema-test hash from a node ID."""
    shortened = unique_id
    for prefix in _NODE_PREFIXES:
        if shortened.startswith(prefix):
            shortened = shortened[len(prefix) :]
            break
    return _TRAILING_HASH_RE.sub("", shortened)


def load_dbt_manifest_info(
    path: Path = DEFAULT_MANIFEST_PATH,
) -> tuple[dict[str, dict[str, Any]], frozenset[str]]:
    """Load dbt node metadata and seed names from ``manifest.json`` if present."""
    if not path.exists():
        return {}, frozenset()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}, frozenset()
    if not isinstance(raw, dict):
        return {}, frozenset()

    raw_nodes = raw.get("nodes")
    if not isinstance(raw_nodes, dict):
        return {}, frozenset()

    nodes: dict[str, dict[str, Any]] = {}
    seed_names: set[str] = set()
    for uid, node in raw_nodes.items():
        if not isinstance(uid, str) or not isinstance(node, dict):
            continue
        nodes[uid] = node
        if node.get("resource_type") == "seed":
            seed_name = node.get("name")
            if isinstance(seed_name, str) and seed_name.strip():
                seed_names.add(seed_name.strip())
    return nodes, frozenset(seed_names)


def _extract_leading_sql_comment(compiled_code: str | None) -> str:
    """Extract consecutive leading ``--`` comment lines from compiled SQL."""
    if not compiled_code:
        return ""
    comment_parts: list[str] = []
    started = False
    for line in compiled_code.splitlines():
        stripped = line.strip()
        if not stripped:
            if started:
                break
            continue
        if stripped.startswith("--"):
            started = True
            text = stripped[2:].strip()
            if text:
                comment_parts.append(text)
            continue
        break
    return " ".join(comment_parts)


def _extract_model_label(raw_expr: str | None) -> str:
    """Extract a readable model or source name from a dbt ref/source expression."""
    text = (raw_expr or "").strip()
    if not text:
        return ""
    ref_match = _REF_RE.search(text)
    if ref_match:
        return ref_match.group(1)
    source_match = _SOURCE_RE.search(text)
    if source_match:
        return f"{source_match.group(1)}.{source_match.group(2)}"
    return text


def _explain_dbt_item(
    status: str,
    node: str,
    message: str,
    compiled_code: str | None,
    manifest_node: Mapping[str, Any] | None,
    seed_names: frozenset[str],
) -> str:
    """Build a plain-English summary for one dbt warning, failure, or error."""
    if status == "error":
        cleaned_msg = " ".join(message.split())
        return cleaned_msg or "dbt compilation or execution error"

    if manifest_node is not None:
        raw_meta = manifest_node.get("test_metadata")
        if isinstance(raw_meta, Mapping):
            test_name = str(raw_meta.get("name") or "").strip()
            raw_kwargs = raw_meta.get("kwargs")
            kwargs = raw_kwargs if isinstance(raw_kwargs, Mapping) else {}
            model = _extract_model_label(str(kwargs.get("model") or ""))
            col = str(
                kwargs.get("column_name") or manifest_node.get("column_name") or ""
            ).strip()
            target = f"{model}.{col}" if model and col else (model or col or node)

            if test_name == "relationships":
                parent = _extract_model_label(str(kwargs.get("to") or ""))
                field = str(kwargs.get("field") or "").strip()
                parent_target = f"{parent}.{field}" if parent and field else parent
                base = f"Values in `{target}` are missing from `{parent_target}`"
                if parent in seed_names:
                    return f"{base} (check `dbt/seeds/{parent}.csv`)."
                return f"{base}."
            if test_name == "not_null":
                return f"NULL values found in `{target}`."
            if test_name == "unique":
                return f"Duplicate values found in `{target}`."
            if test_name == "accepted_values":
                vals = kwargs.get("values")
                if isinstance(vals, list) and 1 <= len(vals) <= 6:
                    allowed = ", ".join(str(v) for v in vals)
                    return f"Unexpected values in `{target}` (allowed: {allowed})."
                return f"Unexpected values in `{target}`."

        raw_desc = manifest_node.get("description")
        if isinstance(raw_desc, str) and raw_desc.strip():
            return " ".join(raw_desc.split())

    comment = _extract_leading_sql_comment(compiled_code)
    if comment:
        return comment

    return " ".join(message.split())


def load_dbt_run_results(
    path: Path = DEFAULT_RUN_RESULTS_PATH,
    *,
    manifest_path: Path | None = DEFAULT_MANIFEST_PATH,
) -> DbtRunSummary:
    """Read dbt ``run_results.json`` and return warning/failure details."""
    if not path.exists():
        return DbtRunSummary(state="missing")

    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return DbtRunSummary(state="invalid", error=str(exc))

    if not isinstance(raw_data, dict):
        return DbtRunSummary(
            state="invalid",
            error="run_results.json top-level JSON is not an object",
        )

    results = raw_data.get("results")
    if not isinstance(results, list):
        return DbtRunSummary(
            state="invalid",
            error="run_results.json is missing a 'results' list",
        )

    manifest_nodes: dict[str, dict[str, Any]] = {}
    seed_names: frozenset[str] = frozenset()
    if manifest_path is not None:
        manifest_nodes, seed_names = load_dbt_manifest_info(manifest_path)

    metadata = raw_data.get("metadata")
    generated_at: str | None = None
    if isinstance(metadata, dict):
        raw_gen = metadata.get("generated_at")
        if isinstance(raw_gen, str) and raw_gen.strip():
            generated_at = raw_gen.strip()

    passed = 0
    succeeded = 0
    warned = 0
    failed = 0
    errored = 0
    skipped = 0
    items: list[DbtResultItem] = []

    for entry in results:
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status") or "").strip().lower()
        if status == "pass":
            passed += 1
        elif status == "success":
            succeeded += 1
        elif status == "warn":
            warned += 1
        elif status == "fail":
            failed += 1
        elif status == "error":
            errored += 1
        elif status == "skipped":
            skipped += 1

        if status in _SEVERITY_ORDER:
            items.append(
                _build_dbt_result_item(entry, status, manifest_nodes, seed_names)
            )

    items.sort(key=lambda item: (_SEVERITY_ORDER.get(item.status, 99), item.node))
    return DbtRunSummary(
        state="ok",
        generated_at=generated_at,
        passed=passed,
        succeeded=succeeded,
        warned=warned,
        failed=failed,
        errored=errored,
        skipped=skipped,
        items=tuple(items),
    )


def _build_dbt_result_item(
    entry: Mapping[str, Any],
    status: str,
    manifest_nodes: Mapping[str, Mapping[str, Any]],
    seed_names: frozenset[str],
) -> DbtResultItem:
    """Convert one warning, failure, or error JSON dict into a DbtResultItem."""
    raw_failures = entry.get("failures")
    failures = (
        raw_failures
        if isinstance(raw_failures, int) and not isinstance(raw_failures, bool)
        else None
    )
    unique_id = str(entry.get("unique_id") or "unknown")
    node = _shorten_dbt_node(unique_id)
    message = str(entry.get("message") or "")
    manifest_node = manifest_nodes.get(unique_id)

    raw_compiled = entry.get("compiled_code")
    compiled_code: str | None = (
        raw_compiled if isinstance(raw_compiled, str) and raw_compiled.strip() else None
    )
    if compiled_code is None and manifest_node is not None:
        manifest_sql = manifest_node.get("compiled_code")
        if isinstance(manifest_sql, str) and manifest_sql.strip():
            compiled_code = manifest_sql

    compiled_path: str | None = None
    if manifest_node is not None:
        raw_path = manifest_node.get("compiled_path")
        if isinstance(raw_path, str) and raw_path.strip():
            cleaned_path = raw_path.strip()
            compiled_path = (
                f"dbt/{cleaned_path}"
                if cleaned_path.startswith("target/")
                else cleaned_path
            )

    summary = _explain_dbt_item(
        status,
        node,
        message,
        compiled_code,
        manifest_node,
        seed_names,
    )
    return DbtResultItem(
        status=status,
        node=node,
        failures=failures,
        message=message,
        unique_id=unique_id,
        summary=summary,
        compiled_code=compiled_code,
        compiled_path=compiled_path,
    )


# --- Read-only SQL sampling and dbt_warnings.csv export ---


def _is_identity_warning_item(item: DbtResultItem) -> bool:
    """Return True for dbt tests already exported to player_identity_review.csv."""
    if item.node in _IDENTITY_WARNING_NODES:
        return True
    return item.node.startswith("warn_int_") and item.node.endswith(
        "_players_possible_duplicates"
    )


def _fetch_dbt_test_rows_for_csv(
    conn: Connection[Any],
    compiled_code: str | None,
    *,
    row_limit: int = DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST,
) -> tuple[tuple[str, ...], list[dict[str, str]], str | None]:
    """Run a read-only query returning sanitized rows for ``dbt_warnings.csv``."""
    cleaned = _clean_readonly_select(compiled_code)
    if cleaned is None:
        return (), [], None
    query = sql.SQL(
        "SELECT * FROM (\n{subquery}\n) AS _health_csv LIMIT {limit};"
    ).format(
        subquery=sql.SQL(cleaned),
        limit=sql.Literal(int(row_limit)),
    )
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY;")
            conn.execute("SET LOCAL statement_timeout = '15000ms';")
            raw_rows = conn.execute(query).fetchall()
    except Exception as exc:
        return (), [], str(exc)

    if not raw_rows:
        return (), [], None
    cols = tuple(str(col) for col in raw_rows[0])
    out: list[dict[str, str]] = []
    for row in raw_rows:
        out.append(
            {
                col: (
                    "[redacted]"
                    if _is_sensitive_column(col)
                    else ""
                    if row.get(col) is None
                    else str(row.get(col))
                )
                for col in cols
            }
        )
    return cols, out, None


def export_dbt_warnings_csv(
    conn: Connection[Any],
    dbt_summary: DbtRunSummary,
    output_path: Path = DEFAULT_WARNINGS_CSV_PATH,
    *,
    max_rows_per_test: int = DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST,
) -> int:
    """Write non-identity dbt warning/failure rows to an Excel-friendly CSV."""
    lo_lock = output_path.parent / f".~lock.{output_path.name}#"
    xl_lock = output_path.parent / f"~${output_path.name}"
    if lo_lock.exists() or xl_lock.exists():
        logger.warning(
            "Skipping %s: spreadsheet lock file is present.", output_path.name
        )
        return 0

    records: list[dict[str, str]] = []
    extra_cols: list[str] = []
    seen_extra: set[str] = set()

    if dbt_summary.state == "ok":
        for item in dbt_summary.items:
            if item.status not in ("warn", "fail") or _is_identity_warning_item(item):
                continue
            cols, rows, err = _fetch_dbt_test_rows_for_csv(
                conn,
                item.compiled_code,
                row_limit=max_rows_per_test,
            )
            if err:
                records.append(
                    {
                        "warning_name": item.node,
                        "status": item.status,
                        "summary": f"Unavailable: {err}",
                    }
                )
                continue
            for col in cols:
                if col not in seen_extra and col not in (
                    "warning_name",
                    "status",
                    "summary",
                ):
                    seen_extra.add(col)
                    extra_cols.append(col)
            for row in rows:
                records.append(
                    {
                        "warning_name": item.node,
                        "status": item.status,
                        "summary": item.summary or item.message,
                        **{
                            k: v
                            for k, v in row.items()
                            if k not in ("warning_name", "status", "summary")
                        },
                    }
                )

    fieldnames = ["warning_name", "status", "summary", *extra_cols]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for rec in records:
        writer.writerow({k: rec.get(k, "") for k in fieldnames})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f".{output_path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_bytes(buf.getvalue().encode("utf-8-sig"))
        tmp_path.replace(output_path)
    except PermissionError:
        tmp_path.unlink(missing_ok=True)
        logger.warning(
            "Skipping %s: close it in Excel or LibreOffice and retry.", output_path.name
        )
        return 0
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    logger.info(
        "dbt_warnings_csv_written",
        extra={"path": str(output_path), "rows": len(records)},
    )
    return len(records)


def _sample_dbt_test_rows(
    conn: Connection[Any],
    compiled_code: str | None,
    *,
    sample_limit: int,
) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...], str | None]:
    """Run a read-only ``LIMIT`` sample of one failing/warning dbt test."""
    if sample_limit <= 0:
        return (), (), None
    cleaned = _clean_readonly_select(compiled_code)
    if cleaned is None:
        return (), (), None

    # Embed LIMIT with sql.Literal and pass no params so SQL LIKE '%' stays untouched.
    query = sql.SQL(
        "SELECT * FROM (\n{subquery}\n) AS _health_sample LIMIT {limit};"
    ).format(
        subquery=sql.SQL(cleaned),
        limit=sql.Literal(int(sample_limit)),
    )
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY;")
            conn.execute("SET LOCAL statement_timeout = '3000ms';")
            raw_rows = conn.execute(query).fetchall()
    except Exception as exc:
        return (), (), str(exc)

    if not raw_rows:
        return (), (), None

    raw_cols = tuple(str(col) for col in raw_rows[0])
    sanitized_rows = tuple(
        tuple(
            "[redacted]"
            if _is_sensitive_column(col)
            else _md_cell(row.get(col), max_len=120)
            for col in raw_cols
        )
        for row in raw_rows
    )
    return raw_cols, sanitized_rows, None
