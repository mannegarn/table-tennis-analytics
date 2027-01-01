"""Unified undo and revalidated redo dispatcher across all 10 editable tables.

Owns reverting active corrections (``undo_correction_action``) and reactivating
reverted corrections (``redo_correction_action``) from the Saved fixes page:
- Delegates ``player_identity`` and ``dismissal`` undo/redo to Step 5 identity
  handlers (after checking that reactivating a ``senior_singles_suspected_defaults``
  dismissal does not conflict with an active default-result score override), and
  delegates ``player_profile`` redo to Step 7 profile validation.
- Re-runs every table's full domain validator before reactivating a reverted row
  in ``event_sponsor``, ``league_match_score``, ``wtt_match_score``,
  ``wtt_match_format``, ``wtt_match_player``, ``wtt_deduced_match``, or
  ``wtt_player_alias`` so stale rows can never re-enter ``active`` status and
  later fail ``make dbt-build``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import (
    get_correction,
    reactivate_correction,
    revert_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.review_ui.data import ReviewMetadata, table_label
from tt_stats.review_ui.identity_actions import (
    IdentityActionResult,
    redo_step5_correction,
    undo_step5_correction,
)
from tt_stats.review_ui.profile_actions import redo_player_profile_correction
from tt_stats.review_ui.sponsor_match_ops.common import (
    EDITABLE_TABLES,
    SUSPECTED_DEFAULTS_CHECK,
    _clean,
    _facade_attr,
    _has_active_default_league_override,
    _parse_pos_int,
    _wtt_event_exists,
)
from tt_stats.review_ui.sponsor_match_ops.league_scores import (
    _validate_league_score_payload,
)
from tt_stats.review_ui.sponsor_match_ops.wtt_aliases import (
    _validate_wtt_player_alias,
)
from tt_stats.review_ui.sponsor_match_ops.wtt_matches import (
    _validate_wtt_deduced_match_row,
    _validate_wtt_format_payload,
    _validate_wtt_match_player_row,
    _validate_wtt_score_payload,
)


def undo_correction_action(
    conn: Connection[Any],
    *,
    table_name: str,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Revert an active correction across all 10 editable correction tables."""
    tbl = _clean(table_name).lower()
    if tbl in {"player_identity", "dismissal"}:
        undo_step5_fn = _facade_attr("undo_step5_correction", undo_step5_correction)
        return undo_step5_fn(
            conn,
            table_name=tbl,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )
    if tbl not in EDITABLE_TABLES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Undo for {tbl!r} is not supported.",
        )

    revert_fn = _facade_attr("revert_correction", revert_correction)
    try:
        res = revert_fn(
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
    label_fn = _facade_attr("table_label", table_label)
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Undone: {label_fn(tbl)} #{correction_id} ({res.row_key}).",
        table_name=tbl,
        correction_id=correction_id,
        changed=True,
    )


def _revalidate_reverted_row(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    tbl: str,
    correction_id: int,
    row: Mapping[str, Any],
) -> tuple[str | None, tuple[str, ...]]:
    """Return ``(error_message, warnings)`` before reactivating ``row`` in ``tbl``.

    Every non-identity/profile table in ``EDITABLE_TABLES`` has its own branch
    mirroring its dbt ``assert_*_valid`` or ``match_score_overrides_valid`` test.
    """
    if tbl == "event_sponsor":
        ev_id, ev_err = _parse_pos_int(row.get("event_id"), "event_id")
        if ev_err or ev_id is None:
            return f"Cannot reactivate #{correction_id}: {ev_err or 'bad id'}", ()
        event_exists_fn = _facade_attr("_wtt_event_exists", _wtt_event_exists)
        ev_exists = event_exists_fn(conn, ev_id)
        if ev_exists is not True:
            msg = (
                "marts_wtt.dim_events is not built yet."
                if ev_exists is None
                else f"WTT event {ev_id} no longer exists."
            )
            return f"Cannot reactivate #{correction_id}: {msg}", ()
        return None, ()

    if tbl == "league_match_score":
        validate_league_fn = _facade_attr(
            "_validate_league_score_payload", _validate_league_score_payload
        )
        validated_payload, errs, warnings = validate_league_fn(
            conn,
            metadata=metadata,
            source_system=str(row["source_system"]),
            match_key=str(row["match_key"]),
            tie_id_raw=row.get("tie_id"),
            rubber_ordinal_raw=row.get("rubber_ordinal"),
            overall_scores_raw=row.get("overall_scores"),
            results_game_scores_raw=row.get("results_game_scores"),
            result_code_raw=row.get("result_code"),
            note_raw=row.get("note"),
        )
        if errs or validated_payload is None:
            return (
                f"Cannot reactivate #{correction_id}: " + " ".join(errs),
                warnings,
            )
        if (
            row.get("tie_id") != validated_payload["tie_id"]
            or row.get("rubber_ordinal") != validated_payload["rubber_ordinal"]
        ):
            return (
                f"Cannot reactivate #{correction_id}: stored tie_id/"
                f"rubber_ordinal ({row.get('tie_id')}/{row.get('rubber_ordinal')}) "
                f"does not match staging ({validated_payload['tie_id']}/"
                f"{validated_payload['rubber_ordinal']}). Save a fresh override "
                "instead.",
                warnings,
            )
        return None, warnings

    if tbl == "wtt_match_score":
        validate_wtt_score_fn = _facade_attr(
            "_validate_wtt_score_payload", _validate_wtt_score_payload
        )
        _, errs, warnings = validate_wtt_score_fn(
            conn,
            event_id_raw=row["event_id"],
            document_code=str(row["document_code"]),
            overall_scores_raw=row.get("overall_scores"),
            results_game_scores_raw=row.get("results_game_scores"),
            note_raw=row.get("note"),
        )
        if errs:
            return (
                f"Cannot reactivate #{correction_id}: " + " ".join(errs),
                warnings,
            )
        return None, warnings

    if tbl == "wtt_match_format":
        validate_wtt_fmt_fn = _facade_attr(
            "_validate_wtt_format_payload", _validate_wtt_format_payload
        )
        _, errs = validate_wtt_fmt_fn(
            conn,
            override_id_raw=str(row["override_id"]),
            event_id_raw=row["event_id"],
            discipline_raw=str(row.get("discipline") or ""),
            is_team_rubber_raw=(
                ""
                if row.get("is_team_rubber") is None
                else ("true" if row["is_team_rubber"] else "false")
            ),
            round_code_raw=str(row.get("round_code") or ""),
            document_code_raw=str(row.get("document_code") or ""),
            match_format_raw=str(row.get("match_format") or ""),
            scoring_rule_raw=str(row.get("scoring_rule") or "games_won"),
            note_raw=str(row.get("note") or ""),
            exclude_correction_id=correction_id,
        )
        if errs:
            return f"Cannot reactivate #{correction_id}: " + " ".join(errs), ()
        return None, ()

    if tbl == "wtt_match_player":
        validate_mp_fn = _facade_attr(
            "_validate_wtt_match_player_row", _validate_wtt_match_player_row
        )
        mp_errs = validate_mp_fn(conn, row)
        if mp_errs:
            return f"Cannot reactivate #{correction_id}: " + " ".join(mp_errs), ()
        return None, ()

    if tbl == "wtt_deduced_match":
        validate_dm_fn = _facade_attr(
            "_validate_wtt_deduced_match_row", _validate_wtt_deduced_match_row
        )
        dm_errs = validate_dm_fn(conn, row)
        if dm_errs:
            return f"Cannot reactivate #{correction_id}: " + " ".join(dm_errs), ()
        return None, ()

    if tbl == "wtt_player_alias":
        validate_alias_fn = _facade_attr(
            "_validate_wtt_player_alias", _validate_wtt_player_alias
        )
        alias_errs = validate_alias_fn(
            conn,
            alias_ittf_id=int(row["alias_ittf_id"]),
            canonical_ittf_id=int(row["canonical_ittf_id"]),
            exclude_correction_id=correction_id,
        )
        if alias_errs:
            return f"Cannot reactivate #{correction_id}: " + " ".join(alias_errs), ()
        return None, ()

    return None, ()


def redo_correction_action(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    table_name: str,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Re-validate and reactivate a reverted correction across all tables."""
    tbl = _clean(table_name).lower()
    if tbl == "player_identity":
        redo_step5_fn = _facade_attr("redo_step5_correction", redo_step5_correction)
        return redo_step5_fn(
            conn,
            table_name=tbl,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )
    if tbl == "player_profile":
        redo_profile_fn = _facade_attr(
            "redo_player_profile_correction", redo_player_profile_correction
        )
        return redo_profile_fn(
            conn,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )

    get_fn = _facade_attr("get_correction", get_correction)
    if tbl == "dismissal":
        row = get_fn(conn, "dismissal", correction_id)
        has_default_fn = _facade_attr(
            "_has_active_default_league_override",
            _has_active_default_league_override,
        )
        if (
            row is not None
            and row.get("status") == "reverted"
            and row.get("check_name") == SUSPECTED_DEFAULTS_CHECK
            and has_default_fn(
                conn,
                str(row.get("source_system") or "").lower(),
                str(row.get("item_key") or ""),
            )
        ):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot reactivate dismissal #{correction_id}: an active "
                    "default-result override exists in league_match_score. "
                    "Undo that override first."
                ),
            )
        redo_step5_fn = _facade_attr("redo_step5_correction", redo_step5_correction)
        return redo_step5_fn(
            conn,
            table_name=tbl,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )

    if tbl not in EDITABLE_TABLES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Redo for {tbl!r} is not supported.",
        )

    row = get_fn(conn, tbl, correction_id)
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

    err_msg, warnings = _revalidate_reverted_row(
        conn,
        metadata=metadata,
        tbl=tbl,
        correction_id=correction_id,
        row=row,
    )
    if err_msg is not None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=err_msg,
            warnings=warnings,
        )

    reactivate_fn = _facade_attr("reactivate_correction", reactivate_correction)
    try:
        res = reactivate_fn(
            conn,
            tbl,
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    label_fn = _facade_attr("table_label", table_label)
    return IdentityActionResult(
        ok=True,
        kind="warn" if warnings else "ok",
        message=f"Redone: {label_fn(tbl)} #{correction_id} ({res.row_key}).",
        table_name=tbl,
        correction_id=correction_id,
        changed=res.changed,
        warnings=warnings,
    )
