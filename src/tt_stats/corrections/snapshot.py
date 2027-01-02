"""Atomic JSON snapshot export, transactional restore, and dbt reset guard."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from psycopg import Connection, sql
from psycopg.errors import CheckViolation, DataError, NotNullViolation, UniqueViolation
from psycopg.types.json import Jsonb

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.corrections.schema import (
    ALL_CORRECTIONS_TABLES,
    CHANGE_LOG_TABLE,
    CORRECTION_TABLES,
    CORRECTIONS_SCHEMA,
    DEFAULT_SNAPSHOT_PATH,
    SNAPSHOT_FORMAT_VERSION,
    CorrectionError,
    CorrectionValidationError,
    SnapshotGuardError,
    TableSpec,
    get_table_spec,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ExportResult:
    """Summary of one ``snapshot.json`` export."""

    snapshot_path: Path
    table_counts: dict[str, int]
    change_log_count: int
    wrote_file: bool


@dataclass(frozen=True, slots=True)
class RestoreResult:
    """Summary of one ``snapshot.json`` restore into PostgreSQL."""

    snapshot_path: Path
    table_counts: dict[str, int]
    change_log_count: int
    total_restored_rows: int


@dataclass(frozen=True, slots=True)
class GuardResult:
    """Outcome of the pre-dbt corrections guard check."""

    status: str
    db_data_rows: int
    snapshot_data_rows: int
    synced_snapshot: bool


def _serialize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, datetime):
        utc_val = value.replace(tzinfo=UTC) if value.tzinfo is None else value
        return utc_val.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def _serialize_row(spec: TableSpec, row: Mapping[str, Any]) -> dict[str, Any]:
    return {col: _serialize_value(row.get(col)) for col in spec.columns}


def _deserialize_row(spec: TableSpec, raw: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise CorrectionValidationError(
            f"Snapshot row in table {spec.name!r} must be a JSON object."
        )
    out: dict[str, Any] = {}
    for col in spec.columns:
        val = raw.get(col)
        if val is None:
            out[col] = None
        elif col in spec.date_columns:
            if not isinstance(val, str):
                raise CorrectionValidationError(
                    f"Invalid date field {col!r} in snapshot table {spec.name!r}."
                )
            try:
                out[col] = date.fromisoformat(val)
            except ValueError:
                raise CorrectionValidationError(
                    f"Malformed ISO date in field {col!r} of snapshot table "
                    f"{spec.name!r}."
                ) from None
        elif col in spec.timestamp_columns:
            if not isinstance(val, str):
                raise CorrectionValidationError(
                    f"Invalid timestamp field {col!r} in snapshot table {spec.name!r}."
                )
            try:
                parsed = datetime.fromisoformat(val)
            except ValueError:
                raise CorrectionValidationError(
                    f"Malformed ISO timestamp in field {col!r} of snapshot table "
                    f"{spec.name!r}."
                ) from None
            out[col] = parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed
        elif col in spec.jsonb_columns:
            out[col] = Jsonb(val)
        else:
            out[col] = val
    return out


def _validate_change_log_dob_redaction(entries: Sequence[Any]) -> None:
    """Refuse snapshots whose change_log contains malformed entries or raw DOBs."""
    for idx, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise CorrectionValidationError(
                f"Snapshot change_log entry #{idx} must be a JSON object."
            )
        for field in ("before_row", "after_row"):
            blob = entry.get(field)
            if isinstance(blob, Mapping) and "dob" in blob:
                dob_val = blob["dob"]
                if dob_val is not None and dob_val != "[redacted]":
                    raise CorrectionValidationError(
                        f"Snapshot change_log entry #{idx} contains an unredacted "
                        f"DOB in {field}; refusing to load."
                    )


@contextlib.contextmanager
def _snapshot_file_lock(snapshot_path: Path) -> Iterator[None]:
    """Serialize snapshot reads/writes across processes using flock."""
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = snapshot_path.parent / f".{snapshot_path.name}.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _fsync_directory(directory: Path) -> None:
    """Best-effort fsync of the parent directory after atomic rename."""
    dir_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    """Atomically write owner-only UTF-8 LF JSON with fsync + replace."""
    data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    fd_closed = False
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd_closed = True
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
        _fsync_directory(path.parent)
    except Exception:
        if not fd_closed:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise


def _corrections_schema_ready(conn: Connection[Any]) -> bool:
    row = conn.execute(
        """
        SELECT
            to_regclass('corrections.player_identity') IS NOT NULL
            AND to_regclass('corrections.change_log') IS NOT NULL AS ready;
        """
    ).fetchone()
    return bool(row and row["ready"])


def _fetch_consistent_snapshot_data(
    conn: Connection[Any],
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Read all corrections tables and change_log in one REPEATABLE READ snapshot."""
    tables_data: dict[str, list[dict[str, Any]]] = {}
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;")
        for table_name in CORRECTION_TABLES:
            spec = get_table_spec(table_name)
            query = sql.SQL("SELECT {cols} FROM {tbl} ORDER BY {id_col} ASC;").format(
                cols=sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns),
                tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name),
                id_col=sql.Identifier(spec.id_column),
            )
            rows = conn.execute(query).fetchall()
            tables_data[table_name] = [_serialize_row(spec, r) for r in rows]

        log_spec = get_table_spec(CHANGE_LOG_TABLE, allow_change_log=True)
        log_query = sql.SQL("SELECT {cols} FROM {tbl} ORDER BY {id_col} ASC;").format(
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in log_spec.columns),
            tbl=sql.Identifier(CORRECTIONS_SCHEMA, CHANGE_LOG_TABLE),
            id_col=sql.Identifier(log_spec.id_column),
        )
        log_rows = conn.execute(log_query).fetchall()
        change_log_data = [_serialize_row(log_spec, r) for r in log_rows]

    return tables_data, change_log_data


def _read_snapshot_file(snapshot_path: Path) -> dict[str, Any]:
    """Load and structurally validate ``snapshot.json``."""
    try:
        raw_text = snapshot_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotGuardError(
            f"Could not read or parse snapshot {snapshot_path}: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise SnapshotGuardError(
            f"Snapshot {snapshot_path} top-level must be an object."
        )
    version = data.get("format_version")
    if version != SNAPSHOT_FORMAT_VERSION:
        raise SnapshotGuardError(
            f"Unsupported snapshot format_version {version!r} in {snapshot_path} "
            f"(expected {SNAPSHOT_FORMAT_VERSION})."
        )
    tables = data.get("tables")
    if not isinstance(tables, dict):
        raise SnapshotGuardError(
            f"Snapshot {snapshot_path} is missing 'tables' object."
        )
    missing_tables = [t for t in CORRECTION_TABLES if t not in tables]
    if missing_tables:
        missing_str = ", ".join(missing_tables)
        raise SnapshotGuardError(
            f"Snapshot {snapshot_path} is missing table(s): {missing_str}."
        )
    for table_name in CORRECTION_TABLES:
        if not isinstance(tables[table_name], list):
            raise SnapshotGuardError(
                f"Snapshot {snapshot_path} table {table_name!r} must be a list."
            )
    change_log = data.get("change_log")
    if not isinstance(change_log, list):
        raise SnapshotGuardError(
            f"Snapshot {snapshot_path} is missing 'change_log' list."
        )
    _validate_change_log_dob_redaction(change_log)
    return data


def _snapshot_semantic_body(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return snapshot content excluding ``exported_at_utc`` for drift checks."""
    return {
        "format_version": data.get("format_version"),
        "tables": data.get("tables"),
        "change_log": data.get("change_log"),
    }


def _tip_entry_from_list(
    entries: Sequence[Mapping[str, Any]],
) -> tuple[int, Mapping[str, Any] | None]:
    max_id = 0
    tip: Mapping[str, Any] | None = None
    for entry in entries:
        raw_id = entry.get("log_id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > max_id:
            max_id = raw_id
            tip = entry
    return max_id, tip


def _tip_fingerprint(entry: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("log_id"),
        entry.get("table_name"),
        entry.get("action"),
        entry.get("row_key"),
        _serialize_value(entry.get("changed_at")),
    )


def _export_snapshot_unlocked(
    conn: Connection[Any],
    snapshot_path: Path,
    *,
    force_write: bool = False,
) -> ExportResult:
    """Export snapshot while the caller already holds ``_snapshot_file_lock``."""
    wrote_file = True
    tables_data, change_log_data = _fetch_consistent_snapshot_data(conn)
    table_counts = {name: len(rows) for name, rows in tables_data.items()}
    counts = {**table_counts, CHANGE_LOG_TABLE: len(change_log_data)}
    payload: dict[str, Any] = {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "exported_at_utc": datetime.now(tz=UTC).isoformat(),
        "counts": counts,
        "tables": tables_data,
        "change_log": change_log_data,
    }

    if not force_write and snapshot_path.exists():
        try:
            existing = _read_snapshot_file(snapshot_path)
        except (SnapshotGuardError, CorrectionValidationError):
            existing = None
        if existing is not None and _snapshot_semantic_body(
            existing
        ) == _snapshot_semantic_body(payload):
            wrote_file = False

    if wrote_file:
        _write_json_atomic(snapshot_path, payload)
    elif snapshot_path.exists() and (snapshot_path.stat().st_mode & 0o777) != 0o600:
        # Enforce strict owner-only permissions even on no-op exports.
        snapshot_path.chmod(0o600)

    logger.info(
        "corrections_snapshot_exported",
        extra={
            "path": str(snapshot_path),
            "total_rows": sum(table_counts.values()),
            "change_log_rows": len(change_log_data),
            "wrote_file": wrote_file,
        },
    )
    return ExportResult(
        snapshot_path=snapshot_path,
        table_counts=table_counts,
        change_log_count=len(change_log_data),
        wrote_file=wrote_file,
    )


def export_snapshot(
    conn: Connection[Any],
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    *,
    force_write: bool = False,
) -> ExportResult:
    """Export all ``corrections.*`` tables and ``change_log`` atomically to JSON.

    Reads PostgreSQL inside the cross-process file lock so two concurrent
    writers can never overwrite a newer snapshot with an older read.
    """
    if not _corrections_schema_ready(conn):
        raise SnapshotGuardError(
            "corrections schema does not exist yet; run `make db-migrate` first."
        )

    with _snapshot_file_lock(snapshot_path):
        return _export_snapshot_unlocked(
            conn,
            snapshot_path,
            force_write=force_write,
        )


def _reset_identity_sequence(conn: Connection[Any], spec: TableSpec) -> None:
    max_row = conn.execute(
        sql.SQL("SELECT max({id_col}) AS max_id FROM {tbl};").format(
            id_col=sql.Identifier(spec.id_column),
            tbl=sql.Identifier(CORRECTIONS_SCHEMA, spec.name),
        )
    ).fetchone()
    max_id = max_row["max_id"] if max_row else None
    qualified_table = f"{CORRECTIONS_SCHEMA}.{spec.name}"
    if max_id is None:
        conn.execute(
            "SELECT setval(pg_get_serial_sequence(%s, %s), 1, false);",
            (qualified_table, spec.id_column),
        )
    else:
        conn.execute(
            "SELECT setval(pg_get_serial_sequence(%s, %s), %s, true);",
            (qualified_table, spec.id_column, int(max_id)),
        )


def _count_all_tables_in_db(conn: Connection[Any]) -> tuple[int, int, int]:
    """Return ``(total_data_rows, change_log_rows, max_log_id)``."""
    data_total = 0
    for table_name in CORRECTION_TABLES:
        row = conn.execute(
            sql.SQL("SELECT count(*) AS cnt FROM {tbl};").format(
                tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name)
            )
        ).fetchone()
        if row:
            data_total += int(row["cnt"])

    log_row = conn.execute(
        sql.SQL(
            "SELECT count(*) AS cnt, coalesce(max(log_id), 0) AS max_id FROM {tbl};"
        ).format(tbl=sql.Identifier(CORRECTIONS_SCHEMA, CHANGE_LOG_TABLE))
    ).fetchone()
    log_count = int(log_row["cnt"]) if log_row else 0
    max_log_id = int(log_row["max_id"]) if log_row else 0
    return data_total, log_count, max_log_id


def restore_snapshot(
    conn: Connection[Any],
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    *,
    force: bool = False,
) -> RestoreResult:
    """Restore ``corrections.*`` tables + ``change_log`` in a single transaction."""
    if not snapshot_path.exists():
        raise SnapshotGuardError(f"Snapshot file not found: {snapshot_path}")
    if not _corrections_schema_ready(conn):
        raise SnapshotGuardError(
            "corrections schema does not exist yet; run `make db-migrate` first."
        )

    with _snapshot_file_lock(snapshot_path):
        if not snapshot_path.exists():
            raise SnapshotGuardError(f"Snapshot file not found: {snapshot_path}")
        snapshot = _read_snapshot_file(snapshot_path)
    tables_raw: Mapping[str, list[dict[str, Any]]] = snapshot["tables"]
    change_log_raw: list[dict[str, Any]] = snapshot["change_log"]

    table_counts: dict[str, int] = {}
    current_table = "corrections"
    try:
        with conn.transaction():
            existing_data, existing_logs, _ = _count_all_tables_in_db(conn)
            if (existing_data > 0 or existing_logs > 0) and not force:
                raise SnapshotGuardError(
                    f"corrections tables are not empty ({existing_data} correction "
                    f"rows, {existing_logs} log rows). Pass --force (or FORCE=1) to "
                    "replace them."
                )
            if existing_data > 0 or existing_logs > 0:
                conn.execute(
                    sql.SQL("TRUNCATE {tbls} RESTART IDENTITY;").format(
                        tbls=sql.SQL(", ").join(
                            sql.Identifier(CORRECTIONS_SCHEMA, t)
                            for t in ALL_CORRECTIONS_TABLES
                        )
                    )
                )

            conn.execute("SET LOCAL corrections.suppress_audit = 'on';")

            for table_name in CORRECTION_TABLES:
                current_table = table_name
                spec = get_table_spec(table_name)
                rows = tables_raw[table_name]
                insert_sql = sql.SQL(
                    "INSERT INTO {tbl} ({cols}) VALUES ({placeholders});"
                ).format(
                    tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name),
                    cols=sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns),
                    placeholders=sql.SQL(", ").join(
                        sql.Placeholder(c) for c in spec.columns
                    ),
                )
                for raw_row in rows:
                    conn.execute(insert_sql, _deserialize_row(spec, raw_row))
                _reset_identity_sequence(conn, spec)
                table_counts[table_name] = len(rows)

            current_table = CHANGE_LOG_TABLE
            log_spec = get_table_spec(CHANGE_LOG_TABLE, allow_change_log=True)
            log_insert_sql = sql.SQL(
                "INSERT INTO {tbl} ({cols}) VALUES ({placeholders});"
            ).format(
                tbl=sql.Identifier(CORRECTIONS_SCHEMA, CHANGE_LOG_TABLE),
                cols=sql.SQL(", ").join(sql.Identifier(c) for c in log_spec.columns),
                placeholders=sql.SQL(", ").join(
                    sql.Placeholder(c) for c in log_spec.columns
                ),
            )
            for raw_log in change_log_raw:
                conn.execute(log_insert_sql, _deserialize_row(log_spec, raw_log))
            _reset_identity_sequence(conn, log_spec)

            total_restored = sum(table_counts.values())
            conn.execute(
                """
                INSERT INTO corrections.change_log (
                    table_name,
                    correction_id,
                    action,
                    row_key,
                    before_row,
                    after_row,
                    note
                )
                VALUES (
                    'snapshot',
                    NULL,
                    'restore',
                    %s,
                    NULL,
                    %s,
                    %s
                );
                """,
                (
                    snapshot_path.name,
                    Jsonb(
                        {
                            "restored_rows": total_restored,
                            "restored_logs": len(change_log_raw),
                            "table_counts": table_counts,
                        }
                    ),
                    f"Restored {total_restored} corrections from {snapshot_path.name}",
                ),
            )
    except (CheckViolation, NotNullViolation, UniqueViolation, DataError) as exc:
        detail = exc.diag.constraint_name or exc.__class__.__name__
        raise SnapshotGuardError(
            f"Snapshot restore failed validation on table {current_table!r}: {detail}."
        ) from None

    logger.info(
        "corrections_snapshot_restored",
        extra={
            "path": str(snapshot_path),
            "restored_rows": total_restored,
            "restored_logs": len(change_log_raw),
            "forced": force,
        },
    )
    return RestoreResult(
        snapshot_path=snapshot_path,
        table_counts=table_counts,
        change_log_count=len(change_log_raw),
        total_restored_rows=total_restored,
    )


def _normalize_snapshot_rows_for_lineage(
    snap_tables: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, list[dict[str, Any]]]:
    """Backfill schema-default None for columns missing in older snapshots."""
    normalized: dict[str, list[dict[str, Any]]] = {}
    for table_name in CORRECTION_TABLES:
        spec = get_table_spec(table_name)
        normalized[table_name] = [
            {col: row.get(col) for col in spec.columns}
            for row in snap_tables.get(table_name, ())
        ]
    return normalized


def _verify_lineage_against_snapshot(
    db_tables: Mapping[str, list[dict[str, Any]]],
    db_logs: Sequence[Mapping[str, Any]],
    snapshot: Mapping[str, Any],
    snapshot_path: Path,
) -> bool:
    """Verify DB is a safe, monotonic descendant of ``snapshot``.

    Returns True when the only changes since ``snapshot`` are ``restore`` log
    entries (so sync logging can stay at INFO rather than WARNING).
    """
    snap_tables = _normalize_snapshot_rows_for_lineage(snapshot["tables"])
    snap_logs: Sequence[Mapping[str, Any]] = snapshot["change_log"]
    snap_max_log_id, snap_tip = _tip_entry_from_list(snap_logs)
    db_max_log_id, _ = _tip_entry_from_list(db_logs)

    if db_max_log_id < snap_max_log_id:
        raise SnapshotGuardError(
            f"Refusing to run dbt: database corrections log (max log_id="
            f"{db_max_log_id}) is behind {snapshot_path} (max log_id="
            f"{snap_max_log_id}). Restore with `make corrections-restore FORCE=1` "
            "or intentionally overwrite the snapshot with `make corrections-export`."
        )

    # Lineage check: snapshot tip entry must still exist identically in DB.
    if snap_tip is not None:
        db_by_log_id = {entry.get("log_id"): entry for entry in db_logs}
        db_match = db_by_log_id.get(snap_max_log_id)
        if db_match is None or _tip_fingerprint(db_match) != _tip_fingerprint(snap_tip):
            raise SnapshotGuardError(
                f"Refusing to run dbt: database change_log diverged from "
                f"{snapshot_path} at log_id={snap_max_log_id} (possible db-reset "
                "followed by new writes). Inspect and run "
                "`make corrections-restore FORCE=1` or `make corrections-export`."
            )

    # Same log tip but different table rows means an unlogged mutation (e.g. TRUNCATE).
    if db_max_log_id == snap_max_log_id and db_tables != snap_tables:
        raise SnapshotGuardError(
            f"Refusing to run dbt: corrections tables differ from {snapshot_path} "
            f"with no new change_log entries (log_id={db_max_log_id}; possible "
            "unlogged TRUNCATE or wipe). Run `make corrections-restore FORCE=1` "
            "or `make corrections-export`."
        )

    # Per-table shrinkage check: no table may lose rows without matching 'delete' logs.
    deletes_since_tip: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    new_actions: set[str] = set()
    for entry in db_logs:
        log_id = entry.get("log_id")
        if isinstance(log_id, int) and log_id > snap_max_log_id:
            action = str(entry.get("action") or "")
            new_actions.add(action)
            tbl = str(entry.get("table_name") or "")
            if action == "delete" and tbl in deletes_since_tip:
                deletes_since_tip[tbl] += 1

    for table_name in CORRECTION_TABLES:
        db_cnt = len(db_tables[table_name])
        snap_cnt = len(snap_tables[table_name])
        allowed_min = snap_cnt - deletes_since_tip[table_name]
        if db_cnt < allowed_min:
            raise SnapshotGuardError(
                f"Refusing to run dbt: corrections.{table_name} shrank from "
                f"{snap_cnt} rows in {snapshot_path} to {db_cnt} rows in Postgres "
                "without matching delete entries in change_log. Run "
                "`make corrections-restore FORCE=1` or `make corrections-export`."
            )

    return db_tables == snap_tables and new_actions == {"restore"}


def guard_corrections(
    conn: Connection[Any],
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    *,
    sync_stale: bool = True,
) -> GuardResult:
    """Verify corrections tables were not wiped or diverged before dbt runs."""
    schema_ready = _corrections_schema_ready(conn)
    if not schema_ready and not snapshot_path.exists():
        return GuardResult(
            status="ok_no_schema",
            db_data_rows=0,
            snapshot_data_rows=0,
            synced_snapshot=False,
        )

    def _run_guard_checks() -> GuardResult:
        snapshot: dict[str, Any] | None = None
        snapshot_data_rows = 0

        if snapshot_path.exists():
            snapshot = _read_snapshot_file(snapshot_path)
            snapshot_data_rows = sum(
                len(snapshot["tables"][t]) for t in CORRECTION_TABLES
            )

        if not schema_ready:
            if snapshot_data_rows > 0:
                raise SnapshotGuardError(
                    f"Refusing to run dbt: corrections schema is missing, but "
                    f"{snapshot_path} contains {snapshot_data_rows} corrections. "
                    "Run `make db-migrate && make corrections-restore` first."
                )
            return GuardResult(
                status="ok_no_schema",
                db_data_rows=0,
                snapshot_data_rows=0,
                synced_snapshot=False,
            )

        db_tables, db_logs = _fetch_consistent_snapshot_data(conn)
        db_data_rows = sum(len(rows) for rows in db_tables.values())

        if snapshot_data_rows > 0 and db_data_rows == 0:
            raise SnapshotGuardError(
                f"Refusing to run dbt: corrections tables are empty, but "
                f"{snapshot_path} contains {snapshot_data_rows} corrections. "
                "Run `make corrections-restore` first."
            )

        restore_only_diff = False
        if snapshot is not None and snapshot_data_rows > 0:
            restore_only_diff = _verify_lineage_against_snapshot(
                db_tables,
                db_logs,
                snapshot,
                snapshot_path,
            )

        synced = False
        if sync_stale and db_data_rows > 0:
            export_res = _export_snapshot_unlocked(conn, snapshot_path=snapshot_path)
            if export_res.wrote_file:
                synced = True
                if restore_only_diff:
                    logger.info(
                        "Recorded restore log entry into %s (%d corrections).",
                        snapshot_path,
                        db_data_rows,
                    )
                else:
                    logger.warning(
                        "Refreshed stale %s from PostgreSQL (%d corrections).",
                        snapshot_path,
                        db_data_rows,
                    )

        return GuardResult(
            status="ok",
            db_data_rows=db_data_rows,
            snapshot_data_rows=snapshot_data_rows,
            synced_snapshot=synced,
        )

    if not snapshot_path.exists():
        # Avoid creating a lock directory on clean CI/empty DB runs with no snapshot.
        db_tables, _ = _fetch_consistent_snapshot_data(conn)
        if (
            sum(len(rows) for rows in db_tables.values()) == 0
            and not snapshot_path.exists()
        ):
            return GuardResult(
                status="ok",
                db_data_rows=0,
                snapshot_data_rows=0,
                synced_snapshot=False,
            )

    with _snapshot_file_lock(snapshot_path):
        return _run_guard_checks()


def export_main(argv: Sequence[str] | None = None) -> int:
    """Console entry point for ``tt-corrections-export``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Export corrections.* tables and change_log to snapshot.json."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help=f"Output snapshot JSON path (default: {DEFAULT_SNAPSHOT_PATH})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Rewrite snapshot file even when content has not changed.",
    )
    args = parser.parse_args(argv)
    try:
        with get_connection() as conn:
            res = export_snapshot(conn, args.snapshot, force_write=args.force)
    except CorrectionError as exc:
        logger.error("Failed to export corrections snapshot: %s", exc)
        print(f"Error: {exc}")  # noqa: T201
        return 1
    except Exception as exc:
        logger.error("Failed to export corrections snapshot: %s", type(exc).__name__)
        print(f"Error: {type(exc).__name__}")  # noqa: T201
        return 1

    total = sum(res.table_counts.values())
    verb = "Exported" if res.wrote_file else "Already up to date:"
    print(  # noqa: T201
        f"{verb} {res.snapshot_path} ({total} corrections, "
        f"{res.change_log_count} log entries)"
    )
    return 0


def restore_main(argv: Sequence[str] | None = None) -> int:
    """Console entry point for ``tt-corrections-restore``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Restore corrections.* tables and change_log from snapshot.json."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help=f"Input snapshot JSON path (default: {DEFAULT_SNAPSHOT_PATH})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Truncate existing corrections tables before restoring.",
    )
    args = parser.parse_args(argv)
    try:
        with get_connection() as conn:
            res = restore_snapshot(conn, args.snapshot, force=args.force)
    except CorrectionError as exc:
        logger.error("Failed to restore corrections snapshot: %s", exc)
        print(f"Error: {exc}")  # noqa: T201
        return 1
    except Exception as exc:
        logger.error("Failed to restore corrections snapshot: %s", type(exc).__name__)
        print(f"Error: {type(exc).__name__}")  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Restored {res.total_restored_rows} corrections and "
        f"{res.change_log_count} log entries from {res.snapshot_path}"
    )
    return 0


def guard_main(argv: Sequence[str] | None = None) -> int:
    """Console entry point for ``tt-corrections-guard``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Guard dbt runs against empty or stale corrections tables."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help=f"Snapshot JSON path (default: {DEFAULT_SNAPSHOT_PATH})",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Check only; do not auto-refresh a stale snapshot.json.",
    )
    args = parser.parse_args(argv)
    try:
        with get_connection() as conn:
            res = guard_corrections(
                conn,
                args.snapshot,
                sync_stale=not args.no_sync,
            )
    except SnapshotGuardError as exc:
        logger.error("Corrections guard blocked dbt run: %s", exc)
        print(f"Error: {exc}")  # noqa: T201
        return 1
    except CorrectionError as exc:
        logger.error("Corrections guard failed: %s", exc)
        print(f"Error: {exc}")  # noqa: T201
        return 1
    except Exception as exc:
        logger.error("Corrections guard failed unexpectedly: %s", type(exc).__name__)
        print(f"Error: {type(exc).__name__}")  # noqa: T201
        return 1

    if res.synced_snapshot:
        print(  # noqa: T201
            f"Refreshed {args.snapshot} from PostgreSQL "
            f"({res.db_data_rows} corrections)."
        )
    return 0
