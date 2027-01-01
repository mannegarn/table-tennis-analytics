"""Pre-save and pre-undo validation for ``corrections.player_identity`` rows.

Mirrors ``plan_identity_override_updates`` and dbt's two hard assertions
(``assert_int_player_overrides_valid`` and ``assert_int_player_identity_conflicts``)
so invalid edits fail immediately in the Review UI instead of breaking the next
dbt build.

Validation runs in five short steps:
1. Syntax and target shape (5-6 digit ITTF IDs, valid source identifiers,
   allowed ``wtt_link`` / ``wtt_block`` / ``cross_link`` / ``cross_block`` /
   ``dual_block`` / ``intra_merge`` combinations).
2. Existing-row reconciliation (no-op detection, automatic upgrade from
   ``wtt_block + cross_block`` to ``dual_block``, or duplicate-key conflict).
3. Transitive N-league cluster graph resolution via ``_resolve_cluster_state``.
4. Canonical and raw player-ID existence checks against warehouse tables.
5. Kind-specific invariants (gender matching across WTT and cross-league links,
   same-league ITTF and root-anchor collision checks, empty WTT profile guard,
   active duplicate-dismissal guard, and anchor-to-secondary WTT agreement).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tt_stats.players.identity_review import (
    LiveIdentityContext,
    OverrideKey,
    _classify_override_row,
    _clean_text,
    _merge_notes,
    _same_override_effect,
)
from tt_stats.review_ui.identity_ops.cluster import (
    _check_anchor_secondary_wtt_conflicts,
    _resolve_cluster_state,
)
from tt_stats.review_ui.identity_ops.common import (
    _DISALLOWED_SOURCE_SYSTEMS,
    _SAFE_IDENT_RE,
    ITTF_ID_RE,
    ITTF_ID_RULE,
    IdentityValidationOutcome,
    _clean_player_id,
    _facade_attr,
    _ResolvedClusterState,
    _to_db_payload,
    _to_override_shape,
    format_duplicate_pair_key,
)


def _parse_and_check_candidate_shape(
    candidate: Mapping[str, Any],
    *,
    context: LiveIdentityContext,
) -> tuple[dict[str, str], str, list[str]]:
    """Normalize raw candidate fields and verify target shape and identifier rules."""
    errors: list[str] = []

    src_sys = _clean_text(candidate.get("source_system")).lower()
    src_id, src_id_err = _clean_player_id(
        candidate.get("source_player_id"), "source_player_id"
    )
    if src_id_err:
        errors.append(src_id_err)

    raw_ittf = _clean_text(candidate.get("target_ittf_id"))
    if raw_ittf.upper() == "NONE":
        tgt_ittf = "NONE"
    else:
        tgt_ittf, ittf_err = _clean_player_id(raw_ittf, "target_ittf_id")
        if ittf_err:
            errors.append(ittf_err)

    raw_tgt_sys = _clean_text(candidate.get("target_source_system"))
    tgt_sys = "NONE" if raw_tgt_sys.upper() == "NONE" else raw_tgt_sys.lower()

    raw_tgt_id = _clean_text(candidate.get("target_source_player_id"))
    if raw_tgt_id.upper() == "NONE":
        tgt_id = "NONE"
    else:
        tgt_id, tgt_id_err = _clean_player_id(raw_tgt_id, "target_source_player_id")
        if tgt_id_err:
            errors.append(tgt_id_err)

    raw_note = candidate.get("note") if "note" in candidate else candidate.get("notes")
    note = _clean_text(raw_note)

    if not src_sys or not _SAFE_IDENT_RE.match(src_sys):
        errors.append(f"Invalid source_system {src_sys!r}.")
    elif src_sys in _DISALLOWED_SOURCE_SYSTEMS:
        errors.append(
            f"source_system {src_sys!r} cannot be overridden in player_identity."
        )
    elif context.source_priorities and src_sys not in context.source_priorities:
        errors.append(
            f"Unknown source_system {src_sys!r} (not present in "
            "intermediate.int_player_identity)."
        )

    if not src_id:
        errors.append("source_player_id is required.")

    cand_row: dict[str, str] = {
        "source_system": src_sys,
        "source_player_id": src_id,
        "target_ittf_id": tgt_ittf,
        "target_source_system": tgt_sys,
        "target_source_player_id": tgt_id,
        "notes": note,
    }
    kind = _classify_override_row(cand_row)
    if kind == "invalid":
        errors.append(
            "Invalid target shape: set either target_ittf_id (numeric or NONE), "
            "or target_source_system + target_source_player_id (league ID or "
            "NONE/NONE), or dual block NONE/NONE/NONE."
        )

    if kind == "wtt_link" and not ITTF_ID_RE.fullmatch(tgt_ittf):
        errors.append(f"ITTF ID {tgt_ittf} is not valid. {ITTF_ID_RULE}.")

    if kind in ("cross_link", "intra_merge"):
        if tgt_sys in _DISALLOWED_SOURCE_SYSTEMS or not _SAFE_IDENT_RE.match(tgt_sys):
            errors.append(f"Invalid target_source_system {tgt_sys!r}.")
        elif context.source_priorities and tgt_sys not in context.source_priorities:
            errors.append(
                f"Unknown target_source_system {tgt_sys!r} "
                "(not present in intermediate.int_player_identity)."
            )
        if tgt_id.upper() == "NONE":
            errors.append(
                "target_source_player_id cannot be 'NONE' unless "
                "target_source_system is also 'NONE'."
            )

    return cand_row, kind, errors


def _reconcile_existing_override(
    key: OverrideKey,
    cand_row: dict[str, str],
    kind: str,
    existing: dict[str, str] | None,
    *,
    allow_replace_key: bool,
) -> tuple[dict[str, str], str, bool, IdentityValidationOutcome | None]:
    """Handle duplicate-key collisions, idempotent no-ops, and dual-block upgrades."""
    if allow_replace_key or existing is None:
        return cand_row, kind, False, None

    if _same_override_effect(existing, cand_row):
        return (
            cand_row,
            kind,
            False,
            IdentityValidationOutcome(
                ok=True,
                normalized_row=_to_db_payload(existing),
                kind=_classify_override_row(existing),
                noop=True,
            ),
        )

    ex_kind = _classify_override_row(existing)
    if ex_kind == "dual_block" and kind in ("wtt_block", "cross_block"):
        return (
            cand_row,
            kind,
            False,
            IdentityValidationOutcome(
                ok=True,
                normalized_row=_to_db_payload(existing),
                kind="dual_block",
                noop=True,
            ),
        )

    if {ex_kind, kind} in (
        {"wtt_block", "cross_block"},
        {"wtt_block", "dual_block"},
        {"cross_block", "dual_block"},
    ):
        upgraded_row = {
            "source_system": key[0],
            "source_player_id": key[1],
            "target_ittf_id": "NONE",
            "target_source_system": "NONE",
            "target_source_player_id": "NONE",
            "notes": _merge_notes(existing["notes"], cand_row["notes"]),
        }
        return upgraded_row, "dual_block", True, None

    return (
        cand_row,
        kind,
        False,
        IdentityValidationOutcome(
            ok=False,
            kind=kind,
            errors=(
                f"Conflict for {key[0]}:{key[1]}: already overridden as "
                f"{ex_kind} (target_ittf_id={existing['target_ittf_id']!r}, "
                f"target_source={existing['target_source_system']}:"
                f"{existing['target_source_player_id']}). Edit or undo the "
                "existing correction on Saved fixes first.",
            ),
        ),
    )


def _check_player_ids_exist(
    *,
    kind: str,
    src_sys: str,
    src_id: str,
    tgt_sys: str,
    tgt_id: str,
    context: LiveIdentityContext,
    known_raw_ids: Mapping[str, set[str]] | None,
    errors: list[str],
) -> None:
    """Verify source and target player IDs exist in canonical or raw ID tables."""
    known_canon_src = context.existing_canonical_ids.get(src_sys)
    if kind != "intra_merge":
        if known_canon_src is not None and src_id not in known_canon_src:
            errors.append(
                f"Unknown canonical player ID {src_sys}:{src_id} "
                "(not found in intermediate.int_player_identity)."
            )
    else:
        raw_src_set = (known_raw_ids or {}).get(src_sys) or set()
        valid_intra_ids = raw_src_set | (known_canon_src or set())
        if valid_intra_ids:
            if src_id not in valid_intra_ids:
                errors.append(
                    f"Unknown player ID {src_sys}:{src_id} for intra-league merge."
                )
            if tgt_id not in valid_intra_ids:
                errors.append(
                    f"Unknown target player ID {src_sys}:{tgt_id} "
                    "for intra-league merge."
                )

    if kind == "cross_link":
        known_canon_tgt = context.existing_canonical_ids.get(tgt_sys)
        if known_canon_tgt is not None and tgt_id not in known_canon_tgt:
            errors.append(
                f"Unknown target canonical player ID {tgt_sys}:{tgt_id} "
                "(not found in intermediate.int_player_identity)."
            )


def _check_wtt_link_rules(
    *,
    key: OverrideKey,
    tgt_ittf: str,
    src_gender: str,
    context: LiveIdentityContext,
    cluster: _ResolvedClusterState,
    empty_raw_wtt: set[str],
    allow_unfetched_wtt_id: bool,
    errors: list[str],
    warnings: list[str],
) -> str | None:
    """Check WTT blocks, WTT/shared gender, empty profiles, and ITTF collisions."""
    src_sys, src_id = key
    unfetched_wtt_id: str | None = None

    if key in cluster.effective_wtt_blocked:
        errors.append(
            f"Cannot link WTT-blocked {src_sys}:{src_id} (or its cluster) "
            f"to WTT {tgt_ittf}."
        )

    wtt_genders = context.known_wtt_genders or {}
    raw_wtt_genders = context.known_raw_wtt_genders or {}
    if tgt_ittf in wtt_genders or tgt_ittf in raw_wtt_genders:
        wtt_gender = wtt_genders.get(tgt_ittf) or raw_wtt_genders.get(tgt_ittf)
        if wtt_gender and (not src_gender or wtt_gender != src_gender):
            errors.append(
                f"Gender mismatch for {src_sys}:{src_id} "
                f"({src_gender or 'unknown'}) -> WTT {tgt_ittf} ({wtt_gender})."
            )
        if tgt_ittf not in wtt_genders:
            warnings.append(
                f"WTT ID {tgt_ittf} is already in raw data; "
                "run `make rebuild-all` to apply."
            )
    elif tgt_ittf in empty_raw_wtt:
        errors.append(
            f"WTT ID {tgt_ittf} was previously fetched from WTT with an empty "
            "profile (not a valid WTT player ID; dbt would reject it)."
        )
    elif (
        context.known_wtt_genders is not None
        or context.known_raw_wtt_genders is not None
    ):
        if allow_unfetched_wtt_id:
            unfetched_wtt_id = tgt_ittf
            warnings.append(
                f"WTT ID {tgt_ittf} is not fetched yet. The player stays "
                "unlinked until your next `make refresh-all` fetches it."
            )
        else:
            errors.append(
                f"WTT ID {tgt_ittf} is not present in marts_wtt.dim_players "
                "or ingest_wtt.player_details_raw."
            )

    # Cross-league shared_player_sk gender check (catches unfetched IDs and
    # NULL-gender WTT stubs shared across M/F leagues).
    genders = context.known_gender_by_key or {}
    if src_gender:
        for other_k in sorted(cluster.ittf_claimants_all.get(tgt_ittf, ())):
            if other_k == key:
                continue
            other_gender = genders.get(other_k, "")
            if other_gender and other_gender != src_gender:
                errors.append(
                    f"Cross-league gender mismatch on shared WTT {tgt_ittf}: "
                    f"{src_sys}:{src_id} ({src_gender}) conflicts with "
                    f"{other_k[0]}:{other_k[1]} ({other_gender})."
                )

    claimants = cluster.ittf_claims.get((src_sys, tgt_ittf), set())
    if len(claimants) > 1:
        errors.append(
            f"Same-league ITTF collision for {src_sys} -> ittf {tgt_ittf}: "
            f"claimed by {sorted(claimants)}."
        )

    _check_anchor_secondary_wtt_conflicts(key, cluster, errors=errors)
    root_k = cluster.root_anchor.get(key, key)
    for child_sys, _child_id in sorted(cluster.children_by_root.get(root_k, ())):
        child_claimants = cluster.ittf_claims.get((child_sys, tgt_ittf), set())
        if len(child_claimants) > 1:
            errors.append(
                f"Transitive same-league ITTF collision for {child_sys} -> "
                f"ittf {tgt_ittf}: claimed by {sorted(child_claimants)}."
            )

    return unfetched_wtt_id


def _check_intra_merge_rules(
    *,
    key: OverrideKey,
    tgt_key: OverrideKey,
    src_gender: str,
    final_state: Mapping[OverrideKey, Mapping[str, str]],
    context: LiveIdentityContext,
    known_raw_genders: Mapping[OverrideKey, str] | None,
    cluster: _ResolvedClusterState,
    dismissed_dups: set[tuple[str, str]],
    errors: list[str],
) -> None:
    """Check intra-league self-loops, dismissals, chains, gender, and ITTF IDs."""
    src_sys, src_id = key
    tgt_id = tgt_key[1]

    if src_id == tgt_id:
        errors.append(f"Self-loop rejected for {src_sys}:{src_id}.")
    else:
        try:
            pair_key = format_duplicate_pair_key(src_id, tgt_id)
        except ValueError as exc:
            errors.append(str(exc))
        else:
            if (src_sys, pair_key) in dismissed_dups:
                errors.append(
                    f"Cannot merge {src_sys}:{src_id} -> {tgt_id}: an active "
                    "dismissal marks this pair as distinct players. Undo the "
                    "dismissal on Saved fixes first."
                )

    for other_k, other_r in final_state.items():
        if other_k == key:
            continue
        other_kind = _classify_override_row(other_r)
        other_tgt = (
            other_r["target_source_system"].lower(),
            other_r["target_source_player_id"],
        )
        if other_kind in ("intra_merge", "cross_link") and other_tgt == key:
            errors.append(
                f"Cannot merge away {src_sys}:{src_id}: it is already a target "
                f"of {other_kind} from {other_k[0]}:{other_k[1]}."
            )
        if other_kind == "intra_merge" and other_k == tgt_key:
            errors.append(
                f"Intra-league chain rejected: {src_sys}:{src_id} -> "
                f"{tgt_id} -> {other_r['target_source_player_id']}."
            )

    genders = context.known_gender_by_key or {}
    raw_genders_map = known_raw_genders or {}
    tgt_gender = genders.get(tgt_key) or raw_genders_map.get(tgt_key, "")
    if src_gender and tgt_gender and src_gender != tgt_gender:
        errors.append(
            f"Gender mismatch for intra-league merge {src_sys}:{src_id} "
            f"({src_gender}) -> {tgt_id} ({tgt_gender})."
        )

    src_ittf = cluster.own_effective_ittf.get(key, "")
    tgt_ittf_eff = cluster.effective_ittf_by_key.get(tgt_key, "")
    if src_ittf and tgt_ittf_eff and src_ittf != tgt_ittf_eff:
        errors.append(
            f"Cannot merge {src_sys}:{src_id} (ittf={src_ittf}) into "
            f"{tgt_id} (ittf={tgt_ittf_eff}): conflicting ITTF IDs."
        )


def _check_cross_link_rules(
    *,
    key: OverrideKey,
    tgt_key: OverrideKey,
    src_gender: str,
    existing_by_key: Mapping[OverrideKey, dict[str, str]],
    final_state: Mapping[OverrideKey, dict[str, str]],
    effective_ctx: LiveIdentityContext,
    cluster: _ResolvedClusterState,
    manual_match_methods: Mapping[OverrideKey, str] | None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None,
    has_live_db_state: bool,
    errors: list[str],
    warnings: list[str],
) -> None:
    """Check priority order, gender, anchor collisions, chains, and WTT blocks."""
    src_sys, src_id = key
    tgt_sys, tgt_id = tgt_key

    if (
        src_sys in effective_ctx.source_priorities
        and tgt_sys in effective_ctx.source_priorities
        and effective_ctx.source_priorities[tgt_sys]
        >= effective_ctx.source_priorities[src_sys]
    ):
        errors.append(
            f"Invalid anchor direction for {src_sys}:{src_id} -> "
            f"{tgt_sys}:{tgt_id} (target must be higher priority)."
        )

    genders = effective_ctx.known_gender_by_key or {}
    if genders:
        tgt_gender = genders.get(tgt_key, "")
        if not src_gender or not tgt_gender or src_gender != tgt_gender:
            errors.append(
                f"Gender mismatch for cross-league link {src_sys}:{src_id} "
                f"({src_gender or 'unknown'}) -> {tgt_sys}:{tgt_id} "
                f"({tgt_gender or 'unknown'})."
            )

    root_tgt = cluster.root_anchor.get(tgt_key, tgt_key)
    claimants = cluster.anchor_claims.get((src_sys, root_tgt[0], root_tgt[1]), set())
    if len(claimants) > 1:
        errors.append(
            f"Same-league anchor collision for {src_sys} -> "
            f"{root_tgt[0]}:{root_tgt[1]}: claimed by {sorted(claimants)}."
        )

    tgt_row = final_state.get(tgt_key)
    if tgt_row is not None and _classify_override_row(tgt_row) in (
        "cross_link",
        "intra_merge",
    ):
        errors.append(
            f"Chained cross-league redirect rejected: {src_sys}:{src_id} -> "
            f"{tgt_sys}:{tgt_id} (target already redirects)."
        )
    for other_k, other_r in final_state.items():
        if other_k == key:
            continue
        if (
            _classify_override_row(other_r) == "cross_link"
            and (
                other_r["target_source_system"].lower(),
                other_r["target_source_player_id"],
            )
            == key
        ):
            errors.append(
                f"Chained cross-league redirect rejected: "
                f"{other_k[0]}:{other_k[1]} -> {src_sys}:{src_id} -> "
                f"{tgt_sys}:{tgt_id}."
            )

    # Compare against pre-change cluster state for WTT-block and ITTF checks.
    resolve_fn = _facade_attr("_resolve_cluster_state", _resolve_cluster_state)
    pre_state = dict(existing_by_key)
    pre_state.pop(key, None)
    pre_cluster = resolve_fn(
        pre_state,
        context=effective_ctx,
        manual_match_methods=manual_match_methods,
        own_ittf_by_key=own_ittf_by_key,
        has_live_db_state=has_live_db_state,
    )
    src_blocked = key in pre_cluster.effective_wtt_blocked
    tgt_blocked = root_tgt in pre_cluster.effective_wtt_blocked
    tgt_ittf_eff = pre_cluster.effective_ittf_by_key.get(root_tgt, "")
    own_src_ittf = cluster.own_effective_ittf.get(key, "")

    if tgt_ittf_eff and own_src_ittf and own_src_ittf != tgt_ittf_eff:
        errors.append(
            f"Cannot link {src_sys}:{src_id} (ittf={own_src_ittf}) to "
            f"{root_tgt[0]}:{root_tgt[1]} (ittf={tgt_ittf_eff}): "
            "conflicting ITTF IDs."
        )
    if own_src_ittf and not tgt_ittf_eff and not tgt_blocked:
        errors.append(
            f"Cannot cross-link {src_sys}:{src_id} (already has own "
            f"ittf={own_src_ittf}) to unmatched anchor "
            f"{root_tgt[0]}:{root_tgt[1]}: set target_ittf_id={own_src_ittf} "
            f"on {root_tgt[0]}:{root_tgt[1]} instead."
        )
    if tgt_ittf_eff:
        ittf_claimants = cluster.ittf_claims.get((src_sys, tgt_ittf_eff), set())
        if len(ittf_claimants) > 1:
            errors.append(
                f"Transitive same-league ITTF collision for {src_sys} -> "
                f"ittf {tgt_ittf_eff}: claimed by {sorted(ittf_claimants)}."
            )
    if src_blocked and tgt_ittf_eff:
        errors.append(
            f"Cannot link WTT-blocked {src_sys}:{src_id} to WTT-matched "
            f"{root_tgt[0]}:{root_tgt[1]} (ittf={tgt_ittf_eff})."
        )
    elif src_blocked:
        warnings.append(
            f"WTT block on {src_sys}:{src_id} will also block "
            f"{root_tgt[0]}:{root_tgt[1]}'s cluster from WTT suggestions."
        )
    elif tgt_blocked:
        warnings.append(
            f"WTT block on {root_tgt[0]}:{root_tgt[1]} will also block "
            f"{src_sys}:{src_id}'s cluster from WTT suggestions."
        )


def _check_block_rules(
    *,
    key: OverrideKey,
    kind: str,
    cluster: _ResolvedClusterState,
    errors: list[str],
    warnings: list[str],
) -> None:
    """Check secondary WTT conflicts and cluster-wide warning notes on blocks."""
    src_sys, src_id = key
    if kind == "cross_block":
        # Removing/replacing a WTT link or WTT block on an anchor with a
        # cross_block must not orphan a linked child's own_ittf_id.
        _check_anchor_secondary_wtt_conflicts(key, cluster, errors=errors)
    if kind in ("cross_block", "dual_block"):
        warnings.append(
            f"Cross-league NONE/NONE block on {src_sys}:{src_id} silences "
            "cross-league suggestions for this player's cluster."
        )
    root_k = cluster.root_anchor.get(key, key)
    if kind in ("wtt_block", "dual_block") and cluster.children_by_root.get(root_k):
        warnings.append(
            f"WTT block on {src_sys}:{src_id} also blocks its linked "
            "cluster member(s) from WTT suggestions."
        )


def validate_identity_candidate(
    candidate: Mapping[str, Any],
    existing_active_rows: Sequence[Mapping[str, Any]],
    *,
    context: LiveIdentityContext,
    known_raw_ids: Mapping[str, set[str]] | None = None,
    known_raw_genders: Mapping[OverrideKey, str] | None = None,
    manual_match_methods: Mapping[OverrideKey, str] | None = None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None = None,
    empty_raw_wtt_ids: set[str] | None = None,
    active_dup_dismissal_pairs: set[tuple[str, str]] | None = None,
    has_live_db_state: bool = False,
    allow_replace_key: bool = False,
    allow_unfetched_wtt_id: bool = True,
) -> IdentityValidationOutcome:
    """Validate one proposed ``player_identity`` row against ADR 0019 invariants.

    Matches ``plan_identity_override_updates`` and dbt's
    ``assert_int_player_overrides_valid`` / ``assert_int_player_identity_conflicts``
    across any number of leagues, while allowing unfetched numeric WTT IDs to be
    queued for ``make refresh-all``.
    """
    if not context.identity_table_exists:
        return IdentityValidationOutcome(
            ok=False,
            errors=(
                "intermediate.int_player_identity is not built yet; "
                "run `make rebuild-all` before saving identity corrections.",
            ),
        )

    cand_row, kind, errors = _parse_and_check_candidate_shape(
        candidate, context=context
    )
    if errors:
        return IdentityValidationOutcome(ok=False, kind=kind, errors=tuple(errors))

    existing_by_key: dict[OverrideKey, dict[str, str]] = {}
    for raw in existing_active_rows:
        shaped = _to_override_shape(raw)
        ek = (shaped["source_system"], shaped["source_player_id"])
        if ek[0] and ek[1]:
            existing_by_key[ek] = shaped

    src_sys = cand_row["source_system"]
    src_id = cand_row["source_player_id"]
    key: OverrideKey = (src_sys, src_id)
    existing = existing_by_key.get(key)

    cand_row, kind, upgraded_dual, early_outcome = _reconcile_existing_override(
        key,
        cand_row,
        kind,
        existing,
        allow_replace_key=allow_replace_key,
    )
    if early_outcome is not None:
        return early_outcome

    final_state: dict[OverrideKey, dict[str, str]] = dict(existing_by_key)
    final_state[key] = cand_row

    # For synthetic parity tests where allow_replace_key=True replaces a live
    # WTT block without full DB state, drop the replaced key from synthetic blocks.
    effective_ctx = context
    if (
        allow_replace_key
        and not has_live_db_state
        and own_ittf_by_key is None
        and existing is not None
        and _classify_override_row(existing) in ("wtt_block", "dual_block")
        and kind not in ("wtt_block", "dual_block")
        and key in context.known_wtt_blocked_keys
    ):
        effective_ctx = LiveIdentityContext(
            source_priorities=context.source_priorities,
            known_ittf_by_key=context.known_ittf_by_key,
            known_wtt_blocked_keys=context.known_wtt_blocked_keys - {key},
            existing_canonical_ids=context.existing_canonical_ids,
            known_linked_anchor_by_key=context.known_linked_anchor_by_key,
            known_gender_by_key=context.known_gender_by_key,
            known_wtt_genders=context.known_wtt_genders,
            known_raw_wtt_genders=context.known_raw_wtt_genders,
            identity_table_exists=context.identity_table_exists,
        )

    resolve_fn = _facade_attr("_resolve_cluster_state", _resolve_cluster_state)
    cluster = resolve_fn(
        final_state,
        context=effective_ctx,
        manual_match_methods=manual_match_methods,
        own_ittf_by_key=own_ittf_by_key,
        has_live_db_state=has_live_db_state,
    )

    tgt_ittf = cand_row["target_ittf_id"]
    tgt_sys = cand_row["target_source_system"]
    tgt_id = cand_row["target_source_player_id"]
    _check_player_ids_exist(
        kind=kind,
        src_sys=src_sys,
        src_id=src_id,
        tgt_sys=tgt_sys,
        tgt_id=tgt_id,
        context=context,
        known_raw_ids=known_raw_ids,
        errors=errors,
    )

    warnings: list[str] = []
    unfetched_wtt_id: str | None = None
    genders = context.known_gender_by_key or {}
    src_gender = genders.get(key) or (known_raw_genders or {}).get(key, "")
    tgt_key: OverrideKey = (tgt_sys, tgt_id)

    if kind == "wtt_link":
        unfetched_wtt_id = _check_wtt_link_rules(
            key=key,
            tgt_ittf=tgt_ittf,
            src_gender=src_gender,
            context=context,
            cluster=cluster,
            empty_raw_wtt=empty_raw_wtt_ids or set(),
            allow_unfetched_wtt_id=allow_unfetched_wtt_id,
            errors=errors,
            warnings=warnings,
        )
    elif kind == "intra_merge":
        _check_intra_merge_rules(
            key=key,
            tgt_key=tgt_key,
            src_gender=src_gender,
            final_state=final_state,
            context=context,
            known_raw_genders=known_raw_genders,
            cluster=cluster,
            dismissed_dups=active_dup_dismissal_pairs or set(),
            errors=errors,
        )
    elif kind == "cross_link":
        _check_cross_link_rules(
            key=key,
            tgt_key=tgt_key,
            src_gender=src_gender,
            existing_by_key=existing_by_key,
            final_state=final_state,
            effective_ctx=effective_ctx,
            cluster=cluster,
            manual_match_methods=manual_match_methods,
            own_ittf_by_key=own_ittf_by_key,
            has_live_db_state=has_live_db_state,
            errors=errors,
            warnings=warnings,
        )
    elif kind in ("wtt_block", "cross_block", "dual_block"):
        _check_block_rules(
            key=key,
            kind=kind,
            cluster=cluster,
            errors=errors,
            warnings=warnings,
        )

    if errors:
        return IdentityValidationOutcome(
            ok=False,
            kind=kind,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

    return IdentityValidationOutcome(
        ok=True,
        normalized_row=_to_db_payload(cand_row),
        kind=kind,
        noop=False,
        upgraded_to_dual_block=upgraded_dual,
        unfetched_wtt_id=unfetched_wtt_id,
        warnings=tuple(warnings),
    )


def validate_identity_undo(
    row_to_revert: Mapping[str, Any],
    existing_active_rows: Sequence[Mapping[str, Any]],
    *,
    context: LiveIdentityContext,
    manual_match_methods: Mapping[OverrideKey, str] | None = None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None = None,
    has_live_db_state: bool = False,
) -> tuple[str, ...]:
    """Check whether reverting ``row_to_revert`` would break dbt identity invariants."""
    if not context.identity_table_exists:
        return ()

    shaped = _to_override_shape(row_to_revert)
    rev_key: OverrideKey = (shaped["source_system"], shaped["source_player_id"])
    rev_kind = _classify_override_row(shaped)
    if rev_kind not in ("wtt_link", "wtt_block", "dual_block"):
        return ()

    remaining: dict[OverrideKey, dict[str, str]] = {}
    for raw in existing_active_rows:
        s = _to_override_shape(raw)
        ek = (s["source_system"], s["source_player_id"])
        if ek != rev_key and ek[0] and ek[1]:
            remaining[ek] = s

    resolve_fn = _facade_attr("_resolve_cluster_state", _resolve_cluster_state)
    post_cluster = resolve_fn(
        remaining,
        context=context,
        manual_match_methods=manual_match_methods,
        own_ittf_by_key=own_ittf_by_key,
        has_live_db_state=has_live_db_state,
    )
    errors: list[str] = []
    _check_anchor_secondary_wtt_conflicts(rev_key, post_cluster, errors=errors)
    return tuple(errors)
