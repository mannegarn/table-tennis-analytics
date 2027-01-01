"""Shared types, ID sanitizers, DOB-safe notes, and live DB readers for Step 5.

Privacy and safety invariants enforced here:
- Typed ITTF IDs must be 5 or 6 ASCII digits (matching the live warehouse range).
- Dismissal keys sort in deterministic Unicode codepoint order (``first|second``)
  and reject ``|`` or control characters.
- Auto-generated default UI notes never embed exact birth dates (``dob``).
- Supplemental warehouse queries run inside short read-only transactions with
  JIT disabled so Review UI requests cannot block or modify warehouse tables.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.profile_keys import _discover_id_map_tables
from tt_stats.players.identity_review import OverrideKey, _clean_text

logger = get_logger(__name__)

IDENTITY_DISMISSAL_CHECK = "players_possible_duplicates"
STEP5_EDITABLE_TABLES: frozenset[str] = frozenset({"player_identity", "dismissal"})

_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# Every ITTF ID in the warehouse has 5 or 6 digits (90051, then 100001 to
# 228311 on 2026-12-21), so a typed ID with more or fewer digits is a typo.
# Only new input is checked this strictly; backup restore stays lenient.
# ASCII digits only ([0-9], not \d, which also matches other scripts' digits).
ITTF_ID_RE = re.compile(r"[1-9][0-9]{4,5}")
ITTF_ID_RULE = "ITTF IDs have 5 or 6 digits, for example 121558"
_FLOAT_ID_RE = re.compile(r"^(?:[0-9]+\.0+|[0-9]+(?:\.[0-9]+)?[eE][+-]?[0-9]+)$")
_CONTROL_CHAR_RE = re.compile(r"[\r\n\t]")
_DISALLOWED_SOURCE_SYSTEMS = frozenset({"wtt", "ittf", "none"})
_READONLY_TIMEOUT_MS = "15000ms"

MAX_IDENTITY_BATCH_ROWS = 1000
MAX_IDENTITY_FORM_ROWS = 4000


def _facade_attr[T](name: str, default: T) -> T:
    """Resolve ``name`` on ``tt_stats.review_ui.identity_actions`` if loaded.

    Allows tests using ``monkeypatch.setattr(identity_actions, ...)`` or
    ``unittest.mock.patch`` against the public facade to intercept internal calls
    without introducing circular imports.
    """
    facade = sys.modules.get("tt_stats.review_ui.identity_actions")
    if facade is None:
        return default
    return getattr(facade, name, default)


@dataclass(frozen=True, slots=True)
class IdentityValidationOutcome:
    """Result of validating one proposed ``corrections.player_identity`` row."""

    ok: bool
    normalized_row: dict[str, str | None] | None = None
    kind: str = ""
    noop: bool = False
    upgraded_to_dual_block: bool = False
    unfetched_wtt_id: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IdentityBatchRow:
    """One queued player-link row submitted by the batch Update database bar."""

    action_type: str = ""
    source_system: str = ""
    source_player_id: str = ""
    target_ittf_id: str = ""
    target_source_system: str = ""
    target_source_player_id: str = ""
    source_name: str = ""
    target_name: str = ""
    suggested_action: str = ""
    note: str = ""


@dataclass(frozen=True, slots=True)
class IdentityActionResult:
    """Outcome returned to Starlette POST handlers for flash messages."""

    ok: bool
    kind: str  # "ok" | "warn" | "err"
    message: str
    table_name: str | None = None
    correction_id: int | None = None
    changed: bool = False
    unfetched_wtt_id: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _LiveSupplementalState:
    """Supplemental live DB facts for edit/undo-before-rebuild validation."""

    known_raw_ids: dict[str, set[str]]
    known_raw_genders: dict[OverrideKey, str]
    manual_match_methods: dict[OverrideKey, str]
    own_ittf_by_key: dict[OverrideKey, str] | None
    empty_raw_wtt_ids: set[str]
    active_dup_dismissal_pairs: set[tuple[str, str]]
    has_live_db_state: bool = True


@dataclass(frozen=True, slots=True)
class _ResolvedClusterState:
    """Transitively resolved multi-league cluster state across any league depth."""

    effective_cross_links: dict[OverrideKey, OverrideKey]
    root_anchor: dict[OverrideKey, OverrideKey]
    cluster_members: dict[OverrideKey, set[OverrideKey]]
    children_by_root: dict[OverrideKey, set[OverrideKey]]
    anchor_claims: dict[tuple[str, str, str], set[str]]
    own_effective_ittf: dict[OverrideKey, str]
    effective_ittf_by_key: dict[OverrideKey, str]
    ittf_claims: dict[tuple[str, str], set[str]]
    ittf_claimants_all: dict[str, set[OverrideKey]]
    effective_wtt_blocked: set[OverrideKey]


# ---------------------------------------------------------------------------
# Player ID, duplicate pair key, and override payload helpers
# ---------------------------------------------------------------------------


def format_duplicate_pair_key(id_a: str, id_b: str) -> str:
    """Return canonical ``a|b`` dismissal key sorted in C / Unicode codepoint order."""
    clean_a = _clean_text(id_a)
    clean_b = _clean_text(id_b)
    if not clean_a or not clean_b:
        raise ValueError("Both player IDs are required to dismiss a duplicate pair.")
    if clean_a == clean_b:
        raise ValueError("Cannot dismiss a pair with identical player IDs.")
    for val in (clean_a, clean_b):
        if "|" in val or _CONTROL_CHAR_RE.search(val):
            raise ValueError(f"Invalid player ID {val!r} for dismissal key.")
    first, second = sorted((clean_a, clean_b))
    return f"{first}|{second}"


def _clean_player_id(raw: Any, field_name: str) -> tuple[str, str | None]:
    """Strip one player ID and reject control characters or spreadsheet float text."""
    if raw is None:
        return "", None
    val = str(raw).strip()
    if not val:
        return "", None
    if _CONTROL_CHAR_RE.search(val):
        return "", f"{field_name} cannot contain tabs or line breaks."
    if _FLOAT_ID_RE.match(val):
        return "", (
            f"{field_name} {val!r} looks like a decimal/scientific number "
            "(enter the exact text or integer ID)."
        )
    return val, None


def _to_override_shape(row: Mapping[str, Any]) -> dict[str, str]:
    """Normalize a DB or form dictionary into string fields for classification."""
    return {
        "source_system": _clean_text(row.get("source_system")).lower(),
        "source_player_id": _clean_text(row.get("source_player_id")),
        "target_ittf_id": _clean_text(row.get("target_ittf_id")),
        "target_source_system": _clean_text(row.get("target_source_system")),
        "target_source_player_id": _clean_text(row.get("target_source_player_id")),
        "notes": _clean_text(row.get("note") if "note" in row else row.get("notes")),
    }


def _to_db_payload(row: Mapping[str, str]) -> dict[str, str | None]:
    """Convert a validated override row into ``corrections.player_identity`` columns."""
    tgt_ittf = _clean_text(row.get("target_ittf_id"))
    tgt_sys = _clean_text(row.get("target_source_system"))
    tgt_pid = _clean_text(row.get("target_source_player_id"))
    note = _clean_text(row.get("notes"))
    return {
        "source_system": _clean_text(row.get("source_system")).lower(),
        "source_player_id": _clean_text(row.get("source_player_id")),
        "target_ittf_id": ("NONE" if tgt_ittf.upper() == "NONE" else tgt_ittf) or None,
        "target_source_system": (
            "NONE"
            if tgt_sys.upper() == "NONE"
            else (tgt_sys.lower() if tgt_sys else None)
        ),
        "target_source_player_id": (
            "NONE" if tgt_pid.upper() == "NONE" else (tgt_pid or None)
        ),
        "note": note or None,
    }


# ---------------------------------------------------------------------------
# DOB-safe default notes and flash summaries
# ---------------------------------------------------------------------------


def _default_ui_note(
    *,
    action_type: str,
    source_system: str,
    source_player_id: str,
    source_name: str,
    target_ittf_id: str,
    target_source_system: str,
    target_source_player_id: str,
    target_name: str,
    suggested_action: str,
) -> str:
    """Build a short default note containing NO birth dates."""
    src_label = _clean_text(source_name) or source_player_id
    clean_tgt_name = _clean_text(target_name)
    tgt_label = clean_tgt_name or target_source_player_id or target_ittf_id
    if action_type == "manual_ittf":
        return f"{src_label} -> WTT {target_ittf_id} (manual ITTF lookup)"
    if action_type == "wtt_approve":
        return f"{src_label} -> {tgt_label} (reviewed WTT match)"
    if action_type == "wtt_block":
        if target_ittf_id and clean_tgt_name:
            return f"{src_label}: confirmed not WTT {target_ittf_id} ({clean_tgt_name})"
        return f"{src_label}: confirmed no WTT match (WTT block)"
    if action_type == "cross_link":
        reason = _clean_text(suggested_action) or "cross-league link"
        return f"{src_label} -> {tgt_label} ({reason})"
    if action_type == "cross_block":
        return (
            f"{src_label}: confirmed not {target_source_system} "
            f"{target_source_player_id} ({tgt_label})"
        )
    if action_type == "intra_merge":
        return f"{src_label} duplicate {source_system} ID -> {target_source_player_id}"
    if action_type == "intra_dismiss":
        return f"Confirmed distinct {source_system} players: {src_label} vs {tgt_label}"
    return f"Reviewed {source_system}:{source_player_id}"


def _summarize_saved_identity(
    payload: Mapping[str, str | None],
    kind: str,
    *,
    verb: str = "Saved",
) -> str:
    """Format a user-facing flash message for a saved or updated identity row."""
    src = f"{payload['source_system']}:{payload['source_player_id']}"
    if kind == "wtt_link":
        return f"{verb} WTT link {src} -> ittf:{payload['target_ittf_id']}."
    if kind == "wtt_block":
        return f"{verb} WTT block (NONE) for {src}."
    if kind == "cross_block":
        return f"{verb} cross-league block (NONE/NONE) for {src}."
    if kind == "dual_block":
        return f"{verb} dual block (NONE / NONE/NONE) for {src}."
    if kind == "cross_link":
        return (
            f"{verb} cross-league link {src} -> "
            f"{payload['target_source_system']}:{payload['target_source_player_id']}."
        )
    if kind == "intra_merge":
        return (
            f"{verb} intra-league merge {src} -> "
            f"{payload['target_source_system']}:{payload['target_source_player_id']}."
        )
    return f"{verb} identity correction for {src}."


# ---------------------------------------------------------------------------
# Supplemental read-only warehouse state for pre-rebuild edits and undos
# ---------------------------------------------------------------------------


def _load_raw_league_ids_and_genders(
    conn: Connection[Any],
    *,
    has_identity: bool,
) -> tuple[dict[str, set[str]], dict[OverrideKey, str]]:
    """Read raw player IDs and canonical genders from each league's ID-map table.

    Needed when editing an already-merged intra-league row whose raw source ID no
    longer appears as its own canonical row in ``intermediate.int_player_identity``.
    """
    discover_fn = _facade_attr("_discover_id_map_tables", _discover_id_map_tables)
    known_raw_ids: dict[str, set[str]] = defaultdict(set)
    known_raw_genders: dict[OverrideKey, str] = {}

    for league, schema, table, raw_col, canon_col in discover_fn(conn):
        if has_identity:
            query = sql.SQL(
                """
                SELECT DISTINCT
                    m.{raw_col}::text AS raw_id,
                    i.gender
                FROM {tbl} AS m
                LEFT JOIN intermediate.int_player_identity AS i
                    ON i.source_system = %s
                   AND i.canonical_source_player_id = m.{canon_col}::text
                WHERE m.{raw_col} IS NOT NULL;
                """
            ).format(
                raw_col=sql.Identifier(raw_col),
                canon_col=sql.Identifier(canon_col),
                tbl=sql.Identifier(schema, table),
            )
            rows = conn.execute(query, (league,)).fetchall()
        else:
            query = sql.SQL(
                "SELECT DISTINCT {raw_col}::text AS raw_id, NULL::text AS gender "
                "FROM {tbl} WHERE {raw_col} IS NOT NULL;"
            ).format(
                raw_col=sql.Identifier(raw_col),
                tbl=sql.Identifier(schema, table),
            )
            rows = conn.execute(query).fetchall()
        for row in rows:
            rid = _clean_text(row.get("raw_id"))
            if rid:
                known_raw_ids[league].add(rid)
                gender = _clean_text(row.get("gender"))
                if gender:
                    known_raw_genders[(league, rid)] = gender

    return dict(known_raw_ids), known_raw_genders


def _load_identity_manual_state(
    conn: Connection[Any],
) -> tuple[dict[OverrideKey, str], dict[OverrideKey, str] | None]:
    """Read ``match_method`` and ``own_ittf_id`` from ``int_player_identity``.

    Distinguishes manual links (which may be edited or undone before the next dbt
    rebuild) from automatic links, and distinguishes a player's own ITTF ID from
    an ITTF ID inherited from a higher-priority cross-league anchor.
    """
    manual_methods: dict[OverrideKey, str] = {}
    own_ittf_by_key: dict[OverrideKey, str] | None = None

    cols_rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'intermediate'
          AND table_name = 'int_player_identity';
        """
    ).fetchall()
    id_cols = {str(r["column_name"]) for r in cols_rows}

    if "match_method" in id_cols:
        for row in conn.execute(
            """
            SELECT
                source_system,
                canonical_source_player_id,
                match_method
            FROM intermediate.int_player_identity
            WHERE match_method IN (
                'manual_override',
                'manual_block',
                'manual_cross_league',
                'manual_cross_league_block'
            );
            """
        ).fetchall():
            src = _clean_text(row.get("source_system")).lower()
            pid = _clean_text(row.get("canonical_source_player_id"))
            method = _clean_text(row.get("match_method"))
            if src and pid and method:
                manual_methods[(src, pid)] = method

    if "own_ittf_id" in id_cols:
        own_ittf_by_key = {}
        for row in conn.execute(
            """
            SELECT
                source_system,
                canonical_source_player_id,
                own_ittf_id
            FROM intermediate.int_player_identity
            WHERE own_ittf_id IS NOT NULL;
            """
        ).fetchall():
            src = _clean_text(row.get("source_system")).lower()
            pid = _clean_text(row.get("canonical_source_player_id"))
            oid = _clean_text(row.get("own_ittf_id"))
            if src and pid and oid:
                own_ittf_by_key[(src, pid)] = oid

    return manual_methods, own_ittf_by_key


def _load_empty_wtt_and_dismissals(
    conn: Connection[Any],
) -> tuple[set[str], set[tuple[str, str]]]:
    """Read known-empty WTT profile IDs and active duplicate-pair dismissals."""
    empty_raw_wtt_ids: set[str] = set()
    active_dup_dismissals: set[tuple[str, str]] = set()

    raw_wtt_reg = conn.execute(
        "SELECT to_regclass('ingest_wtt.player_details_raw') IS NOT NULL AS ok;"
    ).fetchone()
    if raw_wtt_reg and bool(raw_wtt_reg["ok"]):
        for row in conn.execute(
            """
            SELECT player_id::text AS ittf_id
            FROM ingest_wtt.player_details_raw
            WHERE received_count = 0;
            """
        ).fetchall():
            eid = _clean_text(row.get("ittf_id"))
            if eid:
                empty_raw_wtt_ids.add(eid)

    dis_reg = conn.execute(
        "SELECT to_regclass('corrections.dismissal') IS NOT NULL AS ok;"
    ).fetchone()
    if dis_reg and bool(dis_reg["ok"]):
        for row in conn.execute(
            """
            SELECT source_system, item_key
            FROM corrections.dismissal
            WHERE status = 'active'
              AND check_name = %s;
            """,
            (IDENTITY_DISMISSAL_CHECK,),
        ).fetchall():
            src = _clean_text(row.get("source_system")).lower()
            ikey = _clean_text(row.get("item_key"))
            if src and ikey:
                active_dup_dismissals.add((src, ikey))

    return empty_raw_wtt_ids, active_dup_dismissals


def _fetch_supplemental_state(conn: Connection[Any]) -> _LiveSupplementalState:
    """Load raw league IDs/genders, dbt manual match methods, and dismissals."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        conn.execute("SET LOCAL jit = off;")

        id_reg = conn.execute(
            "SELECT to_regclass('intermediate.int_player_identity') IS NOT NULL AS ok;"
        ).fetchone()
        has_identity = bool(id_reg and id_reg["ok"])

        known_raw_ids, known_raw_genders = _load_raw_league_ids_and_genders(
            conn,
            has_identity=has_identity,
        )
        if has_identity:
            manual_methods, own_ittf_by_key = _load_identity_manual_state(conn)
        else:
            manual_methods, own_ittf_by_key = {}, None
        empty_raw_wtt_ids, active_dup_dismissals = _load_empty_wtt_and_dismissals(conn)

    return _LiveSupplementalState(
        known_raw_ids=known_raw_ids,
        known_raw_genders=known_raw_genders,
        manual_match_methods=manual_methods,
        own_ittf_by_key=own_ittf_by_key,
        empty_raw_wtt_ids=empty_raw_wtt_ids,
        active_dup_dismissal_pairs=active_dup_dismissals,
        has_live_db_state=True,
    )
