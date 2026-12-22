"""ADR 0019 identity stewardship actions and live validation for the Review UI.

Handles saving, editing, undoing, and redoing ``corrections.player_identity``
and ``corrections.dismissal`` (``players_possible_duplicates``) entries with
full parity against ``plan_identity_override_updates`` and dbt's
``assert_int_player_overrides_valid`` / ``assert_int_player_identity_conflicts``
tests across any number of leagues (including 3+ league clusters). Exact birth
dates are never logged or embedded in auto-generated notes.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.profile_keys import _discover_id_map_tables
from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    reactivate_correction,
    revert_correction,
    save_correction,
)
from tt_stats.corrections.schema import (
    DEFAULT_SNAPSHOT_PATH,
    CorrectionError,
)
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.players.identity_review import (
    LiveIdentityContext,
    OverrideKey,
    _classify_override_row,
    _clean_text,
    _fetch_live_identity_context,
    _merge_notes,
    _read_overrides_from_db,
    _same_override_effect,
)
from tt_stats.review_ui.data import table_label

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


MAX_IDENTITY_BATCH_ROWS = 200


@dataclass(frozen=True, slots=True)
class IdentityBatchRow:
    """One queued player-link row submitted by the batch Update database bar."""

    action_type: str = ""
    source_system: str = ""
    source_player_id: str = ""
    target_ittf_id: str = ""
    source_name: str = ""
    target_name: str = ""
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
    return {
        "source_system": _clean_text(row.get("source_system")).lower(),
        "source_player_id": _clean_text(row.get("source_player_id")),
        "target_ittf_id": _clean_text(row.get("target_ittf_id")),
        "target_source_system": _clean_text(row.get("target_source_system")),
        "target_source_player_id": _clean_text(row.get("target_source_player_id")),
        "notes": _clean_text(row.get("note") if "note" in row else row.get("notes")),
    }


def _to_db_payload(row: Mapping[str, str]) -> dict[str, str | None]:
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


def _fetch_supplemental_state(conn: Connection[Any]) -> _LiveSupplementalState:
    """Load raw league IDs/genders, dbt manual match methods, and dismissals."""
    known_raw_ids: dict[str, set[str]] = defaultdict(set)
    known_raw_genders: dict[OverrideKey, str] = {}
    manual_methods: dict[OverrideKey, str] = {}
    own_ittf_by_key: dict[OverrideKey, str] | None = None
    empty_raw_wtt_ids: set[str] = set()
    active_dup_dismissals: set[tuple[str, str]] = set()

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

        for league, schema, table, raw_col, canon_col in _discover_id_map_tables(conn):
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
                    g = _clean_text(row.get("gender"))
                    if g:
                        known_raw_genders[(league, rid)] = g

        if has_identity:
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

    return _LiveSupplementalState(
        known_raw_ids=dict(known_raw_ids),
        known_raw_genders=known_raw_genders,
        manual_match_methods=manual_methods,
        own_ittf_by_key=own_ittf_by_key,
        empty_raw_wtt_ids=empty_raw_wtt_ids,
        active_dup_dismissal_pairs=active_dup_dismissals,
        has_live_db_state=True,
    )


def _resolve_cluster_state(
    final_state: Mapping[OverrideKey, Mapping[str, str]],
    *,
    context: LiveIdentityContext,
    manual_match_methods: Mapping[OverrideKey, str] | None = None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None = None,
    has_live_db_state: bool = False,
) -> _ResolvedClusterState:
    """Compute transitive root anchors, ITTF inheritance, and WTT blocks."""
    methods = manual_match_methods or {}

    # 1. Effective direct cross-league links (live non-manual + active overrides).
    effective_cross_links: dict[OverrideKey, OverrideKey] = {}
    for src_k, anc_k in (context.known_linked_anchor_by_key or {}).items():
        if methods.get(src_k) == "manual_cross_league":
            # Active manual cross_link rows are re-added from final_state below;
            # reverted or edited-away manual links must not stay stale.
            continue
        override_row = final_state.get(src_k)
        if override_row is not None and _classify_override_row(override_row) in (
            "cross_block",
            "dual_block",
            "wtt_link",
            "cross_link",
            "intra_merge",
        ):
            continue
        effective_cross_links[src_k] = anc_k

    for src_k, r in final_state.items():
        if _classify_override_row(r) == "cross_link":
            effective_cross_links[src_k] = (
                r["target_source_system"].lower(),
                r["target_source_player_id"],
            )

    # 2. Resolve transitive root anchors across 2, 3, or N leagues.
    all_linked_nodes = set(effective_cross_links) | set(effective_cross_links.values())
    root_anchor: dict[OverrideKey, OverrideKey] = {}
    for node in all_linked_nodes:
        cur = node
        visited: set[OverrideKey] = {cur}
        while cur in effective_cross_links:
            nxt = effective_cross_links[cur]
            if nxt in visited:
                break
            visited.add(nxt)
            cur = nxt
        root_anchor[node] = cur

    cluster_members: dict[OverrideKey, set[OverrideKey]] = defaultdict(set)
    children_by_root: dict[OverrideKey, set[OverrideKey]] = defaultdict(set)
    anchor_claims: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for node, root in root_anchor.items():
        cluster_members[root].add(node)
        if node != root:
            children_by_root[root].add(node)
            anchor_claims[(node[0], root[0], root[1])].add(node[1])

    # 3. Effective WTT blocks (active overrides + live non-DB synthetic fallback,
    #    propagated across entire transitive clusters).
    own_wtt_blocked: set[OverrideKey] = {
        k
        for k, r in final_state.items()
        if _classify_override_row(r) in ("wtt_block", "dual_block")
    }
    if not has_live_db_state and own_ittf_by_key is None:
        own_wtt_blocked.update(context.known_wtt_blocked_keys)

    effective_wtt_blocked: set[OverrideKey] = set(own_wtt_blocked)
    for members in cluster_members.values():
        if any(m in own_wtt_blocked for m in members):
            effective_wtt_blocked.update(members)

    # 4. Own (non-inherited) effective ITTF IDs, then transitive cluster inheritance.
    base_ittf = (
        own_ittf_by_key if own_ittf_by_key is not None else context.known_ittf_by_key
    )
    own_effective_ittf: dict[OverrideKey, str] = {}
    for src_k, ittf_id in base_ittf.items():
        if methods.get(src_k) == "manual_override":
            continue
        override_row = final_state.get(src_k)
        if override_row is not None and _classify_override_row(override_row) in (
            "wtt_link",
            "wtt_block",
            "dual_block",
            "intra_merge",
        ):
            continue
        if own_ittf_by_key is None and src_k in effective_cross_links:
            # In synthetic contexts without own_ittf_id, keep non-anchor entries
            # only if we want child conflict detection separately.
            own_effective_ittf[src_k] = ittf_id
            continue
        own_effective_ittf[src_k] = ittf_id

    for src_k, r in final_state.items():
        if _classify_override_row(r) == "wtt_link":
            own_effective_ittf[src_k] = r["target_ittf_id"]

    effective_ittf_by_key: dict[OverrideKey, str] = {}
    for src_k, ittf_id in own_effective_ittf.items():
        if src_k in effective_wtt_blocked:
            continue
        if src_k in effective_cross_links:
            continue
        effective_ittf_by_key[src_k] = ittf_id

    for node, root in root_anchor.items():
        if node == root or root in effective_wtt_blocked:
            continue
        inherited = effective_ittf_by_key.get(root, "")
        if inherited:
            effective_ittf_by_key[node] = inherited

    ittf_claims: dict[tuple[str, str], set[str]] = defaultdict(set)
    ittf_claimants_all: dict[str, set[OverrideKey]] = defaultdict(set)
    for (s_sys, s_id), ittf_id in effective_ittf_by_key.items():
        ittf_claims[(s_sys, ittf_id)].add(s_id)
        ittf_claimants_all[ittf_id].add((s_sys, s_id))

    return _ResolvedClusterState(
        effective_cross_links=effective_cross_links,
        root_anchor=root_anchor,
        cluster_members=dict(cluster_members),
        children_by_root=dict(children_by_root),
        anchor_claims=dict(anchor_claims),
        own_effective_ittf=own_effective_ittf,
        effective_ittf_by_key=effective_ittf_by_key,
        ittf_claims=dict(ittf_claims),
        ittf_claimants_all=dict(ittf_claimants_all),
        effective_wtt_blocked=effective_wtt_blocked,
    )


def _check_anchor_secondary_wtt_conflicts(
    anchor_key: OverrideKey,
    cluster: _ResolvedClusterState,
    *,
    errors: list[str],
) -> None:
    """Enforce ``assert_int_player_identity_conflicts`` secondary WTT agreement."""
    root = cluster.root_anchor.get(anchor_key, anchor_key)
    if root in cluster.effective_wtt_blocked:
        return
    root_ittf = cluster.effective_ittf_by_key.get(root, "")
    for child_k in sorted(cluster.children_by_root.get(root, ())):
        child_own = cluster.own_effective_ittf.get(child_k, "")
        if not child_own:
            continue
        if not root_ittf:
            errors.append(
                f"Cannot leave anchor {root[0]}:{root[1]} without an ITTF ID "
                f"while linked player {child_k[0]}:{child_k[1]} has own "
                f"ittf={child_own} (would fail secondary_wtt_conflict_with_anchor)."
            )
        elif child_own != root_ittf:
            errors.append(
                f"Cannot set ittf={root_ittf} on {root[0]}:{root[1]}: "
                f"linked player {child_k[0]}:{child_k[1]} already has "
                f"ittf={child_own}."
            )


def validate_identity_candidate(
    candidate: Mapping[str, Any],
    existing_active_rows: Sequence[Mapping[str, Any]],
    *,
    context: LiveIdentityContext,
    known_raw_ids: Mapping[str, set[str]] | None = None,
    known_raw_genders: Mapping[OverrideKey, str] | None = None,
    manual_match_methods: Mapping[OverrideKey, str] | None = None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None = None,
    empty_raw_wtt_ids: set[str] | None = None,
    active_dup_dismissal_pairs: set[tuple[str, str]] | None = None,
    has_live_db_state: bool = False,
    allow_replace_key: bool = False,
    allow_unfetched_wtt_id: bool = True,
) -> IdentityValidationOutcome:
    """Validate one proposed ``player_identity`` row against ADR 0019 invariants.

    Matches ``plan_identity_override_updates`` and dbt's
    ``assert_int_player_overrides_valid`` / ``assert_int_player_identity_conflicts``
    across any number of leagues, while allowing unfetched numeric WTT IDs to be
    queued for ``make refresh-all``.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not context.identity_table_exists:
        return IdentityValidationOutcome(
            ok=False,
            errors=(
                "intermediate.int_player_identity is not built yet; "
                "run `make rebuild-all` before saving identity corrections.",
            ),
        )

    src_sys = _clean_text(candidate.get("source_system")).lower()
    src_id, src_id_err = _clean_player_id(
        candidate.get("source_player_id"), "source_player_id"
    )
    if src_id_err:
        errors.append(src_id_err)

    raw_ittf = _clean_text(candidate.get("target_ittf_id"))
    if raw_ittf.upper() == "NONE":
        tgt_ittf = "NONE"
    else:
        tgt_ittf, ittf_err = _clean_player_id(raw_ittf, "target_ittf_id")
        if ittf_err:
            errors.append(ittf_err)

    raw_tgt_sys = _clean_text(candidate.get("target_source_system"))
    tgt_sys = "NONE" if raw_tgt_sys.upper() == "NONE" else raw_tgt_sys.lower()

    raw_tgt_id = _clean_text(candidate.get("target_source_player_id"))
    if raw_tgt_id.upper() == "NONE":
        tgt_id = "NONE"
    else:
        tgt_id, tgt_id_err = _clean_player_id(raw_tgt_id, "target_source_player_id")
        if tgt_id_err:
            errors.append(tgt_id_err)

    raw_note = candidate.get("note") if "note" in candidate else candidate.get("notes")
    note = _clean_text(raw_note)

    if not src_sys or not _SAFE_IDENT_RE.match(src_sys):
        errors.append(f"Invalid source_system {src_sys!r}.")
    elif src_sys in _DISALLOWED_SOURCE_SYSTEMS:
        errors.append(
            f"source_system {src_sys!r} cannot be overridden in player_identity."
        )
    elif context.source_priorities and src_sys not in context.source_priorities:
        errors.append(
            f"Unknown source_system {src_sys!r} (not present in "
            "intermediate.int_player_identity)."
        )

    if not src_id:
        errors.append("source_player_id is required.")

    cand_row: dict[str, str] = {
        "source_system": src_sys,
        "source_player_id": src_id,
        "target_ittf_id": tgt_ittf,
        "target_source_system": tgt_sys,
        "target_source_player_id": tgt_id,
        "notes": note,
    }
    kind = _classify_override_row(cand_row)
    if kind == "invalid":
        errors.append(
            "Invalid target shape: set either target_ittf_id (numeric or NONE), "
            "or target_source_system + target_source_player_id (league ID or "
            "NONE/NONE), or dual block NONE/NONE/NONE."
        )

    if kind == "wtt_link" and not ITTF_ID_RE.fullmatch(tgt_ittf):
        errors.append(f"ITTF ID {tgt_ittf} is not valid. {ITTF_ID_RULE}.")

    if kind in ("cross_link", "intra_merge"):
        if tgt_sys in _DISALLOWED_SOURCE_SYSTEMS or not _SAFE_IDENT_RE.match(tgt_sys):
            errors.append(f"Invalid target_source_system {tgt_sys!r}.")
        elif context.source_priorities and tgt_sys not in context.source_priorities:
            errors.append(
                f"Unknown target_source_system {tgt_sys!r} "
                "(not present in intermediate.int_player_identity)."
            )
        if tgt_id.upper() == "NONE":
            errors.append(
                "target_source_player_id cannot be 'NONE' unless "
                "target_source_system is also 'NONE'."
            )

    if errors:
        return IdentityValidationOutcome(ok=False, kind=kind, errors=tuple(errors))

    # Index existing active overrides.
    existing_by_key: dict[OverrideKey, dict[str, str]] = {}
    for raw in existing_active_rows:
        shaped = _to_override_shape(raw)
        ek = (shaped["source_system"], shaped["source_player_id"])
        if ek[0] and ek[1]:
            existing_by_key[ek] = shaped

    key: OverrideKey = (src_sys, src_id)
    existing = existing_by_key.get(key)
    upgraded_dual = False

    if not allow_replace_key and existing is not None:
        if _same_override_effect(existing, cand_row):
            return IdentityValidationOutcome(
                ok=True,
                normalized_row=_to_db_payload(existing),
                kind=_classify_override_row(existing),
                noop=True,
            )
        ex_kind = _classify_override_row(existing)
        if ex_kind == "dual_block" and kind in ("wtt_block", "cross_block"):
            return IdentityValidationOutcome(
                ok=True,
                normalized_row=_to_db_payload(existing),
                kind="dual_block",
                noop=True,
            )
        if {ex_kind, kind} in (
            {"wtt_block", "cross_block"},
            {"wtt_block", "dual_block"},
            {"cross_block", "dual_block"},
        ):
            cand_row = {
                "source_system": src_sys,
                "source_player_id": src_id,
                "target_ittf_id": "NONE",
                "target_source_system": "NONE",
                "target_source_player_id": "NONE",
                "notes": _merge_notes(existing["notes"], note),
            }
            kind = "dual_block"
            upgraded_dual = True
        else:
            return IdentityValidationOutcome(
                ok=False,
                kind=kind,
                errors=(
                    f"Conflict for {src_sys}:{src_id}: already overridden as "
                    f"{ex_kind} (target_ittf_id={existing['target_ittf_id']!r}, "
                    f"target_source={existing['target_source_system']}:"
                    f"{existing['target_source_player_id']}). Edit or undo the "
                    "existing correction on Saved fixes first.",
                ),
            )

    final_state: dict[OverrideKey, dict[str, str]] = dict(existing_by_key)
    final_state[key] = cand_row

    # Build transitive cluster graph & effective state.
    # For synthetic parity tests where `allow_replace_key=True` replaces a live
    # WTT block without full DB state, drop the replaced key from synthetic blocks.
    effective_ctx = context
    if (
        allow_replace_key
        and not has_live_db_state
        and own_ittf_by_key is None
        and existing is not None
        and _classify_override_row(existing) in ("wtt_block", "dual_block")
        and kind not in ("wtt_block", "dual_block")
        and key in context.known_wtt_blocked_keys
    ):
        effective_ctx = LiveIdentityContext(
            source_priorities=context.source_priorities,
            known_ittf_by_key=context.known_ittf_by_key,
            known_wtt_blocked_keys=context.known_wtt_blocked_keys - {key},
            existing_canonical_ids=context.existing_canonical_ids,
            known_linked_anchor_by_key=context.known_linked_anchor_by_key,
            known_gender_by_key=context.known_gender_by_key,
            known_wtt_genders=context.known_wtt_genders,
            known_raw_wtt_genders=context.known_raw_wtt_genders,
            identity_table_exists=context.identity_table_exists,
        )

    cluster = _resolve_cluster_state(
        final_state,
        context=effective_ctx,
        manual_match_methods=manual_match_methods,
        own_ittf_by_key=own_ittf_by_key,
        has_live_db_state=has_live_db_state,
    )

    # Validate player ID existence.
    known_canon_src = context.existing_canonical_ids.get(src_sys)
    if kind != "intra_merge":
        if known_canon_src is not None and src_id not in known_canon_src:
            errors.append(
                f"Unknown canonical player ID {src_sys}:{src_id} "
                "(not found in intermediate.int_player_identity)."
            )
    else:
        raw_src_set = (known_raw_ids or {}).get(src_sys) or set()
        valid_intra_ids = raw_src_set | (known_canon_src or set())
        if valid_intra_ids:
            if src_id not in valid_intra_ids:
                errors.append(
                    f"Unknown player ID {src_sys}:{src_id} for intra-league merge."
                )
            if tgt_id not in valid_intra_ids:
                errors.append(
                    f"Unknown target player ID {src_sys}:{tgt_id} "
                    "for intra-league merge."
                )

    if kind == "cross_link":
        known_canon_tgt = context.existing_canonical_ids.get(tgt_sys)
        if known_canon_tgt is not None and tgt_id not in known_canon_tgt:
            errors.append(
                f"Unknown target canonical player ID {tgt_sys}:{tgt_id} "
                "(not found in intermediate.int_player_identity)."
            )

    # Kind-specific global invariants.
    unfetched_wtt_id: str | None = None
    genders = context.known_gender_by_key or {}
    raw_genders_map = known_raw_genders or {}
    src_gender = genders.get(key) or raw_genders_map.get(key, "")
    tgt_key: OverrideKey = (tgt_sys, tgt_id)
    empty_raw_wtt = empty_raw_wtt_ids or set()
    dismissed_dups = active_dup_dismissal_pairs or set()

    if kind == "wtt_link":
        if key in cluster.effective_wtt_blocked:
            errors.append(
                f"Cannot link WTT-blocked {src_sys}:{src_id} (or its cluster) "
                f"to WTT {tgt_ittf}."
            )
        wtt_genders = context.known_wtt_genders or {}
        raw_wtt_genders = context.known_raw_wtt_genders or {}
        if tgt_ittf in wtt_genders or tgt_ittf in raw_wtt_genders:
            wtt_gender = wtt_genders.get(tgt_ittf) or raw_wtt_genders.get(tgt_ittf)
            if wtt_gender and (not src_gender or wtt_gender != src_gender):
                errors.append(
                    f"Gender mismatch for {src_sys}:{src_id} "
                    f"({src_gender or 'unknown'}) -> WTT {tgt_ittf} ({wtt_gender})."
                )
            if tgt_ittf not in wtt_genders:
                warnings.append(
                    f"WTT ID {tgt_ittf} is already in raw data; "
                    "run `make rebuild-all` to apply."
                )
        elif tgt_ittf in empty_raw_wtt:
            errors.append(
                f"WTT ID {tgt_ittf} was previously fetched from WTT with an empty "
                "profile (not a valid WTT player ID; dbt would reject it)."
            )
        elif (
            context.known_wtt_genders is not None
            or context.known_raw_wtt_genders is not None
        ):
            if allow_unfetched_wtt_id:
                unfetched_wtt_id = tgt_ittf
                warnings.append(
                    f"WTT ID {tgt_ittf} is not fetched yet. The player stays "
                    "unlinked until your next `make refresh-all` fetches it."
                )
            else:
                errors.append(
                    f"WTT ID {tgt_ittf} is not present in marts_wtt.dim_players "
                    "or ingest_wtt.player_details_raw."
                )

        # Cross-league shared_player_sk gender check (catches unfetched IDs and
        # NULL-gender WTT stubs shared across M/F leagues).
        if src_gender:
            for other_k in sorted(cluster.ittf_claimants_all.get(tgt_ittf, ())):
                if other_k == key:
                    continue
                other_gender = genders.get(other_k, "")
                if other_gender and other_gender != src_gender:
                    errors.append(
                        f"Cross-league gender mismatch on shared WTT {tgt_ittf}: "
                        f"{src_sys}:{src_id} ({src_gender}) conflicts with "
                        f"{other_k[0]}:{other_k[1]} ({other_gender})."
                    )

        claimants = cluster.ittf_claims.get((src_sys, tgt_ittf), set())
        if len(claimants) > 1:
            errors.append(
                f"Same-league ITTF collision for {src_sys} -> ittf {tgt_ittf}: "
                f"claimed by {sorted(claimants)}."
            )

        _check_anchor_secondary_wtt_conflicts(key, cluster, errors=errors)
        root_k = cluster.root_anchor.get(key, key)
        for child_sys, _child_id in sorted(cluster.children_by_root.get(root_k, ())):
            child_claimants = cluster.ittf_claims.get((child_sys, tgt_ittf), set())
            if len(child_claimants) > 1:
                errors.append(
                    f"Transitive same-league ITTF collision for {child_sys} -> "
                    f"ittf {tgt_ittf}: claimed by {sorted(child_claimants)}."
                )

    elif kind == "intra_merge":
        if src_id == tgt_id:
            errors.append(f"Self-loop rejected for {src_sys}:{src_id}.")
        else:
            try:
                pair_key = format_duplicate_pair_key(src_id, tgt_id)
            except ValueError as exc:
                errors.append(str(exc))
            else:
                if (src_sys, pair_key) in dismissed_dups:
                    errors.append(
                        f"Cannot merge {src_sys}:{src_id} -> {tgt_id}: an active "
                        "dismissal marks this pair as distinct players. Undo the "
                        "dismissal on Saved fixes first."
                    )

        for other_k, other_r in final_state.items():
            if other_k == key:
                continue
            other_kind = _classify_override_row(other_r)
            other_tgt = (
                other_r["target_source_system"].lower(),
                other_r["target_source_player_id"],
            )
            if other_kind in ("intra_merge", "cross_link") and other_tgt == key:
                errors.append(
                    f"Cannot merge away {src_sys}:{src_id}: it is already a target "
                    f"of {other_kind} from {other_k[0]}:{other_k[1]}."
                )
            if other_kind == "intra_merge" and other_k == tgt_key:
                errors.append(
                    f"Intra-league chain rejected: {src_sys}:{src_id} -> "
                    f"{tgt_id} -> {other_r['target_source_player_id']}."
                )

        tgt_gender = genders.get(tgt_key) or raw_genders_map.get(tgt_key, "")
        if src_gender and tgt_gender and src_gender != tgt_gender:
            errors.append(
                f"Gender mismatch for intra-league merge {src_sys}:{src_id} "
                f"({src_gender}) -> {tgt_id} ({tgt_gender})."
            )

        src_ittf = cluster.own_effective_ittf.get(key, "")
        tgt_ittf_eff = cluster.effective_ittf_by_key.get(tgt_key, "")
        if src_ittf and tgt_ittf_eff and src_ittf != tgt_ittf_eff:
            errors.append(
                f"Cannot merge {src_sys}:{src_id} (ittf={src_ittf}) into "
                f"{tgt_id} (ittf={tgt_ittf_eff}): conflicting ITTF IDs."
            )

    elif kind == "cross_link":
        if (
            src_sys in context.source_priorities
            and tgt_sys in context.source_priorities
            and context.source_priorities[tgt_sys] >= context.source_priorities[src_sys]
        ):
            errors.append(
                f"Invalid anchor direction for {src_sys}:{src_id} -> "
                f"{tgt_sys}:{tgt_id} (target must be higher priority)."
            )
        if genders:
            tgt_gender = genders.get(tgt_key, "")
            if not src_gender or not tgt_gender or src_gender != tgt_gender:
                errors.append(
                    f"Gender mismatch for cross-league link {src_sys}:{src_id} "
                    f"({src_gender or 'unknown'}) -> {tgt_sys}:{tgt_id} "
                    f"({tgt_gender or 'unknown'})."
                )

        root_tgt = cluster.root_anchor.get(tgt_key, tgt_key)
        claimants = cluster.anchor_claims.get(
            (src_sys, root_tgt[0], root_tgt[1]), set()
        )
        if len(claimants) > 1:
            errors.append(
                f"Same-league anchor collision for {src_sys} -> "
                f"{root_tgt[0]}:{root_tgt[1]}: claimed by {sorted(claimants)}."
            )

        tgt_row = final_state.get(tgt_key)
        if tgt_row is not None and _classify_override_row(tgt_row) in (
            "cross_link",
            "intra_merge",
        ):
            errors.append(
                f"Chained cross-league redirect rejected: {src_sys}:{src_id} -> "
                f"{tgt_sys}:{tgt_id} (target already redirects)."
            )
        for other_k, other_r in final_state.items():
            if other_k == key:
                continue
            if (
                _classify_override_row(other_r) == "cross_link"
                and (
                    other_r["target_source_system"].lower(),
                    other_r["target_source_player_id"],
                )
                == key
            ):
                errors.append(
                    f"Chained cross-league redirect rejected: "
                    f"{other_k[0]}:{other_k[1]} -> {src_sys}:{src_id} -> "
                    f"{tgt_sys}:{tgt_id}."
                )

        # Check WTT-block isolation and ITTF consistency against transitive root.
        pre_state = dict(existing_by_key)
        pre_state.pop(key, None)
        pre_cluster = _resolve_cluster_state(
            pre_state,
            context=effective_ctx,
            manual_match_methods=manual_match_methods,
            own_ittf_by_key=own_ittf_by_key,
            has_live_db_state=has_live_db_state,
        )
        src_blocked = key in pre_cluster.effective_wtt_blocked
        tgt_blocked = root_tgt in pre_cluster.effective_wtt_blocked
        tgt_ittf_eff = pre_cluster.effective_ittf_by_key.get(root_tgt, "")
        own_src_ittf = cluster.own_effective_ittf.get(key, "")

        if tgt_ittf_eff and own_src_ittf and own_src_ittf != tgt_ittf_eff:
            errors.append(
                f"Cannot link {src_sys}:{src_id} (ittf={own_src_ittf}) to "
                f"{root_tgt[0]}:{root_tgt[1]} (ittf={tgt_ittf_eff}): "
                "conflicting ITTF IDs."
            )
        if own_src_ittf and not tgt_ittf_eff and not tgt_blocked:
            errors.append(
                f"Cannot cross-link {src_sys}:{src_id} (already has own "
                f"ittf={own_src_ittf}) to unmatched anchor "
                f"{root_tgt[0]}:{root_tgt[1]}: set target_ittf_id={own_src_ittf} "
                f"on {root_tgt[0]}:{root_tgt[1]} instead."
            )
        if tgt_ittf_eff:
            ittf_claimants = cluster.ittf_claims.get((src_sys, tgt_ittf_eff), set())
            if len(ittf_claimants) > 1:
                errors.append(
                    f"Transitive same-league ITTF collision for {src_sys} -> "
                    f"ittf {tgt_ittf_eff}: claimed by {sorted(ittf_claimants)}."
                )
        if src_blocked and tgt_ittf_eff:
            errors.append(
                f"Cannot link WTT-blocked {src_sys}:{src_id} to WTT-matched "
                f"{root_tgt[0]}:{root_tgt[1]} (ittf={tgt_ittf_eff})."
            )
        elif src_blocked:
            warnings.append(
                f"WTT block on {src_sys}:{src_id} will also block "
                f"{root_tgt[0]}:{root_tgt[1]}'s cluster from WTT suggestions."
            )
        elif tgt_blocked:
            warnings.append(
                f"WTT block on {root_tgt[0]}:{root_tgt[1]} will also block "
                f"{src_sys}:{src_id}'s cluster from WTT suggestions."
            )

    elif kind in ("wtt_block", "cross_block", "dual_block"):
        if kind == "cross_block":
            # Removing/replacing a WTT link or WTT block on an anchor with a
            # cross_block must not orphan a linked child's own_ittf_id.
            _check_anchor_secondary_wtt_conflicts(key, cluster, errors=errors)
        if kind in ("cross_block", "dual_block"):
            warnings.append(
                f"Cross-league NONE/NONE block on {src_sys}:{src_id} silences "
                "cross-league suggestions for this player's cluster."
            )
        root_k = cluster.root_anchor.get(key, key)
        if kind in ("wtt_block", "dual_block") and cluster.children_by_root.get(root_k):
            warnings.append(
                f"WTT block on {src_sys}:{src_id} also blocks its linked "
                "cluster member(s) from WTT suggestions."
            )

    if errors:
        return IdentityValidationOutcome(
            ok=False,
            kind=kind,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

    return IdentityValidationOutcome(
        ok=True,
        normalized_row=_to_db_payload(cand_row),
        kind=kind,
        noop=False,
        upgraded_to_dual_block=upgraded_dual,
        unfetched_wtt_id=unfetched_wtt_id,
        warnings=tuple(warnings),
    )


def validate_identity_undo(
    row_to_revert: Mapping[str, Any],
    existing_active_rows: Sequence[Mapping[str, Any]],
    *,
    context: LiveIdentityContext,
    manual_match_methods: Mapping[OverrideKey, str] | None = None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None = None,
    has_live_db_state: bool = False,
) -> tuple[str, ...]:
    """Check whether reverting ``row_to_revert`` would break dbt identity invariants."""
    if not context.identity_table_exists:
        return ()

    shaped = _to_override_shape(row_to_revert)
    rev_key: OverrideKey = (shaped["source_system"], shaped["source_player_id"])
    rev_kind = _classify_override_row(shaped)
    if rev_kind not in ("wtt_link", "wtt_block", "dual_block"):
        return ()

    remaining: dict[OverrideKey, dict[str, str]] = {}
    for raw in existing_active_rows:
        s = _to_override_shape(raw)
        ek = (s["source_system"], s["source_player_id"])
        if ek != rev_key and ek[0] and ek[1]:
            remaining[ek] = s

    post_cluster = _resolve_cluster_state(
        remaining,
        context=context,
        manual_match_methods=manual_match_methods,
        own_ittf_by_key=own_ittf_by_key,
        has_live_db_state=has_live_db_state,
    )
    errors: list[str] = []
    _check_anchor_secondary_wtt_conflicts(rev_key, post_cluster, errors=errors)
    return tuple(errors)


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


def save_identity_action(
    conn: Connection[Any],
    *,
    action_type: str,
    source_system: str,
    source_player_id: str,
    target_ittf_id: str = "",
    target_source_system: str = "",
    target_source_player_id: str = "",
    source_name: str = "",
    target_name: str = "",
    suggested_action: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and persist one identity decision from To fix or Search."""
    action = _clean_text(action_type).lower()
    src_sys = _clean_text(source_system).lower()
    src_id = _clean_text(source_player_id)
    tgt_ittf = _clean_text(target_ittf_id)
    tgt_sys = _clean_text(target_source_system).lower()
    tgt_pid = _clean_text(target_source_player_id)
    sugg = _clean_text(suggested_action)
    user_note = _clean_text(note)

    if action == "intra_dismiss":
        return _save_intra_dismissal(
            conn,
            source_system=src_sys,
            player_1_id=src_id,
            player_2_id=tgt_pid,
            player_1_name=source_name,
            player_2_name=target_name,
            note=user_note,
            snapshot_path=snapshot_path,
        )

    if action == "cross_link" and sugg == "repoint_lower_cluster_members_to_higher":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                "Cannot auto-link a multi-member cluster row "
                "(repoint_lower_cluster_members_to_higher); update member rows "
                "individually on Saved fixes."
            ),
        )

    if action == "cross_block" and sugg in (
        "set_target_ittf_id_on_lower",
        "set_target_ittf_id_on_higher",
    ):
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Cannot apply cross-league NONE/NONE block to {sugg}: "
                "blocking here would globally hide valid WTT or cross-league matches."
            ),
        )

    effective_note = user_note or _default_ui_note(
        action_type=action,
        source_system=src_sys,
        source_player_id=src_id,
        source_name=source_name,
        target_ittf_id=tgt_ittf,
        target_source_system=tgt_sys,
        target_source_player_id=tgt_pid,
        target_name=target_name,
        suggested_action=sugg,
    )

    candidate: dict[str, Any]
    if action in ("wtt_approve", "manual_ittf"):
        if not tgt_ittf or tgt_ittf.upper() == "NONE":
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Enter an ITTF ID. {ITTF_ID_RULE}.",
            )
        candidate = {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": tgt_ittf,
            "target_source_system": None,
            "target_source_player_id": None,
            "note": effective_note,
        }
    elif action == "wtt_block":
        candidate = {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": "NONE",
            "target_source_system": None,
            "target_source_player_id": None,
            "note": effective_note,
        }
    elif action == "cross_link":
        candidate = {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": None,
            "target_source_system": tgt_sys,
            "target_source_player_id": tgt_pid,
            "note": effective_note,
        }
    elif action == "cross_block":
        candidate = {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": None,
            "target_source_system": "NONE",
            "target_source_player_id": "NONE",
            "note": effective_note,
        }
    elif action == "intra_merge":
        candidate = {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": None,
            "target_source_system": src_sys,
            "target_source_player_id": tgt_pid,
            "note": effective_note,
        }
    else:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Unsupported identity action {action!r}.",
        )

    ctx = _fetch_live_identity_context(conn)
    sup = _fetch_supplemental_state(conn)
    existing = _read_overrides_from_db(conn)

    validation = validate_identity_candidate(
        candidate,
        existing,
        context=ctx,
        known_raw_ids=sup.known_raw_ids,
        known_raw_genders=sup.known_raw_genders,
        manual_match_methods=sup.manual_match_methods,
        own_ittf_by_key=sup.own_ittf_by_key,
        empty_raw_wtt_ids=sup.empty_raw_wtt_ids,
        active_dup_dismissal_pairs=sup.active_dup_dismissal_pairs,
        has_live_db_state=sup.has_live_db_state,
        allow_replace_key=False,
        allow_unfetched_wtt_id=True,
    )
    if not validation.ok or validation.normalized_row is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(validation.errors) or "Invalid identity override.",
            warnings=validation.warnings,
        )

    if validation.noop:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"No change needed: {src_sys}:{src_id} already has that active "
                "identity override."
            ),
            table_name="player_identity",
            changed=False,
            warnings=validation.warnings,
        )

    try:
        saved = save_correction(
            conn,
            "player_identity",
            validation.normalized_row,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    extra_warnings = validation.warnings
    if validation.upgraded_to_dual_block:
        msg = (
            f"Upgraded {src_sys}:{src_id} to a dual block (WTT NONE + "
            "cross-league NONE/NONE)."
        )
    elif validation.unfetched_wtt_id:
        msg = (
            f"Saved {src_sys}:{src_id} -> WTT {validation.unfetched_wtt_id} "
            "(waiting for fetch; the player stays unlinked until your next "
            "`make refresh-all`)."
        )
        extra_warnings = tuple(
            w for w in validation.warnings if "not fetched yet" not in w
        )
    else:
        msg = _summarize_saved_identity(validation.normalized_row, validation.kind)

    return IdentityActionResult(
        ok=True,
        kind="warn" if (validation.unfetched_wtt_id or extra_warnings) else "ok",
        message=msg,
        table_name="player_identity",
        correction_id=saved.correction_id,
        changed=saved.changed,
        unfetched_wtt_id=validation.unfetched_wtt_id,
        warnings=extra_warnings,
    )


def save_identity_batch(
    conn: Connection[Any],
    rows: Sequence[IdentityBatchRow],
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Validate and save queued WTT player-link decisions in one transaction.

    Valid rows for independent players are saved together in one transaction
    even if another row in the batch fails validation. Rows that conflict with
    each other inside the same batch (two choices for the same player, or two
    same-league players claiming the same ITTF ID) are all rejected so neither
    side is silently saved. Returns ``(result, restore_indices)``.
    """
    if len(rows) > MAX_IDENTITY_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many rows in one batch ({len(rows)}; limit is "
                    f"{MAX_IDENTITY_BATCH_ROWS})."
                ),
            ),
            (),
        )

    changed: list[int] = []
    failed_indices: list[int] = []
    pre_error_players: set[OverrideKey] = set()
    errors: list[str] = []
    queued: list[tuple[int, str, dict[str, Any]]] = []

    for idx, row in enumerate(rows):
        action = _clean_text(row.action_type).lower()
        src_sys = _clean_text(row.source_system).lower()
        src_id = _clean_text(row.source_player_id)
        tgt_ittf = _clean_text(row.target_ittf_id)
        src_name = _clean_text(row.source_name)
        tgt_name = _clean_text(row.target_name)
        note = _clean_text(row.note)
        key_label = f"{src_sys}:{src_id}" if (src_sys or src_id) else f"Row {idx + 1}"
        label = src_name or key_label

        if not action:
            if note:
                changed.append(idx)
                failed_indices.append(idx)
                if src_sys and src_id:
                    pre_error_players.add((src_sys, src_id))
                errors.append(
                    f"{label}: choose Approve or Not in WTT (or clear the note)."
                )
            continue

        changed.append(idx)
        if action not in {"wtt_approve", "wtt_block"}:
            failed_indices.append(idx)
            if src_sys and src_id:
                pre_error_players.add((src_sys, src_id))
            errors.append(f"{label}: unsupported batch action {action!r}.")
            continue

        if action == "wtt_approve":
            if not tgt_ittf:
                failed_indices.append(idx)
                if src_sys and src_id:
                    pre_error_players.add((src_sys, src_id))
                errors.append(f"{label}: missing target ITTF ID.")
                continue
            default_note = (
                f"{src_name} -> {tgt_name} (wtt_approve)"
                if src_name and tgt_name
                else f"manual WTT link -> {tgt_ittf}"
            )
            candidate: dict[str, Any] = {
                "source_system": src_sys,
                "source_player_id": src_id,
                "target_ittf_id": tgt_ittf,
                "target_source_system": None,
                "target_source_player_id": None,
                "note": note or default_note,
            }
        else:
            default_note = (
                f"{src_name} (not in WTT)" if src_name else "no WTT profile (NONE)"
            )
            candidate = {
                "source_system": src_sys,
                "source_player_id": src_id,
                "target_ittf_id": "NONE",
                "target_source_system": None,
                "target_source_player_id": None,
                "note": note or default_note,
            }
        queued.append((idx, label, candidate))

    if not changed:
        return (
            IdentityActionResult(
                ok=True, kind="ok", message="No player links queued to save."
            ),
            (),
        )

    to_write: list[tuple[int, str, str, dict[str, Any]]] = []
    all_warnings: list[str] = []
    unfetched_ids: list[str] = []

    if queued:
        ctx = _fetch_live_identity_context(conn)
        sup = _fetch_supplemental_state(conn)
        working_overrides = list(_read_overrides_from_db(conn))
        pre_state: dict[OverrideKey, Mapping[str, str]] = {
            (r["source_system"].lower(), r["source_player_id"]): r
            for r in working_overrides
        }
        pre_cluster = _resolve_cluster_state(
            pre_state,
            context=ctx,
            manual_match_methods=sup.manual_match_methods,
            own_ittf_by_key=sup.own_ittf_by_key,
            has_live_db_state=sup.has_live_db_state,
        )

        # Reject all rows involved in an intra-batch conflict:
        #   - same player picked twice (or also has a pre-validation row error)
        #   - two clusters in this batch claiming the same ITTF ID in any shared
        #     league (including transitive cross-league cluster members)
        player_key_counts: dict[OverrideKey, int] = {}
        ittf_claimants: dict[tuple[str, str], list[str]] = {}
        row_leagues: dict[int, set[str]] = {}
        for idx, label, cand in queued:
            pkey: OverrideKey = (
                str(cand["source_system"]),
                str(cand["source_player_id"]),
            )
            player_key_counts[pkey] = player_key_counts.get(pkey, 0) + 1
            root_k = pre_cluster.root_anchor.get(pkey, pkey)
            leagues = {
                m[0] for m in pre_cluster.cluster_members.get(root_k, {pkey})
            } | {pkey[0]}
            row_leagues[idx] = leagues
            tgt = str(cand["target_ittf_id"] or "")
            if tgt and tgt != "NONE":
                for lg in leagues:
                    ittf_claimants.setdefault((lg, tgt), []).append(label)

        non_conflicting: list[tuple[int, str, dict[str, Any]]] = []
        reported_conflict_keys: set[tuple[str, str, str]] = set()
        for idx, label, cand in queued:
            pkey = (str(cand["source_system"]), str(cand["source_player_id"]))
            tgt = str(cand["target_ittf_id"] or "")
            if player_key_counts.get(pkey, 0) > 1 or pkey in pre_error_players:
                failed_indices.append(idx)
                ckey = ("player", pkey[0], pkey[1])
                if ckey not in reported_conflict_keys:
                    reported_conflict_keys.add(ckey)
                    if player_key_counts.get(pkey, 0) > 1:
                        errors.append(
                            f"{label}: picked more than one decision for the "
                            "same player."
                        )
                continue
            colliding = [
                (lg, ittf_claimants[(lg, tgt)])
                for lg in sorted(row_leagues[idx])
                if tgt and tgt != "NONE" and len(ittf_claimants.get((lg, tgt), [])) > 1
            ]
            if colliding:
                failed_indices.append(idx)
                for lg, names in colliding:
                    ckey = ("ittf", lg, tgt)
                    if ckey not in reported_conflict_keys:
                        reported_conflict_keys.add(ckey)
                        who = ", ".join(dict.fromkeys(names))
                        errors.append(
                            f"{who}: multiple players in {lg} claim the same "
                            f"ITTF ID {tgt} in this batch."
                        )
                continue
            non_conflicting.append((idx, label, cand))

        for idx, label, candidate in non_conflicting:
            validation = validate_identity_candidate(
                candidate,
                working_overrides,
                context=ctx,
                known_raw_ids=sup.known_raw_ids,
                known_raw_genders=sup.known_raw_genders,
                manual_match_methods=sup.manual_match_methods,
                own_ittf_by_key=sup.own_ittf_by_key,
                empty_raw_wtt_ids=sup.empty_raw_wtt_ids,
                active_dup_dismissal_pairs=sup.active_dup_dismissal_pairs,
                has_live_db_state=sup.has_live_db_state,
                allow_replace_key=False,
                allow_unfetched_wtt_id=True,
            )
            if not validation.ok or validation.normalized_row is None:
                failed_indices.append(idx)
                err_msg = " ".join(validation.errors) or "Invalid identity override."
                errors.append(f"{label}: {err_msg}")
                continue
            if validation.noop:
                continue

            norm = validation.normalized_row
            # Add to working overrides so later rows in the same batch see this claim.
            working_overrides.append(
                {
                    "source_system": str(norm.get("source_system") or ""),
                    "source_player_id": str(norm.get("source_player_id") or ""),
                    "target_ittf_id": str(norm.get("target_ittf_id") or ""),
                    "target_source_system": str(norm.get("target_source_system") or ""),
                    "target_source_player_id": str(
                        norm.get("target_source_player_id") or ""
                    ),
                    "notes": str(norm.get("note") or ""),
                }
            )
            to_write.append((idx, label, validation.kind, norm))
            if validation.unfetched_wtt_id:
                unfetched_ids.append(validation.unfetched_wtt_id)
            for w in validation.warnings:
                if w not in all_warnings:
                    all_warnings.append(w)

    if not to_write:
        if errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(errors),
                ),
                tuple(sorted(set(failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued player links are already active.",
                table_name="player_identity",
                changed=False,
            ),
            (),
        )

    approved_count = 0
    blocked_count = 0
    saved_count = 0
    try:
        with conn.transaction():
            for _idx, _label, kind, norm in to_write:
                res = save_correction(conn, "player_identity", norm, auto_export=False)
                if res.changed:
                    saved_count += 1
                    if kind == "wtt_link":
                        approved_count += 1
                    else:
                        blocked_count += 1
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(changed),
        )

    if saved_count == 0:
        if errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(errors),
                ),
                tuple(sorted(set(failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True, kind="ok", message="No changes to save.", changed=False
            ),
            (),
        )

    export_snapshot(conn, snapshot_path=snapshot_path)
    parts: list[str] = []
    if approved_count:
        parts.append(f"{approved_count} approved")
    if blocked_count:
        parts.append(f"{blocked_count} marked Not in WTT")
    noun = "player link" if saved_count == 1 else "player links"
    detail = f" ({', '.join(parts)})" if parts else ""
    if errors:
        unique_failed = tuple(sorted(set(failed_indices)))
        failed_count = len(unique_failed) or len(errors)
        skipped_noun = "row" if failed_count == 1 else "rows"
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Updated database with {saved_count} {noun}{detail}, "
                    f"but {failed_count} {skipped_noun} could not be saved: "
                    + " | ".join(errors)
                ),
                table_name="player_identity",
                changed=True,
                unfetched_wtt_id=unfetched_ids[0] if unfetched_ids else None,
                warnings=tuple(all_warnings),
            ),
            unique_failed,
        )
    return (
        IdentityActionResult(
            ok=True,
            kind="warn" if (unfetched_ids or all_warnings) else "ok",
            message=f"Updated database with {saved_count} {noun}{detail}.",
            table_name="player_identity",
            changed=True,
            unfetched_wtt_id=unfetched_ids[0] if unfetched_ids else None,
            warnings=tuple(all_warnings),
        ),
        (),
    )


def _save_intra_dismissal(
    conn: Connection[Any],
    *,
    source_system: str,
    player_1_id: str,
    player_2_id: str,
    player_1_name: str,
    player_2_name: str,
    note: str,
    snapshot_path: Path,
) -> IdentityActionResult:
    src_sys = _clean_text(source_system).lower()
    if (
        not src_sys
        or not _SAFE_IDENT_RE.match(src_sys)
        or src_sys in _DISALLOWED_SOURCE_SYSTEMS
    ):
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Invalid league source_system {src_sys!r} for dismissal.",
        )

    try:
        item_key = format_duplicate_pair_key(player_1_id, player_2_id)
    except ValueError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    p1 = _clean_text(player_1_id)
    p2 = _clean_text(player_2_id)
    ctx = _fetch_live_identity_context(conn)
    sup = _fetch_supplemental_state(conn)

    if ctx.identity_table_exists:
        if ctx.source_priorities and src_sys not in ctx.source_priorities:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Unknown league {src_sys!r} for duplicate dismissal.",
            )
        valid_ids = sup.known_raw_ids.get(
            src_sys, set()
        ) | ctx.existing_canonical_ids.get(src_sys, set())
        if valid_ids and (p1 not in valid_ids or p2 not in valid_ids):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot dismiss {src_sys} pair ({p1}, {p2}): one or both "
                    "player IDs do not exist in the warehouse."
                ),
            )

    for row in list_corrections(conn, "player_identity", status="active"):
        if (
            row.get("source_system") == src_sys
            and row.get("target_source_system") == src_sys
            and {
                str(row.get("source_player_id") or ""),
                str(row.get("target_source_player_id") or ""),
            }
            == {p1, p2}
        ):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot dismiss {src_sys} pair ({p1}, {p2}): an active "
                    "intra-league merge already links them. Undo the merge on "
                    "Saved fixes first."
                ),
            )

    effective_note = _clean_text(note) or _default_ui_note(
        action_type="intra_dismiss",
        source_system=src_sys,
        source_player_id=p1,
        source_name=player_1_name,
        target_ittf_id="",
        target_source_system=src_sys,
        target_source_player_id=p2,
        target_name=player_2_name,
        suggested_action="",
    )

    try:
        saved = save_correction(
            conn,
            "dismissal",
            {
                "check_name": IDENTITY_DISMISSAL_CHECK,
                "source_system": src_sys,
                "item_key": item_key,
                "note": effective_note,
            },
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    msg = (
        f"Dismissed distinct {src_sys} pair ({item_key})."
        if saved.changed
        else f"Pair ({item_key}) is already dismissed."
    )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=msg,
        table_name="dismissal",
        correction_id=saved.correction_id,
        changed=saved.changed,
    )


def edit_identity_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    target_ittf_id: str = "",
    target_source_system: str = "",
    target_source_player_id: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.player_identity`` row."""
    existing = get_correction(conn, "player_identity", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Player identity correction #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Correction #{correction_id} is reverted; click Redo first "
                "before editing it."
            ),
        )

    candidate = {
        "source_system": str(existing["source_system"]),
        "source_player_id": str(existing["source_player_id"]),
        "target_ittf_id": _clean_text(target_ittf_id) or None,
        "target_source_system": _clean_text(target_source_system) or None,
        "target_source_player_id": _clean_text(target_source_player_id) or None,
        "note": _clean_text(note) or None,
    }

    ctx = _fetch_live_identity_context(conn)
    sup = _fetch_supplemental_state(conn)
    active_rows = _read_overrides_from_db(conn)

    validation = validate_identity_candidate(
        candidate,
        active_rows,
        context=ctx,
        known_raw_ids=sup.known_raw_ids,
        known_raw_genders=sup.known_raw_genders,
        manual_match_methods=sup.manual_match_methods,
        own_ittf_by_key=sup.own_ittf_by_key,
        empty_raw_wtt_ids=sup.empty_raw_wtt_ids,
        active_dup_dismissal_pairs=sup.active_dup_dismissal_pairs,
        has_live_db_state=sup.has_live_db_state,
        allow_replace_key=True,
        allow_unfetched_wtt_id=True,
    )
    if not validation.ok or validation.normalized_row is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(validation.errors) or "Invalid identity edit.",
            warnings=validation.warnings,
        )

    try:
        saved = save_correction(
            conn,
            "player_identity",
            validation.normalized_row,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes made to correction #{correction_id}.",
            table_name="player_identity",
            correction_id=saved.correction_id,
            changed=False,
        )

    msg = _summarize_saved_identity(
        validation.normalized_row, validation.kind, verb="Updated"
    )
    extra_warnings = validation.warnings
    if validation.unfetched_wtt_id:
        msg += (
            f" (WTT {validation.unfetched_wtt_id} is waiting for fetch; the player "
            "stays unlinked until your next `make refresh-all`)."
        )
        extra_warnings = tuple(
            w for w in validation.warnings if "not fetched yet" not in w
        )
    return IdentityActionResult(
        ok=True,
        kind="warn" if (validation.unfetched_wtt_id or extra_warnings) else "ok",
        message=msg,
        table_name="player_identity",
        correction_id=saved.correction_id,
        changed=True,
        unfetched_wtt_id=validation.unfetched_wtt_id,
        warnings=extra_warnings,
    )


def edit_dismissal_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    note: str,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Update the note on an active ``corrections.dismissal`` row."""
    existing = get_correction(conn, "dismissal", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Dismissal #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Dismissal #{correction_id} is reverted; click Redo first.",
        )
    clean_note = _clean_text(note)
    if not clean_note:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="A non-empty note is required for dismissals.",
        )
    try:
        saved = save_correction(
            conn,
            "dismissal",
            {
                "check_name": existing["check_name"],
                "source_system": existing["source_system"],
                "item_key": existing["item_key"],
                "note": clean_note,
            },
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    msg = (
        f"Updated note on dismissal #{saved.correction_id} ({saved.row_key})."
        if saved.changed
        else f"No changes made to dismissal #{correction_id}."
    )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=msg,
        table_name="dismissal",
        correction_id=saved.correction_id,
        changed=saved.changed,
    )


def undo_step5_correction(
    conn: Connection[Any],
    *,
    table_name: str,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and revert an active ``player_identity`` or ``dismissal`` row."""
    tbl = _clean_text(table_name).lower()
    if tbl not in STEP5_EDITABLE_TABLES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Undo for {tbl!r} is not enabled in Step 5 yet.",
        )

    if tbl == "player_identity":
        existing = get_correction(conn, "player_identity", correction_id)
        if existing is not None and existing.get("status") == "active":
            ctx = _fetch_live_identity_context(conn)
            sup = _fetch_supplemental_state(conn)
            active_rows = _read_overrides_from_db(conn)
            undo_errors = validate_identity_undo(
                existing,
                active_rows,
                context=ctx,
                manual_match_methods=sup.manual_match_methods,
                own_ittf_by_key=sup.own_ittf_by_key,
                has_live_db_state=sup.has_live_db_state,
            )
            if undo_errors:
                return IdentityActionResult(
                    ok=False,
                    kind="err",
                    message=f"Cannot undo #{correction_id}: " + " ".join(undo_errors),
                )

    try:
        res = revert_correction(
            conn,
            tbl,
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not res.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"Correction #{correction_id} ({res.row_key}) was already undone."
            ),
            table_name=tbl,
            correction_id=correction_id,
            changed=False,
        )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Undone: {table_label(tbl)} #{correction_id} ({res.row_key}).",
        table_name=tbl,
        correction_id=correction_id,
        changed=True,
    )


def redo_step5_correction(
    conn: Connection[Any],
    *,
    table_name: str,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Re-validate and reactivate a reverted ``player_identity`` or ``dismissal``."""
    tbl = _clean_text(table_name).lower()
    if tbl not in STEP5_EDITABLE_TABLES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Redo for {tbl!r} is not enabled in Step 5 yet.",
        )

    row = get_correction(conn, tbl, correction_id)
    if row is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"{tbl} correction #{correction_id} was not found.",
        )
    if row.get("status") == "active":
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"Correction #{correction_id} is already active.",
            table_name=tbl,
            correction_id=correction_id,
            changed=False,
        )

    warnings: tuple[str, ...] = ()
    unfetched: str | None = None

    if tbl == "player_identity":
        src_sys = str(row["source_system"]).lower()
        src_id = str(row["source_player_id"])
        active_rows = _read_overrides_from_db(conn)
        for active in active_rows:
            if (
                active["source_system"].lower() == src_sys
                and active["source_player_id"] == src_id
            ):
                return IdentityActionResult(
                    ok=False,
                    kind="err",
                    message=(
                        f"Cannot reactivate #{correction_id}: another active "
                        f"override already occupies {src_sys}:{src_id}. "
                        "Undo or edit the active row first."
                    ),
                )

        ctx = _fetch_live_identity_context(conn)
        sup = _fetch_supplemental_state(conn)
        validation = validate_identity_candidate(
            row,
            active_rows,
            context=ctx,
            known_raw_ids=sup.known_raw_ids,
            known_raw_genders=sup.known_raw_genders,
            manual_match_methods=sup.manual_match_methods,
            own_ittf_by_key=sup.own_ittf_by_key,
            empty_raw_wtt_ids=sup.empty_raw_wtt_ids,
            active_dup_dismissal_pairs=sup.active_dup_dismissal_pairs,
            has_live_db_state=sup.has_live_db_state,
            allow_replace_key=False,
            allow_unfetched_wtt_id=True,
        )
        if not validation.ok:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot reactivate #{correction_id}: "
                    + " ".join(validation.errors)
                ),
                warnings=validation.warnings,
            )
        unfetched = validation.unfetched_wtt_id
        warnings = (
            tuple(w for w in validation.warnings if "not fetched yet" not in w)
            if unfetched
            else validation.warnings
        )
    elif tbl == "dismissal" and row.get("check_name") == IDENTITY_DISMISSAL_CHECK:
        parts = str(row.get("item_key") or "").split("|")
        if len(parts) == 2:
            src_sys = str(row.get("source_system") or "").lower()
            for active in list_corrections(conn, "player_identity", status="active"):
                if (
                    active.get("source_system") == src_sys
                    and active.get("target_source_system") == src_sys
                    and {
                        str(active.get("source_player_id") or ""),
                        str(active.get("target_source_player_id") or ""),
                    }
                    == {parts[0], parts[1]}
                ):
                    return IdentityActionResult(
                        ok=False,
                        kind="err",
                        message=(
                            f"Cannot reactivate dismissal #{correction_id}: "
                            "an active intra-league merge links this pair. "
                            "Undo the merge first."
                        ),
                    )

    try:
        res = reactivate_correction(
            conn,
            tbl,
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    msg = f"Redone: {table_label(tbl)} #{correction_id} ({res.row_key})."
    if unfetched:
        msg += (
            f" WTT {unfetched} is waiting for fetch; the player stays unlinked "
            "until your next `make refresh-all`."
        )
    return IdentityActionResult(
        ok=True,
        kind="warn" if (unfetched or warnings) else "ok",
        message=msg,
        table_name=tbl,
        correction_id=correction_id,
        changed=res.changed,
        unfetched_wtt_id=unfetched,
        warnings=warnings,
    )


def _summarize_saved_identity(
    payload: Mapping[str, str | None],
    kind: str,
    *,
    verb: str = "Saved",
) -> str:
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
