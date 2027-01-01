"""WTT match score, best-of format, player-slot, and deduced-match operations.

Owns WTT match-level overrides and revalidation helpers:
- ``corrections.wtt_match_score``: validates WTT overall scores (including
  ``WO``, ``INJ``, ``RET``, ``DSQ``, ``DNS`` suffixes), forbids game points on
  defaulted matches, checks match existence in WTT marts/staging, and warns when
  non-default overall scores disagree with derived game winners.
- ``corrections.wtt_match_format``: generates collision-free ``override_id``
  slugs, validates ``match_format`` / ``scoring_rule`` / scope fields, and checks
  all three partial unique index rules against active rows before writing.
- ``corrections.wtt_match_player`` and ``corrections.wtt_deduced_match``:
  revalidates reverted rows against live WTT staging and mart tables before
  ``redo_correction_action`` reactivates them.
"""

from __future__ import annotations

import hashlib
import re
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
from tt_stats.review_ui.data import _regclass_exists
from tt_stats.review_ui.identity_actions import IdentityActionResult
from tt_stats.review_ui.sponsor_match_ops.common import (
    _OVERRIDE_ID_RE,
    _WTT_DEFAULT_SUFFIX_RE,
    _WTT_OVERALL_SCORE_RE,
    MATCH_FORMAT_SPECS,
    VALID_DISCIPLINES,
    VALID_ROUND_CODES,
    VALID_SCORING_RULES,
    _clean,
    _facade_attr,
    _has_control_chars,
    _parse_optional_bool,
    _parse_pos_int,
    _parse_score_pair_int16,
    _wtt_event_exists,
    _wtt_match_exists,
)
from tt_stats.review_ui.sponsor_match_ops.score_rules import (
    _derived_games_warning,
    normalize_game_scores,
)


# ---------------------------------------------------------------------------
# WTT Match Scores (corrections.wtt_match_score)
# ---------------------------------------------------------------------------
def _validate_wtt_score_payload(
    conn: Connection[Any],
    *,
    event_id_raw: Any,
    document_code: str,
    overall_scores_raw: Any = None,
    results_game_scores_raw: Any = None,
    note_raw: Any = None,
) -> tuple[dict[str, Any] | None, tuple[str, ...], tuple[str, ...]]:
    """Validate one ``corrections.wtt_match_score`` payload against DB and dbt rules."""
    errors: list[str] = []
    warnings: list[str] = []

    event_id, eid_err = _parse_pos_int(event_id_raw, "event_id")
    if eid_err or event_id is None:
        errors.append(eid_err or "event_id is required.")

    doc_code = _clean(document_code)
    if not doc_code or _has_control_chars(doc_code):
        errors.append("document_code is required.")

    raw_ov = _clean(overall_scores_raw)
    if raw_ov:
        parts = raw_ov.split()
        overall = (
            f"{parts[0]} {parts[1].upper()}" if len(parts) == 2 else raw_ov.upper()
        )
    else:
        overall = ""
    if overall:
        if not _WTT_OVERALL_SCORE_RE.match(overall):
            errors.append(
                "overall_scores must match '3-1' or '0-3 WO' (suffixes: WO, INJ, RET, "
                "DSQ, DNS)."
            )
        else:
            base_pair = overall.split(" ", 1)[0]
            _, ov_bound_err = _parse_score_pair_int16(base_pair, "overall_scores")
            if ov_bound_err:
                errors.append(ov_bound_err)

    game_scores, gs_err = normalize_game_scores(
        results_game_scores_raw, allow_omit=False
    )
    if gs_err:
        errors.append(gs_err)

    note = _clean(note_raw)
    if not note:
        errors.append("A non-empty note is required for WTT score overrides.")

    if not overall and not game_scores:
        errors.append("Provide at least one of overall_scores or results_game_scores.")
    if overall and _WTT_DEFAULT_SUFFIX_RE.search(overall) and game_scores is not None:
        errors.append(
            "results_game_scores must be blank when overall_scores has a default "
            "suffix (WO, INJ, RET, DSQ, DNS)."
        )

    if errors or event_id is None:
        return None, tuple(errors), tuple(warnings)

    match_exists_fn = _facade_attr("_wtt_match_exists", _wtt_match_exists)
    exists = match_exists_fn(conn, event_id, doc_code)
    if exists is None:
        return (
            None,
            ("WTT match tables are not built yet. Run 'make dbt-build' first.",),
            (),
        )
    if exists is False:
        return (
            None,
            (f"WTT match ({event_id}, {doc_code}) was not found in WTT tables.",),
            (),
        )

    mismatch_warn = _derived_games_warning(overall or None, game_scores)
    if mismatch_warn:
        warnings.append(mismatch_warn)

    payload: dict[str, Any] = {
        "event_id": event_id,
        "document_code": doc_code,
        "overall_scores": overall or None,
        "results_game_scores": game_scores,
        "note": note,
    }
    return payload, (), tuple(warnings)


def save_wtt_score_action(
    conn: Connection[Any],
    *,
    event_id_raw: Any,
    document_code: str,
    overall_scores: str = "",
    results_game_scores: str = "",
    note: str = "",
    allow_replace: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one ``corrections.wtt_match_score`` override."""
    validate_fn = _facade_attr(
        "_validate_wtt_score_payload", _validate_wtt_score_payload
    )
    payload, errors, warnings = validate_fn(
        conn,
        event_id_raw=event_id_raw,
        document_code=document_code,
        overall_scores_raw=overall_scores,
        results_game_scores_raw=results_game_scores,
        note_raw=note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid WTT score override.",
            warnings=warnings,
        )

    list_fn = _facade_attr("list_corrections", list_corrections)
    if not allow_replace:
        existing = next(
            (
                r
                for r in list_fn(conn, "wtt_match_score", status="active")
                if int(r["event_id"]) == payload["event_id"]
                and r["document_code"] == payload["document_code"]
            ),
            None,
        )
        if existing is not None:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"WTT match {payload['event_id']}:{payload['document_code']} "
                    f"already has an active override (#{existing['correction_id']})."
                ),
            )

    save_fn = _facade_attr("save_correction", save_correction)
    try:
        saved = save_fn(
            conn,
            "wtt_match_score",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"No changes needed for WTT {payload['event_id']}:"
                f"{payload['document_code']}."
            ),
            table_name="wtt_match_score",
            correction_id=saved.correction_id,
            changed=False,
            warnings=warnings,
        )

    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="warn" if warnings else "ok",
        message=(
            f"{verb} WTT score override for "
            f"{payload['event_id']}:{payload['document_code']}."
        ),
        table_name="wtt_match_score",
        correction_id=saved.correction_id,
        changed=True,
        warnings=warnings,
    )


def edit_wtt_score_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    overall_scores: str = "",
    results_game_scores: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.wtt_match_score`` row."""
    get_fn = _facade_attr("get_correction", get_correction)
    existing = get_fn(conn, "wtt_match_score", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"WTT score override #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    save_action_fn = _facade_attr("save_wtt_score_action", save_wtt_score_action)
    return save_action_fn(
        conn,
        event_id_raw=existing["event_id"],
        document_code=str(existing["document_code"]),
        overall_scores=overall_scores,
        results_game_scores=results_game_scores,
        note=note,
        allow_replace=True,
        snapshot_path=snapshot_path,
    )


# ---------------------------------------------------------------------------
# WTT Match Formats (corrections.wtt_match_format)
# ---------------------------------------------------------------------------
def _auto_format_override_id(
    *,
    event_id: int,
    discipline: str | None,
    is_team_rubber: bool | None,
    round_code: str | None,
    document_code: str | None,
) -> str:
    """Build a deterministic, DB-regex-safe ``override_id`` when left blank.

    Long WTT ``document_code`` values (40+ characters) are truncated with a
    6-hex-char SHA-256 suffix so distinct matches in the same event never
    collide after slugification.
    """
    parts = [f"ev_{event_id}"]
    if document_code:
        slug = re.sub(r"[^a-z0-9]+", "_", document_code.lower()).strip("_")
        if len(slug) > 48:
            digest = hashlib.sha256(document_code.encode("utf-8")).hexdigest()[:6]
            parts.append(f"{slug[:41]}_{digest}")
        else:
            parts.append(slug or "match")
    else:
        if is_team_rubber is True:
            parts.append("team")
        elif is_team_rubber is False:
            parts.append("indiv")
        if discipline:
            parts.append(discipline)
        if round_code:
            parts.append(round_code.lower())
    return "_".join(parts)


def _check_wtt_format_uniqueness(
    conn: Connection[Any],
    *,
    override_id: str,
    event_id: int,
    disc: str | None,
    is_team: bool | None,
    rc: str | None,
    doc_code: str | None,
    exclude_correction_id: int | None,
) -> str | None:
    """Enforce all three active partial unique index rules on ``wtt_match_format``.

    Checks match-target uniqueness ``(event_id, document_code)``, full scope
    uniqueness, and ``override_id`` uniqueness so a fresh save never silently
    overwrites an existing active rule covering a different scope.
    """
    list_fn = _facade_attr("list_corrections", list_corrections)
    scope_tuple = (
        event_id,
        disc or "",
        "" if is_team is None else ("true" if is_team else "false"),
        rc or "",
        doc_code or "",
    )
    for active in list_fn(conn, "wtt_match_format", status="active"):
        active_id = int(active["correction_id"])
        if exclude_correction_id is not None and active_id == exclude_correction_id:
            continue
        if (
            doc_code is not None
            and int(active["event_id"]) == event_id
            and active.get("document_code") == doc_code
        ):
            return (
                f"Another active format override (#{active_id}, "
                f"{active['override_id']}) already targets match "
                f"{event_id}:{doc_code}. Edit it on Saved fixes."
            )
        active_team = active.get("is_team_rubber")
        active_scope = (
            int(active["event_id"]),
            str(active.get("discipline") or ""),
            "" if active_team is None else ("true" if active_team else "false"),
            str(active.get("round_code") or ""),
            str(active.get("document_code") or ""),
        )
        if active_scope == scope_tuple:
            return (
                f"Another active format override (#{active_id}, "
                f"{active['override_id']}) already covers that exact scope. "
                "Edit it on Saved fixes."
            )
        if active["override_id"] == override_id:
            return (
                f"Another active format override (#{active_id}, event "
                f"{active['event_id']}) already uses override_id {override_id!r}. "
                "Choose a different override_id or edit it on Saved fixes."
            )
    return None


def _validate_wtt_format_payload(
    conn: Connection[Any],
    *,
    override_id_raw: str = "",
    event_id_raw: Any,
    discipline_raw: str = "",
    is_team_rubber_raw: Any = "",
    round_code_raw: str = "",
    document_code_raw: str = "",
    match_format_raw: str = "",
    scoring_rule_raw: str = "games_won",
    note_raw: str = "",
    exclude_correction_id: int | None = None,
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    """Validate one ``corrections.wtt_match_format`` payload before saving."""
    errors: list[str] = []

    event_id, eid_err = _parse_pos_int(event_id_raw, "event_id")
    if eid_err or event_id is None:
        errors.append(eid_err or "event_id is required.")

    disc = _clean(discipline_raw).lower() or None
    if disc is not None and disc not in VALID_DISCIPLINES:
        errors.append(
            f"Invalid discipline {disc!r} (expected {', '.join(VALID_DISCIPLINES)})."
        )

    is_team, team_err = _parse_optional_bool(is_team_rubber_raw)
    if team_err:
        errors.append(team_err)

    rc = _clean(round_code_raw).upper() or None
    if rc is not None and rc not in VALID_ROUND_CODES:
        errors.append(
            f"Invalid round_code {rc!r} (expected {', '.join(VALID_ROUND_CODES)})."
        )

    doc_code = _clean(document_code_raw) or None
    if doc_code is not None and _has_control_chars(doc_code):
        errors.append("document_code cannot contain tabs or line breaks.")

    if disc is None and doc_code is None:
        errors.append("Provide at least one of discipline or document_code.")

    mf = _clean(match_format_raw).lower()
    if mf not in MATCH_FORMAT_SPECS:
        errors.append(
            f"Invalid match_format {mf!r} (expected {', '.join(MATCH_FORMAT_SPECS)})."
        )

    sr = (_clean(scoring_rule_raw) or "games_won").lower()
    if sr not in VALID_SCORING_RULES:
        errors.append(
            f"Invalid scoring_rule {sr!r} (expected {', '.join(VALID_SCORING_RULES)})."
        )

    note = _clean(note_raw)
    if not note:
        errors.append("A non-empty note is required for WTT format overrides.")

    if errors or event_id is None:
        return None, tuple(errors)

    override_id = _clean(override_id_raw).lower() or _auto_format_override_id(
        event_id=event_id,
        discipline=disc,
        is_team_rubber=is_team,
        round_code=rc,
        document_code=doc_code,
    )
    if not _OVERRIDE_ID_RE.match(override_id):
        errors.append(
            f"Invalid override_id {override_id!r} "
            "(use lowercase letters, digits, hyphens, and underscores)."
        )

    event_exists_fn = _facade_attr("_wtt_event_exists", _wtt_event_exists)
    match_exists_fn = _facade_attr("_wtt_match_exists", _wtt_match_exists)
    ev_exists = event_exists_fn(conn, event_id)
    if ev_exists is None:
        errors.append(
            "marts_wtt.dim_events is not built yet. Run 'make dbt-build' first."
        )
    elif ev_exists is False:
        errors.append(f"WTT event {event_id} was not found in marts_wtt.dim_events.")
    elif doc_code is not None:
        match_exists = match_exists_fn(conn, event_id, doc_code)
        if match_exists is None:
            errors.append(
                "WTT match tables are not built yet. Run 'make dbt-build' first."
            )
        elif match_exists is False:
            errors.append(
                f"WTT match ({event_id}, {doc_code}) was not found in WTT tables."
            )

    if errors:
        return None, tuple(errors)

    uniq_err = _check_wtt_format_uniqueness(
        conn,
        override_id=override_id,
        event_id=event_id,
        disc=disc,
        is_team=is_team,
        rc=rc,
        doc_code=doc_code,
        exclude_correction_id=exclude_correction_id,
    )
    if uniq_err:
        return None, (uniq_err,)

    best_of, scheduled_games = MATCH_FORMAT_SPECS[mf]
    payload: dict[str, Any] = {
        "override_id": override_id,
        "event_id": event_id,
        "discipline": disc,
        "is_team_rubber": is_team,
        "round_code": rc,
        "document_code": doc_code,
        "match_format": mf,
        "best_of": best_of,
        "scheduled_games": scheduled_games,
        "scoring_rule": sr,
        "note": note,
    }
    return payload, ()


def save_wtt_format_action(
    conn: Connection[Any],
    *,
    override_id: str = "",
    event_id_raw: Any,
    discipline: str = "",
    is_team_rubber: Any = "",
    round_code: str = "",
    document_code: str = "",
    match_format: str = "",
    scoring_rule: str = "games_won",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one ``corrections.wtt_match_format`` override."""
    validate_fn = _facade_attr(
        "_validate_wtt_format_payload", _validate_wtt_format_payload
    )
    payload, errors = validate_fn(
        conn,
        override_id_raw=override_id,
        event_id_raw=event_id_raw,
        discipline_raw=discipline,
        is_team_rubber_raw=is_team_rubber,
        round_code_raw=round_code,
        document_code_raw=document_code,
        match_format_raw=match_format,
        scoring_rule_raw=scoring_rule,
        note_raw=note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid WTT format override.",
        )

    save_fn = _facade_attr("save_correction", save_correction)
    try:
        saved = save_fn(
            conn,
            "wtt_match_format",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes needed for format override {payload['override_id']}.",
            table_name="wtt_match_format",
            correction_id=saved.correction_id,
            changed=False,
        )

    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=(
            f"{verb} WTT format override {payload['override_id']} "
            f"({payload['match_format']}, {payload['scoring_rule']})."
        ),
        table_name="wtt_match_format",
        correction_id=saved.correction_id,
        changed=True,
    )


def edit_wtt_format_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    discipline: str = "",
    is_team_rubber: Any = "",
    round_code: str = "",
    document_code: str = "",
    match_format: str = "",
    scoring_rule: str = "games_won",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.wtt_match_format`` row."""
    get_fn = _facade_attr("get_correction", get_correction)
    existing = get_fn(conn, "wtt_match_format", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"WTT format override #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    validate_fn = _facade_attr(
        "_validate_wtt_format_payload", _validate_wtt_format_payload
    )
    payload, errors = validate_fn(
        conn,
        override_id_raw=str(existing["override_id"]),
        event_id_raw=existing["event_id"],
        discipline_raw=discipline,
        is_team_rubber_raw=is_team_rubber,
        round_code_raw=round_code,
        document_code_raw=document_code,
        match_format_raw=match_format,
        scoring_rule_raw=scoring_rule,
        note_raw=note,
        exclude_correction_id=correction_id,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid WTT format edit.",
        )

    save_fn = _facade_attr("save_correction", save_correction)
    try:
        saved = save_fn(
            conn,
            "wtt_match_format",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes made to format override #{correction_id}.",
            table_name="wtt_match_format",
            correction_id=saved.correction_id,
            changed=False,
        )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=(
            f"Updated WTT format override {payload['override_id']} "
            f"({payload['match_format']}, {payload['scoring_rule']})."
        ),
        table_name="wtt_match_format",
        correction_id=saved.correction_id,
        changed=True,
    )


# ---------------------------------------------------------------------------
# Revalidation helpers for wtt_match_player and wtt_deduced_match (Redo)
# ---------------------------------------------------------------------------
def _validate_wtt_match_player_row(
    conn: Connection[Any],
    row: Mapping[str, Any],
) -> tuple[str, ...]:
    """Verify a ``wtt_match_player`` override still matches WTT staging/marts.

    Mirrors ``assert_wtt_match_player_overrides_valid.sql`` so reactivating an
    undone player-slot replacement cannot fail ``make dbt-build`` when upstream
    WTT payloads have already fixed the player ID or removed the match.
    """
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not (
        regclass_fn(conn, "staging_wtt.stg_match_details")
        and regclass_fn(conn, "staging_wtt.stg_match_entries")
        and regclass_fn(conn, "staging_wtt.stg_team_match_rubbers")
        and regclass_fn(conn, "marts_wtt.dim_players")
    ):
        return (
            "WTT staging/mart tables are not built yet. Run `make dbt-build` first.",
        )

    eid = int(row["event_id"])
    doc = str(row["document_code"])
    side = int(row["player_side"])
    wrong_pid = int(row["wrong_player_id"])
    correct_pid = int(row["correct_player_id"])
    m_row = conn.execute(
        """
        SELECT gender_category, raw_p1_id, raw_p2_id
        FROM (
            SELECT
                e.gender_category,
                COALESCE(
                    d.comp_1_player_1_id,
                    CASE
                        WHEN d.comp_1_id ~ '^[0-9]+$' AND d.comp_1_id::bigint > 0
                            THEN d.comp_1_id::bigint
                    END
                ) AS raw_p1_id,
                COALESCE(
                    d.comp_2_player_1_id,
                    CASE
                        WHEN d.comp_2_id ~ '^[0-9]+$' AND d.comp_2_id::bigint > 0
                            THEN d.comp_2_id::bigint
                    END
                ) AS raw_p2_id
            FROM staging_wtt.stg_match_details AS d
            INNER JOIN staging_wtt.stg_match_entries AS e
                ON d.event_id = e.event_id AND d.document_code = e.document_code
            WHERE d.event_id = %s AND d.document_code = %s
              AND e.discipline = 'singles' AND NOT e.is_youth AND NOT e.is_para
              AND d.result_status = 'OFFICIAL'
              AND d.comp_1_player_2_id IS NULL AND d.comp_2_player_2_id IS NULL
            UNION ALL
            SELECT
                r.gender_category,
                r.comp_1_player_1_id AS raw_p1_id,
                r.comp_2_player_1_id AS raw_p2_id
            FROM staging_wtt.stg_team_match_rubbers AS r
            WHERE r.event_id = %s AND r.document_code = %s
              AND r.discipline = 'singles' AND NOT r.is_youth AND NOT r.is_para
              AND r.result_status = 'OFFICIAL'
        ) AS s
        LIMIT 1;
        """,
        (eid, doc, eid, doc),
    ).fetchone()
    p_row = conn.execute(
        "SELECT ittf_id, gender FROM marts_wtt.dim_players WHERE ittf_id = %s;",
        (str(correct_pid),),
    ).fetchone()

    errs: list[str] = []
    if m_row is None:
        errs.append(f"WTT senior singles match {eid}:{doc} not found.")
    else:
        raw_pid = m_row["raw_p1_id"] if side == 1 else m_row["raw_p2_id"]
        if raw_pid != wrong_pid:
            errs.append(
                f"Side p{side} has raw player_id={raw_pid}, expected {wrong_pid}."
            )
    if p_row is None:
        errs.append(f"Player {correct_pid} not found in marts_wtt.dim_players.")
    elif m_row is not None:
        expected_g = (
            "M"
            if m_row["gender_category"] == "men"
            else ("F" if m_row["gender_category"] == "women" else None)
        )
        if expected_g and p_row["gender"] and p_row["gender"] != expected_g:
            errs.append(
                f"Player {correct_pid} gender {p_row['gender']!r} does not "
                f"match {m_row['gender_category']!r}."
            )
    return tuple(errs)


def _validate_wtt_deduced_match_row(
    conn: Connection[Any],
    row: Mapping[str, Any],
) -> tuple[str, ...]:
    """Verify a ``wtt_deduced_match`` row does not duplicate upstream WTT data.

    Mirrors ``assert_wtt_deduced_matches_valid.sql`` so reactivating an undone
    deduced match fails cleanly if WTT later backfilled the official match card
    or if either player / non-Para event invariant no longer holds.
    """
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not (
        regclass_fn(conn, "staging_wtt.stg_match_entries")
        and regclass_fn(conn, "staging_wtt.stg_team_match_rubbers")
        and regclass_fn(conn, "marts_wtt.dim_events")
        and regclass_fn(conn, "marts_wtt.dim_players")
    ):
        return (
            "WTT staging/mart tables are not built yet. Run `make dbt-build` first.",
        )

    eid = int(row["event_id"])
    doc = str(row["document_code"])
    gender_cat = str(row["gender_category"])
    p1_id = str(row["p1_player_id"])
    p2_id = str(row["p2_player_id"])
    ev_row = conn.execute(
        """
        SELECT source_event_id, event_type, event_name
        FROM marts_wtt.dim_events
        WHERE source_event_id = %s;
        """,
        (eid,),
    ).fetchone()
    dup_row = conn.execute(
        """
        SELECT 1 AS hit FROM staging_wtt.stg_match_entries
        WHERE event_id = %s AND document_code = %s
        UNION ALL
        SELECT 1 AS hit FROM staging_wtt.stg_team_match_rubbers
        WHERE event_id = %s AND document_code = %s
        LIMIT 1;
        """,
        (eid, doc, eid, doc),
    ).fetchone()
    p_rows = conn.execute(
        """
        SELECT ittf_id, gender
        FROM marts_wtt.dim_players
        WHERE ittf_id IN (%s, %s);
        """,
        (p1_id, p2_id),
    ).fetchall()
    p_by_id = {str(r["ittf_id"]): r["gender"] for r in p_rows}

    errs: list[str] = []
    if ev_row is None:
        errs.append(f"WTT event {eid} not found in marts_wtt.dim_events.")
    elif ev_row["event_type"] == "Para Open" or re.search(
        r"\b(para|paralympic)\b", str(ev_row["event_name"] or ""), re.IGNORECASE
    ):
        errs.append(f"WTT event {eid} is a Para event.")
    if dup_row is not None:
        errs.append(f"Upstream WTT already contains match {eid}:{doc}.")
    expected_g = "M" if gender_cat == "men" else "F"
    for pid in (p1_id, p2_id):
        if pid not in p_by_id:
            errs.append(f"Player {pid} not found in marts_wtt.dim_players.")
        elif p_by_id[pid] and p_by_id[pid] != expected_g:
            errs.append(
                f"Player {pid} gender {p_by_id[pid]!r} does not match {gender_cat!r}."
            )
    return tuple(errs)
