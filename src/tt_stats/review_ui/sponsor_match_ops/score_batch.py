"""Score-warning dismissals and atomic Scores tab batch save operations.

Owns score-tab ``corrections.dismissal`` saves and ``save_scores_batch``:
- Validates score-warning dismissals against manifest-discovered ``scores``
  warning checks and prevents dismissing a ``senior_singles_suspected_defaults``
  match as verified PLAYED when an active default-result score override exists.
- Runs order-independent conflict detection across all queued rows in a
  ``Scores`` batch submit, commits independent valid rows together inside one
  transaction, exports ``data/corrections/snapshot.json`` once at the end, and
  returns failed row indices so the UI restores unsaved user selections.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import list_corrections, save_correction
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.review_ui.data import ReviewMetadata, _regclass_exists
from tt_stats.review_ui.identity_actions import IdentityActionResult
from tt_stats.review_ui.sponsor_match_ops.common import (
    _SAFE_IDENT_RE,
    DEFAULT_RESULT_CODES,
    MAX_SCORE_BATCH_ROWS,
    MAX_SCORE_FORM_ROWS,
    NON_STANDARD_SCORES_CHECK,
    SUSPECTED_DEFAULTS_CHECK,
    ScoreBatchRow,
    _clean,
    _facade_attr,
    _has_active_default_league_override,
    _has_control_chars,
    _merge_batch_notes,
)
from tt_stats.review_ui.sponsor_match_ops.league_scores import (
    _validate_league_score_payload,
)


# ---------------------------------------------------------------------------
# Score warning dismissals (corrections.dismissal)
# ---------------------------------------------------------------------------
def _validate_score_dismissal_payload(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    check_name: str,
    source_system: str,
    item_key: str,
    note: str = "",
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    """Validate one score-warning dismissal row against manifest and DB rules."""
    cname = _clean(check_name).lower()
    src_sys = _clean(source_system).lower()
    ikey = _clean(item_key)
    clean_note = _clean(note)

    if not cname or not _SAFE_IDENT_RE.match(cname):
        return None, (f"Invalid check_name {cname!r}.",)
    if not src_sys or not _SAFE_IDENT_RE.match(src_sys) or src_sys == "none":
        return None, (f"Invalid source_system {src_sys!r}.",)
    if not ikey or _has_control_chars(ikey):
        return None, ("item_key is required for dismissal.",)

    if not metadata.manifest_available:
        return (
            None,
            (
                "dbt manifest.json is required to validate score dismissals. "
                "Run 'make dbt-build' first.",
            ),
        )

    discovered_score_checks = {
        (t.check_name.lower(), t.source_system.lower())
        for t in metadata.warning_tests
        if t.tab == "scores"
    }
    if (cname, src_sys) not in discovered_score_checks:
        return (
            None,
            (f"Unknown score warning check ({cname}, {src_sys}) in manifest.json.",),
        )

    has_default_fn = _facade_attr(
        "_has_active_default_league_override",
        _has_active_default_league_override,
    )
    if cname == SUSPECTED_DEFAULTS_CHECK and has_default_fn(conn, src_sys, ikey):
        return (
            None,
            (
                f"Cannot dismiss {src_sys}:{ikey} as verified PLAYED: an active "
                "default-result override exists in league_match_score. Undo that "
                "override on Saved fixes first.",
            ),
        )

    if not clean_note:
        if cname == SUSPECTED_DEFAULTS_CHECK:
            clean_note = "Verified PLAYED in Review UI"
        elif cname == NON_STANDARD_SCORES_CHECK:
            clean_note = "Verified non-standard set score in Review UI"
        else:
            clean_note = f"Verified and dismissed ({cname}) in Review UI"

    return (
        {
            "check_name": cname,
            "source_system": src_sys,
            "item_key": ikey,
            "note": clean_note,
        },
        (),
    )


def save_score_dismissal_action(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    check_name: str,
    source_system: str,
    item_key: str,
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Dismiss a verified score warning (e.g. verified PLAYED or verified set score)."""
    validate_fn = _facade_attr(
        "_validate_score_dismissal_payload", _validate_score_dismissal_payload
    )
    payload, errors = validate_fn(
        conn,
        metadata=metadata,
        check_name=check_name,
        source_system=source_system,
        item_key=item_key,
        note=note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid score dismissal.",
        )

    cname = str(payload["check_name"])
    src_sys = str(payload["source_system"])
    ikey = str(payload["item_key"])
    save_fn = _facade_attr("save_correction", save_correction)
    try:
        saved = save_fn(
            conn,
            "dismissal",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    msg = (
        f"Dismissed {cname} for {src_sys}:{ikey}."
        if saved.changed
        else f"{src_sys}:{ikey} is already dismissed for {cname}."
    )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=msg,
        table_name="dismissal",
        correction_id=saved.correction_id,
        changed=saved.changed,
    )


# ---------------------------------------------------------------------------
# Atomic Scores batch triage (save_scores_batch)
# ---------------------------------------------------------------------------
_RawDefaultItem = tuple[int, str, str, str, str, str]
_RawDismissalItem = tuple[int, str, str, str, str, str]
_DedupedDefaultItem = tuple[tuple[int, ...], str, str, str, str, str]
_DedupedDismissalItem = tuple[tuple[int, ...], str, str, str, str, str]


@dataclass(slots=True)
class _ParsedScoreBatch:
    """Partitioned form rows and early input errors for ``save_scores_batch``."""

    changed: list[int] = field(default_factory=list)
    failed_indices: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    pre_error_matches: set[tuple[str, str]] = field(default_factory=set)
    pre_error_dismissals: set[tuple[str, str, str]] = field(default_factory=set)
    queued_defaults: list[_RawDefaultItem] = field(default_factory=list)
    queued_dismissals: list[_RawDismissalItem] = field(default_factory=list)


def _parse_score_batch_rows(rows: Sequence[ScoreBatchRow]) -> _ParsedScoreBatch:
    """Classify submitted batch rows into defaults, dismissals, and early errors."""
    parsed = _ParsedScoreBatch()
    for idx, row in enumerate(rows):
        raw_action = _clean(row.action_type)
        src_sys = _clean(row.source_system).lower()
        cname = _clean(row.check_name).lower()
        mkey = _clean(row.match_key)
        ikey = _clean(row.item_key)
        note = _clean(row.note)
        key_id = mkey or ikey
        base_label = f"{src_sys}:{key_id}" if (src_sys or key_id) else f"Row {idx + 1}"
        label = (
            f"{base_label} ({cname})"
            if cname and cname != SUSPECTED_DEFAULTS_CHECK
            else base_label
        )

        if not raw_action:
            if note:
                parsed.changed.append(idx)
                parsed.failed_indices.append(idx)
                if src_sys and (not cname or cname == SUSPECTED_DEFAULTS_CHECK):
                    if mkey:
                        parsed.pre_error_matches.add((src_sys, mkey))
                    if ikey:
                        parsed.pre_error_matches.add((src_sys, ikey))
                if src_sys and cname and ikey:
                    parsed.pre_error_dismissals.add((src_sys, cname, ikey))
                parsed.errors.append(f"{label}: choose a decision (or clear the note).")
            continue

        parsed.changed.append(idx)
        action_lower = raw_action.lower()
        action_upper = raw_action.upper()
        if action_lower == "dismiss":
            parsed.queued_dismissals.append((idx, label, src_sys, cname, ikey, note))
        elif action_upper in DEFAULT_RESULT_CODES:
            parsed.queued_defaults.append(
                (idx, label, src_sys, mkey, action_upper, note)
            )
        else:
            parsed.failed_indices.append(idx)
            if src_sys and (not cname or cname == SUSPECTED_DEFAULTS_CHECK):
                if mkey:
                    parsed.pre_error_matches.add((src_sys, mkey))
                if ikey:
                    parsed.pre_error_matches.add((src_sys, ikey))
            if src_sys and cname and ikey:
                parsed.pre_error_dismissals.add((src_sys, cname, ikey))
            parsed.errors.append(f"{label}: unsupported score action {raw_action!r}.")
    return parsed


def _dedupe_score_batch_items(
    parsed: _ParsedScoreBatch,
) -> tuple[list[_DedupedDefaultItem], list[_DedupedDismissalItem]]:
    """Reject contradictory intra-batch actions and merge duplicate-key notes.

    Order-independent conflict rules:
    1. Same ``(source_system, match_key)`` given two different default codes.
    2. Same ``(source_system, match_key)`` given both a default code and a
       ``senior_singles_suspected_defaults`` dismissal ("Match was played").
    3. Any row colliding with an earlier parse error on the same match or check.
    """
    defaults_by_match: dict[tuple[str, str], list[_RawDefaultItem]] = {}
    unkeyed_defaults: list[_DedupedDefaultItem] = []
    for def_item in parsed.queued_defaults:
        d_src, d_mkey = def_item[2], def_item[3]
        if not d_src or not d_mkey:
            unkeyed_defaults.append(
                (
                    (def_item[0],),
                    def_item[1],
                    d_src,
                    d_mkey,
                    def_item[4],
                    def_item[5],
                )
            )
            continue
        defaults_by_match.setdefault((d_src, d_mkey), []).append(def_item)

    suspected_dismiss_by_match: dict[tuple[str, str], list[_RawDismissalItem]] = {}
    dismissals_by_key: dict[tuple[str, str, str], list[_RawDismissalItem]] = {}
    unkeyed_dismissals: list[_DedupedDismissalItem] = []
    for dis_item in parsed.queued_dismissals:
        s_src, s_cname, s_ikey = dis_item[2], dis_item[3], dis_item[4]
        if not s_src or not s_cname or not s_ikey:
            unkeyed_dismissals.append(
                (
                    (dis_item[0],),
                    dis_item[1],
                    s_src,
                    s_cname,
                    s_ikey,
                    dis_item[5],
                )
            )
            continue
        dismissals_by_key.setdefault((s_src, s_cname, s_ikey), []).append(dis_item)
        if s_cname == SUSPECTED_DEFAULTS_CHECK:
            suspected_dismiss_by_match.setdefault((s_src, s_ikey), []).append(dis_item)

    conflicting_matches: set[tuple[str, str]] = set()
    for match_id in sorted(set(defaults_by_match) & set(suspected_dismiss_by_match)):
        conflicting_matches.add(match_id)
        parsed.errors.append(
            f"{match_id[0]}:{match_id[1]}: cannot both mark a default and mark "
            "Match was played in the same batch."
        )

    deduped_defaults: list[_DedupedDefaultItem] = list(unkeyed_defaults)
    for match_id, group in defaults_by_match.items():
        if match_id in conflicting_matches or match_id in parsed.pre_error_matches:
            parsed.failed_indices.extend(g[0] for g in group)
            continue
        codes = {g[4] for g in group}
        if len(codes) > 1:
            parsed.failed_indices.extend(g[0] for g in group)
            parsed.errors.append(
                f"{group[0][1]}: picked conflicting default codes "
                f"({', '.join(sorted(codes))}) for the same match."
            )
            continue
        combined_note = ""
        for g in group:
            combined_note = _merge_batch_notes(combined_note, g[5])
        deduped_defaults.append(
            (
                tuple(g[0] for g in group),
                group[0][1],
                group[0][2],
                group[0][3],
                group[0][4],
                combined_note,
            )
        )

    deduped_dismissals: list[_DedupedDismissalItem] = list(unkeyed_dismissals)
    for dis_key, group in dismissals_by_key.items():
        s_src, s_cname, s_ikey = dis_key
        if (
            dis_key in parsed.pre_error_dismissals
            or (
                s_cname == SUSPECTED_DEFAULTS_CHECK
                and (s_src, s_ikey) in conflicting_matches
            )
            or (
                s_cname == SUSPECTED_DEFAULTS_CHECK
                and (s_src, s_ikey) in parsed.pre_error_matches
            )
        ):
            parsed.failed_indices.extend(g[0] for g in group)
            continue
        combined_note = ""
        for g in group:
            combined_note = _merge_batch_notes(combined_note, g[5])
        deduped_dismissals.append(
            (
                tuple(g[0] for g in group),
                group[0][1],
                s_src,
                s_cname,
                s_ikey,
                combined_note,
            )
        )

    return deduped_defaults, deduped_dismissals


def _validate_deduped_score_items(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    deduped_defaults: Sequence[_DedupedDefaultItem],
    deduped_dismissals: Sequence[_DedupedDismissalItem],
    parsed: _ParsedScoreBatch,
) -> tuple[
    list[tuple[tuple[int, ...], str, str, dict[str, Any]]],
    list[tuple[tuple[int, ...], str, str, dict[str, Any]]],
    list[str],
]:
    """Validate deduplicated batch defaults and dismissals against DB state."""
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    list_fn = _facade_attr("list_corrections", list_corrections)
    validate_league_fn = _facade_attr(
        "_validate_league_score_payload", _validate_league_score_payload
    )
    validate_dismissal_fn = _facade_attr(
        "_validate_score_dismissal_payload", _validate_score_dismissal_payload
    )

    active_league_scores: dict[tuple[str, str], dict[str, Any]] = {}
    if deduped_defaults and regclass_fn(conn, "corrections.league_match_score"):
        for existing_row in list_fn(conn, "league_match_score", status="active"):
            ex_src = _clean(existing_row.get("source_system")).lower()
            ex_key = _clean(existing_row.get("match_key"))
            if ex_src and ex_key:
                active_league_scores[(ex_src, ex_key)] = dict(existing_row)

    to_write_scores: list[tuple[tuple[int, ...], str, str, dict[str, Any]]] = []
    to_write_dismissals: list[tuple[tuple[int, ...], str, str, dict[str, Any]]] = []
    all_warnings: list[str] = []

    for indices, label, src_sys, mkey, rc, note in deduped_defaults:
        effective_note = note or f"Marked {rc} in Review UI"
        existing_score = active_league_scores.get((src_sys, mkey))
        if existing_score is not None:
            same_effect = (
                _clean(existing_score.get("result_code")).upper() == rc
                and not _clean(existing_score.get("overall_scores"))
                and not _clean(existing_score.get("results_game_scores"))
            )
            if same_effect:
                continue
            parsed.failed_indices.extend(indices)
            parsed.errors.append(
                f"{label}: already has an active score override "
                f"(#{existing_score['correction_id']}). Use Edit score or result "
                "or Saved fixes to change it."
            )
            continue
        payload, val_errors, val_warnings = validate_league_fn(
            conn,
            metadata=metadata,
            source_system=src_sys,
            match_key=mkey,
            result_code_raw=rc,
            note_raw=effective_note,
        )
        if val_errors or payload is None:
            parsed.failed_indices.extend(indices)
            parsed.errors.append(
                f"{label}: {' '.join(val_errors) or 'Invalid league score override.'}"
            )
            continue
        to_write_scores.append((indices, label, rc, payload))
        for w in val_warnings:
            if w not in all_warnings:
                all_warnings.append(w)

    for indices, label, src_sys, cname, ikey, note in deduped_dismissals:
        payload, val_errors = validate_dismissal_fn(
            conn,
            metadata=metadata,
            check_name=cname,
            source_system=src_sys,
            item_key=ikey,
            note=note,
        )
        if val_errors or payload is None:
            parsed.failed_indices.extend(indices)
            parsed.errors.append(
                f"{label}: {' '.join(val_errors) or 'Invalid score dismissal.'}"
            )
            continue
        to_write_dismissals.append((indices, label, cname, payload))

    return to_write_scores, to_write_dismissals, all_warnings


def _commit_and_summarize_score_batch(
    conn: Connection[Any],
    *,
    to_write_scores: Sequence[tuple[tuple[int, ...], str, str, dict[str, Any]]],
    to_write_dismissals: Sequence[tuple[tuple[int, ...], str, str, dict[str, Any]]],
    all_warnings: Sequence[str],
    parsed: _ParsedScoreBatch,
    snapshot_path: Path,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Write validated batch items in one transaction and export snapshot once."""
    save_fn = _facade_attr("save_correction", save_correction)
    export_fn = _facade_attr("export_snapshot", export_snapshot)

    code_counts: dict[str, int] = {}
    played_dismiss_count = 0
    other_dismiss_count = 0
    saved_count = 0
    try:
        with conn.transaction():
            for _idxs, _label, rc, payload in to_write_scores:
                res = save_fn(conn, "league_match_score", payload, auto_export=False)
                if res.changed:
                    saved_count += 1
                    code_counts[rc] = code_counts.get(rc, 0) + 1
            for _idxs, _label, cname, payload in to_write_dismissals:
                res = save_fn(conn, "dismissal", payload, auto_export=False)
                if res.changed:
                    saved_count += 1
                    if cname == SUSPECTED_DEFAULTS_CHECK:
                        played_dismiss_count += 1
                    else:
                        other_dismiss_count += 1
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(parsed.changed),
        )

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
                message="No changes needed: queued score checks are already saved.",
                changed=False,
            ),
            (),
        )

    export_fn(conn, snapshot_path=snapshot_path)
    parts: list[str] = []
    for rc_code in ("WO", "RET", "DSQ", "INJ", "DNS"):
        cnt = code_counts.get(rc_code, 0)
        if cnt:
            parts.append(f"{cnt} marked {rc_code}")
    if played_dismiss_count:
        parts.append(f"{played_dismiss_count} marked played")
    if other_dismiss_count:
        parts.append(f"{other_dismiss_count} dismissed")
    noun = "score check" if saved_count == 1 else "score checks"
    detail = f" ({', '.join(parts)})" if parts else ""
    dismissed_total = played_dismiss_count + other_dismiss_count
    result_table = (
        "dismissal" if dismissed_total == saved_count else "league_match_score"
    )

    if parsed.errors:
        unique_failed = tuple(sorted(set(parsed.failed_indices)))
        failed_count = len(unique_failed) or len(parsed.errors)
        skipped_noun = "row" if failed_count == 1 else "rows"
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
                warnings=tuple(all_warnings),
            ),
            unique_failed,
        )
    return (
        IdentityActionResult(
            ok=True,
            kind="warn" if all_warnings else "ok",
            message=f"Updated database with {saved_count} {noun}{detail}.",
            table_name=result_table,
            changed=True,
            warnings=tuple(all_warnings),
        ),
        (),
    )


def save_scores_batch(
    conn: Connection[Any],
    rows: Sequence[ScoreBatchRow],
    *,
    metadata: ReviewMetadata,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Validate and save queued score-check decisions in one atomic transaction.

    Supports league default result codes (``WO``, ``RET``, ``DSQ``, ``INJ``,
    ``DNS`` -> ``corrections.league_match_score``) and verified warning
    dismissals (``dismiss`` -> ``corrections.dismissal``). Independent valid
    rows save together even if another row fails; conflicting rows targeting
    the same match inside one batch are all rejected regardless of row order.
    Returns ``(result, restore_indices)``.
    """
    if len(rows) > MAX_SCORE_FORM_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many rows in one form ({len(rows)}; limit is "
                    f"{MAX_SCORE_FORM_ROWS})."
                ),
            ),
            (),
        )

    parsed = _parse_score_batch_rows(rows)
    if not parsed.changed:
        return (
            IdentityActionResult(
                ok=True, kind="ok", message="No score checks queued to save."
            ),
            (),
        )
    if len(parsed.changed) > MAX_SCORE_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many queued decisions in one batch ({len(parsed.changed)}; "
                    f"limit is {MAX_SCORE_BATCH_ROWS})."
                ),
            ),
            tuple(parsed.changed),
        )

    deduped_defaults, deduped_dismissals = _dedupe_score_batch_items(parsed)
    to_write_scores, to_write_dismissals, all_warnings = _validate_deduped_score_items(
        conn,
        metadata=metadata,
        deduped_defaults=deduped_defaults,
        deduped_dismissals=deduped_dismissals,
        parsed=parsed,
    )

    if not to_write_scores and not to_write_dismissals:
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
                message="No changes needed: queued score checks are already saved.",
                table_name="league_match_score",
                changed=False,
            ),
            (),
        )

    return _commit_and_summarize_score_batch(
        conn,
        to_write_scores=to_write_scores,
        to_write_dismissals=to_write_dismissals,
        all_warnings=all_warnings,
        parsed=parsed,
        snapshot_path=snapshot_path,
    )
