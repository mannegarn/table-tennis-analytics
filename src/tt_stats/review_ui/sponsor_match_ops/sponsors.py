"""WTT event table and ball sponsor override actions (corrections.event_sponsor).

Owns creating and editing manual equipment-sponsor overrides for WTT events:
- Validates positive int32 ``event_id``, control-character-free brand names,
  non-empty table or ball sponsor input, and ``table_sponsor_source`` provenance
  (``manual`` vs ``gemini_youtube``).
- Verifies the target ``event_id`` exists in ``marts_wtt.dim_events`` before
  writing so orphan overrides cannot enter ``corrections.event_sponsor``.
- Preserves ``table_sponsor_source = 'gemini_youtube'`` when editing an active
  row's ball sponsor or note without changing its ``table_sponsor`` brand.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.review_ui.identity_actions import IdentityActionResult
from tt_stats.review_ui.sponsor_match_ops.common import (
    VALID_SPONSOR_SOURCES,
    _clean,
    _facade_attr,
    _has_control_chars,
    _parse_pos_int,
    _wtt_event_exists,
)


def _resolve_table_sponsor_source(
    *,
    table_sponsor: str,
    raw_source: str,
    existing: Mapping[str, Any] | None,
) -> str | None:
    """Determine ``table_sponsor_source`` according to DB CHECK constraint rules.

    PostgreSQL requires ``table_sponsor_source`` to be ``NULL`` whenever
    ``table_sponsor`` is ``NULL``, and non-null (``manual`` or ``gemini_youtube``)
    whenever ``table_sponsor`` is set. If an edit leaves an existing
    ``table_sponsor`` unchanged and omits ``raw_source``, keep the prior source.
    """
    if not table_sponsor:
        return None
    if raw_source in VALID_SPONSOR_SOURCES:
        return raw_source
    if existing is not None and _clean(existing.get("table_sponsor")) == table_sponsor:
        prev_src = existing.get("table_sponsor_source")
        return str(prev_src) if prev_src is not None else None
    return "manual"


def save_event_sponsor_action(
    conn: Connection[Any],
    *,
    event_id_raw: Any,
    table_sponsor: str = "",
    ball_sponsor: str = "",
    table_sponsor_source: str = "",
    note: str = "",
    allow_replace: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one WTT ``corrections.event_sponsor`` override."""
    event_id, eid_err = _parse_pos_int(event_id_raw, "event_id")
    if eid_err or event_id is None:
        return IdentityActionResult(
            ok=False, kind="err", message=eid_err or "event_id is required."
        )

    tbl_sp = _clean(table_sponsor)
    ball_sp = _clean(ball_sponsor)
    clean_note = _clean(note)
    raw_src = _clean(table_sponsor_source).lower()

    if _has_control_chars(tbl_sp) or _has_control_chars(ball_sp):
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="Sponsor names cannot contain tabs or line breaks.",
        )
    if not tbl_sp and not ball_sp:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="Enter at least one of table_sponsor or ball_sponsor.",
        )
    if raw_src and raw_src not in VALID_SPONSOR_SOURCES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Invalid table_sponsor_source {raw_src!r} "
                "(expected 'manual' or 'gemini_youtube')."
            ),
        )

    event_exists_fn = _facade_attr("_wtt_event_exists", _wtt_event_exists)
    exists = event_exists_fn(conn, event_id)
    if exists is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                "marts_wtt.dim_events is not built yet. Run 'make dbt-build' first."
            ),
        )
    if exists is False:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"WTT event {event_id} was not found in marts_wtt.dim_events.",
        )

    list_fn = _facade_attr("list_corrections", list_corrections)
    existing = next(
        (
            r
            for r in list_fn(conn, "event_sponsor", status="active")
            if int(r["event_id"]) == event_id
        ),
        None,
    )
    if existing is not None and not allow_replace:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Event {event_id} already has an active sponsor override "
                f"(#{existing['correction_id']}). Edit it on Saved fixes."
            ),
        )

    resolved_source = _resolve_table_sponsor_source(
        table_sponsor=tbl_sp,
        raw_source=raw_src,
        existing=existing,
    )
    payload: dict[str, Any] = {
        "event_id": event_id,
        "ball_sponsor": ball_sp or None,
        "table_sponsor": tbl_sp or None,
        "table_sponsor_source": resolved_source,
        "note": clean_note or None,
    }
    save_fn = _facade_attr("save_correction", save_correction)
    try:
        saved = save_fn(
            conn,
            "event_sponsor",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes needed for event {event_id} sponsors.",
            table_name="event_sponsor",
            correction_id=saved.correction_id,
            changed=False,
        )

    parts = []
    if tbl_sp:
        parts.append(f"table={tbl_sp}")
    if ball_sp:
        parts.append(f"ball={ball_sp}")
    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"{verb} sponsors for WTT event {event_id} ({', '.join(parts)}).",
        table_name="event_sponsor",
        correction_id=saved.correction_id,
        changed=True,
    )


def edit_event_sponsor_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    table_sponsor: str = "",
    ball_sponsor: str = "",
    table_sponsor_source: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.event_sponsor`` row."""
    get_fn = _facade_attr("get_correction", get_correction)
    existing = get_fn(conn, "event_sponsor", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Event sponsor correction #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    save_action_fn = _facade_attr(
        "save_event_sponsor_action", save_event_sponsor_action
    )
    return save_action_fn(
        conn,
        event_id_raw=existing["event_id"],
        table_sponsor=table_sponsor,
        ball_sponsor=ball_sponsor,
        table_sponsor_source=table_sponsor_source,
        note=note,
        allow_replace=True,
        snapshot_path=snapshot_path,
    )
