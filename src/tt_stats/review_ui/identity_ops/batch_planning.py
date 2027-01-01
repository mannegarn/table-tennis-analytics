"""In-memory batch row parsing and order-independent conflict planning.

Contains pure functions (no database reads or writes) that turn submitted
``IdentityBatchRow`` form entries into a deterministic, conflict-free list of
candidate overrides and duplicate-pair dismissals:
- ``_parse_batch_rows``: cleans form fields, rejects stray notes with no action,
  normalizes ``intra_merge_reverse`` into ``intra_merge``, and builds candidate
  payloads.
- ``_coalesce_same_player_decisions``: merges compatible same-player choices in
  one batch (``wtt_block + cross_block -> dual_block`` and duplicate identical
  ``wtt_approve`` rows) while rejecting contradictory actions on the same player
  or duplicate pair.
- ``_find_batch_graph_conflicts``: rejects both sides of chained intra-merges,
  cross-links targeting a player being merged away, chained cross-links, and
  WTT-blocked players linking to an anchor receiving ``wtt_approve``.
- ``_filter_batch_claim_collisions``: rejects opposite-gender claims on the same
  ITTF ID and same-league ITTF or root-anchor collisions, then sorts surviving
  rows deterministically (WTT -> intra-merge -> cross-block -> cross-link).
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from tt_stats.players.identity_review import (
    LiveIdentityContext,
    OverrideKey,
    _clean_text,
    _merge_notes,
)
from tt_stats.review_ui.identity_ops.common import (
    _DISALLOWED_SOURCE_SYSTEMS,
    _SAFE_IDENT_RE,
    IDENTITY_DISMISSAL_CHECK,
    IdentityBatchRow,
    _default_ui_note,
    _LiveSupplementalState,
    _ResolvedClusterState,
    format_duplicate_pair_key,
)

_SUPPORTED_BATCH_ACTIONS: frozenset[str] = frozenset(
    {
        "wtt_approve",
        "wtt_block",
        "cross_link",
        "cross_block",
        "intra_merge",
        "intra_merge_reverse",
        "intra_dismiss",
    }
)

_BATCH_PHASE_ORDER: dict[str, int] = {
    "wtt_approve": 0,
    "wtt_block": 0,
    "dual_block": 0,
    "intra_merge": 1,
    "cross_block": 2,
    "cross_link": 3,
}

type _QueuedIdentityItem = tuple[int, str, str, dict[str, Any]]
type _MergedIdentityItem = tuple[tuple[int, ...], str, str, dict[str, Any]]
type _QueuedDismissalItem = tuple[int, str, str, str, str, dict[str, Any]]


@dataclass(slots=True)
class _ParsedBatchInput:
    """Normalized queues and pre-validation errors produced from raw form rows."""

    changed: list[int] = field(default_factory=list)
    failed_indices: list[int] = field(default_factory=list)
    pre_error_players: set[OverrideKey] = field(default_factory=set)
    pre_error_pairs: set[tuple[str, str]] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    queued_identity: list[_QueuedIdentityItem] = field(default_factory=list)
    queued_dismissals: list[_QueuedDismissalItem] = field(default_factory=list)
    intra_pair_rows: dict[tuple[str, str], list[tuple[int, str]]] = field(
        default_factory=dict
    )


def _queue_intra_batch_row(
    *,
    idx: int,
    action: str,
    src_sys: str,
    src_id: str,
    tgt_pid: str,
    src_name: str,
    tgt_name: str,
    note: str,
    label: str,
    parsed: _ParsedBatchInput,
) -> None:
    """Normalize an intra-league merge, reverse-merge, or duplicate dismissal row."""
    if action in ("intra_merge", "intra_merge_reverse"):
        eff_src_id = tgt_pid if action == "intra_merge_reverse" else src_id
        eff_tgt_id = src_id if action == "intra_merge_reverse" else tgt_pid
        eff_src_name = tgt_name if action == "intra_merge_reverse" else src_name
        eff_tgt_name = src_name if action == "intra_merge_reverse" else tgt_name
        eff_label = eff_src_name or f"{src_sys}:{eff_src_id}"
        try:
            pair_key = format_duplicate_pair_key(eff_src_id, eff_tgt_id)
        except ValueError as exc:
            parsed.failed_indices.append(idx)
            parsed.errors.append(f"{eff_label}: {exc}")
            return
        parsed.intra_pair_rows.setdefault((src_sys, pair_key), []).append(
            (idx, eff_label)
        )
        effective_note = note or _default_ui_note(
            action_type="intra_merge",
            source_system=src_sys,
            source_player_id=eff_src_id,
            source_name=eff_src_name,
            target_ittf_id="",
            target_source_system=src_sys,
            target_source_player_id=eff_tgt_id,
            target_name=eff_tgt_name,
            suggested_action="",
        )
        parsed.queued_identity.append(
            (
                idx,
                eff_label,
                "intra_merge",
                {
                    "source_system": src_sys,
                    "source_player_id": eff_src_id,
                    "target_ittf_id": None,
                    "target_source_system": src_sys,
                    "target_source_player_id": eff_tgt_id,
                    "note": effective_note,
                },
            )
        )
        return

    # action == "intra_dismiss"
    if (
        not src_sys
        or not _SAFE_IDENT_RE.match(src_sys)
        or src_sys in _DISALLOWED_SOURCE_SYSTEMS
    ):
        parsed.failed_indices.append(idx)
        parsed.errors.append(
            f"{label}: invalid league source_system {src_sys!r} for dismissal."
        )
        return
    try:
        item_key = format_duplicate_pair_key(src_id, tgt_pid)
    except ValueError as exc:
        parsed.failed_indices.append(idx)
        parsed.errors.append(f"{label}: {exc}")
        return
    parsed.intra_pair_rows.setdefault((src_sys, item_key), []).append((idx, label))
    effective_note = note or _default_ui_note(
        action_type="intra_dismiss",
        source_system=src_sys,
        source_player_id=src_id,
        source_name=src_name,
        target_ittf_id="",
        target_source_system=src_sys,
        target_source_player_id=tgt_pid,
        target_name=tgt_name,
        suggested_action="",
    )
    parsed.queued_dismissals.append(
        (
            idx,
            label,
            src_sys,
            src_id,
            tgt_pid,
            {
                "check_name": IDENTITY_DISMISSAL_CHECK,
                "source_system": src_sys,
                "item_key": item_key,
                "note": effective_note,
            },
        )
    )


def _parse_one_batch_row(
    idx: int,
    row: IdentityBatchRow,
    parsed: _ParsedBatchInput,
) -> None:
    """Clean one form row and append it to ``parsed`` queues or errors."""
    action = _clean_text(row.action_type).lower()
    src_sys = _clean_text(row.source_system).lower()
    src_id = _clean_text(row.source_player_id)
    tgt_ittf = _clean_text(row.target_ittf_id)
    tgt_sys = _clean_text(row.target_source_system).lower()
    tgt_pid = _clean_text(row.target_source_player_id)
    src_name = _clean_text(row.source_name)
    tgt_name = _clean_text(row.target_name)
    sugg = _clean_text(row.suggested_action)
    note = _clean_text(row.note)
    key_label = f"{src_sys}:{src_id}" if (src_sys or src_id) else f"Row {idx + 1}"
    label = src_name or key_label

    if not action:
        if note:
            parsed.changed.append(idx)
            parsed.failed_indices.append(idx)
            if src_sys and src_id:
                parsed.pre_error_players.add((src_sys, src_id))
            if src_sys and tgt_sys == src_sys and src_id and tgt_pid:
                parsed.pre_error_players.add((src_sys, tgt_pid))
                with contextlib.suppress(ValueError):
                    parsed.pre_error_pairs.add(
                        (src_sys, format_duplicate_pair_key(src_id, tgt_pid))
                    )
            parsed.errors.append(f"{label}: choose a decision (or clear the note).")
        return

    parsed.changed.append(idx)
    if action not in _SUPPORTED_BATCH_ACTIONS:
        parsed.failed_indices.append(idx)
        if src_sys and src_id:
            parsed.pre_error_players.add((src_sys, src_id))
        parsed.errors.append(f"{label}: unsupported batch action {action!r}.")
        return

    if action in ("wtt_approve", "wtt_block"):
        if action == "wtt_approve" and (not tgt_ittf or tgt_ittf.upper() == "NONE"):
            parsed.failed_indices.append(idx)
            if src_sys and src_id:
                parsed.pre_error_players.add((src_sys, src_id))
            parsed.errors.append(f"{label}: missing target ITTF ID.")
            return
        effective_note = note or _default_ui_note(
            action_type=action,
            source_system=src_sys,
            source_player_id=src_id,
            source_name=src_name,
            target_ittf_id=tgt_ittf,
            target_source_system="",
            target_source_player_id="",
            target_name=tgt_name,
            suggested_action=sugg,
        )
        parsed.queued_identity.append(
            (
                idx,
                label,
                action,
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": "NONE" if action == "wtt_block" else tgt_ittf,
                    "target_source_system": None,
                    "target_source_player_id": None,
                    "note": effective_note,
                },
            )
        )
        return

    if action in ("cross_link", "cross_block"):
        if action == "cross_link" and sugg == "repoint_lower_cluster_members_to_higher":
            parsed.failed_indices.append(idx)
            if src_sys and src_id:
                parsed.pre_error_players.add((src_sys, src_id))
            parsed.errors.append(
                f"{label}: cannot auto-link a multi-member cluster row; "
                "update member rows individually on Saved fixes."
            )
            return
        if action == "cross_block" and sugg in (
            "set_target_ittf_id_on_lower",
            "set_target_ittf_id_on_higher",
        ):
            parsed.failed_indices.append(idx)
            if src_sys and src_id:
                parsed.pre_error_players.add((src_sys, src_id))
            parsed.errors.append(
                f"{label}: cannot apply cross-league NONE/NONE block to {sugg}."
            )
            return
        effective_note = note or _default_ui_note(
            action_type=action,
            source_system=src_sys,
            source_player_id=src_id,
            source_name=src_name,
            target_ittf_id="",
            target_source_system=tgt_sys,
            target_source_player_id=tgt_pid,
            target_name=tgt_name,
            suggested_action=sugg,
        )
        parsed.queued_identity.append(
            (
                idx,
                label,
                action,
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": None,
                    "target_source_system": (
                        "NONE" if action == "cross_block" else tgt_sys
                    ),
                    "target_source_player_id": (
                        "NONE" if action == "cross_block" else tgt_pid
                    ),
                    "note": effective_note,
                },
            )
        )
        return

    _queue_intra_batch_row(
        idx=idx,
        action=action,
        src_sys=src_sys,
        src_id=src_id,
        tgt_pid=tgt_pid,
        src_name=src_name,
        tgt_name=tgt_name,
        note=note,
        label=label,
        parsed=parsed,
    )


def _parse_batch_rows(rows: Sequence[IdentityBatchRow]) -> _ParsedBatchInput:
    """Parse all submitted form rows into candidate identity and dismissal items."""
    parsed = _ParsedBatchInput()
    for idx, row in enumerate(rows):
        _parse_one_batch_row(idx, row, parsed)
    return parsed


def _coalesce_same_player_decisions(
    parsed: _ParsedBatchInput,
) -> tuple[list[_MergedIdentityItem], set[int]]:
    """Coalesce compatible same-player pairs and reject duplicate-pair conflicts."""
    conflicting_pair_indices: set[int] = set()
    for (pair_sys, pair_key), entries in parsed.intra_pair_rows.items():
        if len(entries) > 1 or (pair_sys, pair_key) in parsed.pre_error_pairs:
            for entry_idx, _entry_label in entries:
                conflicting_pair_indices.add(entry_idx)
            if len(entries) > 1:
                who = ", ".join(dict.fromkeys(el for _, el in entries))
                parsed.errors.append(
                    f"{who}: picked conflicting actions for the same duplicate "
                    "pair in this batch."
                )

    by_player_key: dict[OverrideKey, list[_QueuedIdentityItem]] = {}
    for item in parsed.queued_identity:
        idx, _label, _act, cand = item
        if idx in conflicting_pair_indices:
            parsed.failed_indices.append(idx)
            continue
        pkey: OverrideKey = (
            str(cand["source_system"]),
            str(cand["source_player_id"]),
        )
        by_player_key.setdefault(pkey, []).append(item)

    merged_identity: list[_MergedIdentityItem] = []
    for pkey, group in by_player_key.items():
        if pkey in parsed.pre_error_players:
            parsed.failed_indices.extend(g[0] for g in group)
            continue
        if len(group) == 1:
            g_idx, g_label, g_act, g_cand = group[0]
            merged_identity.append(((g_idx,), g_label, g_act, g_cand))
            continue

        actions_set = {g[2] for g in group}
        if actions_set <= {"wtt_block", "cross_block"}:
            combined_note = ""
            for _g_idx, _g_label, _g_act, g_cand in group:
                combined_note = _merge_notes(
                    combined_note, str(g_cand.get("note") or "")
                )
            indices = tuple(g[0] for g in group)
            if actions_set == {"wtt_block", "cross_block"}:
                merged_cand: dict[str, Any] = {
                    "source_system": pkey[0],
                    "source_player_id": pkey[1],
                    "target_ittf_id": "NONE",
                    "target_source_system": "NONE",
                    "target_source_player_id": "NONE",
                    "note": combined_note,
                }
                merged_identity.append(
                    (indices, group[0][1], "dual_block", merged_cand)
                )
            else:
                sole_act = group[0][2]
                merged_cand = dict(group[0][3])
                merged_cand["note"] = combined_note
                merged_identity.append((indices, group[0][1], sole_act, merged_cand))
            continue

        if (
            actions_set == {"wtt_approve"}
            and len({str(g[3].get("target_ittf_id") or "") for g in group}) == 1
        ):
            combined_note = ""
            for _g_idx, _g_label, _g_act, g_cand in group:
                combined_note = _merge_notes(
                    combined_note, str(g_cand.get("note") or "")
                )
            merged_cand = dict(group[0][3])
            merged_cand["note"] = combined_note
            merged_identity.append(
                (tuple(g[0] for g in group), group[0][1], "wtt_approve", merged_cand)
            )
            continue

        parsed.failed_indices.extend(g[0] for g in group)
        parsed.errors.append(
            f"{group[0][1]}: picked more than one decision for the same player."
        )

    return merged_identity, conflicting_pair_indices


def _find_batch_graph_conflicts(
    merged_identity: Sequence[_MergedIdentityItem],
    *,
    pre_cluster: _ResolvedClusterState,
    errors: list[str],
) -> tuple[set[int], dict[OverrideKey, tuple[tuple[int, ...], str, str]]]:
    """Flag intra-batch merge chains, cross-link chains, and WTT-block conflicts."""
    batch_wtt_by_key: dict[OverrideKey, tuple[tuple[int, ...], str, str]] = {}
    batch_wtt_blocked: set[OverrideKey] = set()
    intra_sources: dict[OverrideKey, list[tuple[tuple[int, ...], str]]] = {}
    intra_targets: dict[OverrideKey, list[tuple[tuple[int, ...], str]]] = {}
    cross_sources: dict[OverrideKey, list[tuple[tuple[int, ...], str]]] = {}
    cross_targets: dict[OverrideKey, list[tuple[tuple[int, ...], str]]] = {}

    for indices, label, act, cand in merged_identity:
        pkey = (str(cand["source_system"]), str(cand["source_player_id"]))
        tgt_i = str(cand["target_ittf_id"] or "")
        tgt_s = str(cand["target_source_system"] or "")
        tgt_p = str(cand["target_source_player_id"] or "")
        if act == "wtt_approve" and tgt_i and tgt_i != "NONE":
            batch_wtt_by_key[pkey] = (indices, label, tgt_i)
        elif act in ("wtt_block", "dual_block"):
            batch_wtt_blocked.add(pkey)
        elif act == "intra_merge" and tgt_s == pkey[0] and tgt_p:
            intra_sources.setdefault(pkey, []).append((indices, label))
            intra_targets.setdefault((tgt_s, tgt_p), []).append((indices, label))
        elif act == "cross_link" and tgt_s and tgt_p and tgt_s != "NONE":
            cross_sources.setdefault(pkey, []).append((indices, label))
            cross_targets.setdefault((tgt_s, tgt_p), []).append((indices, label))

    conflicting_entry_indices: set[int] = set()
    for chain_key in sorted(set(intra_sources) & set(intra_targets)):
        chain_entries = intra_sources[chain_key] + intra_targets[chain_key]
        for entry_idxs, _el in chain_entries:
            conflicting_entry_indices.update(entry_idxs)
        who = ", ".join(dict.fromkeys(el for _, el in chain_entries))
        errors.append(
            f"{who}: chained intra-league merge involving "
            f"{chain_key[0]}:{chain_key[1]} in this batch."
        )

    for x_key in sorted(set(intra_sources) & set(cross_targets)):
        x_entries = intra_sources[x_key] + cross_targets[x_key]
        for entry_idxs, _el in x_entries:
            conflicting_entry_indices.update(entry_idxs)
        who = ", ".join(dict.fromkeys(el for _, el in x_entries))
        errors.append(
            f"{who}: cannot cross-link to {x_key[0]}:{x_key[1]} while also "
            "merging it away in this batch."
        )

    for c_key in sorted(set(cross_sources) & set(cross_targets)):
        c_entries = cross_sources[c_key] + cross_targets[c_key]
        for entry_idxs, _el in c_entries:
            conflicting_entry_indices.update(entry_idxs)
        who = ", ".join(dict.fromkeys(el for _, el in c_entries))
        errors.append(
            f"{who}: chained cross-league redirect involving "
            f"{c_key[0]}:{c_key[1]} in this batch."
        )

    for indices, label, act, cand in merged_identity:
        if act != "cross_link":
            continue
        pkey = (str(cand["source_system"]), str(cand["source_player_id"]))
        tgt_s = str(cand["target_source_system"] or "")
        tgt_p = str(cand["target_source_player_id"] or "")
        if not tgt_s or not tgt_p or tgt_s == "NONE":
            continue
        root_tgt = pre_cluster.root_anchor.get((tgt_s, tgt_p), (tgt_s, tgt_p))
        if (
            pkey in pre_cluster.effective_wtt_blocked or pkey in batch_wtt_blocked
        ) and root_tgt in batch_wtt_by_key:
            anc_idxs, anc_label, anc_ittf = batch_wtt_by_key[root_tgt]
            conflicting_entry_indices.update(indices)
            conflicting_entry_indices.update(anc_idxs)
            errors.append(
                f"{label}, {anc_label}: cannot link WTT-blocked "
                f"{pkey[0]}:{pkey[1]} to {root_tgt[0]}:{root_tgt[1]} while "
                f"setting ITTF ID {anc_ittf} in this batch."
            )

    return conflicting_entry_indices, batch_wtt_by_key


def _filter_batch_claim_collisions(
    merged_identity: Sequence[_MergedIdentityItem],
    *,
    conflicting_entry_indices: set[int],
    batch_wtt_by_key: Mapping[OverrideKey, tuple[tuple[int, ...], str, str]],
    pre_cluster: _ResolvedClusterState,
    ctx: LiveIdentityContext,
    sup: _LiveSupplementalState,
    failed_indices: list[int],
    errors: list[str],
) -> list[_MergedIdentityItem]:
    """Reject cross-gender WTT claims and same-league ITTF or anchor collisions."""
    ittf_claimants: dict[tuple[str, str], list[str]] = {}
    ittf_genders: dict[str, set[str]] = {}
    ittf_gender_names: dict[str, list[str]] = {}
    anchor_claimants: dict[tuple[str, str, str], list[str]] = {}
    entry_leagues: dict[tuple[int, ...], set[str]] = {}
    entry_eff_ittf: dict[tuple[int, ...], str] = {}
    entry_root_tgt: dict[tuple[int, ...], OverrideKey] = {}
    genders_map = ctx.known_gender_by_key or {}

    for indices, label, act, cand in merged_identity:
        if any(i in conflicting_entry_indices for i in indices):
            continue
        pkey = (str(cand["source_system"]), str(cand["source_player_id"]))
        root_k = pre_cluster.root_anchor.get(pkey, pkey)
        leagues = {m[0] for m in pre_cluster.cluster_members.get(root_k, {pkey})} | {
            pkey[0]
        }
        entry_leagues[indices] = leagues
        tgt_i = str(cand["target_ittf_id"] or "")
        tgt_s = str(cand["target_source_system"] or "")
        tgt_p = str(cand["target_source_player_id"] or "")
        eff_ittf = tgt_i if (tgt_i and tgt_i != "NONE") else ""
        if act == "cross_link" and tgt_s and tgt_p and tgt_s != "NONE":
            root_tgt = pre_cluster.root_anchor.get((tgt_s, tgt_p), (tgt_s, tgt_p))
            entry_root_tgt[indices] = root_tgt
            for lg in leagues:
                anchor_claimants.setdefault((lg, root_tgt[0], root_tgt[1]), []).append(
                    label
                )
            if not eff_ittf:
                eff_ittf = pre_cluster.effective_ittf_by_key.get(root_tgt, "")
                if not eff_ittf and root_tgt in batch_wtt_by_key:
                    eff_ittf = batch_wtt_by_key[root_tgt][2]
        entry_eff_ittf[indices] = eff_ittf
        if eff_ittf:
            for lg in leagues:
                ittf_claimants.setdefault((lg, eff_ittf), []).append(label)
            gender_val = genders_map.get(pkey) or sup.known_raw_genders.get(pkey, "")
            if gender_val:
                ittf_genders.setdefault(eff_ittf, set()).add(gender_val)
                ittf_gender_names.setdefault(eff_ittf, []).append(label)

    non_conflicting: list[_MergedIdentityItem] = []
    reported_conflict_keys: set[tuple[str, ...]] = set()
    for indices, label, act, cand in merged_identity:
        if any(i in conflicting_entry_indices for i in indices):
            failed_indices.extend(indices)
            continue
        eff_ittf = entry_eff_ittf.get(indices, "")
        if eff_ittf and len(ittf_genders.get(eff_ittf, ())) > 1:
            failed_indices.extend(indices)
            ckey: tuple[str, ...] = ("ittf_gender", eff_ittf)
            if ckey not in reported_conflict_keys:
                reported_conflict_keys.add(ckey)
                who = ", ".join(dict.fromkeys(ittf_gender_names.get(eff_ittf, ())))
                errors.append(
                    f"{who}: opposite-gender players claim the same ITTF ID "
                    f"{eff_ittf} in this batch."
                )
            continue
        colliding_ittf = [
            (lg, ittf_claimants[(lg, eff_ittf)])
            for lg in sorted(entry_leagues[indices])
            if eff_ittf and len(ittf_claimants.get((lg, eff_ittf), [])) > 1
        ]
        if colliding_ittf:
            failed_indices.extend(indices)
            for lg, names in colliding_ittf:
                ckey = ("ittf", lg, eff_ittf)
                if ckey not in reported_conflict_keys:
                    reported_conflict_keys.add(ckey)
                    who = ", ".join(dict.fromkeys(names))
                    errors.append(
                        f"{who}: multiple players in {lg} claim the same "
                        f"ITTF ID {eff_ittf} in this batch."
                    )
            continue
        root_tgt_opt = entry_root_tgt.get(indices)
        colliding_anchor = (
            [
                (lg, anchor_claimants[(lg, root_tgt_opt[0], root_tgt_opt[1])])
                for lg in sorted(entry_leagues[indices])
                if len(anchor_claimants.get((lg, root_tgt_opt[0], root_tgt_opt[1]), []))
                > 1
            ]
            if root_tgt_opt is not None
            else []
        )
        if colliding_anchor and root_tgt_opt is not None:
            failed_indices.extend(indices)
            for lg, names in colliding_anchor:
                ckey = ("anchor", lg, root_tgt_opt[0], root_tgt_opt[1])
                if ckey not in reported_conflict_keys:
                    reported_conflict_keys.add(ckey)
                    who = ", ".join(dict.fromkeys(names))
                    errors.append(
                        f"{who}: multiple players in {lg} link to the same "
                        f"anchor {root_tgt_opt[0]}:{root_tgt_opt[1]} in this batch."
                    )
            continue
        non_conflicting.append((indices, label, act, cand))

    # Validate WTT links/blocks before cross-links so anchor ITTF updates are
    # visible to child cross-links deterministically regardless of form order.
    non_conflicting.sort(
        key=lambda item: (_BATCH_PHASE_ORDER.get(item[2], 9), item[0][0])
    )
    return non_conflicting
