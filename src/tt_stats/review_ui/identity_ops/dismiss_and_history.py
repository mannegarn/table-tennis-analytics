"""Intra-league duplicate dismissals, Saved fixes edits, and undo/redo actions.

Enforces symmetric mutual exclusion between ``corrections.player_identity``
intra-league merges and ``corrections.dismissal`` (``players_possible_duplicates``)
entries so a pair cannot be simultaneously merged as the same person and
dismissed as two distinct players. Undo and redo re-check full cluster invariants
before writing to PostgreSQL and exporting the JSON corrections backup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    reactivate_correction,
    revert_correction,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.players.identity_review import (
    _clean_text,
    _fetch_live_identity_context,
    _read_overrides_from_db,
)
from tt_stats.review_ui.data import table_label
from tt_stats.review_ui.identity_ops.common import (
    _DISALLOWED_SOURCE_SYSTEMS,
    _SAFE_IDENT_RE,
    IDENTITY_DISMISSAL_CHECK,
    STEP5_EDITABLE_TABLES,
    IdentityActionResult,
    _default_ui_note,
    _facade_attr,
    _fetch_supplemental_state,
    _summarize_saved_identity,
    format_duplicate_pair_key,
)
from tt_stats.review_ui.identity_ops.validation import (
    validate_identity_candidate,
    validate_identity_undo,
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
    """Persist a ``players_possible_duplicates`` dismissal for two distinct players."""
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
    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    fetch_sup_fn = _facade_attr("_fetch_supplemental_state", _fetch_supplemental_state)
    list_corr_fn = _facade_attr("list_corrections", list_corrections)
    save_corr_fn = _facade_attr("save_correction", save_correction)

    ctx = fetch_ctx_fn(conn)
    sup = fetch_sup_fn(conn)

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

    for row in list_corr_fn(conn, "player_identity", status="active"):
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
        saved = save_corr_fn(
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
    get_corr_fn = _facade_attr("get_correction", get_correction)
    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    fetch_sup_fn = _facade_attr("_fetch_supplemental_state", _fetch_supplemental_state)
    read_overrides_fn = _facade_attr("_read_overrides_from_db", _read_overrides_from_db)
    validate_fn = _facade_attr(
        "validate_identity_candidate", validate_identity_candidate
    )
    save_corr_fn = _facade_attr("save_correction", save_correction)

    existing = get_corr_fn(conn, "player_identity", correction_id)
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

    ctx = fetch_ctx_fn(conn)
    sup = fetch_sup_fn(conn)
    active_rows = read_overrides_fn(conn)

    validation = validate_fn(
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
        saved = save_corr_fn(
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
    get_corr_fn = _facade_attr("get_correction", get_correction)
    save_corr_fn = _facade_attr("save_correction", save_correction)

    existing = get_corr_fn(conn, "dismissal", correction_id)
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
        saved = save_corr_fn(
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

    get_corr_fn = _facade_attr("get_correction", get_correction)
    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    fetch_sup_fn = _facade_attr("_fetch_supplemental_state", _fetch_supplemental_state)
    read_overrides_fn = _facade_attr("_read_overrides_from_db", _read_overrides_from_db)
    validate_undo_fn = _facade_attr("validate_identity_undo", validate_identity_undo)
    revert_corr_fn = _facade_attr("revert_correction", revert_correction)
    table_label_fn = _facade_attr("table_label", table_label)

    if tbl == "player_identity":
        existing = get_corr_fn(conn, "player_identity", correction_id)
        if existing is not None and existing.get("status") == "active":
            ctx = fetch_ctx_fn(conn)
            sup = fetch_sup_fn(conn)
            active_rows = read_overrides_fn(conn)
            undo_errors = validate_undo_fn(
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
        res = revert_corr_fn(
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
        message=f"Undone: {table_label_fn(tbl)} #{correction_id} ({res.row_key}).",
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

    get_corr_fn = _facade_attr("get_correction", get_correction)
    list_corr_fn = _facade_attr("list_corrections", list_corrections)
    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    fetch_sup_fn = _facade_attr("_fetch_supplemental_state", _fetch_supplemental_state)
    read_overrides_fn = _facade_attr("_read_overrides_from_db", _read_overrides_from_db)
    validate_fn = _facade_attr(
        "validate_identity_candidate", validate_identity_candidate
    )
    reactivate_corr_fn = _facade_attr("reactivate_correction", reactivate_correction)
    table_label_fn = _facade_attr("table_label", table_label)

    row = get_corr_fn(conn, tbl, correction_id)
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
        active_rows = read_overrides_fn(conn)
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

        ctx = fetch_ctx_fn(conn)
        sup = fetch_sup_fn(conn)
        validation = validate_fn(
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
            for active in list_corr_fn(conn, "player_identity", status="active"):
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
        res = reactivate_corr_fn(
            conn,
            tbl,
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    msg = f"Redone: {table_label_fn(tbl)} #{correction_id} ({res.row_key})."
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
