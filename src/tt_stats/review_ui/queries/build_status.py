"""Warehouse build freshness banner state and failed-step inspection.

What this file owns:
- Computes `BuildFreshness` (`fetch_build_freshness`) for the persistent top
  status bar across all Review UI tabs.
- Inspects failed or errored dbt nodes from `dbt/target/run_results.json`
  (`load_build_errors`), re-running failed test SQL read-only to show whether a
  new correction already cleared the failure before the next `dbt build`.

Inputs & key design choices:
- Compares `corrections.change_log.changed_at` against
  `marts.mart_metadata.built_at_utc` to count unsynced edits per source.
- Detects partial `dbt build --select` runs from `run_results.json` and checks
  `CORE_REVIEW_RELATIONS` in PostgreSQL so views dropped by a mid-build
  `DROP ... CASCADE` failure are surfaced with a clear rebuild hint.
- Separates newly saved manual WTT IDs into "waiting for fetch" vs "bad ID"
  (`ingest_wtt.player_details_raw.received_count = 0`).
- Redacts sensitive columns (`dob`) to `"hidden"` whenever sampling failing
  test rows for the error panel.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.schema import CORRECTION_TABLES, DEFAULT_SNAPSHOT_PATH
from tt_stats.health_report import (
    DEFAULT_RUN_RESULTS_PATH,
    DbtRunSummary,
    _clean_readonly_select,
    _is_sensitive_column,
    load_dbt_manifest_info,
)
from tt_stats.review_ui.queries.common import (
    FALLBACK_REVIEW_SOURCES,
    _regclass_exists,
    _run_readonly_query,
    format_source_label,
)
from tt_stats.review_ui.queries.metadata import ReviewMetadata, _file_key, _FileKey

logger = get_logger(__name__)

# Relations the review UI or the website export reads. A failed dbt build can
# drop these views (DROP ... CASCADE on rebuilt parents) and then skip
# recreating them.
CORE_REVIEW_RELATIONS: tuple[str, ...] = (
    "intermediate.int_player_identity",
    "marts.dim_players",
    "marts.dim_events",
    "marts.fct_senior_singles_matches",
    "marts.fct_senior_singles_games",
)

BUILD_ERROR_FIX_KINDS: tuple[str, ...] = ("correction", "download", "code")
_BUILD_ERROR_ROW_LIMIT = 20
_BUILD_ERROR_SAMPLE_TIMEOUT_MS = "5000ms"
_FIX_COMMAND_RE = re.compile(r"^make [a-z0-9_\-]+(?: [A-Za-z0-9_=+\-.]+)*$")
_FIX_HINT_MAX = 500
_FAILED_NODE_STATUSES = frozenset({"fail", "error", "runtime error"})

_WTT_RELEVANT_TABLES = frozenset(
    {
        "event_sponsor",
        "wtt_match_score",
        "wtt_match_format",
        "wtt_match_player",
        "wtt_deduced_match",
        "wtt_player_alias",
        "player_identity",
        "player_profile",
        "dismissal",
        "snapshot",
    }
)
_LEAGUE_RELEVANT_TABLES = frozenset(
    {
        "league_match_score",
        "player_identity",
        "player_profile",
        "dismissal",
        "snapshot",
    }
)


@dataclass(frozen=True, slots=True)
class SourceFreshness:
    """Freshness state for one discovered data source."""

    source_system: str
    label: str
    covered_in_last_run: bool
    has_unsynced_changes: bool
    status: str  # "in_sync", "unsynced", "partial_build", "not_built"


@dataclass(frozen=True, slots=True)
class SnapshotStatus:
    """On-disk ``data/corrections/snapshot.json`` backup status."""

    path: Path
    exists: bool
    row_count: int | None = None
    updated_at_utc: datetime | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class FailedBuildNode:
    """One dbt node that failed or errored in the last ``run_results.json``."""

    name: str
    resource_type: str
    status: str
    failures: int | None


@dataclass(frozen=True, slots=True)
class BadManualWttId:
    """An active manual ITTF ID whose WTT fetch came back with no player."""

    ittf_id: str
    source_keys: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BuildFreshness:
    """Warehouse build freshness and pending-rebuild banner state."""

    built_at_utc: datetime | None
    last_edit_at_utc: datetime | None
    unsynced_change_count: int
    last_run_was_partial: bool
    dbt_run_generated_at: str | None
    sources: tuple[SourceFreshness, ...]
    unfetched_manual_wtt_ids: tuple[str, ...]
    snapshot: SnapshotStatus
    active_counts_by_table: dict[str, int]
    reverted_counts_by_table: dict[str, int]
    failed_build_nodes: tuple[FailedBuildNode, ...] = ()
    skipped_build_node_count: int = 0
    missing_core_relations: tuple[str, ...] = ()
    bad_manual_wtt_ids: tuple[BadManualWttId, ...] = ()

    @property
    def build_failed(self) -> bool:
        """Return True when the last dbt run failed or core views went missing."""
        return bool(self.failed_build_nodes) or (
            bool(self.missing_core_relations) and self.built_at_utc is not None
        )

    @property
    def bad_manual_wtt_id_set(self) -> frozenset[str]:
        return frozenset(b.ittf_id for b in self.bad_manual_wtt_ids)

    @property
    def flagged_manual_wtt_ids(self) -> frozenset[str]:
        """IDs whose rows get a pill: waiting for fetch, or wrong (fetch empty)."""
        return frozenset(self.unfetched_manual_wtt_ids) | self.bad_manual_wtt_id_set

    @property
    def needs_rebuild(self) -> bool:
        """Return True when corrections have unsynced edits or marts are unbuilt."""
        return (
            self.built_at_utc is None
            or self.unsynced_change_count > 0
            or self.last_run_was_partial
            or self.build_failed
        )

    @property
    def total_active_corrections(self) -> int:
        return sum(self.active_counts_by_table.values())


@dataclass(frozen=True, slots=True)
class RunResultsSummary:
    """The parts of ``dbt/target/run_results.json`` the banner needs."""

    generated_at: str | None = None
    attempted_models: frozenset[str] = frozenset()
    succeeded_models: frozenset[str] = frozenset()
    failed_nodes: tuple[FailedBuildNode, ...] = ()
    skipped_count: int = 0


def _read_snapshot_status(snapshot_path: Path) -> SnapshotStatus:
    if not snapshot_path.exists():
        return SnapshotStatus(path=snapshot_path, exists=False)
    try:
        stat = snapshot_path.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
        tables = payload.get("tables") if isinstance(payload, dict) else None
        total = (
            sum(len(rows) for rows in tables.values() if isinstance(rows, list))
            if isinstance(tables, dict)
            else None
        )
        return SnapshotStatus(
            path=snapshot_path,
            exists=True,
            row_count=total,
            updated_at_utc=mtime,
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return SnapshotStatus(path=snapshot_path, exists=True, error=str(exc))


def _node_short_name(unique_id: str) -> str:
    """``test.tt_stats.assert_x.abc123`` -> ``assert_x``; models keep the last part."""
    parts = unique_id.split(".")
    if parts[0] == "test" and len(parts) >= 4:
        return parts[2]
    return parts[-1] if parts else unique_id


def _load_run_results(run_results_path: Path) -> RunResultsSummary:
    """Parse ``run_results.json``; a missing or broken file is an empty summary."""
    if not run_results_path.exists():
        return RunResultsSummary()
    try:
        raw = json.loads(run_results_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return RunResultsSummary()
    if not isinstance(raw, dict):
        return RunResultsSummary()
    raw_meta = raw.get("metadata")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    raw_gen = meta.get("generated_at")
    gen_at = str(raw_gen) if isinstance(raw_gen, str) else None
    attempted: set[str] = set()
    succeeded: set[str] = set()
    failed: list[FailedBuildNode] = []
    skipped = 0
    results = raw.get("results")
    if isinstance(results, list):
        for entry in results:
            if not isinstance(entry, dict):
                continue
            uid = str(entry.get("unique_id") or "")
            status = str(entry.get("status") or "").lower()
            if status == "skipped":
                skipped += 1
            if status in _FAILED_NODE_STATUSES and uid:
                raw_failures = entry.get("failures")
                failed.append(
                    FailedBuildNode(
                        name=_node_short_name(uid),
                        resource_type=uid.split(".")[0],
                        status=status,
                        failures=(
                            raw_failures
                            if isinstance(raw_failures, int)
                            and not isinstance(raw_failures, bool)
                            else None
                        ),
                    )
                )
            if uid.startswith("model."):
                parts = uid.split(".")
                if len(parts) >= 3:
                    model_name = parts[-1]
                    attempted.add(model_name)
                    if status == "success":
                        succeeded.add(model_name)
    failed.sort(key=lambda n: (n.resource_type != "test", n.name))
    return RunResultsSummary(
        generated_at=gen_at,
        attempted_models=frozenset(attempted),
        succeeded_models=frozenset(succeeded),
        failed_nodes=tuple(failed),
        skipped_count=skipped,
    )


def _unrecognized_wtt_id_filter_sql(conn: Connection[Any]) -> sql.Composable:
    """SQL clauses excluding ITTF IDs already present in known WTT tables."""
    known_clauses: list[sql.Composable] = []
    if _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        known_clauses.append(
            sql.SQL(
                """
                AND NOT EXISTS (
                    SELECT 1 FROM intermediate_wtt.int_wtt_player_catalog AS w
                    WHERE w.ittf_id = pi.target_ittf_id
                )
                """
            )
        )
    if _regclass_exists(conn, "marts_wtt.dim_players"):
        known_clauses.append(
            sql.SQL(
                """
                AND NOT EXISTS (
                    SELECT 1 FROM marts_wtt.dim_players AS w
                    WHERE w.ittf_id = pi.target_ittf_id
                )
                """
            )
        )
    if _regclass_exists(conn, "ingest_wtt.player_directory_raw"):
        known_clauses.append(
            sql.SQL(
                """
                AND NOT EXISTS (
                    SELECT 1 FROM ingest_wtt.player_directory_raw AS d
                    WHERE d.player_id = CASE
                        WHEN pi.target_ittf_id ~ '^[1-9][0-9]{0,17}$'
                        THEN pi.target_ittf_id::bigint
                    END
                )
                """
            )
        )
    return sql.SQL("\n").join(known_clauses) if known_clauses else sql.SQL("")


def _fetch_bad_manual_wtt_ids(conn: Connection[Any]) -> tuple[BadManualWttId, ...]:
    """Active manual ITTF IDs whose fetch returned an empty WTT profile."""
    if not (
        _regclass_exists(conn, "corrections.player_identity")
        and _regclass_exists(conn, "ingest_wtt.player_details_raw")
    ):
        return ()
    mart_clause = _unrecognized_wtt_id_filter_sql(conn)
    rows = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT
                pi.target_ittf_id,
                pi.source_system || ':' || pi.source_player_id AS source_key
            FROM corrections.player_identity AS pi
            INNER JOIN ingest_wtt.player_details_raw AS r
                ON r.player_id = CASE
                    WHEN pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
                    THEN pi.target_ittf_id::bigint
                END
            WHERE pi.status = 'active'
              AND pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
              AND r.received_count = 0
              {mart_clause}
            ORDER BY pi.target_ittf_id, source_key;
            """
        ).format(mart_clause=mart_clause),
    )
    by_id: dict[str, list[str]] = {}
    for r in rows:
        by_id.setdefault(str(r["target_ittf_id"]), []).append(str(r["source_key"]))
    return tuple(
        BadManualWttId(ittf_id=k, source_keys=tuple(v)) for k, v in by_id.items()
    )


def _fetch_unfetched_manual_wtt_ids(conn: Connection[Any]) -> list[str]:
    """Active numeric WTT IDs waiting to be fetched on the next refresh-all."""
    if not (
        _regclass_exists(conn, "corrections.player_identity")
        and _regclass_exists(conn, "ingest_wtt.player_details_raw")
    ):
        return []
    wtt_mart_clause = _unrecognized_wtt_id_filter_sql(conn)
    rows = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT DISTINCT pi.target_ittf_id
            FROM corrections.player_identity AS pi
            WHERE pi.status = 'active'
              AND pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
              AND NOT EXISTS (
                  SELECT 1
                  FROM ingest_wtt.player_details_raw AS r
                  WHERE r.received_count > 0
                    AND r.player_id = CASE
                        WHEN pi.target_ittf_id ~ '^[1-9][0-9]{{0,17}}$'
                        THEN pi.target_ittf_id::bigint
                    END
              )
              {wtt_mart_clause}
            ORDER BY pi.target_ittf_id ASC;
            """
        ).format(wtt_mart_clause=wtt_mart_clause),
    )
    return [str(r["target_ittf_id"]) for r in rows]


def _fetch_missing_core_relations(conn: Connection[Any]) -> tuple[str, ...]:
    return tuple(r for r in CORE_REVIEW_RELATIONS if not _regclass_exists(conn, r))


def _fetch_correction_table_counts(
    conn: Connection[Any],
) -> tuple[dict[str, int], dict[str, int]]:
    active_counts: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    reverted_counts: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    for table in CORRECTION_TABLES:
        if not _regclass_exists(conn, f"corrections.{table}"):
            continue
        cnt_rows = _run_readonly_query(
            conn,
            sql.SQL(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'active') AS active_cnt,
                    COUNT(*) FILTER (WHERE status = 'reverted') AS reverted_cnt
                FROM {};
                """
            ).format(sql.Identifier("corrections", table)),
        )
        if cnt_rows:
            active_counts[table] = int(cnt_rows[0]["active_cnt"])
            reverted_counts[table] = int(cnt_rows[0]["reverted_cnt"])
    return active_counts, reverted_counts


def _fetch_change_log_freshness(
    conn: Connection[Any],
    built_at: datetime | None,
) -> tuple[datetime | None, int, dict[str, datetime]]:
    last_edit_at: datetime | None = None
    unsynced_count = 0
    latest_by_table: dict[str, datetime] = {}
    if not _regclass_exists(conn, "corrections.change_log"):
        return last_edit_at, unsynced_count, latest_by_table

    log_rows = _run_readonly_query(
        conn,
        """
        SELECT table_name, MAX(changed_at) AS max_changed_at
        FROM corrections.change_log
        GROUP BY table_name;
        """,
    )
    for r in log_rows:
        ts = r.get("max_changed_at")
        if isinstance(ts, datetime):
            utc_ts = ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)
            latest_by_table[str(r["table_name"])] = utc_ts
            if last_edit_at is None or utc_ts > last_edit_at:
                last_edit_at = utc_ts

    if built_at is not None:
        cnt = _run_readonly_query(
            conn,
            "SELECT COUNT(*) AS n FROM corrections.change_log WHERE changed_at > %s;",
            (built_at,),
        )
        unsynced_count = int(cnt[0]["n"]) if cnt else 0
    elif last_edit_at is not None:
        cnt = _run_readonly_query(
            conn,
            "SELECT COUNT(*) AS n FROM corrections.change_log;",
        )
        unsynced_count = int(cnt[0]["n"]) if cnt else 0
    return last_edit_at, unsynced_count, latest_by_table


def _build_source_freshness_list(
    sources: Sequence[str],
    *,
    built_at: datetime | None,
    latest_by_table: Mapping[str, datetime],
    run_summary: RunResultsSummary,
) -> tuple[tuple[SourceFreshness, ...], bool]:
    source_states: list[SourceFreshness] = []
    any_partial = False
    has_run_models = bool(run_summary.attempted_models)
    succeeded = run_summary.succeeded_models

    for src in sources:
        expected_model = f"{src}__dim_players"
        covered = not has_run_models or (expected_model in succeeded)
        if src == "wtt" and has_run_models:
            covered = covered and ("wtt__dim_events" in succeeded)
        if has_run_models and not covered:
            any_partial = True

        relevant_tables = (
            _WTT_RELEVANT_TABLES if src == "wtt" else _LEAGUE_RELEVANT_TABLES
        )
        src_unsynced = bool(
            built_at is not None
            and any(
                (tbl_ts := latest_by_table.get(tbl)) is not None and tbl_ts > built_at
                for tbl in relevant_tables
            )
        )

        if built_at is None:
            status = "not_built"
        elif src_unsynced:
            status = "unsynced"
        elif not covered:
            status = "partial_build"
        else:
            status = "in_sync"

        source_states.append(
            SourceFreshness(
                source_system=src,
                label=format_source_label(src),
                covered_in_last_run=covered,
                has_unsynced_changes=src_unsynced,
                status=status,
            )
        )
    return tuple(source_states), any_partial


def fetch_build_freshness(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> BuildFreshness:
    """Compute per-source freshness, unsynced edit counts, and snapshot status."""
    built_at: datetime | None = None
    if _regclass_exists(conn, "marts.mart_metadata"):
        rows = _run_readonly_query(
            conn,
            "SELECT built_at_utc FROM marts.mart_metadata LIMIT 1;",
        )
        if rows and isinstance(rows[0].get("built_at_utc"), datetime):
            ts = rows[0]["built_at_utc"]
            built_at = ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)

    active_counts, reverted_counts = _fetch_correction_table_counts(conn)
    last_edit_at, unsynced_count, latest_by_table = _fetch_change_log_freshness(
        conn, built_at
    )

    bad_ids = _fetch_bad_manual_wtt_ids(conn)
    bad_id_set = {b.ittf_id for b in bad_ids}
    unfetched_ids = [
        i for i in _fetch_unfetched_manual_wtt_ids(conn) if i not in bad_id_set
    ]

    run_summary = _load_run_results(run_results_path)
    sources = metadata.discovered_sources or FALLBACK_REVIEW_SOURCES
    source_states, any_partial = _build_source_freshness_list(
        sources,
        built_at=built_at,
        latest_by_table=latest_by_table,
        run_summary=run_summary,
    )

    return BuildFreshness(
        built_at_utc=built_at,
        last_edit_at_utc=last_edit_at,
        unsynced_change_count=unsynced_count,
        last_run_was_partial=any_partial,
        dbt_run_generated_at=run_summary.generated_at,
        sources=source_states,
        unfetched_manual_wtt_ids=tuple(unfetched_ids),
        snapshot=_read_snapshot_status(snapshot_path),
        active_counts_by_table=active_counts,
        reverted_counts_by_table=reverted_counts,
        failed_build_nodes=run_summary.failed_nodes,
        skipped_build_node_count=run_summary.skipped_count,
        missing_core_relations=_fetch_missing_core_relations(conn),
        bad_manual_wtt_ids=bad_ids,
    )


@dataclass(frozen=True, slots=True)
class BuildErrorFix:
    """What to do about a failed dbt step, from the test's ``meta.review_ui_fix``."""

    kind: str
    hint: str = ""
    table: str = ""
    command: str = ""


@dataclass(frozen=True, slots=True)
class BuildError:
    """One dbt test or model that failed or errored in the last build."""

    node: str
    unique_id: str
    resource_type: str
    status: str
    failures: int | None
    summary: str
    message: str
    file_path: str
    fix: BuildErrorFix
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    checked_now: bool = False
    check_error: str | None = None

    @property
    def fixed_since_build(self) -> bool:
        """The test SQL returns no rows now, so a rebuild should clear it."""
        return self.checked_now and not self.rows and self.check_error is None


_BUILD_FIX_CACHE: dict[_FileKey, dict[str, tuple[BuildErrorFix | None, str]]] = {}


def _parse_build_fix(meta: Mapping[str, Any]) -> BuildErrorFix | None:
    """Read and validate ``meta.review_ui_fix``; None when absent or invalid."""
    raw = meta.get("review_ui_fix")
    if not isinstance(raw, Mapping):
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in BUILD_ERROR_FIX_KINDS:
        return None
    hint = " ".join(str(raw.get("hint") or "").split())[:_FIX_HINT_MAX]
    table = str(raw.get("table") or "").strip().lower()
    if table not in CORRECTION_TABLES:
        table = ""
    command = " ".join(str(raw.get("command") or "").split())
    if not _FIX_COMMAND_RE.match(command):
        command = ""
    return BuildErrorFix(kind=kind, hint=hint, table=table, command=command)


def _build_fix_info(
    manifest_path: Path,
) -> dict[str, tuple[BuildErrorFix | None, str]]:
    """Map dbt unique_id -> (fix tag, source file path), cached per manifest."""
    key = _file_key(manifest_path)
    if key is not None and key in _BUILD_FIX_CACHE:
        return _BUILD_FIX_CACHE[key]
    nodes, _ = load_dbt_manifest_info(manifest_path)
    info: dict[str, tuple[BuildErrorFix | None, str]] = {}
    for uid, node in nodes.items():
        if node.get("resource_type") not in ("test", "model"):
            continue
        raw_cfg = node.get("config")
        cfg: Mapping[str, Any] = raw_cfg if isinstance(raw_cfg, Mapping) else {}
        raw_meta = cfg.get("meta")
        meta: Mapping[str, Any] = raw_meta if isinstance(raw_meta, Mapping) else {}
        if not meta and isinstance(node.get("meta"), Mapping):
            meta = node["meta"]
        raw_path = str(node.get("original_file_path") or "").strip()
        info[uid] = (_parse_build_fix(meta), f"dbt/{raw_path}" if raw_path else "")
    if key is not None:
        _BUILD_FIX_CACHE.clear()
        _BUILD_FIX_CACHE[key] = info
    return info


def _short_cell(value: object, max_len: int = 120) -> str:
    if value is None:
        return "-"
    text = " ".join(str(value).split())
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text or "-"


def _sample_failing_rows(
    conn: Connection[Any], compiled_code: str | None
) -> tuple[bool, tuple[str, ...], tuple[tuple[str, ...], ...], str | None]:
    """Re-run one failed test read-only; DOB columns are hidden."""
    cleaned = _clean_readonly_select(compiled_code)
    if cleaned is None:
        return False, (), (), None
    query = sql.SQL(
        "SELECT * FROM (\n{subquery}\n) AS _build_error LIMIT {lim};"
    ).format(subquery=sql.SQL(cleaned), lim=sql.Literal(_BUILD_ERROR_ROW_LIMIT))
    try:
        found = _run_readonly_query(
            conn, query, timeout_ms=_BUILD_ERROR_SAMPLE_TIMEOUT_MS
        )
    except psycopg.Error as exc:
        logger.warning("Build error re-check failed: %s", type(exc).__name__)
        return True, (), (), f"Could not re-run the test ({type(exc).__name__})."
    if not found:
        return True, (), (), None
    cols = tuple(str(c) for c in found[0])
    rows = tuple(
        tuple(
            "hidden" if _is_sensitive_column(c) else _short_cell(r.get(c)) for c in cols
        )
        for r in found
    )
    return True, cols, rows, None


def load_build_errors(
    conn: Connection[Any],
    dbt_summary: DbtRunSummary,
    manifest_path: Path,
) -> tuple[BuildError, ...]:
    """Failed and errored dbt steps from the last build, with failing rows now."""
    if dbt_summary.state != "ok":
        return ()
    failed = [i for i in dbt_summary.items if i.status in ("fail", "error")]
    if not failed:
        return ()
    fix_info = _build_fix_info(manifest_path)
    out: list[BuildError] = []
    for item in failed:
        tagged, file_path = fix_info.get(item.unique_id, (None, ""))
        resource_type = item.unique_id.split(".")[0] if item.unique_id else ""
        if tagged is not None:
            fix = tagged
        elif item.status == "error":
            fix = BuildErrorFix(
                kind="code",
                hint=(
                    "dbt could not run this step (SQL or setup error), so it "
                    "is not about your data. The message below says why."
                ),
            )
        else:
            fix = BuildErrorFix(kind="unknown")
        checked, cols, rows, err = (
            _sample_failing_rows(conn, item.compiled_code)
            if item.status == "fail"
            else (False, (), (), None)
        )
        out.append(
            BuildError(
                node=item.node,
                unique_id=item.unique_id,
                resource_type=resource_type,
                status=item.status,
                failures=item.failures,
                summary=item.summary,
                message=" ".join(item.message.split()),
                file_path=file_path,
                fix=fix,
                columns=cols,
                rows=rows,
                checked_now=checked,
                check_error=err,
            )
        )
    return tuple(out)
