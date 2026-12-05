"""Generate a human-readable pipeline health report in ``logs/health-report.md``."""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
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
DEFAULT_SPONSORS_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "event_sponsors_manual.csv"
)
DEFAULT_PROFILES_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "player_profile_overrides.csv"
)
DEFAULT_MAX_ROWS = 50
DEFAULT_ERROR_MAX_LEN = 160

INGEST_SOURCES: tuple[tuple[str, str], ...] = (
    ("WTT", "ingest_wtt"),
    ("TTBL", "ingest_ttbl"),
)

_NODE_PREFIXES: tuple[str, ...] = (
    "test.tt_stats.",
    "model.tt_stats.",
    "seed.tt_stats.",
    "snapshot.tt_stats.",
)
_SEVERITY_ORDER: dict[str, int] = {"error": 0, "fail": 1, "warn": 2}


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
    """One row in ``event_sponsors_manual.csv`` missing a ``table_sponsor``."""

    event_id: str
    start_date: str
    event_name: str


@dataclass(frozen=True, slots=True)
class SeedPendingSummary:
    """Summary of pending manual edits in local ``dbt/seeds/`` CSVs."""

    sponsors_csv_exists: bool
    sponsors_total: int
    sponsors_event_ids: frozenset[int]
    sponsors_blank_rows: tuple[BlankManualSponsorRow, ...]
    sponsors_lock_present: bool
    profiles_csv_exists: bool
    profiles_total: int
    profiles_missing_any: int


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
    # Escape pipes after truncation so a trailing backslash is never left alone.
    return text.replace("|", "\\|")


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Render a GitHub-flavored Markdown table."""
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in headers) + " |"
    body_lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([header_line, sep_line, *body_lines])


def _shorten_dbt_node(unique_id: str) -> str:
    """Strip common dbt ``tt_stats`` prefixes from a node unique_id."""
    for prefix in _NODE_PREFIXES:
        if unique_id.startswith(prefix):
            return unique_id[len(prefix) :]
    return unique_id


def load_dbt_run_results(path: Path = DEFAULT_RUN_RESULTS_PATH) -> DbtRunSummary:
    """Read dbt ``run_results.json`` and return warning/failure details."""
    if not path.exists():
        return DbtRunSummary(state="missing")

    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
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
            node = _shorten_dbt_node(str(entry.get("unique_id") or "unknown"))
            message = str(entry.get("message") or "")
            items.append(
                DbtResultItem(
                    status=status,
                    node=node,
                    failures=failures,
                    message=message,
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
            ORDER BY l.finished_at DESC NULLS LAST, l.endpoint, l.entity_key;
            """
        ).format(runs_table=runs_table, cooldowns_table=cooldowns_table)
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
                endpoint,
                entity_key,
                http_status,
                NULL::integer AS failure_count,
                finished_at AS last_failed_at,
                NULL::timestamptz AS retry_after,
                error
            FROM latest
            WHERE status = 'failed'
            ORDER BY finished_at DESC NULLS LAST, endpoint, entity_key;
            """
        ).format(runs_table=runs_table)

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


def collect_health_report_data(
    conn: Connection[Any],
    *,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    sponsors_csv_path: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv_path: Path = DEFAULT_PROFILES_CSV_PATH,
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
    dbt_summary = load_dbt_run_results(run_results_path)
    seed_summary = read_seed_pending_summary(sponsors_csv_path, profiles_csv_path)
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
            "Active failed fetches (WTT / TTBL)",
            f"{_fmt_int(total_active_failures)} ({wtt_active} / {ttbl_active})",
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
            "Blank `table_sponsor` rows in manual CSV",
            blank_sp_count,
            blank_sp_status,
        ],
    ]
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
    failure_lines = ["## Active Failed Fetches", ""]
    if not data.active_failures:
        failure_lines.append("No active failed fetches (latest attempt succeeded).")
    else:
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
        f"WTT {_fmt_int(wtt_hist)}, TTBL {_fmt_int(ttbl_hist)}."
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
                    _md_cell(item.message, max_len=DEFAULT_ERROR_MAX_LEN),
                ]
                for item in shown_items
            ]
            dbt_lines.append(_md_table(["Status", "Node", "Rows", "Message"], dbt_rows))
            if len(dbt.items) > max_rows:
                dbt_lines.append("")
                dbt_lines.append(
                    f"_Showing {max_rows} of {len(dbt.items)} dbt warnings/failures._"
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
                ["Event ID", "Start Date", "Event", "Matches", "In Manual CSV"],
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
    manual_lines.append("### Player Profile Overrides CSV")
    manual_lines.append("")
    if not seeds.profiles_csv_exists:
        manual_lines.append("`dbt/seeds/player_profile_overrides.csv` was not found.")
    else:
        manual_lines.append(
            f"- {_fmt_int(seeds.profiles_missing_any)} of "
            f"{_fmt_int(seeds.profiles_total)} rows still missing `hand`, "
            f"`grip`, or `style`."
        )

    sections.append("\n".join(manual_lines))

    return "\n\n".join(sections) + "\n"


def build_health_report_markdown(
    conn: Connection[Any],
    *,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    sponsors_csv_path: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv_path: Path = DEFAULT_PROFILES_CSV_PATH,
    max_rows: int = DEFAULT_MAX_ROWS,
    now: datetime | None = None,
) -> str:
    """Query Postgres and local files and render the health report Markdown."""
    data = collect_health_report_data(
        conn,
        run_results_path=run_results_path,
        sponsors_csv_path=sponsors_csv_path,
        profiles_csv_path=profiles_csv_path,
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
    sponsors_csv_path: Path = DEFAULT_SPONSORS_CSV_PATH,
    profiles_csv_path: Path = DEFAULT_PROFILES_CSV_PATH,
    max_rows: int = DEFAULT_MAX_ROWS,
    now: datetime | None = None,
) -> Path:
    """Build the pipeline health report and write it atomically to ``output_path``."""
    with get_connection() as conn:
        markdown = build_health_report_markdown(
            conn,
            run_results_path=run_results_path,
            sponsors_csv_path=sponsors_csv_path,
            profiles_csv_path=profiles_csv_path,
            max_rows=max_rows,
            now=now,
        )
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
        "--sponsors-csv",
        type=Path,
        default=DEFAULT_SPONSORS_CSV_PATH,
        help=(
            f"Path to event_sponsors_manual.csv (default: {DEFAULT_SPONSORS_CSV_PATH})"
        ),
    )
    parser.add_argument(
        "--profiles-csv",
        type=Path,
        default=DEFAULT_PROFILES_CSV_PATH,
        help=(
            f"Path to player_profile_overrides.csv "
            f"(default: {DEFAULT_PROFILES_CSV_PATH})"
        ),
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=DEFAULT_MAX_ROWS,
        help=f"Maximum rows shown per detail table (default: {DEFAULT_MAX_ROWS})",
    )
    args = parser.parse_args(argv)
    if args.max_rows < 1:
        parser.error("--max-rows must be a positive integer")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-health-report``."""
    configure_logging()
    args = _parse_args(argv)
    write_health_report(
        args.output,
        run_results_path=args.run_results,
        sponsors_csv_path=args.sponsors_csv,
        profiles_csv_path=args.profiles_csv,
        max_rows=args.max_rows,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
