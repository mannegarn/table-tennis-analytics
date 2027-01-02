"""Shared schema definitions and validation helpers for ``corrections.*``."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from tt_stats.core.config import project_root

CORRECTIONS_SCHEMA = "corrections"
CHANGE_LOG_TABLE = "change_log"
SNAPSHOT_FORMAT_VERSION = 1
DEFAULT_SNAPSHOT_PATH = project_root() / "data" / "corrections" / "snapshot.json"

CORRECTION_TABLES: tuple[str, ...] = (
    "player_identity",
    "player_profile",
    "event_sponsor",
    "league_match_score",
    "wtt_match_score",
    "wtt_match_format",
    "wtt_match_player",
    "wtt_deduced_match",
    "wtt_player_alias",
    "dismissal",
)

ALL_CORRECTIONS_TABLES: tuple[str, ...] = (*CORRECTION_TABLES, CHANGE_LOG_TABLE)

_VALID_STATUSES = frozenset({"active", "reverted"})
_VALID_AUDIT_ACTIONS = frozenset({"promote"})
_ITTF_ID_RE = re.compile(r"^[1-9][0-9]{0,17}$")


class CorrectionError(RuntimeError):
    """Base error for manual correction storage and snapshot operations."""


class CorrectionValidationError(CorrectionError, ValueError):
    """Raised when a correction payload fails validation before write."""


class CorrectionConflictError(CorrectionError):
    """Raised when an active correction already occupies the same natural key."""


class CorrectionNotFoundError(CorrectionError):
    """Raised when a referenced ``correction_id`` does not exist."""


class SnapshotGuardError(CorrectionError):
    """Raised when the database is empty or behind ``snapshot.json``."""


@dataclass(frozen=True, slots=True)
class TableSpec:
    """Metadata describing one table in the ``corrections`` schema."""

    name: str
    id_column: str
    columns: tuple[str, ...]
    key_columns: tuple[str, ...]
    payload_columns: tuple[str, ...]
    date_columns: tuple[str, ...] = ()
    timestamp_columns: tuple[str, ...] = ("created_at", "updated_at")
    jsonb_columns: tuple[str, ...] = ()
    note_required: bool = False


TABLE_SPECS: Mapping[str, TableSpec] = {
    "player_identity": TableSpec(
        name="player_identity",
        id_column="correction_id",
        columns=(
            "correction_id",
            "source_system",
            "source_player_id",
            "target_ittf_id",
            "target_source_system",
            "target_source_player_id",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("source_system", "source_player_id"),
        payload_columns=(
            "target_ittf_id",
            "target_source_system",
            "target_source_player_id",
        ),
        note_required=False,
    ),
    "player_profile": TableSpec(
        name="player_profile",
        id_column="correction_id",
        columns=(
            "correction_id",
            "ittf_id",
            "source_system",
            "source_player_id",
            "dob",
            "hand",
            "grip",
            "style",
            "country_code",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("ittf_id", "source_system", "source_player_id"),
        payload_columns=("dob", "hand", "grip", "style", "country_code"),
        date_columns=("dob",),
        note_required=False,
    ),
    "event_sponsor": TableSpec(
        name="event_sponsor",
        id_column="correction_id",
        columns=(
            "correction_id",
            "event_id",
            "ball_sponsor",
            "table_sponsor",
            "table_sponsor_source",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("event_id",),
        payload_columns=("ball_sponsor", "table_sponsor", "table_sponsor_source"),
        note_required=False,
    ),
    "league_match_score": TableSpec(
        name="league_match_score",
        id_column="correction_id",
        columns=(
            "correction_id",
            "source_system",
            "match_key",
            "tie_id",
            "rubber_ordinal",
            "overall_scores",
            "results_game_scores",
            "result_code",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("source_system", "match_key"),
        payload_columns=(
            "tie_id",
            "rubber_ordinal",
            "overall_scores",
            "results_game_scores",
            "result_code",
        ),
        note_required=True,
    ),
    "wtt_match_score": TableSpec(
        name="wtt_match_score",
        id_column="correction_id",
        columns=(
            "correction_id",
            "event_id",
            "document_code",
            "overall_scores",
            "results_game_scores",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("event_id", "document_code"),
        payload_columns=("overall_scores", "results_game_scores"),
        note_required=True,
    ),
    "wtt_match_format": TableSpec(
        name="wtt_match_format",
        id_column="correction_id",
        columns=(
            "correction_id",
            "override_id",
            "event_id",
            "discipline",
            "is_team_rubber",
            "round_code",
            "document_code",
            "match_format",
            "best_of",
            "scheduled_games",
            "scoring_rule",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("override_id",),
        payload_columns=(
            "event_id",
            "discipline",
            "is_team_rubber",
            "round_code",
            "document_code",
            "match_format",
            "best_of",
            "scheduled_games",
            "scoring_rule",
        ),
        note_required=True,
    ),
    "wtt_match_player": TableSpec(
        name="wtt_match_player",
        id_column="correction_id",
        columns=(
            "correction_id",
            "event_id",
            "document_code",
            "player_side",
            "wrong_player_id",
            "correct_player_id",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("event_id", "document_code", "player_side"),
        payload_columns=("wrong_player_id", "correct_player_id"),
        note_required=True,
    ),
    "wtt_deduced_match": TableSpec(
        name="wtt_deduced_match",
        id_column="correction_id",
        columns=(
            "correction_id",
            "event_id",
            "document_code",
            "gender_category",
            "raw_round_token",
            "match_date",
            "match_format",
            "best_of",
            "p1_player_id",
            "p2_player_id",
            "winner_side",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("event_id", "document_code"),
        payload_columns=(
            "gender_category",
            "raw_round_token",
            "match_date",
            "match_format",
            "best_of",
            "p1_player_id",
            "p2_player_id",
            "winner_side",
        ),
        date_columns=("match_date",),
        note_required=True,
    ),
    "wtt_player_alias": TableSpec(
        name="wtt_player_alias",
        id_column="correction_id",
        columns=(
            "correction_id",
            "alias_ittf_id",
            "canonical_ittf_id",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("alias_ittf_id",),
        payload_columns=("canonical_ittf_id",),
        note_required=True,
    ),
    "dismissal": TableSpec(
        name="dismissal",
        id_column="correction_id",
        columns=(
            "correction_id",
            "check_name",
            "source_system",
            "item_key",
            "status",
            "note",
            "created_at",
            "updated_at",
        ),
        key_columns=("check_name", "source_system", "item_key"),
        payload_columns=(),
        note_required=True,
    ),
    CHANGE_LOG_TABLE: TableSpec(
        name=CHANGE_LOG_TABLE,
        id_column="log_id",
        columns=(
            "log_id",
            "table_name",
            "correction_id",
            "action",
            "row_key",
            "before_row",
            "after_row",
            "note",
            "changed_at",
        ),
        key_columns=("log_id",),
        payload_columns=(),
        timestamp_columns=("changed_at",),
        jsonb_columns=("before_row", "after_row"),
        note_required=False,
    ),
}


def get_table_spec(table_name: str, *, allow_change_log: bool = False) -> TableSpec:
    """Return the validated ``TableSpec`` for ``table_name``."""
    allowed = ALL_CORRECTIONS_TABLES if allow_change_log else CORRECTION_TABLES
    if table_name not in allowed:
        raise CorrectionValidationError(f"Unknown corrections table: {table_name!r}")
    return TABLE_SPECS[table_name]


def clean_optional_text(value: Any) -> str | None:
    """Trim whitespace and normalize blank strings to ``None``."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def clean_optional_int(value: Any, *, field_name: str) -> int | None:
    """Parse an integer or return ``None`` for blank/NULL inputs."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise CorrectionValidationError(f"{field_name} must be an integer, not bool.")
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise CorrectionValidationError(
            f"{field_name} must be an integer, got {text!r}."
        ) from exc


def clean_optional_bool(value: Any, *, field_name: str) -> bool | None:
    """Parse a boolean (or CSV string ``true``/``false``) or return ``None``."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return None
    if text == "true":
        return True
    if text == "false":
        return False
    raise CorrectionValidationError(
        f"{field_name} must be true/false, got {str(value)!r}."
    )


def clean_optional_date(
    value: Any,
    *,
    field_name: str,
    disallow_future: bool = True,
) -> date | None:
    """Parse an ISO ``YYYY-MM-DD`` date without logging the raw date on errors."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            raise CorrectionValidationError(
                f"{field_name} must be an ISO YYYY-MM-DD date."
            )
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            raise CorrectionValidationError(
                f"{field_name} is not a valid calendar date."
            ) from None
    if parsed < date(1900, 1, 1):
        raise CorrectionValidationError(f"{field_name} must be on or after 1900-01-01.")
    if disallow_future and parsed > date.today():
        raise CorrectionValidationError(f"{field_name} cannot be in the future.")
    return parsed


def validate_audit_action(audit_action: str | None) -> str | None:
    """Validate optional custom audit action tag passed to Postgres triggers."""
    if audit_action is None:
        return None
    cleaned = audit_action.strip().lower()
    if not cleaned:
        return None
    if cleaned not in _VALID_AUDIT_ACTIONS:
        raise CorrectionValidationError(
            f"Unsupported audit_action {audit_action!r}; "
            f"allowed: {sorted(_VALID_AUDIT_ACTIONS)}."
        )
    return cleaned


def validate_status(status: str) -> str:
    """Validate correction row status (``active`` or ``reverted``)."""
    cleaned = status.strip().lower()
    if cleaned not in _VALID_STATUSES:
        raise CorrectionValidationError(
            f"Invalid status {status!r}; expected 'active' or 'reverted'."
        )
    return cleaned


def build_safe_row_key(table_name: str, row: Mapping[str, Any]) -> str:
    """Build a DOB-free human-readable key for logs and diagnostics."""
    if table_name == "player_identity":
        return f"{row.get('source_system', '')}|{row.get('source_player_id', '')}"
    if table_name == "player_profile":
        ittf = row.get("ittf_id")
        if ittf:
            return f"ittf|{ittf}"
        return f"{row.get('source_system', '')}|{row.get('source_player_id', '')}"
    if table_name == "event_sponsor":
        return str(row.get("event_id", ""))
    if table_name == "league_match_score":
        return f"{row.get('source_system', '')}|{row.get('match_key', '')}"
    if table_name == "wtt_match_score":
        return f"{row.get('event_id', '')}|{row.get('document_code', '')}"
    if table_name == "wtt_match_format":
        return str(row.get("override_id", ""))
    if table_name == "wtt_match_player":
        return (
            f"{row.get('event_id', '')}|"
            f"{row.get('document_code', '')}|"
            f"p{row.get('player_side', '')}"
        )
    if table_name == "wtt_deduced_match":
        return f"{row.get('event_id', '')}|{row.get('document_code', '')}"
    if table_name == "wtt_player_alias":
        return str(row.get("alias_ittf_id", ""))
    if table_name == "dismissal":
        return (
            f"{row.get('check_name', '')}|"
            f"{row.get('source_system', '')}|"
            f"{row.get('item_key', '')}"
        )
    return str(row.get("correction_id", "unknown"))


def is_numeric_ittf_id(value: str | None) -> bool:
    """Return True when ``value`` is a valid positive integer ITTF ID."""
    return bool(value and _ITTF_ID_RE.fullmatch(value))
