"""Live warehouse validation, transactional write, and snapshot export for batches.

Orchestrates ``save_identity_batch`` after ``batch_planning`` parses form rows
and removes intra-batch conflicts:
1. Validates each surviving identity candidate and duplicate dismissal against
   live warehouse cluster state, updating the working override set as rows pass.
2. Writes all valid overrides and dismissals atomically inside a single
   PostgreSQL transaction.
3. Exports ``data/corrections/snapshot.json`` once after commit and formats the
   flash result plus failed row indices for browser-side form restoration.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import save_correction
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.players.identity_review import (
    LiveIdentityContext,
    OverrideKey,
    _fetch_live_identity_context,
    _read_overrides_from_db,
)
from tt_stats.review_ui.identity_ops.batch_planning import (
    _coalesce_same_player_decisions,
    _filter_batch_claim_collisions,
    _find_batch_graph_conflicts,
    _MergedIdentityItem,
    _parse_batch_rows,
    _QueuedDismissalItem,
)
from tt_stats.review_ui.identity_ops.cluster import _resolve_cluster_state
from tt_stats.review_ui.identity_ops.common import (
    MAX_IDENTITY_BATCH_ROWS,
    MAX_IDENTITY_FORM_ROWS,
    IdentityActionResult,
    IdentityBatchRow,
    _facade_attr,
    _fetch_supplemental_state,
    _LiveSupplementalState,
)
from tt_stats.review_ui.identity_ops.validation import validate_identity_candidate

type _ValidatedIdentityWrite = tuple[tuple[int, ...], str, str, str, dict[str, Any]]
type _ValidatedDismissalWrite = tuple[int, str, dict[str, Any]]


@dataclass(slots=True)
class _BatchWriteCounts:
    """Per-action counters tallied while writing a validated batch to Postgres."""

    saved: int = 0
    approved: int = 0
    wtt_blocked: int = 0
    cross_linked: int = 0
    cross_blocked: int = 0
    dual_blocked: int = 0
    intra_merged: int = 0
    dismissed: int = 0


def _validate_queued_batch_items(
    non_conflicting_identity: Sequence[_MergedIdentityItem],
    queued_dismissals: Sequence[_QueuedDismissalItem],
    *,
    conflicting_pair_indices: set[int],
    working_overrides: list[dict[str, str]],
    working_dup_dismissals: set[tuple[str, str]],
    ctx: LiveIdentityContext,
    sup: _LiveSupplementalState,
    failed_indices: list[int],
    errors: list[str],
) -> tuple[
    list[_ValidatedIdentityWrite],
    list[_ValidatedDismissalWrite],
    list[str],
    list[str],
]:
    """Run ``validate_identity_candidate`` and dismissal checks sequentially."""
    validate_fn = _facade_attr(
        "validate_identity_candidate", validate_identity_candidate
    )
    to_write_identity: list[_ValidatedIdentityWrite] = []
    to_write_dismissals: list[_ValidatedDismissalWrite] = []
    all_warnings: list[str] = []
    unfetched_ids: list[str] = []

    for indices, label, act, candidate in non_conflicting_identity:
        validation = validate_fn(
            candidate,
            working_overrides,
            context=ctx,
            known_raw_ids=sup.known_raw_ids,
            known_raw_genders=sup.known_raw_genders,
            manual_match_methods=sup.manual_match_methods,
            own_ittf_by_key=sup.own_ittf_by_key,
            empty_raw_wtt_ids=sup.empty_raw_wtt_ids,
            active_dup_dismissal_pairs=working_dup_dismissals,
            has_live_db_state=sup.has_live_db_state,
            allow_replace_key=False,
            allow_unfetched_wtt_id=True,
        )
        if not validation.ok or validation.normalized_row is None:
            failed_indices.extend(indices)
            err_msg = " ".join(validation.errors) or "Invalid identity override."
            errors.append(f"{label}: {err_msg}")
            continue
        if validation.noop:
            continue

        norm = validation.normalized_row
        norm_src_sys = str(norm.get("source_system") or "").lower()
        norm_src_id = str(norm.get("source_player_id") or "")
        new_working_row = {
            "source_system": norm_src_sys,
            "source_player_id": norm_src_id,
            "target_ittf_id": str(norm.get("target_ittf_id") or ""),
            "target_source_system": str(norm.get("target_source_system") or ""),
            "target_source_player_id": str(norm.get("target_source_player_id") or ""),
            "notes": str(norm.get("note") or ""),
        }
        # Replace an existing working entry on dual-block upgrade so later rows
        # in the batch see the updated row rather than a stale duplicate key.
        working_overrides = [
            r
            for r in working_overrides
            if not (
                r.get("source_system", "").lower() == norm_src_sys
                and r.get("source_player_id", "") == norm_src_id
            )
        ]
        working_overrides.append(new_working_row)
        to_write_identity.append((indices, label, act, validation.kind, norm))
        if validation.unfetched_wtt_id:
            unfetched_ids.append(validation.unfetched_wtt_id)
        for warning in validation.warnings:
            if warning not in all_warnings:
                all_warnings.append(warning)

    for idx, label, src_sys, p1, p2, dismissal_payload in queued_dismissals:
        if idx in conflicting_pair_indices:
            failed_indices.append(idx)
            continue
        if ctx.identity_table_exists:
            if ctx.source_priorities and src_sys not in ctx.source_priorities:
                failed_indices.append(idx)
                errors.append(
                    f"{label}: unknown league {src_sys!r} for duplicate dismissal."
                )
                continue
            valid_ids = sup.known_raw_ids.get(
                src_sys, set()
            ) | ctx.existing_canonical_ids.get(src_sys, set())
            if valid_ids and (p1 not in valid_ids or p2 not in valid_ids):
                failed_indices.append(idx)
                errors.append(
                    f"{label}: cannot dismiss {src_sys} pair ({p1}, {p2}); "
                    "one or both player IDs do not exist in the warehouse."
                )
                continue
        has_merge = any(
            r.get("source_system", "").lower() == src_sys
            and r.get("target_source_system", "").lower() == src_sys
            and {
                str(r.get("source_player_id") or ""),
                str(r.get("target_source_player_id") or ""),
            }
            == {p1, p2}
            for r in working_overrides
        )
        if has_merge:
            failed_indices.append(idx)
            errors.append(
                f"{label}: cannot dismiss {src_sys} pair ({p1}, {p2}); "
                "an active intra-league merge links them."
            )
            continue
        item_key = str(dismissal_payload["item_key"])
        if (src_sys, item_key) in working_dup_dismissals:
            continue
        working_dup_dismissals.add((src_sys, item_key))
        to_write_dismissals.append((idx, label, dismissal_payload))

    return to_write_identity, to_write_dismissals, unfetched_ids, all_warnings


def _persist_batch_writes(
    conn: Connection[Any],
    *,
    to_write_identity: Sequence[_ValidatedIdentityWrite],
    to_write_dismissals: Sequence[_ValidatedDismissalWrite],
) -> _BatchWriteCounts:
    """Write validated identity and dismissal rows inside one DB transaction."""
    save_corr_fn = _facade_attr("save_correction", save_correction)
    counts = _BatchWriteCounts()

    with conn.transaction():
        for _idxs, _label, act, kind, norm in to_write_identity:
            res = save_corr_fn(conn, "player_identity", norm, auto_export=False)
            if not res.changed:
                continue
            counts.saved += 1
            if kind == "wtt_link":
                counts.approved += 1
            elif kind == "wtt_block" or (kind == "dual_block" and act == "wtt_block"):
                counts.wtt_blocked += 1
            elif kind == "dual_block" and act == "dual_block":
                counts.dual_blocked += 1
            elif kind == "cross_link":
                counts.cross_linked += 1
            elif kind == "intra_merge":
                counts.intra_merged += 1
            else:
                counts.cross_blocked += 1

        for _idx, _label, dismissal_payload in to_write_dismissals:
            res = save_corr_fn(conn, "dismissal", dismissal_payload, auto_export=False)
            if res.changed:
                counts.saved += 1
                counts.dismissed += 1

    return counts


def _format_batch_result(
    counts: _BatchWriteCounts,
    *,
    errors: Sequence[str],
    failed_indices: Sequence[int],
    unfetched_ids: Sequence[str],
    all_warnings: Sequence[str],
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Build the flash message and restore-index tuple after a batch write."""
    parts: list[str] = []
    if counts.approved:
        parts.append(f"{counts.approved} approved")
    if counts.wtt_blocked:
        parts.append(f"{counts.wtt_blocked} marked Not in WTT")
    if counts.cross_linked:
        parts.append(f"{counts.cross_linked} linked")
    if counts.intra_merged:
        parts.append(f"{counts.intra_merged} merged")
    if counts.cross_blocked:
        parts.append(f"{counts.cross_blocked} marked not same")
    if counts.dual_blocked:
        parts.append(f"{counts.dual_blocked} dual-blocked")
    if counts.dismissed:
        parts.append(f"{counts.dismissed} dismissed")

    noun = "player link" if counts.saved == 1 else "player links"
    detail = f" ({', '.join(parts)})" if parts else ""
    result_table = (
        "dismissal" if counts.dismissed == counts.saved else "player_identity"
    )
    first_unfetched = unfetched_ids[0] if unfetched_ids else None

    if errors:
        unique_failed = tuple(sorted(set(failed_indices)))
        failed_count = len(unique_failed) or len(errors)
        skipped_noun = "row" if failed_count == 1 else "rows"
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Updated database with {counts.saved} {noun}{detail}, "
                    f"but {failed_count} {skipped_noun} could not be saved: "
                    + " | ".join(errors)
                ),
                table_name=result_table,
                changed=True,
                unfetched_wtt_id=first_unfetched,
                warnings=tuple(all_warnings),
            ),
            unique_failed,
        )

    return (
        IdentityActionResult(
            ok=True,
            kind="warn" if (unfetched_ids or all_warnings) else "ok",
            message=f"Updated database with {counts.saved} {noun}{detail}.",
            table_name=result_table,
            changed=True,
            unfetched_wtt_id=first_unfetched,
            warnings=tuple(all_warnings),
        ),
        (),
    )


def save_identity_batch(
    conn: Connection[Any],
    rows: Sequence[IdentityBatchRow],
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Validate and save queued player-link and merge decisions in one transaction.

    Supports WTT (``wtt_approve``, ``wtt_block``), cross-league (``cross_link``,
    ``cross_block``), and intra-league (``intra_merge``, ``intra_merge_reverse``,
    ``intra_dismiss``) choices from the unified Player links Update database bar.
    Valid rows for independent players save together even if another row fails.
    Conflicting rows inside the same batch are all rejected so neither side is
    silently saved. Returns ``(result, restore_indices)``.
    """
    if len(rows) > MAX_IDENTITY_FORM_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many rows in one form ({len(rows)}; limit is "
                    f"{MAX_IDENTITY_FORM_ROWS})."
                ),
            ),
            (),
        )

    parsed = _parse_batch_rows(rows)
    if not parsed.changed:
        return (
            IdentityActionResult(
                ok=True, kind="ok", message="No player links queued to save."
            ),
            (),
        )
    if len(parsed.changed) > MAX_IDENTITY_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many queued decisions in one batch ({len(parsed.changed)}; "
                    f"limit is {MAX_IDENTITY_BATCH_ROWS})."
                ),
            ),
            tuple(parsed.changed),
        )

    to_write_identity: list[_ValidatedIdentityWrite] = []
    to_write_dismissals: list[_ValidatedDismissalWrite] = []
    all_warnings: list[str] = []
    unfetched_ids: list[str] = []

    if parsed.queued_identity or parsed.queued_dismissals:
        fetch_ctx_fn = _facade_attr(
            "_fetch_live_identity_context", _fetch_live_identity_context
        )
        fetch_sup_fn = _facade_attr(
            "_fetch_supplemental_state", _fetch_supplemental_state
        )
        read_overrides_fn = _facade_attr(
            "_read_overrides_from_db", _read_overrides_from_db
        )
        resolve_fn = _facade_attr("_resolve_cluster_state", _resolve_cluster_state)

        ctx = fetch_ctx_fn(conn)
        sup = fetch_sup_fn(conn)
        working_overrides = list(read_overrides_fn(conn))
        working_dup_dismissals = set(sup.active_dup_dismissal_pairs)
        pre_state: dict[OverrideKey, Mapping[str, str]] = {
            (r["source_system"].lower(), r["source_player_id"]): r
            for r in working_overrides
        }
        pre_cluster = resolve_fn(
            pre_state,
            context=ctx,
            manual_match_methods=sup.manual_match_methods,
            own_ittf_by_key=sup.own_ittf_by_key,
            has_live_db_state=sup.has_live_db_state,
        )

        merged_identity, conflicting_pair_indices = _coalesce_same_player_decisions(
            parsed
        )
        conflicting_entry_indices, batch_wtt_by_key = _find_batch_graph_conflicts(
            merged_identity,
            pre_cluster=pre_cluster,
            errors=parsed.errors,
        )
        non_conflicting_identity = _filter_batch_claim_collisions(
            merged_identity,
            conflicting_entry_indices=conflicting_entry_indices,
            batch_wtt_by_key=batch_wtt_by_key,
            pre_cluster=pre_cluster,
            ctx=ctx,
            sup=sup,
            failed_indices=parsed.failed_indices,
            errors=parsed.errors,
        )
        (
            to_write_identity,
            to_write_dismissals,
            unfetched_ids,
            all_warnings,
        ) = _validate_queued_batch_items(
            non_conflicting_identity,
            parsed.queued_dismissals,
            conflicting_pair_indices=conflicting_pair_indices,
            working_overrides=working_overrides,
            working_dup_dismissals=working_dup_dismissals,
            ctx=ctx,
            sup=sup,
            failed_indices=parsed.failed_indices,
            errors=parsed.errors,
        )

    if not to_write_identity and not to_write_dismissals:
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
                message="No changes needed: queued player links are already active.",
                table_name="player_identity",
                changed=False,
            ),
            (),
        )

    try:
        counts = _persist_batch_writes(
            conn,
            to_write_identity=to_write_identity,
            to_write_dismissals=to_write_dismissals,
        )
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(parsed.changed),
        )

    if counts.saved == 0:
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
                ok=True, kind="ok", message="No changes to save.", changed=False
            ),
            (),
        )

    export_fn = _facade_attr("export_snapshot", export_snapshot)
    export_fn(conn, snapshot_path=snapshot_path)

    return _format_batch_result(
        counts,
        errors=parsed.errors,
        failed_indices=parsed.failed_indices,
        unfetched_ids=unfetched_ids,
        all_warnings=all_warnings,
    )
