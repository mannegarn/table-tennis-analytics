"""Single-row identity action save handler for To Fix and Warehouse Search.

Handles direct single-row submissions (``manual_ittf`` from ``/find``, single
approve/block/link/merge POSTs, and ``intra_dismiss`` delegations), validating
against live warehouse cluster state before persisting and exporting the JSON
corrections snapshot.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import save_correction
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.players.identity_review import (
    _clean_text,
    _fetch_live_identity_context,
    _read_overrides_from_db,
)
from tt_stats.review_ui.identity_ops.common import (
    ITTF_ID_RULE,
    IdentityActionResult,
    _default_ui_note,
    _facade_attr,
    _fetch_supplemental_state,
    _summarize_saved_identity,
)
from tt_stats.review_ui.identity_ops.dismiss_and_history import _save_intra_dismissal
from tt_stats.review_ui.identity_ops.validation import validate_identity_candidate


def _build_single_action_candidate(
    *,
    action: str,
    src_sys: str,
    src_id: str,
    tgt_ittf: str,
    tgt_sys: str,
    tgt_pid: str,
    sugg: str,
    effective_note: str,
) -> tuple[dict[str, Any] | None, IdentityActionResult | None]:
    """Translate one UI action type into a ``player_identity`` candidate payload."""
    if action == "cross_link" and sugg == "repoint_lower_cluster_members_to_higher":
        return None, IdentityActionResult(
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
        return None, IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Cannot apply cross-league NONE/NONE block to {sugg}: "
                "blocking here would globally hide valid WTT or cross-league matches."
            ),
        )

    if action in ("wtt_approve", "manual_ittf"):
        if not tgt_ittf or tgt_ittf.upper() == "NONE":
            return None, IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Enter an ITTF ID. {ITTF_ID_RULE}.",
            )
        return {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": tgt_ittf,
            "target_source_system": None,
            "target_source_player_id": None,
            "note": effective_note,
        }, None

    if action == "wtt_block":
        return {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": "NONE",
            "target_source_system": None,
            "target_source_player_id": None,
            "note": effective_note,
        }, None

    if action == "cross_link":
        return {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": None,
            "target_source_system": tgt_sys,
            "target_source_player_id": tgt_pid,
            "note": effective_note,
        }, None

    if action == "cross_block":
        return {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": None,
            "target_source_system": "NONE",
            "target_source_player_id": "NONE",
            "note": effective_note,
        }, None

    if action == "intra_merge":
        return {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": None,
            "target_source_system": src_sys,
            "target_source_player_id": tgt_pid,
            "note": effective_note,
        }, None

    return None, IdentityActionResult(
        ok=False,
        kind="err",
        message=f"Unsupported identity action {action!r}.",
    )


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
        dismiss_fn = _facade_attr("_save_intra_dismissal", _save_intra_dismissal)
        return dismiss_fn(
            conn,
            source_system=src_sys,
            player_1_id=src_id,
            player_2_id=tgt_pid,
            player_1_name=source_name,
            player_2_name=target_name,
            note=user_note,
            snapshot_path=snapshot_path,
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
    candidate, early_error = _build_single_action_candidate(
        action=action,
        src_sys=src_sys,
        src_id=src_id,
        tgt_ittf=tgt_ittf,
        tgt_sys=tgt_sys,
        tgt_pid=tgt_pid,
        sugg=sugg,
        effective_note=effective_note,
    )
    if early_error is not None or candidate is None:
        return early_error or IdentityActionResult(
            ok=False, kind="err", message="Invalid identity override."
        )

    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    fetch_sup_fn = _facade_attr("_fetch_supplemental_state", _fetch_supplemental_state)
    read_overrides_fn = _facade_attr("_read_overrides_from_db", _read_overrides_from_db)
    validate_fn = _facade_attr(
        "validate_identity_candidate", validate_identity_candidate
    )
    save_corr_fn = _facade_attr("save_correction", save_correction)

    ctx = fetch_ctx_fn(conn)
    sup = fetch_sup_fn(conn)
    existing = read_overrides_fn(conn)

    validation = validate_fn(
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
        saved = save_corr_fn(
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
