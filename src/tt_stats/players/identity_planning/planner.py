"""Decision parsing, sibling resolution, and override batch planning.

:func:`plan_identity_override_updates` validates human decisions from a review
CSV against existing ``corrections.player_identity`` rows and live warehouse
state (:class:`LiveIdentityContext`):

1. Index existing overrides and flag duplicate ``(source_system, source_player_id)``
   keys (:func:`_index_existing_overrides`).
2. Normalize review rows and reject spreadsheet float corruption, malformed
   manual ITTF IDs, or invalid ``decision`` values (:func:`_normalize_review_rows`).
3. Translate ``yes`` / ``no`` / ``manual_ittf_id`` entries into desired override
   rows while enforcing sibling completeness before writing ``'NONE'`` blocks
   (:func:`_collect_desired_actions`).
4. Collapse multiple actions for the same player key, automatically combining
   WTT-only and cross-league-only blocks into a ``dual_block``
   (:func:`_collapse_desired_actions`).
5. Reconcile collapsed actions against existing ``corrections.player_identity``
   rows for idempotent skips, complementary block upgrades, or conflict errors
   (:func:`_reconcile_with_existing_overrides`).
6. Delegate cluster-graph resolution, global invariant validation, and manual
   ITTF ID classification to ``cluster_validation``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence

from tt_stats.players.identity_planning.cluster_validation import (
    _build_cluster_graph,
    _classify_manual_ittf_ids,
    _validate_batch_invariants,
)
from tt_stats.players.identity_planning.models import (
    _FLOAT_ID_RE,
    _ITTF_ID_RE,
    _VALID_DECISIONS,
    _VALID_REVIEW_TYPES,
    OVERRIDE_FIELDNAMES,
    REVIEW_FIELDNAMES,
    ApplyPlan,
    LiveIdentityContext,
    OverrideKey,
    _classify_override_row,
    _clean_text,
    _default_note,
    _merge_notes,
    _same_override_effect,
)

# ---------------------------------------------------------------------------
# Step 1 & 2: Existing override indexing and row-level input validation
# ---------------------------------------------------------------------------


def _index_existing_overrides(
    existing_overrides: Sequence[Mapping[str, str]],
    errors: list[str],
) -> dict[OverrideKey, dict[str, str]]:
    """Map active override rows by ``(source_system, source_player_id)``."""
    existing_by_key: dict[OverrideKey, dict[str, str]] = {}
    for row in existing_overrides:
        key = (
            _clean_text(row.get("source_system")).lower(),
            _clean_text(row.get("source_player_id")),
        )
        if key[0] and key[1]:
            if key in existing_by_key:
                errors.append(
                    f"Duplicate existing override key in "
                    f"corrections.player_identity: {key[0]}:{key[1]}."
                )
            existing_by_key[key] = {
                k: _clean_text(row.get(k)) for k in OVERRIDE_FIELDNAMES
            }
    return existing_by_key


def _normalize_review_rows(
    review_rows: Sequence[Mapping[str, str]],
    errors: list[str],
) -> list[dict[str, str]]:
    """Clean and validate per-row fields from ``player_identity_review.csv``."""
    normalized: list[dict[str, str]] = []
    for idx, raw in enumerate(review_rows, start=2):
        row = {k: _clean_text(raw.get(k)) for k in REVIEW_FIELDNAMES}
        decision = row["decision"].lower()
        row["decision"] = decision
        if row["review_type"] not in _VALID_REVIEW_TYPES:
            errors.append(f"Line {idx}: unknown review_type {row['review_type']!r}.")
            continue
        for id_field in ("source_id", "target_id"):
            if row[id_field] and _FLOAT_ID_RE.match(row[id_field]):
                errors.append(
                    f"Line {idx}: {id_field} {row[id_field]!r} looks corrupted by "
                    "Excel (.0 or scientific notation). Format ID columns as Text "
                    "and retry."
                )
        manual_ittf_id = row["manual_ittf_id"]
        if manual_ittf_id:
            if not _ITTF_ID_RE.match(manual_ittf_id):
                errors.append(
                    f"Line {idx}: invalid manual_ittf_id {manual_ittf_id!r} for "
                    f"{row['source_system']}:{row['source_id']} "
                    "(must be a positive integer ITTF ID)."
                )
                continue
            if row["review_type"] == "intra_league_dup":
                errors.append(
                    f"Line {idx}: cannot set manual_ittf_id on intra_league_dup row "
                    f"{row['source_system']}:{row['source_id']} vs {row['target_id']} "
                    "(ambiguous which ID gets it). Put it on a manual_lookup row."
                )
                continue
            if decision == "no":
                errors.append(
                    f"Line {idx}: cannot set both decision='no' and "
                    f"manual_ittf_id={manual_ittf_id!r} for "
                    f"{row['source_system']}:{row['source_id']}."
                )
                continue
            if not row["source_system"] or not row["source_id"]:
                errors.append(
                    f"Line {idx}: missing source_system/source_id for "
                    f"manual_ittf_id={manual_ittf_id!r}."
                )
                continue
        if decision and decision not in _VALID_DECISIONS:
            errors.append(
                f"Line {idx}: invalid decision {row['decision']!r} "
                f"for {row['source_system']}:{row['source_id']} "
                "(use yes, no, or leave blank)."
            )
            continue
        if decision and row["review_type"] == "manual_lookup":
            errors.append(
                f"Line {idx}: manual_lookup row {row['source_system']}:"
                f"{row['source_id']} does not use decision={decision!r}; "
                "enter an ID in manual_ittf_id instead."
            )
            continue
        if decision and (
            not row["source_system"]
            or not row["source_id"]
            or not row["target_system"]
            or not row["target_id"]
        ):
            errors.append(
                f"Line {idx}: missing source/target system or ID for "
                f"{row['review_type']} decision {decision!r}."
            )
            continue
        if (
            decision == "yes"
            and row["target_id"].upper() == "NONE"
            and row["review_type"] in ("wtt_match", "cross_league_match")
        ):
            errors.append(
                f"Line {idx}: cannot apply 'yes' with target_id='NONE' "
                f"for {row['source_system']}:{row['source_id']}."
            )
            continue
        normalized.append(row)
    return normalized


# ---------------------------------------------------------------------------
# Step 3: Translate review decisions into desired per-player actions
# ---------------------------------------------------------------------------


def _collect_wtt_decision(
    row: Mapping[str, str],
    *,
    key: OverrideKey,
    note: str,
    wtt_siblings: Mapping[OverrideKey, list[dict[str, str]]],
    desired_by_key: dict[OverrideKey, list[dict[str, str]]],
    errors: list[str],
) -> int:
    """Record a ``wtt_match`` decision; return 1 when a redundant ``no`` is skipped."""
    src_sys, src_id = key
    if row["decision"] == "yes":
        desired_by_key[key].append(
            {
                "source_system": src_sys,
                "source_player_id": src_id,
                "target_ittf_id": row["target_id"],
                "target_source_system": "",
                "target_source_player_id": "",
                "notes": note,
            }
        )
        return 0

    sibs = wtt_siblings[key]
    if any(s["decision"] == "yes" or s["manual_ittf_id"] for s in sibs):
        return 1
    if any(s["decision"] == "" for s in sibs):
        errors.append(
            f"Cannot block WTT for {src_sys}:{src_id}: another WTT "
            "candidate row for this player is still blank. Mark all "
            "candidates no (or mark the real match yes)."
        )
        return 0
    desired_by_key[key].append(
        {
            "source_system": src_sys,
            "source_player_id": src_id,
            "target_ittf_id": "NONE",
            "target_source_system": "",
            "target_source_player_id": "",
            "notes": note,
        }
    )
    return 0


def _collect_cross_league_decision(
    row: Mapping[str, str],
    *,
    key: OverrideKey,
    note: str,
    cross_siblings: Mapping[OverrideKey, list[dict[str, str]]],
    desired_by_key: dict[OverrideKey, list[dict[str, str]]],
    warnings: list[str],
    errors: list[str],
) -> int:
    """Record a ``cross_league_match`` decision; return 1 on redundant ``no`` skip."""
    src_sys, src_id = key
    tgt_sys = row["target_system"].lower()
    tgt_id = row["target_id"]
    action = row["suggested_action"]
    decision = row["decision"]

    if action == "repoint_lower_cluster_members_to_higher":
        errors.append(
            f"Cannot auto-apply multi-member cluster row {src_sys}:{src_id} "
            f"-> {tgt_sys}:{tgt_id} ({action}); edit "
            "corrections.player_identity via `make review-ui`."
        )
        return 0
    if action in ("set_target_ittf_id_on_lower", "set_target_ittf_id_on_higher"):
        if decision == "no":
            errors.append(
                f"Cannot apply 'no' to {src_sys}:{src_id} ({action}): "
                "blocking here would globally hide either all WTT matches "
                "or all cross-league matches. Leave blank or add the "
                "specific NONE block in `make review-ui`."
            )
            return 0
        desired_by_key[key].append(
            {
                "source_system": src_sys,
                "source_player_id": src_id,
                "target_ittf_id": tgt_id,
                "target_source_system": "",
                "target_source_player_id": "",
                "notes": note,
            }
        )
        return 0
    if action == "link_lower_to_higher":
        if decision == "yes":
            desired_by_key[key].append(
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": "",
                    "target_source_system": tgt_sys,
                    "target_source_player_id": tgt_id,
                    "notes": note,
                }
            )
            return 0
        sibs = cross_siblings[key]
        if any(s["decision"] == "yes" for s in sibs):
            return 1
        if any(s["decision"] == "" for s in sibs):
            errors.append(
                f"Cannot apply cross-league NONE/NONE block for "
                f"{src_sys}:{src_id}: another cross-league candidate "
                "for this player is still blank."
            )
            return 0
        warnings.append(
            f"Cross-league 'no' on {src_sys}:{src_id} adds a global "
            "NONE/NONE block for that player's cluster."
        )
        desired_by_key[key].append(
            {
                "source_system": src_sys,
                "source_player_id": src_id,
                "target_ittf_id": "",
                "target_source_system": "NONE",
                "target_source_player_id": "NONE",
                "notes": note,
            }
        )
        return 0

    errors.append(f"Unknown suggested_action {action!r} for {src_sys}:{src_id}.")
    return 0


def _collect_desired_actions(
    normalized_reviews: Sequence[dict[str, str]],
    *,
    warnings: list[str],
    errors: list[str],
) -> tuple[dict[OverrideKey, list[dict[str, str]]], set[str], int]:
    """Group candidate override rows by ``(source_system, source_player_id)``."""
    wtt_siblings: dict[OverrideKey, list[dict[str, str]]] = defaultdict(list)
    cross_siblings: dict[OverrideKey, list[dict[str, str]]] = defaultdict(list)
    for row in normalized_reviews:
        key = (row["source_system"].lower(), row["source_id"])
        if row["review_type"] == "wtt_match":
            wtt_siblings[key].append(row)
        elif (
            row["review_type"] == "cross_league_match"
            and row["suggested_action"] == "link_lower_to_higher"
        ):
            cross_siblings[key].append(row)

    desired_by_key: dict[OverrideKey, list[dict[str, str]]] = defaultdict(list)
    manual_ittf_ids_requested: set[str] = set()
    skipped_redundant_no = 0

    for row in normalized_reviews:
        decision = row["decision"]
        manual_ittf_id = row["manual_ittf_id"]
        if not decision and not manual_ittf_id:
            continue
        rtype = row["review_type"]
        src_sys = row["source_system"].lower()
        src_id = row["source_id"]
        tgt_id = row["target_id"]
        key = (src_sys, src_id)

        if manual_ittf_id:
            manual_ittf_ids_requested.add(manual_ittf_id)
            desired_by_key[key].append(
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": manual_ittf_id,
                    "target_source_system": "",
                    "target_source_player_id": "",
                    "notes": _default_note(
                        row, decision, manual_ittf_id=manual_ittf_id
                    ),
                }
            )
            if not decision:
                continue
        if rtype == "manual_lookup":
            continue
        note = _default_note(row, decision)

        if rtype == "wtt_match":
            skipped_redundant_no += _collect_wtt_decision(
                row,
                key=key,
                note=note,
                wtt_siblings=wtt_siblings,
                desired_by_key=desired_by_key,
                errors=errors,
            )
        elif rtype == "cross_league_match":
            skipped_redundant_no += _collect_cross_league_decision(
                row,
                key=key,
                note=note,
                cross_siblings=cross_siblings,
                desired_by_key=desired_by_key,
                warnings=warnings,
                errors=errors,
            )
        elif rtype == "intra_league_dup":
            if decision == "no":
                errors.append(
                    f"Cannot apply 'no' to intra_league_dup {src_sys}:{src_id} vs "
                    f"{tgt_id}: players_possible_duplicates has no block sentinel "
                    "in dbt yet. Leave blank (or keep 'no' as a note in the review "
                    "CSV; dbt will continue warning on this pair)."
                )
                continue
            desired_by_key[key].append(
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": "",
                    "target_source_system": src_sys,
                    "target_source_player_id": tgt_id,
                    "notes": note,
                }
            )

    return desired_by_key, manual_ittf_ids_requested, skipped_redundant_no


# ---------------------------------------------------------------------------
# Step 4 & 5: Collapse batch actions and reconcile against existing overrides
# ---------------------------------------------------------------------------


def _collapse_desired_actions(
    desired_by_key: Mapping[OverrideKey, list[dict[str, str]]],
    errors: list[str],
) -> dict[OverrideKey, dict[str, str]]:
    """Collapse identical actions and merge complementary NONE blocks per player."""
    collapsed_batch: dict[OverrideKey, dict[str, str]] = {}
    for key, actions in desired_by_key.items():
        kinds = {_classify_override_row(a) for a in actions}
        if len(actions) == 1:
            collapsed_batch[key] = actions[0]
        elif (
            all(_same_override_effect(actions[0], a) for a in actions[1:])
            or kinds <= {"wtt_block"}
            or kinds <= {"cross_block"}
        ):
            note = ""
            for a in actions:
                note = _merge_notes(note, a["notes"])
            collapsed_batch[key] = {**actions[0], "notes": note}
        elif kinds <= {"wtt_block", "cross_block", "dual_block"}:
            note = ""
            for a in actions:
                note = _merge_notes(note, a["notes"])
            collapsed_batch[key] = {
                "source_system": key[0],
                "source_player_id": key[1],
                "target_ittf_id": "NONE",
                "target_source_system": "NONE",
                "target_source_player_id": "NONE",
                "notes": note,
            }
        else:
            errors.append(
                f"Conflicting decisions in review CSV for {key[0]}:{key[1]} "
                f"({', '.join(sorted(kinds))}). Keep only one action per player."
            )
    return collapsed_batch


def _reconcile_with_existing_overrides(
    collapsed_batch: Mapping[OverrideKey, dict[str, str]],
    existing_by_key: Mapping[OverrideKey, dict[str, str]],
    errors: list[str],
) -> tuple[
    list[dict[str, str]],
    dict[OverrideKey, dict[str, str]],
    dict[OverrideKey, dict[str, str]],
    int,
]:
    """Partition collapsed actions into appends, dual-block upgrades, and skips."""
    appends: list[dict[str, str]] = []
    upgrades: dict[OverrideKey, dict[str, str]] = {}
    final_state: dict[OverrideKey, dict[str, str]] = dict(existing_by_key)
    skipped_existing = 0

    for key in sorted(collapsed_batch):
        cand = collapsed_batch[key]
        existing = existing_by_key.get(key)
        if existing is None:
            appends.append(cand)
            final_state[key] = cand
            continue
        if _same_override_effect(existing, cand):
            skipped_existing += 1
            continue
        ex_kind = _classify_override_row(existing)
        ca_kind = _classify_override_row(cand)
        if ex_kind == "dual_block" and ca_kind in ("wtt_block", "cross_block"):
            skipped_existing += 1
            continue
        if {ex_kind, ca_kind} in (
            {"wtt_block", "cross_block"},
            {"wtt_block", "dual_block"},
            {"cross_block", "dual_block"},
        ):
            upgraded = {
                "source_system": key[0],
                "source_player_id": key[1],
                "target_ittf_id": "NONE",
                "target_source_system": "NONE",
                "target_source_player_id": "NONE",
                "notes": _merge_notes(existing["notes"], cand["notes"]),
            }
            upgrades[key] = upgraded
            final_state[key] = upgraded
        else:
            errors.append(
                f"Conflict for {key[0]}:{key[1]}: already overridden in "
                f"corrections.player_identity as {ex_kind} "
                f"(target_ittf_id={existing['target_ittf_id']!r}, "
                f"target_source={existing['target_source_system']}:"
                f"{existing['target_source_player_id']}); review CSV asks "
                f"for {ca_kind}."
            )

    return appends, upgrades, final_state, skipped_existing


# ---------------------------------------------------------------------------
# Public planner entry point
# ---------------------------------------------------------------------------


def plan_identity_override_updates(
    review_rows: Sequence[Mapping[str, str]],
    existing_overrides: Sequence[Mapping[str, str]],
    *,
    context: LiveIdentityContext | None = None,
) -> ApplyPlan:
    """Validate review decisions and produce deterministic override updates."""
    ctx = context or LiveIdentityContext({}, {}, set(), {})
    warnings: list[str] = []
    errors: list[str] = []

    existing_by_key = _index_existing_overrides(existing_overrides, errors)
    normalized_reviews = _normalize_review_rows(review_rows, errors)
    desired_by_key, manual_ittf_ids_requested, skipped_redundant_no = (
        _collect_desired_actions(
            normalized_reviews,
            warnings=warnings,
            errors=errors,
        )
    )
    collapsed_batch = _collapse_desired_actions(desired_by_key, errors)
    appends, upgrades, final_state, skipped_existing = (
        _reconcile_with_existing_overrides(
            collapsed_batch,
            existing_by_key,
            errors,
        )
    )

    batch_keys = {
        (r["source_system"].lower(), r["source_player_id"]) for r in appends
    } | set(upgrades)
    graph = _build_cluster_graph(existing_by_key, final_state, ctx)
    _validate_batch_invariants(
        batch_keys,
        final_state=final_state,
        graph=graph,
        ctx=ctx,
        warnings=warnings,
        errors=errors,
    )
    missing_ittf_ids, raw_only_ittf_ids = _classify_manual_ittf_ids(
        manual_ittf_ids_requested, ctx
    )

    return ApplyPlan(
        appends=appends,
        upgrades=upgrades,
        skipped_existing=skipped_existing,
        skipped_redundant_no=skipped_redundant_no,
        warnings=warnings,
        errors=errors,
        missing_ittf_ids=missing_ittf_ids,
        raw_only_ittf_ids=raw_only_ittf_ids,
    )
