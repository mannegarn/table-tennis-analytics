"""Transactional repository for reading and writing ``corrections.*`` tables."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection, sql
from psycopg.errors import CheckViolation, DataError, NotNullViolation, UniqueViolation
from psycopg.pq import TransactionStatus

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.schema import (
    CHANGE_LOG_TABLE,
    CORRECTION_TABLES,
    CORRECTIONS_SCHEMA,
    DEFAULT_SNAPSHOT_PATH,
    CorrectionConflictError,
    CorrectionError,
    CorrectionNotFoundError,
    CorrectionValidationError,
    TableSpec,
    build_safe_row_key,
    clean_optional_bool,
    clean_optional_date,
    clean_optional_int,
    clean_optional_text,
    get_table_spec,
    validate_audit_action,
    validate_status,
)
from tt_stats.corrections.snapshot import export_snapshot

logger = get_logger(__name__)

_ALLOWED_LOG_TABLES = frozenset((*CORRECTION_TABLES, "snapshot"))
_REQUIRED_NON_NULL_COLUMNS: Mapping[str, tuple[str, ...]] = {
    "player_identity": ("source_system", "source_player_id"),
    "player_profile": (),
    "event_sponsor": ("event_id",),
    "league_match_score": ("source_system", "match_key", "note"),
    "wtt_match_score": ("event_id", "document_code", "note"),
    "wtt_match_format": (
        "override_id",
        "event_id",
        "match_format",
        "scoring_rule",
        "note",
    ),
    "wtt_match_player": (
        "event_id",
        "document_code",
        "player_side",
        "wrong_player_id",
        "correct_player_id",
        "note",
    ),
    "wtt_deduced_match": (
        "event_id",
        "document_code",
        "gender_category",
        "raw_round_token",
        "match_date",
        "match_format",
        "p1_player_id",
        "p2_player_id",
        "winner_side",
        "note",
    ),
    "wtt_player_alias": (
        "alias_ittf_id",
        "canonical_ittf_id",
        "note",
    ),
    "dismissal": ("check_name", "source_system", "item_key", "note"),
}


@dataclass(frozen=True, slots=True)
class SaveResult:
    """Outcome of an idempotent correction save."""

    table_name: str
    action: str  # "inserted" | "replaced" | "noop"
    correction_id: int
    previous_correction_id: int | None
    changed: bool
    row_key: str


@dataclass(frozen=True, slots=True)
class StatusChangeResult:
    """Outcome of reverting or reactivating one correction row."""

    table_name: str
    action: str  # "reverted" | "reactivated" | "noop"
    correction_id: int
    changed: bool
    row_key: str


def _normalize_row_data(
    table_name: str,
    raw: Mapping[str, Any],
) -> dict[str, Any]:
    """Normalize and validate writable columns before sending to PostgreSQL."""
    spec = get_table_spec(table_name)
    writable_cols = (*spec.key_columns, *spec.payload_columns, "note")
    unknown = set(raw) - set(writable_cols)
    if unknown:
        raise CorrectionValidationError(
            f"Unexpected column(s) for {table_name}: {', '.join(sorted(unknown))}."
        )

    out: dict[str, Any] = {}
    if table_name == "player_identity":
        src_sys = clean_optional_text(raw.get("source_system"))
        out["source_system"] = src_sys.lower() if src_sys else None
        out["source_player_id"] = clean_optional_text(raw.get("source_player_id"))
        tgt_ittf = clean_optional_text(raw.get("target_ittf_id"))
        out["target_ittf_id"] = (
            "NONE" if tgt_ittf and tgt_ittf.upper() == "NONE" else tgt_ittf
        )
        tgt_sys = clean_optional_text(raw.get("target_source_system"))
        out["target_source_system"] = (
            "NONE"
            if tgt_sys and tgt_sys.upper() == "NONE"
            else (tgt_sys.lower() if tgt_sys else None)
        )
        tgt_pid = clean_optional_text(raw.get("target_source_player_id"))
        out["target_source_player_id"] = (
            "NONE" if tgt_pid and tgt_pid.upper() == "NONE" else tgt_pid
        )
    elif table_name == "player_profile":
        out["ittf_id"] = clean_optional_text(raw.get("ittf_id"))
        src_sys = clean_optional_text(raw.get("source_system"))
        out["source_system"] = src_sys.lower() if src_sys else None
        out["source_player_id"] = clean_optional_text(raw.get("source_player_id"))
        has_ittf = out["ittf_id"] is not None
        has_src = (
            out["source_system"] is not None or out["source_player_id"] is not None
        )
        has_full_src = (
            out["source_system"] is not None and out["source_player_id"] is not None
        )
        if not ((has_ittf and not has_src) or (not has_ittf and has_full_src)):
            raise CorrectionValidationError(
                "player_profile requires either ittf_id alone OR both "
                "source_system and source_player_id (never both)."
            )
        out["dob"] = clean_optional_date(raw.get("dob"), field_name="dob")
        out["hand"] = clean_optional_text(raw.get("hand"))
        out["grip"] = clean_optional_text(raw.get("grip"))
        out["style"] = clean_optional_text(raw.get("style"))
        cc = clean_optional_text(raw.get("country_code"))
        out["country_code"] = cc.upper() if cc is not None else None
    elif table_name == "event_sponsor":
        out["event_id"] = clean_optional_int(raw.get("event_id"), field_name="event_id")
        out["ball_sponsor"] = clean_optional_text(raw.get("ball_sponsor"))
        out["table_sponsor"] = clean_optional_text(raw.get("table_sponsor"))
        src = clean_optional_text(raw.get("table_sponsor_source"))
        out["table_sponsor_source"] = src.lower() if src else None
    elif table_name == "league_match_score":
        src_sys = clean_optional_text(raw.get("source_system"))
        out["source_system"] = src_sys.lower() if src_sys else None
        out["match_key"] = clean_optional_text(raw.get("match_key"))
        out["tie_id"] = clean_optional_text(raw.get("tie_id"))
        out["rubber_ordinal"] = clean_optional_int(
            raw.get("rubber_ordinal"), field_name="rubber_ordinal"
        )
        out["overall_scores"] = clean_optional_text(raw.get("overall_scores"))
        gs = clean_optional_text(raw.get("results_game_scores"))
        out["results_game_scores"] = "OMIT" if gs and gs.upper() == "OMIT" else gs
        rc = clean_optional_text(raw.get("result_code"))
        out["result_code"] = rc.upper() if rc else None
    elif table_name == "wtt_match_score":
        out["event_id"] = clean_optional_int(raw.get("event_id"), field_name="event_id")
        out["document_code"] = clean_optional_text(raw.get("document_code"))
        out["overall_scores"] = clean_optional_text(raw.get("overall_scores"))
        out["results_game_scores"] = clean_optional_text(raw.get("results_game_scores"))
    elif table_name == "wtt_match_format":
        oid = clean_optional_text(raw.get("override_id"))
        out["override_id"] = oid.lower() if oid else None
        out["event_id"] = clean_optional_int(raw.get("event_id"), field_name="event_id")
        disc = clean_optional_text(raw.get("discipline"))
        out["discipline"] = disc.lower() if disc else None
        out["is_team_rubber"] = clean_optional_bool(
            raw.get("is_team_rubber"), field_name="is_team_rubber"
        )
        rc = clean_optional_text(raw.get("round_code"))
        out["round_code"] = rc.upper() if rc else None
        out["document_code"] = clean_optional_text(raw.get("document_code"))
        mf = clean_optional_text(raw.get("match_format"))
        out["match_format"] = mf.lower() if mf else None
        out["best_of"] = clean_optional_int(raw.get("best_of"), field_name="best_of")
        out["scheduled_games"] = clean_optional_int(
            raw.get("scheduled_games"), field_name="scheduled_games"
        )
        sr = clean_optional_text(raw.get("scoring_rule"))
        out["scoring_rule"] = sr.lower() if sr else None
    elif table_name == "wtt_match_player":
        out["event_id"] = clean_optional_int(raw.get("event_id"), field_name="event_id")
        out["document_code"] = clean_optional_text(raw.get("document_code"))
        out["player_side"] = clean_optional_int(
            raw.get("player_side"), field_name="player_side"
        )
        out["wrong_player_id"] = clean_optional_int(
            raw.get("wrong_player_id"), field_name="wrong_player_id"
        )
        out["correct_player_id"] = clean_optional_int(
            raw.get("correct_player_id"), field_name="correct_player_id"
        )
    elif table_name == "wtt_deduced_match":
        out["event_id"] = clean_optional_int(raw.get("event_id"), field_name="event_id")
        out["document_code"] = clean_optional_text(raw.get("document_code"))
        gc = clean_optional_text(raw.get("gender_category"))
        out["gender_category"] = gc.lower() if gc else None
        out["raw_round_token"] = clean_optional_text(raw.get("raw_round_token"))
        out["match_date"] = clean_optional_date(
            raw.get("match_date"), field_name="match_date", disallow_future=False
        )
        mf = clean_optional_text(raw.get("match_format"))
        out["match_format"] = mf.lower() if mf else None
        out["best_of"] = clean_optional_int(raw.get("best_of"), field_name="best_of")
        out["p1_player_id"] = clean_optional_int(
            raw.get("p1_player_id"), field_name="p1_player_id"
        )
        out["p2_player_id"] = clean_optional_int(
            raw.get("p2_player_id"), field_name="p2_player_id"
        )
        out["winner_side"] = clean_optional_int(
            raw.get("winner_side"), field_name="winner_side"
        )
    elif table_name == "wtt_player_alias":
        out["alias_ittf_id"] = clean_optional_int(
            raw.get("alias_ittf_id"), field_name="alias_ittf_id"
        )
        out["canonical_ittf_id"] = clean_optional_int(
            raw.get("canonical_ittf_id"), field_name="canonical_ittf_id"
        )
    elif table_name == "dismissal":
        cn = clean_optional_text(raw.get("check_name"))
        out["check_name"] = cn.lower() if cn else None
        src_sys = clean_optional_text(raw.get("source_system"))
        out["source_system"] = src_sys.lower() if src_sys else None
        out["item_key"] = clean_optional_text(raw.get("item_key"))

    out["note"] = clean_optional_text(raw.get("note"))

    missing_required = [
        col for col in _REQUIRED_NON_NULL_COLUMNS[table_name] if out.get(col) is None
    ]
    if missing_required:
        raise CorrectionValidationError(
            f"Missing required column(s) for {table_name}: "
            f"{', '.join(missing_required)}."
        )
    return out


def _find_active_by_key(
    conn: Connection[Any],
    spec: TableSpec,
    normalized: Mapping[str, Any],
    *,
    for_update: bool = True,
) -> dict[str, Any] | None:
    """Return the active row for the natural key, optionally locking it."""
    tbl = sql.Identifier(CORRECTIONS_SCHEMA, spec.name)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns)
    lock_clause = sql.SQL(" FOR UPDATE") if for_update else sql.SQL("")

    if spec.name == "player_profile":
        if normalized.get("ittf_id") is not None:
            query = sql.SQL(
                "SELECT {cols} FROM {tbl} "
                "WHERE status = 'active' AND ittf_id = %s{lock};"
            ).format(cols=cols, tbl=tbl, lock=lock_clause)
            return conn.execute(query, (normalized["ittf_id"],)).fetchone()
        query = sql.SQL(
            "SELECT {cols} FROM {tbl} "
            "WHERE status = 'active' AND ittf_id IS NULL "
            "AND source_system = %s AND source_player_id = %s{lock};"
        ).format(cols=cols, tbl=tbl, lock=lock_clause)
        return conn.execute(
            query,
            (normalized.get("source_system"), normalized.get("source_player_id")),
        ).fetchone()

    where_clauses: list[sql.Composable] = [sql.SQL("status = 'active'")]
    params: list[Any] = []
    for col in spec.key_columns:
        where_clauses.append(sql.SQL("{col} = %s").format(col=sql.Identifier(col)))
        params.append(normalized.get(col))

    query = sql.SQL("SELECT {cols} FROM {tbl} WHERE {where}{lock};").format(
        cols=cols,
        tbl=tbl,
        where=sql.SQL(" AND ").join(where_clauses),
        lock=lock_clause,
    )
    return conn.execute(query, params).fetchone()


def _same_content(
    spec: TableSpec,
    existing: Mapping[str, Any],
    normalized: Mapping[str, Any],
) -> bool:
    for col in (*spec.payload_columns, "note"):
        if existing.get(col) != normalized.get(col):
            return False
    return True


def _check_auto_export_allowed(conn: Connection[Any], *, auto_export: bool) -> None:
    if auto_export and conn.info.transaction_status == TransactionStatus.INTRANS:
        raise CorrectionError(
            "auto_export=True cannot run inside an already-open outer transaction; "
            "pass auto_export=False and call export_snapshot after committing."
        )


def save_correction(
    conn: Connection[Any],
    table_name: str,
    data: Mapping[str, Any],
    *,
    auto_export: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    audit_action: str | None = None,
) -> SaveResult:
    """Idempotently save a correction (insert, replace via revert+insert, or noop)."""
    spec = get_table_spec(table_name)
    _check_auto_export_allowed(conn, auto_export=auto_export)
    normalized = _normalize_row_data(table_name, data)
    validated_audit = validate_audit_action(audit_action)
    row_key = build_safe_row_key(table_name, normalized)

    insert_cols = (*spec.key_columns, *spec.payload_columns, "note")
    insert_sql = sql.SQL(
        "INSERT INTO {tbl} ({cols}) VALUES ({vals}) RETURNING correction_id;"
    ).format(
        tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name),
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in insert_cols),
        vals=sql.SQL(", ").join(sql.Placeholder(c) for c in insert_cols),
    )

    try:
        with conn.transaction():
            existing = _find_active_by_key(conn, spec, normalized, for_update=True)
            if existing is not None and _same_content(spec, existing, normalized):
                result = SaveResult(
                    table_name=table_name,
                    action="noop",
                    correction_id=int(existing["correction_id"]),
                    previous_correction_id=None,
                    changed=False,
                    row_key=row_key,
                )
            else:
                prev_id: int | None = None
                if existing is not None:
                    prev_id = int(existing["correction_id"])
                    conn.execute(
                        sql.SQL(
                            "UPDATE {tbl} SET status = 'reverted' "
                            "WHERE correction_id = %s;"
                        ).format(tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name)),
                        (prev_id,),
                    )
                # Always reset transaction-local audit_action so a prior promote
                # inside an outer transaction cannot bleed into this insert.
                conn.execute(
                    "SELECT set_config('corrections.audit_action', %s, true);",
                    (validated_audit or "",),
                )
                inserted = conn.execute(insert_sql, normalized).fetchone()
                if inserted is None:
                    raise CorrectionValidationError(
                        f"Failed to insert row into {table_name}."
                    )
                new_id = int(inserted["correction_id"])
                result = SaveResult(
                    table_name=table_name,
                    action="replaced" if prev_id is not None else "inserted",
                    correction_id=new_id,
                    previous_correction_id=prev_id,
                    changed=True,
                    row_key=row_key,
                )
    except (CheckViolation, NotNullViolation, DataError) as exc:
        # Use `from None` so PostgreSQL's `DETAIL: Failing row contains (...)`
        # (which includes raw DOB on player_profile) is never chained in tracebacks.
        detail = exc.diag.constraint_name or exc.__class__.__name__
        raise CorrectionValidationError(
            f"Rejected invalid {table_name} correction ({row_key}): {detail}."
        ) from None
    except UniqueViolation as exc:
        detail = exc.diag.constraint_name or "unique_violation"
        raise CorrectionConflictError(
            f"Active {table_name} correction conflict ({row_key}): {detail}."
        ) from None

    logger.info(
        "correction_saved",
        extra={
            "table": table_name,
            "action": result.action,
            "correction_id": result.correction_id,
            "previous_correction_id": result.previous_correction_id,
            "row_key": row_key,
        },
    )
    if result.changed and auto_export:
        export_snapshot(conn, snapshot_path=snapshot_path)
    return result


def revert_correction(
    conn: Connection[Any],
    table_name: str,
    correction_id: int,
    *,
    auto_export: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> StatusChangeResult:
    """Idempotently set one correction row's status to ``reverted``."""
    spec = get_table_spec(table_name)
    _check_auto_export_allowed(conn, auto_export=auto_export)
    tbl = sql.Identifier(CORRECTIONS_SCHEMA, table_name)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns)

    try:
        with conn.transaction():
            row = conn.execute(
                sql.SQL(
                    "SELECT {cols} FROM {tbl} WHERE correction_id = %s FOR UPDATE;"
                ).format(cols=cols, tbl=tbl),
                (correction_id,),
            ).fetchone()
            if row is None:
                raise CorrectionNotFoundError(
                    f"{table_name} correction_id={correction_id} not found."
                )
            row_key = build_safe_row_key(table_name, row)
            if row["status"] == "reverted":
                return StatusChangeResult(
                    table_name=table_name,
                    action="noop",
                    correction_id=correction_id,
                    changed=False,
                    row_key=row_key,
                )
            conn.execute(
                sql.SQL(
                    "UPDATE {tbl} SET status = 'reverted' WHERE correction_id = %s;"
                ).format(tbl=tbl),
                (correction_id,),
            )
    except (CheckViolation, NotNullViolation, DataError) as exc:
        detail = exc.diag.constraint_name or exc.__class__.__name__
        raise CorrectionValidationError(
            f"Failed to revert {table_name} correction_id={correction_id}: {detail}."
        ) from None

    logger.info(
        "correction_reverted",
        extra={
            "table": table_name,
            "correction_id": correction_id,
            "row_key": row_key,
        },
    )
    if auto_export:
        export_snapshot(conn, snapshot_path=snapshot_path)
    return StatusChangeResult(
        table_name=table_name,
        action="reverted",
        correction_id=correction_id,
        changed=True,
        row_key=row_key,
    )


def reactivate_correction(
    conn: Connection[Any],
    table_name: str,
    correction_id: int,
    *,
    auto_export: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    audit_action: str | None = None,
) -> StatusChangeResult:
    """Idempotently set a reverted correction back to ``active``."""
    spec = get_table_spec(table_name)
    _check_auto_export_allowed(conn, auto_export=auto_export)
    validated_audit = validate_audit_action(audit_action)
    tbl = sql.Identifier(CORRECTIONS_SCHEMA, table_name)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns)

    try:
        with conn.transaction():
            row = conn.execute(
                sql.SQL(
                    "SELECT {cols} FROM {tbl} WHERE correction_id = %s FOR UPDATE;"
                ).format(cols=cols, tbl=tbl),
                (correction_id,),
            ).fetchone()
            if row is None:
                raise CorrectionNotFoundError(
                    f"{table_name} correction_id={correction_id} not found."
                )
            row_key = build_safe_row_key(table_name, row)
            if row["status"] == "active":
                return StatusChangeResult(
                    table_name=table_name,
                    action="noop",
                    correction_id=correction_id,
                    changed=False,
                    row_key=row_key,
                )
            conn.execute(
                "SELECT set_config('corrections.audit_action', %s, true);",
                (validated_audit or "",),
            )
            conn.execute(
                sql.SQL(
                    "UPDATE {tbl} SET status = 'active' WHERE correction_id = %s;"
                ).format(tbl=tbl),
                (correction_id,),
            )
    except UniqueViolation:
        raise CorrectionConflictError(
            f"Cannot reactivate {table_name} correction_id={correction_id}: "
            "another active correction already occupies that key."
        ) from None
    except (CheckViolation, NotNullViolation, DataError) as exc:
        detail = exc.diag.constraint_name or exc.__class__.__name__
        raise CorrectionValidationError(
            f"Cannot reactivate {table_name} correction_id={correction_id}: {detail}."
        ) from None

    logger.info(
        "correction_reactivated",
        extra={
            "table": table_name,
            "correction_id": correction_id,
            "row_key": row_key,
        },
    )
    if auto_export:
        export_snapshot(conn, snapshot_path=snapshot_path)
    return StatusChangeResult(
        table_name=table_name,
        action="reactivated",
        correction_id=correction_id,
        changed=True,
        row_key=row_key,
    )


def get_correction(
    conn: Connection[Any],
    table_name: str,
    correction_id: int,
) -> dict[str, Any] | None:
    """Return one correction row by ``correction_id``, or ``None``."""
    spec = get_table_spec(table_name)
    query = sql.SQL("SELECT {cols} FROM {tbl} WHERE correction_id = %s;").format(
        cols=sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns),
        tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name),
    )
    row = conn.execute(query, (correction_id,)).fetchone()
    return dict(row) if row is not None else None


def list_corrections(
    conn: Connection[Any],
    table_name: str,
    *,
    status: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """List correction rows newest first, optionally filtered by status."""
    spec = get_table_spec(table_name)
    tbl = sql.Identifier(CORRECTIONS_SCHEMA, table_name)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns)

    parts: list[sql.Composable] = [
        sql.SQL("SELECT {cols} FROM {tbl}").format(cols=cols, tbl=tbl)
    ]
    params: list[Any] = []
    if status is not None:
        validated = validate_status(status)
        parts.append(sql.SQL("WHERE status = %s"))
        params.append(validated)
    parts.append(sql.SQL("ORDER BY updated_at DESC, correction_id DESC"))
    if limit is not None:
        parts.append(sql.SQL("LIMIT %s"))
        params.append(int(limit))

    query = sql.SQL(" ").join(parts) + sql.SQL(";")
    return [dict(r) for r in conn.execute(query, params).fetchall()]


def list_change_log(
    conn: Connection[Any],
    *,
    table_name: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Return newest-first entries from ``corrections.change_log``.

    Sorted by ``log_id``, which only counts up. ``changed_at`` can step back
    with the clock of the computer.
    """
    spec = get_table_spec(CHANGE_LOG_TABLE, allow_change_log=True)
    tbl = sql.Identifier(CORRECTIONS_SCHEMA, CHANGE_LOG_TABLE)
    cols = sql.SQL(", ").join(sql.Identifier(c) for c in spec.columns)

    if table_name is not None:
        if table_name not in _ALLOWED_LOG_TABLES:
            raise CorrectionValidationError(
                f"Unknown change_log table_name filter: {table_name!r}"
            )
        query = sql.SQL(
            "SELECT {cols} FROM {tbl} WHERE table_name = %s "
            "ORDER BY log_id DESC LIMIT %s;"
        ).format(cols=cols, tbl=tbl)
        rows = conn.execute(query, (table_name, int(limit))).fetchall()
    else:
        query = sql.SQL(
            "SELECT {cols} FROM {tbl} ORDER BY log_id DESC LIMIT %s;"
        ).format(cols=cols, tbl=tbl)
        rows = conn.execute(query, (int(limit),)).fetchall()
    return [dict(r) for r in rows]


def count_corrections(conn: Connection[Any]) -> dict[str, dict[str, int]]:
    """Return ``{table_name: {'active': ..., 'reverted': ..., 'total': ...}}``."""
    counts: dict[str, dict[str, int]] = {}
    for table_name in CORRECTION_TABLES:
        row = conn.execute(
            sql.SQL(
                """
                SELECT
                    count(*) FILTER (WHERE status = 'active') AS active,
                    count(*) FILTER (WHERE status = 'reverted') AS reverted,
                    count(*) AS total
                FROM {tbl};
                """
            ).format(tbl=sql.Identifier(CORRECTIONS_SCHEMA, table_name))
        ).fetchone()
        counts[table_name] = {
            "active": int(row["active"]) if row else 0,
            "reverted": int(row["reverted"]) if row else 0,
            "total": int(row["total"]) if row else 0,
        }
    return counts
