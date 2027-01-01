"""WTT duplicate player alias merges and dismissals (corrections.wtt_player_alias).

Owns manual merges and non-duplicate dismissals for pairs of WTT ITTF player IDs:
- Mirrors ``dbt/tests/assert_wtt_player_alias_overrides_valid.sql`` before
  saving so every alias maps an active WTT catalog ID to a distinct same-gender
  canonical ID without creating A -> B -> C chains.
- Checks ``intermediate_wtt.int_wtt_senior_singles`` across the full merged
  equivalence group (canonical ID + existing active DB aliases + peer aliases
  queued in the same batch) so merging two IDs never creates a player-vs-self
  match.
- Executes batch triage submissions inside one transaction and exports
  ``data/corrections/snapshot.json`` once when at least one row changes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import save_correction
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.review_ui.data import _regclass_exists
from tt_stats.review_ui.identity_actions import IdentityActionResult
from tt_stats.review_ui.sponsor_match_ops.common import (
    MAX_WTT_ALIAS_BATCH_ROWS,
    MAX_WTT_ALIAS_FORM_ROWS,
    WttAliasBatchRow,
    _clean,
    _facade_attr,
    _parse_strict_ittf_id,
)


# ---------------------------------------------------------------------------
# WTT player alias validation and single-pair actions
# ---------------------------------------------------------------------------
def _validate_wtt_player_alias(
    conn: Connection[Any],
    *,
    alias_ittf_id: int,
    canonical_ittf_id: int,
    exclude_correction_id: int | None = None,
    extra_group_ids: frozenset[int] = frozenset(),
) -> list[str]:
    """Mirror ``assert_wtt_player_alias_overrides_valid.sql`` before writing."""
    errs: list[str] = []
    if alias_ittf_id <= 0 or canonical_ittf_id <= 0:
        errs.append("Both ITTF IDs must be positive integers.")
    elif alias_ittf_id == canonical_ittf_id:
        errs.append("Alias and canonical ITTF IDs must differ.")
    if errs:
        return errs

    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not regclass_fn(conn, "intermediate_wtt.int_wtt_player_catalog"):
        return ["WTT player catalog is not built yet. Run `make dbt-build` first."]

    rows = conn.execute(
        """
        SELECT ittf_id, gender
        FROM intermediate_wtt.int_wtt_player_catalog
        WHERE ittf_id = ANY(%s);
        """,
        ([str(alias_ittf_id), str(canonical_ittf_id)],),
    ).fetchall()
    by_id = {str(r["ittf_id"]): str(r["gender"] or "") for r in rows}
    if str(alias_ittf_id) not in by_id:
        errs.append(f"Alias ITTF ID {alias_ittf_id} not found in WTT catalog.")
    if str(canonical_ittf_id) not in by_id:
        errs.append(f"Canonical ITTF ID {canonical_ittf_id} not found in WTT catalog.")
    ga = by_id.get(str(alias_ittf_id), "")
    gc = by_id.get(str(canonical_ittf_id), "")
    if ga in ("M", "F") and gc in ("M", "F") and ga != gc:
        errs.append(f"Gender mismatch ({ga} vs {gc}).")

    # Prevent creating self-matches in int_wtt_senior_singles across the full
    # merged equivalence group (canonical + existing active aliases + batch peers).
    group_ids: set[int] = {alias_ittf_id, canonical_ittf_id, *extra_group_ids}
    has_alias_tbl = regclass_fn(conn, "corrections.wtt_player_alias")
    if has_alias_tbl:
        peer_rows = conn.execute(
            """
            SELECT alias_ittf_id
            FROM corrections.wtt_player_alias
            WHERE status = 'active'
              AND canonical_ittf_id = %s
              AND (%s::bigint IS NULL OR correction_id <> %s::bigint);
            """,
            (canonical_ittf_id, exclude_correction_id, exclude_correction_id),
        ).fetchall()
        for pr in peer_rows:
            group_ids.add(int(pr["alias_ittf_id"]))

    if regclass_fn(conn, "intermediate_wtt.int_wtt_senior_singles"):
        id_list = sorted(group_ids)
        self_match = conn.execute(
            """
            SELECT event_id, document_code, p1_player_id, p2_player_id
            FROM intermediate_wtt.int_wtt_senior_singles
            WHERE p1_player_id = ANY(%s)
              AND p2_player_id = ANY(%s)
            LIMIT 1;
            """,
            (id_list, id_list),
        ).fetchone()
        if self_match is not None:
            errs.append(
                f"Merging {alias_ittf_id} into {canonical_ittf_id} creates a "
                f"self-match ({self_match['p1_player_id']} vs "
                f"{self_match['p2_player_id']}) in "
                f"{self_match['event_id']}:{self_match['document_code']}."
            )

    if not has_alias_tbl:
        return errs

    # Prevent chains: canonical cannot itself be an active alias, and alias cannot
    # already be the canonical target of another active alias.
    chain_as_alias = conn.execute(
        """
        SELECT canonical_ittf_id
        FROM corrections.wtt_player_alias
        WHERE status = 'active'
          AND alias_ittf_id = %s
          AND (%s::bigint IS NULL OR correction_id <> %s::bigint);
        """,
        (canonical_ittf_id, exclude_correction_id, exclude_correction_id),
    ).fetchone()
    if chain_as_alias is not None:
        errs.append(
            f"Target {canonical_ittf_id} is already aliased to "
            f"{chain_as_alias['canonical_ittf_id']}."
        )
    incoming = conn.execute(
        """
        SELECT alias_ittf_id
        FROM corrections.wtt_player_alias
        WHERE status = 'active'
          AND canonical_ittf_id = %s
          AND (%s::bigint IS NULL OR correction_id <> %s::bigint)
        LIMIT 1;
        """,
        (alias_ittf_id, exclude_correction_id, exclude_correction_id),
    ).fetchone()
    if incoming is not None:
        errs.append(
            f"ID {alias_ittf_id} is already the canonical target for "
            f"{incoming['alias_ittf_id']}."
        )
    return errs


def save_wtt_player_alias_action(
    conn: Connection[Any],
    *,
    alias_ittf_id: str,
    canonical_ittf_id: str,
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one duplicate WTT ITTF-ID merge into wtt_player_alias."""
    alias_id = _parse_strict_ittf_id(alias_ittf_id)
    canon_id = _parse_strict_ittf_id(canonical_ittf_id)
    if alias_id is None or canon_id is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                "Both alias and canonical ITTF IDs must be positive ASCII integers."
            ),
        )
    validate_fn = _facade_attr("_validate_wtt_player_alias", _validate_wtt_player_alias)
    errs = validate_fn(
        conn,
        alias_ittf_id=alias_id,
        canonical_ittf_id=canon_id,
    )
    if errs:
        return IdentityActionResult(ok=False, kind="err", message=" ".join(errs))

    clean_note = _clean(note) or (
        f"Confirmed duplicate WTT player: merge ITTF {alias_id} into {canon_id}."
    )
    save_fn = _facade_attr("save_correction", save_correction)
    try:
        res = save_fn(
            conn,
            "wtt_player_alias",
            {
                "alias_ittf_id": alias_id,
                "canonical_ittf_id": canon_id,
                "note": clean_note,
            },
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Saved WTT player merge: {alias_id} -> {canon_id}.",
        table_name="wtt_player_alias",
        correction_id=res.correction_id,
        changed=res.changed,
    )


def dismiss_wtt_duplicate_action(
    conn: Connection[Any],
    *,
    id_a: str,
    id_b: str,
    name_a: str = "",
    name_b: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Dismiss a candidate WTT duplicate pair (e.g. twins) so it stays hidden."""
    parsed_a = _parse_strict_ittf_id(id_a)
    parsed_b = _parse_strict_ittf_id(id_b)
    if parsed_a is None or parsed_b is None or parsed_a == parsed_b:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="Provide two distinct positive ASCII ITTF IDs to dismiss.",
        )
    raw_a = str(parsed_a)
    raw_b = str(parsed_b)
    item_key = "|".join(sorted((raw_a, raw_b)))
    label_a = _clean(name_a) or raw_a
    label_b = _clean(name_b) or raw_b
    clean_note = _clean(note) or (
        f"Confirmed different WTT players (e.g. twins): {label_a} ({raw_a}) vs "
        f"{label_b} ({raw_b})."
    )
    save_fn = _facade_attr("save_correction", save_correction)
    try:
        res = save_fn(
            conn,
            "dismissal",
            {
                "check_name": "wtt_possible_duplicates",
                "source_system": "wtt",
                "item_key": item_key,
                "note": clean_note,
            },
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Dismissed WTT duplicate pair {item_key}.",
        table_name="dismissal",
        correction_id=res.correction_id,
        changed=res.changed,
    )


# ---------------------------------------------------------------------------
# Atomic WTT duplicate-pair batch triage (save_wtt_alias_batch)
# ---------------------------------------------------------------------------
_QueuedMerge = tuple[int, str, int, int, str, str]
_QueuedDismissal = tuple[int, str, str, str]


@dataclass(slots=True)
class _ParsedWttAliasBatch:
    """Partitioned form rows and early parse errors for ``save_wtt_alias_batch``."""

    changed: list[int] = field(default_factory=list)
    failed_indices: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    queued_merges: list[_QueuedMerge] = field(default_factory=list)
    queued_dismissals: list[_QueuedDismissal] = field(default_factory=list)


def _parse_wtt_alias_batch_rows(
    rows: Sequence[WttAliasBatchRow],
) -> _ParsedWttAliasBatch:
    """Parse ``keep_a``, ``keep_b``, and ``dismiss`` decisions before DB queries."""
    parsed = _ParsedWttAliasBatch()
    for idx, row in enumerate(rows):
        raw_action = _clean(row.action_type).lower()
        note = _clean(row.note)
        raw_a = _clean(row.id_a)
        raw_b = _clean(row.id_b)
        name_a = _clean(row.name_a)
        name_b = _clean(row.name_b)
        org = _clean(row.org)
        gender = _clean(row.gender)
        label = (
            f"{raw_a}/{raw_b}"
            if (raw_a and raw_b)
            else (raw_a or raw_b or f"Row {idx + 1}")
        )

        if not raw_action:
            if note:
                parsed.changed.append(idx)
                parsed.failed_indices.append(idx)
                parsed.errors.append(f"{label}: choose a decision (or clear the note).")
            continue

        parsed.changed.append(idx)
        if raw_action not in {"keep_a", "keep_b", "dismiss"}:
            parsed.failed_indices.append(idx)
            parsed.errors.append(f"{label}: unsupported action {raw_action!r}.")
            continue

        parsed_a = _parse_strict_ittf_id(raw_a)
        parsed_b = _parse_strict_ittf_id(raw_b)
        if parsed_a is None or parsed_b is None or parsed_a == parsed_b:
            parsed.failed_indices.append(idx)
            parsed.errors.append(
                f"{label}: both ITTF IDs must be distinct positive ASCII integers."
            )
            continue

        pair_key = "|".join(sorted((str(parsed_a), str(parsed_b))))
        if raw_action == "dismiss":
            label_a = name_a or str(parsed_a)
            label_b = name_b or str(parsed_b)
            default_note = (
                f"Confirmed different WTT players (e.g. twins): {label_a} "
                f"({parsed_a}) vs {label_b} ({parsed_b})."
            )
            parsed.queued_dismissals.append(
                (idx, label, pair_key, note or default_note)
            )
        else:
            if raw_action == "keep_a":
                alias_id, canon_id = parsed_b, parsed_a
                alias_name = name_b or str(parsed_b)
                canon_name = name_a or str(parsed_a)
            else:
                alias_id, canon_id = parsed_a, parsed_b
                alias_name = name_a or str(parsed_a)
                canon_name = name_b or str(parsed_b)
            ctx_bits = [b for b in (org, gender) if b]
            ctx_suffix = f"; same DOB, {', '.join(ctx_bits)}" if ctx_bits else ""
            default_note = (
                f"Merged duplicate WTT ID {alias_id} ({alias_name}) into "
                f"{canon_id} ({canon_name}){ctx_suffix}."
            )
            parsed.queued_merges.append(
                (idx, label, alias_id, canon_id, pair_key, note or default_note)
            )
    return parsed


def _dedupe_and_validate_wtt_alias_batch(
    conn: Connection[Any],
    parsed: _ParsedWttAliasBatch,
) -> tuple[
    list[tuple[list[int], dict[str, Any]]],
    list[tuple[list[int], dict[str, Any]]],
]:
    """Detect intra-batch chains/conflicts and validate non-conflicting merges.

    Order-independent conflict checks:
    1. Same pair queued for both merge and dismiss.
    2. Same ``alias_id`` mapped to two different ``canonical_id`` targets.
    3. Chain where an ID is merged away in one row and kept canonical in another.
    """
    merge_pairs = {item[4] for item in parsed.queued_merges}
    dismiss_pairs = {item[2] for item in parsed.queued_dismissals}
    conflicting_pairs = merge_pairs & dismiss_pairs
    for pkey in sorted(conflicting_pairs):
        parsed.errors.append(
            f"{pkey}: cannot both merge and mark Not same person in the same batch."
        )

    targets_by_alias: dict[int, set[int]] = {}
    canonical_ids: set[int] = set()
    for _idx, _label, alias_id, canon_id, pkey, _note in parsed.queued_merges:
        if pkey in conflicting_pairs:
            continue
        targets_by_alias.setdefault(alias_id, set()).add(canon_id)
        canonical_ids.add(canon_id)

    multi_target_aliases = {
        aid for aid, targets in targets_by_alias.items() if len(targets) > 1
    }
    chained_ids = set(targets_by_alias) & canonical_ids
    for aid in sorted(multi_target_aliases):
        tlist = ", ".join(str(t) for t in sorted(targets_by_alias[aid]))
        parsed.errors.append(
            f"ITTF {aid}: cannot merge into multiple canonical IDs ({tlist}) "
            "in the same batch."
        )
    for cid in sorted(chained_ids):
        parsed.errors.append(
            f"ITTF {cid}: cannot both be merged away and kept as canonical in "
            "the same batch. Pick one canonical ID for all pairs."
        )

    merges_by_alias: dict[int, tuple[list[int], str, int, int, str]] = {}
    for idx, label, alias_id, canon_id, pkey, note in parsed.queued_merges:
        if (
            pkey in conflicting_pairs
            or alias_id in multi_target_aliases
            or alias_id in chained_ids
            or canon_id in chained_ids
        ):
            parsed.failed_indices.append(idx)
            continue
        existing = merges_by_alias.get(alias_id)
        if existing is None:
            merges_by_alias[alias_id] = ([idx], label, alias_id, canon_id, note)
        else:
            existing[0].append(idx)

    dismissals_by_pair: dict[str, tuple[list[int], str, str]] = {}
    for idx, label, pkey, note in parsed.queued_dismissals:
        if pkey in conflicting_pairs:
            parsed.failed_indices.append(idx)
            continue
        existing_d = dismissals_by_pair.get(pkey)
        if existing_d is None:
            dismissals_by_pair[pkey] = ([idx], label, note)
        else:
            existing_d[0].append(idx)

    batch_aliases_by_canon: dict[int, set[int]] = {}
    for _indices, _label, alias_id, canon_id, _note in merges_by_alias.values():
        batch_aliases_by_canon.setdefault(canon_id, set()).add(alias_id)

    validate_fn = _facade_attr("_validate_wtt_player_alias", _validate_wtt_player_alias)
    to_write_merges: list[tuple[list[int], dict[str, Any]]] = []
    for indices, label, alias_id, canon_id, note in merges_by_alias.values():
        val_errs = validate_fn(
            conn,
            alias_ittf_id=alias_id,
            canonical_ittf_id=canon_id,
            extra_group_ids=frozenset(batch_aliases_by_canon.get(canon_id, ())),
        )
        if val_errs:
            parsed.failed_indices.extend(indices)
            parsed.errors.append(f"{label}: {' '.join(val_errs)}")
            continue
        to_write_merges.append(
            (
                indices,
                {
                    "alias_ittf_id": alias_id,
                    "canonical_ittf_id": canon_id,
                    "note": note,
                },
            )
        )

    to_write_dismissals: list[tuple[list[int], dict[str, Any]]] = [
        (
            indices,
            {
                "check_name": "wtt_possible_duplicates",
                "source_system": "wtt",
                "item_key": pkey,
                "note": note,
            },
        )
        for pkey, (indices, _label, note) in dismissals_by_pair.items()
    ]
    return to_write_merges, to_write_dismissals


def _commit_and_summarize_wtt_alias_batch(
    conn: Connection[Any],
    *,
    to_write_merges: Sequence[tuple[list[int], dict[str, Any]]],
    to_write_dismissals: Sequence[tuple[list[int], dict[str, Any]]],
    parsed: _ParsedWttAliasBatch,
    snapshot_path: Path,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Write validated WTT alias decisions in one transaction and export snapshot."""
    save_fn = _facade_attr("save_correction", save_correction)
    export_fn = _facade_attr("export_snapshot", export_snapshot)

    merged_count = 0
    dismissed_count = 0
    try:
        with conn.transaction():
            for _idxs, payload in to_write_merges:
                res = save_fn(conn, "wtt_player_alias", payload, auto_export=False)
                if res.changed:
                    merged_count += 1
            for _idxs, payload in to_write_dismissals:
                res = save_fn(conn, "dismissal", payload, auto_export=False)
                if res.changed:
                    dismissed_count += 1
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(parsed.changed),
        )

    saved_count = merged_count + dismissed_count
    if saved_count == 0:
        if parsed.errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(parsed.errors),
                ),
                tuple(sorted(set(parsed.failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued pairs are already saved.",
                changed=False,
            ),
            (),
        )

    export_fn(conn, snapshot_path=snapshot_path)
    parts: list[str] = []
    if merged_count:
        parts.append(f"{merged_count} merged")
    if dismissed_count:
        parts.append(f"{dismissed_count} dismissed")
    noun = "pair" if saved_count == 1 else "pairs"
    detail = f" ({', '.join(parts)})" if parts else ""
    result_table = "dismissal" if merged_count == 0 else "wtt_player_alias"

    if parsed.errors:
        unique_failed = tuple(sorted(set(parsed.failed_indices)))
        failed_count = len(unique_failed) or len(parsed.errors)
        skipped_noun = "pair" if failed_count == 1 else "pairs"
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Updated database with {saved_count} {noun}{detail}, "
                    f"but {failed_count} {skipped_noun} could not be saved: "
                    + " | ".join(parsed.errors)
                ),
                table_name=result_table,
                changed=True,
            ),
            unique_failed,
        )

    return (
        IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"Updated database with {saved_count} WTT duplicate {noun}{detail}."
            ),
            table_name=result_table,
            changed=True,
        ),
        (),
    )


def save_wtt_alias_batch(
    conn: Connection[Any],
    rows: Sequence[WttAliasBatchRow],
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Validate and save queued WTT duplicate-pair decisions in one transaction.

    Supports ``keep_a`` (alias ``id_b`` -> canonical ``id_a``), ``keep_b``
    (alias ``id_a`` -> canonical ``id_b``), and ``dismiss`` (mark pair as
    different people in ``corrections.dismissal``). Independent valid rows save
    together while conflicting or invalid rows are reported and returned for
    form restoration. Exports ``snapshot.json`` once at the end.
    """
    if len(rows) > MAX_WTT_ALIAS_FORM_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many rows in one form ({len(rows)}; limit is "
                    f"{MAX_WTT_ALIAS_FORM_ROWS})."
                ),
            ),
            (),
        )

    parsed = _parse_wtt_alias_batch_rows(rows)
    if not parsed.changed:
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No WTT duplicate pairs queued to save.",
            ),
            (),
        )
    if len(parsed.changed) > MAX_WTT_ALIAS_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many queued decisions in one batch ({len(parsed.changed)}; "
                    f"limit is {MAX_WTT_ALIAS_BATCH_ROWS})."
                ),
            ),
            tuple(parsed.changed),
        )

    to_write_merges, to_write_dismissals = _dedupe_and_validate_wtt_alias_batch(
        conn, parsed
    )
    if not to_write_merges and not to_write_dismissals:
        if parsed.errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(parsed.errors),
                ),
                tuple(sorted(set(parsed.failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued pairs are already saved.",
                changed=False,
            ),
            (),
        )

    return _commit_and_summarize_wtt_alias_batch(
        conn,
        to_write_merges=to_write_merges,
        to_write_dismissals=to_write_dismissals,
        parsed=parsed,
        snapshot_path=snapshot_path,
    )
