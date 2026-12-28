"""Generate a human-readable pipeline health report in ``logs/health-report.md``."""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import os
import re
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from psycopg import Connection, sql

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger

logger = get_logger(__name__)

DEFAULT_OUTPUT_PATH = project_root() / "logs" / "health-report.md"
DEFAULT_RUN_RESULTS_PATH = project_root() / "dbt" / "target" / "run_results.json"
DEFAULT_MANIFEST_PATH = project_root() / "dbt" / "target" / "manifest.json"
DEFAULT_SPONSORS_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "event_sponsors_manual.csv"
)
DEFAULT_PROFILES_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "player_profile_overrides.csv"
)
DEFAULT_IDENTITY_REVIEW_CSV_PATH = (
    project_root() / "logs" / "player_identity_review.csv"
)
DEFAULT_WARNINGS_CSV_PATH = project_root() / "logs" / "dbt_warnings.csv"
DEFAULT_WARNINGS_CSV_MAX_ROWS_PER_TEST = 1000
_IDENTITY_WARNING_NODES: frozenset[str] = frozenset(
    {
        "warn_int_player_identity_unmatched_candidates",
        "warn_int_player_identity_cross_league_candidates",
    }
)
DEFAULT_MAX_ROWS = 50
DEFAULT_MAX_SAMPLE_ROWS = 5
DEFAULT_ERROR_MAX_LEN = 160

INGEST_SOURCES: tuple[tuple[str, str], ...] = (
    ("WTT", "ingest_wtt"),
    ("TTBL", "ingest_ttbl"),
    ("TTBL Damen", "ingest_ttbl_damen"),
    ("T.League", "ingest_tleague"),
    ("ETTU", "ingest_ettu"),
    ("PL Superliga", "ingest_pl_superliga"),
    ("MLTT", "ingest_mltt"),
    ("JTTA", "ingest_jtta"),
    ("UK", "ingest_uk"),
    ("China", "ingest_china"),
    ("Sweden", "ingest_sweden"),
    ("ITTF Results", "ingest_results_ittf"),
    ("UTT", "ingest_utt"),
    ("Ukraine", "ingest_ukraine"),
    ("Russia", "ingest_russia"),
    ("Korea", "ingest_korea"),
    ("Spain", "ingest_spain"),
    ("Multi-Sport", "ingest_multisport"),
    ("Germany DM", "ingest_germany_dm"),
    ("USA", "ingest_usa"),
)

_NODE_PREFIXES: tuple[str, ...] = (
    "test.tt_stats.",
    "model.tt_stats.",
    "seed.tt_stats.",
    "snapshot.tt_stats.",
)
_SEVERITY_ORDER: dict[str, int] = {"error": 0, "fail": 1, "warn": 2}
_SENSITIVE_SAMPLE_COLUMNS: frozenset[str] = frozenset(
    {"dob", "date_of_birth", "birth_date", "birthdate"}
)
_TRAILING_HASH_RE = re.compile(r"\.[0-9a-f]{10}$")
_REF_RE = re.compile(r"ref\(\s*['\"]([^'\"]+)['\"]\s*\)")
_SOURCE_RE = re.compile(
    r"source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)"
)
_URL_RE = re.compile(r"https?://\S+")
_PIPE_ESCAPE_RE = re.compile(r"(\\*)\|")
_READONLY_SQL_START_RE = re.compile(r"^(?:select|with)(?:$|\s|\()", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FailedFetch:
    """One entity whose most recent ingestion attempt failed."""

    source: str
    endpoint: str
    entity_key: str
    http_status: int | None
    failure_count_7d: int | None
    last_failed_at: datetime | None
    retry_after: datetime | None
    error: str | None


@dataclass(frozen=True, slots=True)
class LiveMatch:
    """One WTT match payload currently saved with ``resultStatus = 'LIVE'``."""

    event_id: int
    event_name: str | None
    end_date: date | None
    document_code: str
    fetched_at: datetime | None
    in_pending_queue: bool | None


@dataclass(frozen=True, slots=True)
class DbtResultItem:
    """One warning, failure, or error entry from dbt ``run_results.json``."""

    status: str
    node: str
    failures: int | None
    message: str
    unique_id: str = ""
    summary: str = ""
    compiled_code: str | None = None
    compiled_path: str | None = None
    sample_columns: tuple[str, ...] = ()
    sample_rows: tuple[tuple[str, ...], ...] = ()
    sample_error: str | None = None


@dataclass(frozen=True, slots=True)
class DbtRunSummary:
    """Parsed summary of the latest local dbt run."""

    state: Literal["ok", "missing", "invalid"]
    generated_at: str | None = None
    passed: int = 0
    succeeded: int = 0
    warned: int = 0
    failed: int = 0
    errored: int = 0
    skipped: int = 0
    items: tuple[DbtResultItem, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class MissingSponsorEvent:
    """One WTT senior singles event with a null or blank ``table_sponsor``."""

    event_id: int
    start_date: date | None
    event_name: str
    senior_singles_matches: int
    in_manual_csv: bool | None


@dataclass(frozen=True, slots=True)
class BlankManualSponsorRow:
    """One event missing a ``table_sponsor`` in corrections or a legacy CSV."""

    event_id: str
    start_date: str
    event_name: str


@dataclass(frozen=True, slots=True)
class SeedPendingSummary:
    """Summary of pending manual edits in ``corrections.*`` or legacy CSVs."""

    sponsors_csv_exists: bool
    sponsors_total: int
    sponsors_event_ids: frozenset[int]
    sponsors_blank_rows: tuple[BlankManualSponsorRow, ...]
    sponsors_lock_present: bool
    profiles_csv_exists: bool
    profiles_total: int
    profiles_missing_any: int
    source: Literal["csv", "postgres"] = "csv"


@dataclass(frozen=True, slots=True)
class PendingIdentityReviewRow:
    """One filled row in ``logs/player_identity_review.csv`` (no DOB or notes)."""

    review_type: str
    decision: str
    manual_ittf_id: str
    source_system: str
    source_id: str
    source_name: str
    target_system: str
    target_id: str


@dataclass(frozen=True, slots=True)
class IdentityReviewSummary:
    """Summary of ``logs/player_identity_review.csv`` for the health report."""

    csv_exists: bool
    lock_present: bool
    wtt_rows: int = 0
    cross_league_rows: int = 0
    intra_league_rows: int = 0
    manual_lookup_rows: int = 0
    pending_entries: tuple[PendingIdentityReviewRow, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class HealthReportData:
    """All inputs rendered into ``logs/health-report.md``."""

    generated_at: datetime
    db_name: str
    active_failures: tuple[FailedFetch, ...]
    historical_failure_counts: dict[str, int]
    live_matches: tuple[LiveMatch, ...]
    dbt_summary: DbtRunSummary
    marts_available: bool
    missing_sponsor_events: tuple[MissingSponsorEvent, ...]
    seed_summary: SeedPendingSummary
    identity_review: IdentityReviewSummary | None = None


def _as_utc(value: datetime) -> datetime:
    """Normalize naive or offset-aware datetimes to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _fmt_int(value: int | None) -> str:
    """Format an integer with thousands separators, or ``-`` if None."""
    if value is None:
        return "-"
    return f"{value:,}"


def _fmt_ts(value: datetime | None) -> str:
    """Format a timestamp in UTC as ``YYYY-MM-DD HH:MM UTC``."""
    if value is None:
        return "-"
    return _as_utc(value).strftime("%Y-%m-%d %H:%M UTC")


def _fmt_retry_after(retry_after: datetime | None, now: datetime) -> str:
    """Format a cooldown retry timestamp relative to ``now``."""
    if retry_after is None:
        return "ready (older than 7d)"
    retry_utc = _as_utc(retry_after)
    now_utc = _as_utc(now)
    formatted = retry_utc.strftime("%Y-%m-%d %H:%M UTC")
    if retry_utc <= now_utc:
        return f"{formatted} (ready)"
    return formatted


def _md_cell(value: object, *, max_len: int | None = None) -> str:
    """Normalize a value into a safe single-line Markdown table cell."""
    if value is None:
        return "-"
    text = " ".join(str(value).split())
    if not text:
        return "-"
    if max_len is not None and len(text) > max_len:
        text = text[:max_len] if max_len <= 3 else text[: max_len - 3].rstrip() + "..."
    # Escape unescaped pipes after truncation; keep already-escaped \| intact.
    return _PIPE_ESCAPE_RE.sub(
        lambda m: m.group(1) + ("|" if len(m.group(1)) % 2 else "\\|"),
        text,
    )


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Render a GitHub-flavored Markdown table."""
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in headers) + " |"
    body_lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([header_line, sep_line, *body_lines])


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
                raw_compiled
                if isinstance(raw_compiled, str) and raw_compiled.strip()
                else None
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
            items.append(
                DbtResultItem(
                    status=status,
                    node=node,
                    failures=failures,
                    message=message,
                    unique_id=unique_id,
                    summary=summary,
                    compiled_code=compiled_code,
                    compiled_path=compiled_path,
                )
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


def read_seed_pending_summary(
    sponsors_csv: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv: Path = DEFAULT_PROFILES_CSV_PATH,
) -> SeedPendingSummary:
    """Inspect local seed CSVs for blank sponsor rows and missing player fields."""
    lock_path = sponsors_csv.parent / f".~lock.{sponsors_csv.name}#"
    sponsors_lock_present = lock_path.exists()

    sponsors_csv_exists = sponsors_csv.exists()
    sponsors_total = 0
    sponsor_ids: set[int] = set()
    blank_rows: list[BlankManualSponsorRow] = []

    if sponsors_csv_exists:
        with sponsors_csv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                raw_id = (row.get("event_id") or "").strip()
                if not raw_id:
                    continue
                sponsors_total += 1
                with contextlib.suppress(ValueError):
                    sponsor_ids.add(int(raw_id))
                if not (row.get("table_sponsor") or "").strip():
                    blank_rows.append(
                        BlankManualSponsorRow(
                            event_id=raw_id,
                            start_date=(row.get("start_date") or "").strip(),
                            event_name=(row.get("event_name") or "").strip(),
                        )
                    )

    profiles_csv_exists = profiles_csv.exists()
    profiles_total = 0
    profiles_missing_any = 0

    if profiles_csv_exists:
        with profiles_csv.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if not any((val or "").strip() for val in row.values()):
                    continue
                profiles_total += 1
                # Never read or copy dob or player names; count missing fields only.
                if (
                    not (row.get("hand") or "").strip()
                    or not (row.get("grip") or "").strip()
                    or not (row.get("style") or "").strip()
                ):
                    profiles_missing_any += 1

    return SeedPendingSummary(
        sponsors_csv_exists=sponsors_csv_exists,
        sponsors_total=sponsors_total,
        sponsors_event_ids=frozenset(sponsor_ids),
        sponsors_blank_rows=tuple(blank_rows),
        sponsors_lock_present=sponsors_lock_present,
        profiles_csv_exists=profiles_csv_exists,
        profiles_total=profiles_total,
        profiles_missing_any=profiles_missing_any,
    )


def read_identity_review_summary(
    review_csv: Path = DEFAULT_IDENTITY_REVIEW_CSV_PATH,
) -> IdentityReviewSummary:
    """Summarize ``logs/player_identity_review.csv`` without reading DOB or notes."""
    lo_lock = review_csv.parent / f".~lock.{review_csv.name}#"
    xl_lock = review_csv.parent / f"~${review_csv.name}"
    lock_present = lo_lock.exists() or xl_lock.exists()
    if not review_csv.exists():
        return IdentityReviewSummary(csv_exists=False, lock_present=lock_present)

    wtt_rows = 0
    cross_rows = 0
    intra_rows = 0
    lookup_rows = 0
    pending: list[PendingIdentityReviewRow] = []
    try:
        with review_csv.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or "review_type" not in reader.fieldnames:
                return IdentityReviewSummary(
                    csv_exists=True,
                    lock_present=lock_present,
                    error="missing review_type header column",
                )
            for row in reader:
                if not any((v or "").strip() for v in row.values()):
                    continue
                rtype = (row.get("review_type") or "").strip()
                if rtype == "wtt_match":
                    wtt_rows += 1
                elif rtype == "cross_league_match":
                    cross_rows += 1
                elif rtype == "intra_league_dup":
                    intra_rows += 1
                elif rtype == "manual_lookup":
                    lookup_rows += 1
                decision = (row.get("decision") or "").strip()
                manual_ittf_id = (row.get("manual_ittf_id") or "").strip()
                if decision or manual_ittf_id:
                    pending.append(
                        PendingIdentityReviewRow(
                            review_type=rtype,
                            decision=decision,
                            manual_ittf_id=manual_ittf_id,
                            source_system=(row.get("source_system") or "").strip(),
                            source_id=(row.get("source_id") or "").strip(),
                            source_name=(row.get("source_name") or "").strip(),
                            target_system=(row.get("target_system") or "").strip(),
                            target_id=(row.get("target_id") or "").strip(),
                        )
                    )
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        return IdentityReviewSummary(
            csv_exists=True,
            lock_present=lock_present,
            error=str(exc),
        )

    return IdentityReviewSummary(
        csv_exists=True,
        lock_present=lock_present,
        wtt_rows=wtt_rows,
        cross_league_rows=cross_rows,
        intra_league_rows=intra_rows,
        manual_lookup_rows=lookup_rows,
        pending_entries=tuple(pending),
    )


def _regclass_exists(conn: Connection[Any], qualified_name: str) -> bool:
    """Return True when the named relation exists in PostgreSQL."""
    row = conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL AS exists;",
        (qualified_name,),
    ).fetchone()
    if row is None:
        return False
    return bool(row["exists"])


def _fetch_active_failures(
    conn: Connection[Any],
    source_label: str,
    schema: str,
) -> tuple[list[FailedFetch], int]:
    """Fetch entities whose latest run failed, plus total historical failures."""
    runs_qualified = f"{schema}.ingest_runs"
    if not _regclass_exists(conn, runs_qualified):
        return [], 0

    runs_table = sql.Identifier(schema, "ingest_runs")
    hist_row = conn.execute(
        sql.SQL("SELECT COUNT(*) AS cnt FROM {} WHERE status = 'failed';").format(
            runs_table
        )
    ).fetchone()
    historical_count = int(hist_row["cnt"]) if hist_row is not None else 0

    has_cooldowns = _regclass_exists(conn, f"{schema}.ingest_run_cooldowns")
    suppress_recovered_wtt = schema == "ingest_wtt" and _regclass_exists(
        conn, "ingest_wtt.match_details_raw"
    )
    suppress_skipped_russia_wo = schema == "ingest_russia" and _regclass_exists(
        conn, "ingest_russia.fntr_schedules_raw"
    )
    if suppress_recovered_wtt:
        recovered_clause = sql.SQL(
            """
            AND NOT (
                l.endpoint = 'wtt_matchcentre'
                AND l.entity_key ~ '^[0-9]{1,18}:.+'
                AND EXISTS (
                    SELECT 1
                    FROM ingest_wtt.match_details_raw AS d
                    WHERE d.event_id = CASE
                            WHEN l.entity_key ~ '^[0-9]{1,18}:.+'
                            THEN split_part(l.entity_key, ':', 1)::bigint
                          END
                      AND d.document_code = substring(
                          l.entity_key FROM position(':' IN l.entity_key) + 1
                      )
                      AND d.http_status = 200
                      AND d.payload <> '{}'::jsonb
                      AND GREATEST(d.fetched_at, d.ingested_at) >= l.finished_at
                )
            )
            """
        )
    elif suppress_skipped_russia_wo:
        # Suppress permanently skipped FNTR whole-team walkover rubbers
        # excluded by migration 048 from ingest_russia.fntr_game_pages_pending.
        recovered_clause = sql.SQL(
            """
            AND NOT (
                l.endpoint = 'russia_fntr_game_page'
                AND l.entity_key ~ '^[1-9][0-9]{0,8}$'
                AND EXISTS (
                    SELECT 1
                    FROM ingest_russia.fntr_schedules_raw AS sr
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(sr.payload) = 'array' THEN sr.payload
                            ELSE '[]'::jsonb
                        END
                    ) AS elem (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(elem.value) = 'object'
                             AND jsonb_typeof(elem.value -> 'table') = 'object'
                             AND jsonb_typeof(
                                     elem.value -> 'table' -> 'sections'
                                 ) = 'array'
                                THEN elem.value -> 'table' -> 'sections'
                            ELSE '[]'::jsonb
                        END
                    ) AS sec (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(sec.value) = 'object'
                             AND jsonb_typeof(sec.value -> 'rounds') = 'array'
                                THEN sec.value -> 'rounds'
                            ELSE '[]'::jsonb
                        END
                    ) AS rnd (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(rnd.value) = 'object'
                             AND jsonb_typeof(rnd.value -> 'series') = 'array'
                                THEN rnd.value -> 'series'
                            ELSE '[]'::jsonb
                        END
                    ) AS ser (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(ser.value) = 'object'
                             AND (
                                 translate(
                                     lower(btrim(COALESCE(
                                         ser.value ->> 'score_a', ''
                                     ))),
                                     'ВПНЯТ',
                                     'впнят'
                                 ) IN ('в', 'п', 'wo', 'н/я', 'т.п.')
                                 OR translate(
                                     lower(btrim(COALESCE(
                                         ser.value ->> 'score_b', ''
                                     ))),
                                     'ВПНЯТ',
                                     'впнят'
                                 ) IN ('в', 'п', 'wo', 'н/я', 'т.п.')
                             )
                             AND jsonb_typeof(ser.value -> 'games') = 'array'
                                THEN ser.value -> 'games'
                            ELSE '[]'::jsonb
                        END
                    ) AS g (value)
                    WHERE sr.stage_type = 'final'
                      AND jsonb_typeof(g.value) = 'object'
                      AND btrim(COALESCE(g.value ->> 'id', '')) = l.entity_key
                )
            )
            """
        )
    else:
        recovered_clause = sql.SQL("")
    if has_cooldowns:
        cooldowns_table = sql.Identifier(schema, "ingest_run_cooldowns")
        query = sql.SQL(
            """
            WITH latest AS (
                SELECT DISTINCT ON (endpoint, entity_key)
                    endpoint,
                    entity_key,
                    status,
                    http_status,
                    error,
                    finished_at
                FROM {runs_table}
                ORDER BY endpoint, entity_key, finished_at DESC, run_id DESC
            )
            SELECT
                l.endpoint,
                l.entity_key,
                l.http_status,
                c.failure_count,
                l.finished_at AS last_failed_at,
                c.retry_after,
                l.error
            FROM latest AS l
            LEFT JOIN {cooldowns_table} AS c
                ON c.endpoint = l.endpoint
               AND c.entity_key = l.entity_key
            WHERE l.status = 'failed'
            {recovered_clause}
            ORDER BY l.finished_at DESC NULLS LAST, l.endpoint, l.entity_key;
            """
        ).format(
            runs_table=runs_table,
            cooldowns_table=cooldowns_table,
            recovered_clause=recovered_clause,
        )
    else:
        query = sql.SQL(
            """
            WITH latest AS (
                SELECT DISTINCT ON (endpoint, entity_key)
                    endpoint,
                    entity_key,
                    status,
                    http_status,
                    error,
                    finished_at
                FROM {runs_table}
                ORDER BY endpoint, entity_key, finished_at DESC, run_id DESC
            )
            SELECT
                l.endpoint,
                l.entity_key,
                l.http_status,
                NULL::integer AS failure_count,
                l.finished_at AS last_failed_at,
                NULL::timestamptz AS retry_after,
                l.error
            FROM latest AS l
            WHERE l.status = 'failed'
            {recovered_clause}
            ORDER BY l.finished_at DESC NULLS LAST, l.endpoint, l.entity_key;
            """
        ).format(runs_table=runs_table, recovered_clause=recovered_clause)

    rows = conn.execute(query).fetchall()
    failures = [
        FailedFetch(
            source=source_label,
            endpoint=str(r["endpoint"]),
            entity_key=str(r["entity_key"]),
            http_status=int(r["http_status"]) if r["http_status"] is not None else None,
            failure_count_7d=(
                int(r["failure_count"]) if r["failure_count"] is not None else None
            ),
            last_failed_at=r["last_failed_at"],
            retry_after=r["retry_after"],
            error=str(r["error"]) if r["error"] is not None else None,
        )
        for r in rows
    ]
    return failures, historical_count


def _fetch_live_matches(conn: Connection[Any]) -> list[LiveMatch]:
    """Return WTT match details still saved with ``resultStatus = 'LIVE'``."""
    if not _regclass_exists(conn, "ingest_wtt.match_details_raw"):
        return []

    has_events = _regclass_exists(conn, "ingest_wtt.events_latest")
    has_pending = _regclass_exists(conn, "ingest_wtt.match_details_pending")

    event_cols = (
        sql.SQL("e.event_name, e.end_date")
        if has_events
        else sql.SQL("NULL::text AS event_name, NULL::date AS end_date")
    )
    event_join = (
        sql.SQL("LEFT JOIN ingest_wtt.events_latest AS e ON e.event_id = m.event_id")
        if has_events
        else sql.SQL("")
    )
    pending_col = (
        sql.SQL("(p.event_id IS NOT NULL) AS in_pending_queue")
        if has_pending
        else sql.SQL("NULL::boolean AS in_pending_queue")
    )
    pending_join = (
        sql.SQL(
            """
            LEFT JOIN ingest_wtt.match_details_pending AS p
                ON p.event_id = m.event_id
               AND p.document_code = m.document_code
            """
        )
        if has_pending
        else sql.SQL("")
    )

    query = sql.SQL(
        """
        SELECT
            m.event_id,
            {event_cols},
            m.document_code,
            m.fetched_at,
            {pending_col}
        FROM ingest_wtt.match_details_raw AS m
        {event_join}
        {pending_join}
        WHERE m.payload ->> 'resultStatus' = 'LIVE'
          -- Matches partial index match_details_raw_non_official_idx.
          AND COALESCE(m.payload ->> 'resultStatus', '') <> 'OFFICIAL'
        ORDER BY m.fetched_at DESC NULLS LAST, m.event_id DESC, m.document_code;
        """
    ).format(
        event_cols=event_cols,
        pending_col=pending_col,
        event_join=event_join,
        pending_join=pending_join,
    )
    rows = conn.execute(query).fetchall()
    return [
        LiveMatch(
            event_id=int(r["event_id"]),
            event_name=str(r["event_name"]) if r["event_name"] is not None else None,
            end_date=r["end_date"],
            document_code=str(r["document_code"]),
            fetched_at=r["fetched_at"],
            in_pending_queue=(
                bool(r["in_pending_queue"])
                if r["in_pending_queue"] is not None
                else None
            ),
        )
        for r in rows
    ]


_HEALTH_PENDING_SPONSORS_DETAIL_QUERY = """
WITH senior_events AS (
    SELECT DISTINCT d.event_id
    FROM staging_wtt.stg_match_details AS d
    WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
      AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
),
missing_senior AS (
    SELECT
        e.source_event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM marts_wtt.dim_events AS e
    INNER JOIN senior_events AS s
        ON e.source_event_id = s.event_id
    LEFT JOIN corrections.event_sponsor AS c
        ON c.event_id = e.source_event_id
       AND c.status = 'active'
    WHERE c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
),
partial_overrides AS (
    SELECT
        c.event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM corrections.event_sponsor AS c
    LEFT JOIN marts_wtt.dim_events AS e
        ON e.source_event_id = c.event_id
    WHERE c.status = 'active'
      AND c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
)
SELECT DISTINCT event_id, start_date, event_name
FROM (
    SELECT * FROM missing_senior
    UNION
    SELECT * FROM partial_overrides
) AS pending
ORDER BY start_date DESC NULLS LAST, event_id DESC;
"""

_HEALTH_PENDING_SPONSORS_WITH_MART_QUERY = """
WITH senior_events AS (
    SELECT DISTINCT d.event_id
    FROM staging_wtt.stg_match_details AS d
    WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
      AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
    UNION
    SELECT DISTINCT e_m.source_event_id AS event_id
    FROM marts_wtt.fct_senior_singles_matches AS f
    INNER JOIN marts_wtt.dim_events AS e_m
        ON e_m.event_sk = f.event_sk
),
missing_senior AS (
    SELECT
        e.source_event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM marts_wtt.dim_events AS e
    INNER JOIN senior_events AS s
        ON e.source_event_id = s.event_id
    LEFT JOIN corrections.event_sponsor AS c
        ON c.event_id = e.source_event_id
       AND c.status = 'active'
    WHERE c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
),
partial_overrides AS (
    SELECT
        c.event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM corrections.event_sponsor AS c
    LEFT JOIN marts_wtt.dim_events AS e
        ON e.source_event_id = c.event_id
    WHERE c.status = 'active'
      AND c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
)
SELECT DISTINCT event_id, start_date, event_name
FROM (
    SELECT * FROM missing_senior
    UNION
    SELECT * FROM partial_overrides
) AS pending
ORDER BY start_date DESC NULLS LAST, event_id DESC;
"""


def _fetch_corrections_pending_summary(
    conn: Connection[Any],
) -> SeedPendingSummary | None:
    """Summarize pending sponsor and profile work from Postgres ``corrections.*``."""
    if not (
        _regclass_exists(conn, "corrections.event_sponsor")
        and _regclass_exists(conn, "corrections.player_profile")
    ):
        return None

    active_sponsor_rows = conn.execute(
        """
        SELECT event_id
        FROM corrections.event_sponsor
        WHERE status = 'active'
        ORDER BY event_id ASC;
        """
    ).fetchall()
    sponsor_ids = frozenset(int(r["event_id"]) for r in active_sponsor_rows)
    sponsors_total = len(sponsor_ids)

    blank_rows: list[BlankManualSponsorRow] = []
    has_dim_events = _regclass_exists(conn, "marts_wtt.dim_events")
    has_details = _regclass_exists(conn, "staging_wtt.stg_match_details")
    if has_dim_events and has_details:
        has_senior_mart = _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches")
        pending_query = (
            _HEALTH_PENDING_SPONSORS_WITH_MART_QUERY
            if has_senior_mart
            else _HEALTH_PENDING_SPONSORS_DETAIL_QUERY
        )
        pending_sponsor_rows = conn.execute(pending_query).fetchall()
        for r in pending_sponsor_rows:
            start_d = r["start_date"]
            blank_rows.append(
                BlankManualSponsorRow(
                    event_id=str(int(r["event_id"])),
                    start_date=start_d.isoformat() if start_d is not None else "",
                    event_name=str(r["event_name"] or ""),
                )
            )
    else:
        partial_rows = conn.execute(
            """
            SELECT event_id
            FROM corrections.event_sponsor
            WHERE status = 'active'
              AND table_sponsor IS NULL
            ORDER BY event_id ASC;
            """
        ).fetchall()
        for r in partial_rows:
            blank_rows.append(
                BlankManualSponsorRow(
                    event_id=str(int(r["event_id"])),
                    start_date="",
                    event_name="",
                )
            )

    if _regclass_exists(conn, "marts.dim_players"):
        prof_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (
                    WHERE hand IS NULL OR btrim(hand) = ''
                       OR grip IS NULL OR btrim(grip) = ''
                       OR style IS NULL OR btrim(style) = ''
                ) AS missing_any
            FROM marts.dim_players;
            """
        ).fetchone()
        profiles_total = int(prof_row["total"]) if prof_row is not None else 0
        profiles_missing_any = (
            int(prof_row["missing_any"]) if prof_row is not None else 0
        )
        profiles_available = True
    else:
        profiles_total = 0
        profiles_missing_any = 0
        profiles_available = False

    return SeedPendingSummary(
        sponsors_csv_exists=True,
        sponsors_total=sponsors_total,
        sponsors_event_ids=sponsor_ids,
        sponsors_blank_rows=tuple(blank_rows),
        sponsors_lock_present=False,
        profiles_csv_exists=profiles_available,
        profiles_total=profiles_total,
        profiles_missing_any=profiles_missing_any,
        source="postgres",
    )


def _fetch_missing_sponsor_events(
    conn: Connection[Any],
    manual_ids: frozenset[int] | None,
) -> tuple[bool, list[MissingSponsorEvent]]:
    """Return WTT senior singles events whose ``table_sponsor`` is missing."""
    has_events = _regclass_exists(conn, "marts_wtt.dim_events")
    has_matches = _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches")
    if not (has_events and has_matches):
        return False, []

    rows = conn.execute(
        """
        SELECT
            e.source_event_id::bigint AS event_id,
            e.start_date,
            e.event_name,
            COUNT(f.match_sk) AS senior_singles_matches
        FROM marts_wtt.dim_events AS e
        INNER JOIN marts_wtt.fct_senior_singles_matches AS f
            ON e.event_sk = f.event_sk
        WHERE e.table_sponsor IS NULL
           OR btrim(e.table_sponsor) = ''
        GROUP BY e.source_event_id, e.start_date, e.event_name
        ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC;
        """
    ).fetchall()
    events = [
        MissingSponsorEvent(
            event_id=int(r["event_id"]),
            start_date=r["start_date"],
            event_name=str(r["event_name"] or ""),
            senior_singles_matches=int(r["senior_singles_matches"]),
            in_manual_csv=(
                int(r["event_id"]) in manual_ids if manual_ids is not None else None
            ),
        )
        for r in rows
    ]
    return True, events


def _clean_readonly_select(compiled_code: str | None) -> str | None:
    """Return stripped SQL if it starts with ``SELECT`` or ``WITH``, else None."""
    if not compiled_code:
        return None
    stripped = compiled_code.strip().rstrip(";").strip()
    if not stripped:
        return None
    first_code_lines: list[str] = []
    for line in stripped.splitlines():
        line_str = line.strip()
        if not line_str or line_str.startswith("--"):
            continue
        first_code_lines.append(line_str)
        break
    if not first_code_lines:
        return None
    if not _READONLY_SQL_START_RE.match(first_code_lines[0]):
        return None
    return stripped


def _is_sensitive_column(col_name: str) -> bool:
    """Return True for birth-date columns (including aliased ``*_dob``)."""
    lowered = col_name.strip().lower()
    return (
        lowered in _SENSITIVE_SAMPLE_COLUMNS
        or lowered.endswith("_dob")
        or "birth_date" in lowered
        or "date_of_birth" in lowered
        or "birthdate" in lowered
    )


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


def _normalize_failure_reason(error: str | None, http_status: int | None) -> str:
    """Group noisy fetch error strings into a short human-readable bucket."""
    if error is None or not error.strip():
        return f"HTTP {http_status}" if http_status is not None else "Unknown error"
    text = " ".join(error.split())
    if text.startswith("HTTP request failed:") and http_status is not None:
        return f"HTTP {http_status}"
    if text.startswith("Response was not valid JSON"):
        return "Response was not valid JSON"
    cleaned = _URL_RE.sub("", text).strip(" :;-")
    if not cleaned:
        return f"HTTP {http_status}" if http_status is not None else "Request failed"
    if len(cleaned) > 80:
        return cleaned[:77].rstrip() + "..."
    return cleaned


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

    all_failures: list[FailedFetch] = []
    historical_counts: dict[str, int] = {}
    for source_label, schema in INGEST_SOURCES:
        src_failures, hist_count = _fetch_active_failures(conn, source_label, schema)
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

    live_matches = _fetch_live_matches(conn)
    dbt_summary = load_dbt_run_results(run_results_path, manifest_path=manifest_path)
    if dbt_summary.state == "ok" and max_sample_rows > 0 and dbt_summary.items:
        enriched_items: list[DbtResultItem] = []
        for item in dbt_summary.items:
            if item.status in ("fail", "warn") and item.compiled_code:
                cols, rows, err = _sample_dbt_test_rows(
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
    seed_summary = (
        _fetch_corrections_pending_summary(conn) if use_postgres_summary else None
    )
    if seed_summary is None:
        seed_summary = read_seed_pending_summary(sponsors_csv_path, profiles_csv_path)
    identity_review = read_identity_review_summary(identity_review_csv_path)
    manual_ids = (
        seed_summary.sponsors_event_ids if seed_summary.sponsors_csv_exists else None
    )
    marts_available, missing_sponsor_events = _fetch_missing_sponsor_events(
        conn, manual_ids
    )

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


def render_health_report(
    data: HealthReportData,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
) -> str:
    """Render collected pipeline health data into Markdown."""
    sections: list[str] = []

    sections.append(
        "\n".join(
            [
                "# Pipeline Health Report",
                "",
                f"- **Generated at**: {_fmt_ts(data.generated_at)}",
                f"- **Database**: `{_md_cell(data.db_name)}`",
            ]
        )
    )

    # 1. At a Glance
    total_active_failures = len(data.active_failures)
    wtt_active = sum(1 for f in data.active_failures if f.source == "WTT")
    ttbl_active = sum(1 for f in data.active_failures if f.source == "TTBL")
    damen_active = sum(1 for f in data.active_failures if f.source == "TTBL Damen")
    tleague_active = sum(1 for f in data.active_failures if f.source == "T.League")
    ettu_active = sum(1 for f in data.active_failures if f.source == "ETTU")
    pl_superliga_active = sum(
        1 for f in data.active_failures if f.source == "PL Superliga"
    )
    mltt_active = sum(1 for f in data.active_failures if f.source == "MLTT")
    jtta_active = sum(1 for f in data.active_failures if f.source == "JTTA")
    uk_active = sum(1 for f in data.active_failures if f.source == "UK")
    china_active = sum(1 for f in data.active_failures if f.source == "China")
    sweden_active = sum(1 for f in data.active_failures if f.source == "Sweden")
    results_ittf_active = sum(
        1 for f in data.active_failures if f.source == "ITTF Results"
    )
    utt_active = sum(1 for f in data.active_failures if f.source == "UTT")
    ukraine_active = sum(1 for f in data.active_failures if f.source == "Ukraine")
    russia_active = sum(1 for f in data.active_failures if f.source == "Russia")
    korea_active = sum(1 for f in data.active_failures if f.source == "Korea")
    spain_active = sum(1 for f in data.active_failures if f.source == "Spain")
    multisport_active = sum(
        1 for f in data.active_failures if f.source == "Multi-Sport"
    )
    germany_dm_active = sum(1 for f in data.active_failures if f.source == "Germany DM")
    usa_active = sum(1 for f in data.active_failures if f.source == "USA")
    total_live = len(data.live_matches)
    stuck_live = sum(1 for m in data.live_matches if m.in_pending_queue is False)

    dbt = data.dbt_summary
    if dbt.state == "missing":
        dbt_fail_count = "-"
        dbt_fail_status = "no run_results.json yet"
        dbt_warn_count = "-"
        dbt_warn_status = "no run_results.json yet"
    elif dbt.state == "invalid":
        dbt_fail_count = "-"
        dbt_fail_status = "unreadable run_results.json"
        dbt_warn_count = "-"
        dbt_warn_status = "unreadable run_results.json"
    else:
        fail_total = dbt.failed + dbt.errored
        dbt_fail_count = _fmt_int(fail_total)
        dbt_fail_status = "ok" if fail_total == 0 else "needs attention"
        dbt_warn_count = _fmt_int(dbt.warned)
        dbt_warn_status = "ok" if dbt.warned == 0 else "review warnings"

    if data.marts_available:
        missing_sp_count = _fmt_int(len(data.missing_sponsor_events))
        missing_sp_status = (
            "ok" if not data.missing_sponsor_events else "missing table_sponsor"
        )
    else:
        missing_sp_count = "-"
        missing_sp_status = "marts not built yet"

    seeds = data.seed_summary
    if seeds.sponsors_csv_exists:
        blank_sp_count = _fmt_int(len(seeds.sponsors_blank_rows))
        blank_sp_status = (
            "ok" if not seeds.sponsors_blank_rows else "needs manual entry"
        )
    else:
        blank_sp_count = "-"
        blank_sp_status = "CSV not found"

    live_status = "ok"
    if total_live > 0:
        if stuck_live > 0:
            live_status = f"{_fmt_int(stuck_live)} stuck (not queued)"
        else:
            live_status = "queued for retry"

    glance_rows = [
        [
            "Active failed fetches "
            "(WTT / TTBL / TTBL Damen / T.League / ETTU / PL Superliga / "
            "MLTT / JTTA / UK / China / Sweden / ITTF Results / UTT / "
            "Ukraine / Russia / Korea / Spain / Multi-Sport / Germany DM / "
            "USA)",
            (
                f"{_fmt_int(total_active_failures)} "
                f"({wtt_active} / {ttbl_active} / {damen_active} / "
                f"{tleague_active} / {ettu_active} / {pl_superliga_active} / "
                f"{mltt_active} / {jtta_active} / {uk_active} / "
                f"{china_active} / {sweden_active} / {results_ittf_active} / "
                f"{utt_active} / {ukraine_active} / {russia_active} / "
                f"{korea_active} / {spain_active} / {multisport_active} / "
                f"{germany_dm_active} / {usa_active})"
            ),
            "ok" if total_active_failures == 0 else "needs retry or check",
        ],
        [
            "Matches saved as `LIVE` (WTT)",
            _fmt_int(total_live),
            live_status,
        ],
        [
            "dbt test failures / errors",
            dbt_fail_count,
            dbt_fail_status,
        ],
        [
            "dbt test warnings",
            dbt_warn_count,
            dbt_warn_status,
        ],
        [
            "WTT senior events missing `table_sponsor`",
            missing_sp_count,
            missing_sp_status,
        ],
        [
            (
                "Pending `table_sponsor` rows (`corrections.event_sponsor`)"
                if seeds.source == "postgres"
                else "Blank `table_sponsor` rows in manual CSV"
            ),
            blank_sp_count,
            blank_sp_status,
        ],
    ]
    id_rev = data.identity_review
    if id_rev is not None:
        if not id_rev.csv_exists:
            glance_rows.append(
                [
                    "Flagged player identity pairs (WTT / cross-league / dup)",
                    "-",
                    "CSV not found",
                ]
            )
            glance_rows.append(
                [
                    "Unapplied edits in identity review CSV",
                    "-",
                    "CSV not found",
                ]
            )
        elif id_rev.error:
            glance_rows.append(
                [
                    "Flagged player identity pairs (WTT / cross-league / dup)",
                    "-",
                    "unreadable CSV",
                ]
            )
            glance_rows.append(
                [
                    "Unapplied edits in identity review CSV",
                    "-",
                    "unreadable CSV",
                ]
            )
        else:
            flagged_total = (
                id_rev.wtt_rows + id_rev.cross_league_rows + id_rev.intra_league_rows
            )
            glance_rows.append(
                [
                    "Flagged player identity pairs (WTT / cross-league / dup)",
                    (
                        f"{_fmt_int(flagged_total)} "
                        f"({id_rev.wtt_rows} / {id_rev.cross_league_rows} / "
                        f"{id_rev.intra_league_rows})"
                    ),
                    "ok" if flagged_total == 0 else "review CSV",
                ]
            )
            pending_count = len(id_rev.pending_entries)
            glance_rows.append(
                [
                    "Unapplied edits in identity review CSV",
                    _fmt_int(pending_count),
                    "ok" if pending_count == 0 else "run make player-identity-apply",
                ]
            )
    sections.append(
        "\n".join(
            [
                "## At a Glance",
                "",
                _md_table(["Check", "Count", "Status"], glance_rows),
            ]
        )
    )

    # 2. Active Failed Fetches
    wtt_hist = data.historical_failure_counts.get("WTT", 0)
    ttbl_hist = data.historical_failure_counts.get("TTBL", 0)
    damen_hist = data.historical_failure_counts.get("TTBL Damen", 0)
    tleague_hist = data.historical_failure_counts.get("T.League", 0)
    ettu_hist = data.historical_failure_counts.get("ETTU", 0)
    pl_superliga_hist = data.historical_failure_counts.get("PL Superliga", 0)
    mltt_hist = data.historical_failure_counts.get("MLTT", 0)
    jtta_hist = data.historical_failure_counts.get("JTTA", 0)
    uk_hist = data.historical_failure_counts.get("UK", 0)
    china_hist = data.historical_failure_counts.get("China", 0)
    sweden_hist = data.historical_failure_counts.get("Sweden", 0)
    results_ittf_hist = data.historical_failure_counts.get("ITTF Results", 0)
    utt_hist = data.historical_failure_counts.get("UTT", 0)
    ukraine_hist = data.historical_failure_counts.get("Ukraine", 0)
    russia_hist = data.historical_failure_counts.get("Russia", 0)
    korea_hist = data.historical_failure_counts.get("Korea", 0)
    spain_hist = data.historical_failure_counts.get("Spain", 0)
    multisport_hist = data.historical_failure_counts.get("Multi-Sport", 0)
    germany_dm_hist = data.historical_failure_counts.get("Germany DM", 0)
    usa_hist = data.historical_failure_counts.get("USA", 0)
    failure_lines = ["## Active Failed Fetches", ""]
    if not data.active_failures:
        failure_lines.append("No active failed fetches (latest attempt succeeded).")
    else:
        reason_counts = Counter(
            (f.source, f.endpoint, _normalize_failure_reason(f.error, f.http_status))
            for f in data.active_failures
        )
        grouped = sorted(
            reason_counts.items(),
            key=lambda kv: (-kv[1], kv[0][0], kv[0][1], kv[0][2]),
        )
        grouped_parts = [
            f"{count} x {_md_cell(src)} `{_md_cell(ep)}` ({_md_cell(reason)})"
            for (src, ep, reason), count in grouped
        ]
        failure_lines.append(f"- **Summary by issue:** {'; '.join(grouped_parts)}.")
        failure_lines.append("")

        shown_failures = data.active_failures[:max_rows]
        failure_rows = [
            [
                _md_cell(f.source),
                f"`{_md_cell(f.endpoint)}`",
                f"`{_md_cell(f.entity_key)}`",
                str(f.http_status) if f.http_status is not None else "-",
                _fmt_int(f.failure_count_7d),
                _fmt_ts(f.last_failed_at),
                _fmt_retry_after(f.retry_after, data.generated_at),
                _md_cell(f.error, max_len=DEFAULT_ERROR_MAX_LEN),
            ]
            for f in shown_failures
        ]
        failure_lines.append(
            _md_table(
                [
                    "Source",
                    "Endpoint",
                    "Entity",
                    "HTTP",
                    "Fails (7d)",
                    "Last Failed (UTC)",
                    "Retry After (UTC)",
                    "Error",
                ],
                failure_rows,
            )
        )
        if len(data.active_failures) > max_rows:
            failure_lines.append("")
            failure_lines.append(
                f"_Showing {max_rows} of {len(data.active_failures)} active failures._"
            )
    failure_lines.append("")
    failure_lines.append(
        f"Historical failed attempts in `ingest_runs` (including recovered): "
        f"WTT {_fmt_int(wtt_hist)}, TTBL {_fmt_int(ttbl_hist)}, "
        f"TTBL Damen {_fmt_int(damen_hist)}, T.League {_fmt_int(tleague_hist)}, "
        f"ETTU {_fmt_int(ettu_hist)}, PL Superliga {_fmt_int(pl_superliga_hist)}, "
        f"MLTT {_fmt_int(mltt_hist)}, JTTA {_fmt_int(jtta_hist)}, "
        f"UK {_fmt_int(uk_hist)}, China {_fmt_int(china_hist)}, "
        f"Sweden {_fmt_int(sweden_hist)}, "
        f"ITTF Results {_fmt_int(results_ittf_hist)}, "
        f"UTT {_fmt_int(utt_hist)}, "
        f"Ukraine {_fmt_int(ukraine_hist)}, "
        f"Russia {_fmt_int(russia_hist)}, "
        f"Korea {_fmt_int(korea_hist)}, "
        f"Spain {_fmt_int(spain_hist)}, "
        f"Multi-Sport {_fmt_int(multisport_hist)}, "
        f"Germany DM {_fmt_int(germany_dm_hist)}, "
        f"USA {_fmt_int(usa_hist)}."
    )
    sections.append("\n".join(failure_lines))

    # 3. Matches Saved as LIVE
    live_lines = ["## Matches Saved as LIVE", ""]
    if not data.live_matches:
        live_lines.append("No matches currently saved with `resultStatus = 'LIVE'`.")
    else:
        shown_live = data.live_matches[:max_rows]
        live_rows: list[list[str]] = []
        for match in shown_live:
            if match.in_pending_queue is True:
                queue_label = "queued for retry"
            elif match.in_pending_queue is False:
                queue_label = "stuck"
            else:
                queue_label = "unknown"
            live_rows.append(
                [
                    str(match.event_id),
                    _md_cell(match.event_name),
                    match.end_date.isoformat() if match.end_date is not None else "-",
                    f"`{_md_cell(match.document_code)}`",
                    _fmt_ts(match.fetched_at),
                    queue_label,
                ]
            )
        live_lines.append(
            _md_table(
                [
                    "Event ID",
                    "Event",
                    "End Date",
                    "Document Code",
                    "Fetched (UTC)",
                    "Queue Status",
                ],
                live_rows,
            )
        )
        if len(data.live_matches) > max_rows:
            live_lines.append("")
            live_lines.append(
                f"_Showing {max_rows} of {len(data.live_matches)} LIVE matches._"
            )
    sections.append("\n".join(live_lines))

    # 4. Latest dbt Run Results
    dbt_lines = ["## Latest dbt Run Results", ""]
    if dbt.state == "missing":
        dbt_lines.append(
            "No `dbt/target/run_results.json` found. "
            "Run `make dbt-build` to generate it."
        )
    elif dbt.state == "invalid":
        dbt_lines.append(
            f"Could not read `dbt/target/run_results.json`: {_md_cell(dbt.error)}."
        )
    else:
        gen_str = _md_cell(dbt.generated_at)
        dbt_lines.append(
            f"- **Generated at**: `{gen_str}`\n"
            f"- **Totals**: {_fmt_int(dbt.passed)} passed, "
            f"{_fmt_int(dbt.succeeded)} models ok, "
            f"{_fmt_int(dbt.warned)} warnings, "
            f"{_fmt_int(dbt.failed)} failed, "
            f"{_fmt_int(dbt.errored)} errors, "
            f"{_fmt_int(dbt.skipped)} skipped."
        )
        dbt_lines.append("")
        if not dbt.items:
            dbt_lines.append("All dbt tests passed with zero warnings.")
        else:
            shown_items = dbt.items[:max_rows]
            dbt_rows = [
                [
                    _md_cell(item.status),
                    f"`{_md_cell(item.node)}`",
                    _fmt_int(item.failures),
                    _md_cell(
                        item.summary or item.message,
                        max_len=DEFAULT_ERROR_MAX_LEN,
                    ),
                ]
                for item in shown_items
            ]
            dbt_lines.append(_md_table(["Status", "Test", "Rows", "Summary"], dbt_rows))
            dbt_lines.append("")
            dbt_lines.append(
                "_Full non-identity warning/failure rows: `logs/dbt_warnings.csv` "
                "(player-identity candidates live in "
                "`logs/player_identity_review.csv`)._"
            )
            if len(dbt.items) > max_rows:
                dbt_lines.append("")
                dbt_lines.append(
                    f"_Showing {max_rows} of {len(dbt.items)} dbt warnings/failures._"
                )
            for item in shown_items:
                has_detail = bool(
                    item.sample_rows
                    or item.sample_error
                    or item.compiled_path
                    or (item.unique_id and item.unique_id != item.node)
                    or item.status in ("fail", "error", "warn")
                )
                if not has_detail:
                    continue
                rows_label = (
                    f"{_fmt_int(item.failures)} rows"
                    if item.failures is not None
                    else "no row count"
                )
                dbt_lines.append("")
                dbt_lines.append(
                    f"### Details: `{_md_cell(item.node)}` "
                    f"({_md_cell(item.status)}, {rows_label})"
                )
                dbt_lines.append("")
                node_id_display = _md_cell(item.unique_id or item.node)
                dbt_lines.append(f"- **Node ID:** `{node_id_display}`")
                if item.compiled_path:
                    dbt_lines.append(
                        f"- **Compiled SQL:** `{_md_cell(item.compiled_path)}`"
                    )
                summary_norm = _md_cell(item.summary)
                message_norm = _md_cell(item.message)
                if item.message.strip() and (
                    item.status == "error" or summary_norm != message_norm
                ):
                    dbt_lines.append(
                        "- **Message:** "
                        + _md_cell(item.message, max_len=DEFAULT_ERROR_MAX_LEN)
                    )
                if item.sample_error:
                    dbt_lines.append(
                        "- **Sample rows:** unavailable ("
                        + _md_cell(item.sample_error, max_len=DEFAULT_ERROR_MAX_LEN)
                        + ")."
                    )
                elif item.sample_rows:
                    dbt_lines.append("")
                    dbt_lines.append(
                        _md_table(
                            [_md_cell(col) for col in item.sample_columns],
                            [
                                [_md_cell(cell) for cell in row]
                                for row in item.sample_rows
                            ],
                        )
                    )
                    if item.failures is not None and item.failures > len(
                        item.sample_rows
                    ):
                        dbt_lines.append("")
                        dbt_lines.append(
                            f"_Showing {len(item.sample_rows)} of "
                            f"{_fmt_int(item.failures)} matching rows._"
                        )
    sections.append("\n".join(dbt_lines))

    # 5. Pending Manual Items
    manual_lines = ["## Pending Manual Items", ""]
    manual_lines.append("### WTT Senior Singles Events Missing Table Sponsor")
    manual_lines.append("")
    if not data.marts_available:
        manual_lines.append(
            "Skipped (`marts_wtt.dim_events` or "
            "`marts_wtt.fct_senior_singles_matches` not built yet)."
        )
    elif not data.missing_sponsor_events:
        manual_lines.append(
            "All WTT events with senior singles matches have a `table_sponsor`."
        )
    else:
        shown_missing = data.missing_sponsor_events[:max_rows]
        missing_rows: list[list[str]] = []
        for ev in shown_missing:
            if ev.in_manual_csv is True:
                in_csv_str = "yes"
            elif ev.in_manual_csv is False:
                in_csv_str = "no"
            else:
                in_csv_str = "unknown"
            missing_rows.append(
                [
                    str(ev.event_id),
                    ev.start_date.isoformat() if ev.start_date is not None else "-",
                    _md_cell(ev.event_name),
                    _fmt_int(ev.senior_singles_matches),
                    in_csv_str,
                ]
            )
        manual_lines.append(
            _md_table(
                [
                    "Event ID",
                    "Start Date",
                    "Event",
                    "Matches",
                    "In Corrections" if seeds.source == "postgres" else "In Manual CSV",
                ],
                missing_rows,
            )
        )
        if len(data.missing_sponsor_events) > max_rows:
            manual_lines.append("")
            manual_lines.append(
                f"_Showing {max_rows} of {len(data.missing_sponsor_events)} "
                f"events missing table sponsors._"
            )

    manual_lines.append("")
    if seeds.source == "postgres":
        manual_lines.append("### Event Sponsor Overrides (`corrections.event_sponsor`)")
    else:
        manual_lines.append("### Manual Sponsors CSV")
    manual_lines.append("")
    if seeds.sponsors_lock_present:
        manual_lines.append(
            "> **Note:** `.~lock.event_sponsors_manual.csv#` is present. "
            "Save and close the file in your spreadsheet app before syncing."
        )
        manual_lines.append("")

    if not seeds.sponsors_csv_exists:
        manual_lines.append("`dbt/seeds/event_sponsors_manual.csv` was not found.")
    elif not seeds.sponsors_blank_rows:
        if seeds.source == "postgres":
            manual_lines.append(
                "0 senior events missing `table_sponsor` "
                f"({_fmt_int(seeds.sponsors_total)} active rows in "
                "`corrections.event_sponsor`)."
            )
        else:
            manual_lines.append(
                f"0 blank `table_sponsor` rows "
                f"(out of {_fmt_int(seeds.sponsors_total)} total)."
            )
    else:
        shown_blank = seeds.sponsors_blank_rows[:max_rows]
        blank_table_rows = [
            [
                _md_cell(row.event_id),
                _md_cell(row.start_date),
                _md_cell(row.event_name),
            ]
            for row in shown_blank
        ]
        manual_lines.append(
            _md_table(["Event ID", "Start Date", "Event"], blank_table_rows)
        )
        if len(seeds.sponsors_blank_rows) > max_rows:
            manual_lines.append("")
            manual_lines.append(
                f"_Showing {max_rows} of {len(seeds.sponsors_blank_rows)} blank rows._"
            )

    manual_lines.append("")
    if seeds.source == "postgres":
        manual_lines.append(
            "### Player Profile Coverage "
            "(`marts.dim_players` + `corrections.player_profile`)"
        )
    else:
        manual_lines.append("### Player Profile Overrides CSV")
    manual_lines.append("")
    if not seeds.profiles_csv_exists:
        if seeds.source == "postgres":
            manual_lines.append("Skipped (`marts.dim_players` not built yet).")
        else:
            manual_lines.append(
                "`dbt/seeds/player_profile_overrides.csv` was not found."
            )
    elif seeds.source == "postgres":
        manual_lines.append(
            f"- {_fmt_int(seeds.profiles_missing_any)} of "
            f"{_fmt_int(seeds.profiles_total)} players still missing `hand`, "
            f"`grip`, or `style`."
        )
    else:
        manual_lines.append(
            f"- {_fmt_int(seeds.profiles_missing_any)} of "
            f"{_fmt_int(seeds.profiles_total)} rows still missing `hand`, "
            f"`grip`, or `style`."
        )

    if id_rev is not None:
        manual_lines.append("")
        manual_lines.append("### Player Identity Review CSV")
        manual_lines.append("")
        if id_rev.lock_present:
            manual_lines.append(
                "> **Note:** A spreadsheet lock file is present for "
                "`logs/player_identity_review.csv`. Save and close the file "
                "before syncing or applying."
            )
            manual_lines.append("")
        if not id_rev.csv_exists:
            manual_lines.append(
                "`logs/player_identity_review.csv` was not found. "
                "Run `make player-identity-review` to generate it."
            )
        elif id_rev.error:
            manual_lines.append(
                f"Could not read `logs/player_identity_review.csv`: "
                f"{_md_cell(id_rev.error)}."
            )
        else:
            flagged_total = (
                id_rev.wtt_rows + id_rev.cross_league_rows + id_rev.intra_league_rows
            )
            manual_lines.append(
                f"- **Flagged pairs:** {_fmt_int(flagged_total)} "
                f"({_fmt_int(id_rev.wtt_rows)} `wtt_match`, "
                f"{_fmt_int(id_rev.cross_league_rows)} `cross_league_match`, "
                f"{_fmt_int(id_rev.intra_league_rows)} `intra_league_dup`)."
            )
            manual_lines.append(
                f"- **Unmatched manual lookup anchors:** "
                f"{_fmt_int(id_rev.manual_lookup_rows)} `manual_lookup` rows."
            )
            manual_lines.append(
                f"- **Unapplied filled edits:** "
                f"{_fmt_int(len(id_rev.pending_entries))} rows with `decision` "
                "or `manual_ittf_id`."
            )
            if id_rev.pending_entries:
                manual_lines.append("")
                shown_pending = id_rev.pending_entries[:max_rows]
                pending_rows = [
                    [
                        f"`{_md_cell(p.review_type)}`",
                        _md_cell(p.decision),
                        _md_cell(p.manual_ittf_id),
                        _md_cell(
                            f"{p.source_system}:{p.source_id} ({p.source_name})"
                            if p.source_name
                            else f"{p.source_system}:{p.source_id}"
                        ),
                        _md_cell(
                            f"{p.target_system}:{p.target_id}"
                            if p.target_id
                            else p.target_system
                        ),
                    ]
                    for p in shown_pending
                ]
                manual_lines.append(
                    _md_table(
                        ["Type", "Decision", "Manual ITTF", "Source", "Target"],
                        pending_rows,
                    )
                )
                if len(id_rev.pending_entries) > max_rows:
                    manual_lines.append("")
                    manual_lines.append(
                        f"_Showing {max_rows} of "
                        f"{len(id_rev.pending_entries)} pending rows._"
                    )
                manual_lines.append("")
                manual_lines.append(
                    "Run `make player-identity-apply` (or add `FETCH_MISSING=1` "
                    "to fetch missing WTT IDs) and then `make dbt-build`."
                )

    sections.append("\n".join(manual_lines))

    return "\n\n".join(sections) + "\n"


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
    data = collect_health_report_data(
        conn,
        run_results_path=run_results_path,
        manifest_path=manifest_path,
        sponsors_csv_path=sponsors_csv_path,
        profiles_csv_path=profiles_csv_path,
        identity_review_csv_path=identity_review_csv_path,
        max_sample_rows=max_sample_rows,
        now=now,
    )
    return render_health_report(data, max_rows=max_rows)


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
    with get_connection() as conn:
        markdown = build_health_report_markdown(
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
            dbt_summary = load_dbt_run_results(
                run_results_path, manifest_path=manifest_path
            )
            export_dbt_warnings_csv(conn, dbt_summary, warnings_csv_path)
    _write_text_atomic(output_path, markdown)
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
    configure_logging()
    args = _parse_args(argv)
    write_health_report(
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


if __name__ == "__main__":
    raise SystemExit(main())
