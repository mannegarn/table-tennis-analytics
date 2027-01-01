"""Cluster-graph construction and warehouse invariant checks for identity plans.

Once per-player decisions from a review CSV have been collapsed and reconciled
against existing overrides, this module builds the effective cross-league
cluster graph (:func:`_build_cluster_graph`) and checks global invariants
(:func:`_validate_batch_invariants`) so that applying the batch cannot break
dbt's ``assert_int_player_overrides_valid`` or
``assert_int_player_identity_conflicts`` assertions:

- Every source and target canonical player ID must exist in
  ``intermediate.int_player_identity``.
- ``wtt_link``: rejects WTT-blocked clusters, gender mismatches against WTT
  marts/catalog/raw profiles, same-league ITTF collisions, and conflicting ITTF
  IDs on cross-league children anchored to this player.
- ``intra_merge``: rejects self-loops, 2-hop merge chains (``A -> B -> C``), and
  merging away an ID that another override already targets.
- ``cross_link``: enforces strict source-priority anchor direction (lower
  priority -> higher priority, i.e. smaller ``source_priority`` integer),
  single-hop anchors (no chained redirects), same-league anchor uniqueness,
  ITTF ID agreement across the merged cluster, and WTT-block compatibility.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from tt_stats.players.identity_planning.models import (
    LiveIdentityContext,
    OverrideKey,
    _classify_override_row,
)


@dataclass(frozen=True)
class _ClusterGraph:
    """Effective post-batch cross-league links, anchor children, and ITTF claims."""

    all_override_sources: set[OverrideKey]
    all_override_targets: set[OverrideKey]
    effective_cross_links: dict[OverrideKey, OverrideKey]
    children_by_anchor: dict[OverrideKey, set[OverrideKey]]
    anchor_claims: dict[tuple[str, str, str], set[str]]
    effective_ittf_by_key: dict[OverrideKey, str]
    ittf_claims: dict[tuple[str, str], set[str]]


def _build_cluster_graph(
    existing_by_key: Mapping[OverrideKey, dict[str, str]],
    final_state: Mapping[OverrideKey, dict[str, str]],
    ctx: LiveIdentityContext,
) -> _ClusterGraph:
    """Compute effective cross-league clusters and ITTF ID claims after overrides."""
    all_override_sources = set(existing_by_key)
    all_override_targets: set[OverrideKey] = set()
    for r in existing_by_key.values():
        ts = r["target_source_system"].lower()
        ti = r["target_source_player_id"]
        if ts and ti and ts != "none" and ti.lower() != "none":
            all_override_targets.add((ts, ti))

    # Start from live cross-league links in int_player_identity, then overlay
    # any final override row that replaces or blocks the cross-league anchor.
    effective_cross_links: dict[OverrideKey, OverrideKey] = {}
    for src_key, anc_key in (ctx.known_linked_anchor_by_key or {}).items():
        override_row = final_state.get(src_key)
        if override_row is not None and _classify_override_row(override_row) in (
            "cross_block",
            "dual_block",
            "wtt_link",
            "cross_link",
        ):
            continue
        effective_cross_links[src_key] = anc_key
    for src_key, r in final_state.items():
        if _classify_override_row(r) == "cross_link":
            effective_cross_links[src_key] = (
                r["target_source_system"].lower(),
                r["target_source_player_id"],
            )

    children_by_anchor: dict[OverrideKey, set[OverrideKey]] = defaultdict(set)
    anchor_claims: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for (src_sys, src_id), (anc_sys, anc_id) in effective_cross_links.items():
        children_by_anchor[(anc_sys, anc_id)].add((src_sys, src_id))
        anchor_claims[(src_sys, anc_sys, anc_id)].add(src_id)

    # Propagate effective ITTF IDs from direct links and cross-league anchors so
    # transitive same-league collisions are caught before writing overrides.
    effective_ittf_by_key: dict[OverrideKey, str] = {}
    for src_key, ittf_id in ctx.known_ittf_by_key.items():
        override_row = final_state.get(src_key)
        if override_row is not None and _classify_override_row(override_row) in (
            "wtt_link",
            "wtt_block",
            "dual_block",
        ):
            continue
        effective_ittf_by_key[src_key] = ittf_id
    for src_key, r in final_state.items():
        if _classify_override_row(r) == "wtt_link":
            effective_ittf_by_key[src_key] = r["target_ittf_id"]

    ittf_claims: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (src_sys, src_id), ittf_id in effective_ittf_by_key.items():
        ittf_claims[(src_sys, ittf_id)].add(src_id)
    for (src_sys, src_id), (anc_sys, anc_id) in effective_cross_links.items():
        inherited_ittf = effective_ittf_by_key.get((anc_sys, anc_id), "")
        if inherited_ittf:
            ittf_claims[(src_sys, inherited_ittf)].add(src_id)

    return _ClusterGraph(
        all_override_sources=all_override_sources,
        all_override_targets=all_override_targets,
        effective_cross_links=effective_cross_links,
        children_by_anchor=children_by_anchor,
        anchor_claims=anchor_claims,
        effective_ittf_by_key=effective_ittf_by_key,
        ittf_claims=ittf_claims,
    )


def _validate_canonical_ids_exist(
    *,
    kind: str,
    src_sys: str,
    src_id: str,
    tgt_sys: str,
    tgt_id: str,
    ctx: LiveIdentityContext,
    errors: list[str],
) -> None:
    """Verify source and target canonical IDs exist in ``int_player_identity``."""
    known_src_ids = ctx.existing_canonical_ids.get(src_sys)
    if known_src_ids and src_id not in known_src_ids:
        errors.append(
            f"Unknown canonical player ID {src_sys}:{src_id} "
            "(not found in intermediate.int_player_identity)."
        )
    if kind == "cross_link":
        known_tgt_ids = ctx.existing_canonical_ids.get(tgt_sys)
        if known_tgt_ids and tgt_id not in known_tgt_ids:
            errors.append(
                f"Unknown target canonical player ID {tgt_sys}:{tgt_id} "
                "(not found in intermediate.int_player_identity)."
            )
    elif kind == "intra_merge":
        known_tgt_ids = ctx.existing_canonical_ids.get(src_sys)
        if known_tgt_ids and tgt_id not in known_tgt_ids:
            errors.append(
                f"Unknown target canonical player ID {src_sys}:{tgt_id} "
                "(not found in intermediate.int_player_identity)."
            )


def _validate_wtt_link_invariants(
    *,
    key: OverrideKey,
    target_ittf: str,
    graph: _ClusterGraph,
    ctx: LiveIdentityContext,
    errors: list[str],
) -> None:
    """Check WTT blocks, gender match, and direct/transitive ITTF collisions."""
    src_sys, src_id = key
    if key in ctx.known_wtt_blocked_keys:
        errors.append(
            f"Cannot link WTT-blocked {src_sys}:{src_id} (or its cluster) "
            f"to WTT {target_ittf}."
        )
    wtt_genders = ctx.known_wtt_genders or {}
    raw_genders = ctx.known_raw_wtt_genders or {}
    wtt_gender = wtt_genders.get(target_ittf) or raw_genders.get(target_ittf)
    src_gender = (ctx.known_gender_by_key or {}).get(key, "")
    if wtt_gender and src_gender and wtt_gender != src_gender:
        errors.append(
            f"Gender mismatch for {src_sys}:{src_id} ({src_gender}) -> "
            f"WTT {target_ittf} ({wtt_gender})."
        )
    claimants = graph.ittf_claims[(src_sys, target_ittf)]
    if len(claimants) > 1:
        errors.append(
            f"Same-league ITTF collision for {src_sys} -> ittf "
            f"{target_ittf}: claimed by {sorted(claimants)}."
        )
    for child_sys, child_id in sorted(graph.children_by_anchor.get(key, ())):
        child_ittf = ctx.known_ittf_by_key.get((child_sys, child_id), "")
        if child_ittf and child_ittf != target_ittf:
            errors.append(
                f"Cannot set ittf={target_ittf} on {src_sys}:{src_id}: "
                f"linked player {child_sys}:{child_id} already has "
                f"ittf={child_ittf}."
            )
        child_claimants = graph.ittf_claims[(child_sys, target_ittf)]
        if len(child_claimants) > 1:
            errors.append(
                f"Transitive same-league ITTF collision for {child_sys} -> "
                f"ittf {target_ittf}: claimed by "
                f"{sorted(child_claimants)}."
            )


def _validate_intra_merge_invariants(
    *,
    key: OverrideKey,
    tgt_id: str,
    final_state: Mapping[OverrideKey, dict[str, str]],
    graph: _ClusterGraph,
    errors: list[str],
) -> None:
    """Reject self-loops, multi-hop intra-league chains, and targeted merge-aways."""
    src_sys, src_id = key
    if src_id == tgt_id:
        errors.append(f"Self-loop rejected for {src_sys}:{src_id}.")
    if key in graph.all_override_targets:
        errors.append(
            f"Cannot merge away {src_sys}:{src_id}: it is already a target "
            "of an existing override."
        )
    for other_key, other_r in final_state.items():
        if other_key == key:
            continue
        other_kind = _classify_override_row(other_r)
        if other_kind == "intra_merge" and other_key == (src_sys, tgt_id):
            errors.append(
                f"Intra-league chain rejected: {src_sys}:{src_id} -> "
                f"{tgt_id} -> {other_r['target_source_player_id']}."
            )
        if (
            other_kind == "intra_merge"
            and other_key[0] == src_sys
            and other_r["target_source_player_id"] == src_id
            and other_key not in graph.all_override_sources
        ):
            errors.append(
                f"Intra-league chain rejected in batch: {other_key[1]} -> "
                f"{src_id} -> {tgt_id}."
            )
        if (
            other_kind == "cross_link"
            and (
                other_r["target_source_system"].lower(),
                other_r["target_source_player_id"],
            )
            == key
        ):
            errors.append(
                f"Cannot merge away {src_sys}:{src_id}: targeted by "
                f"cross-league link from {other_key[0]}:{other_key[1]}."
            )


def _validate_cross_link_invariants(
    *,
    key: OverrideKey,
    tgt_key: OverrideKey,
    final_state: Mapping[OverrideKey, dict[str, str]],
    graph: _ClusterGraph,
    ctx: LiveIdentityContext,
    warnings: list[str],
    errors: list[str],
) -> None:
    """Enforce priority ordering, single-hop anchors, and ITTF/block consistency."""
    src_sys, src_id = key
    tgt_sys, tgt_id = tgt_key
    if (
        src_sys in ctx.source_priorities
        and tgt_sys in ctx.source_priorities
        and ctx.source_priorities[tgt_sys] >= ctx.source_priorities[src_sys]
    ):
        errors.append(
            f"Invalid anchor direction for {src_sys}:{src_id} -> "
            f"{tgt_sys}:{tgt_id} (target must be higher priority)."
        )
    claimants = graph.anchor_claims[(src_sys, tgt_sys, tgt_id)]
    if len(claimants) > 1:
        errors.append(
            f"Same-league anchor collision for {src_sys} -> "
            f"{tgt_sys}:{tgt_id}: claimed by {sorted(claimants)}."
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
    for other_key, other_r in final_state.items():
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
                f"{other_key[0]}:{other_key[1]} -> {src_sys}:{src_id} -> "
                f"{tgt_sys}:{tgt_id}."
            )

    src_blocked = key in ctx.known_wtt_blocked_keys
    tgt_kind = _classify_override_row(tgt_row) if tgt_row is not None else ""
    tgt_blocked = tgt_key in ctx.known_wtt_blocked_keys or tgt_kind in (
        "wtt_block",
        "dual_block",
    )
    tgt_ittf = graph.effective_ittf_by_key.get(tgt_key, "")
    own_src_ittf = ctx.known_ittf_by_key.get(key, "")
    if tgt_ittf and own_src_ittf and own_src_ittf != tgt_ittf:
        errors.append(
            f"Cannot link {src_sys}:{src_id} (ittf={own_src_ittf}) to "
            f"{tgt_sys}:{tgt_id} (ittf={tgt_ittf}): conflicting ITTF IDs."
        )
    if tgt_ittf:
        ittf_claimants = graph.ittf_claims[(src_sys, tgt_ittf)]
        if len(ittf_claimants) > 1:
            errors.append(
                f"Transitive same-league ITTF collision for {src_sys} -> "
                f"ittf {tgt_ittf}: claimed by {sorted(ittf_claimants)}."
            )
    if src_blocked and tgt_ittf:
        errors.append(
            f"Cannot link WTT-blocked {src_sys}:{src_id} to WTT-matched "
            f"{tgt_sys}:{tgt_id} (ittf={tgt_ittf})."
        )
    elif src_blocked:
        warnings.append(
            f"WTT block on {src_sys}:{src_id} will also block "
            f"{tgt_sys}:{tgt_id}'s cluster from WTT suggestions."
        )
    elif tgt_blocked:
        warnings.append(
            f"WTT block on {tgt_sys}:{tgt_id} will also block "
            f"{src_sys}:{src_id}'s cluster from WTT suggestions."
        )


def _validate_batch_invariants(
    batch_keys: set[OverrideKey],
    *,
    final_state: Mapping[OverrideKey, dict[str, str]],
    graph: _ClusterGraph,
    ctx: LiveIdentityContext,
    warnings: list[str],
    errors: list[str],
) -> None:
    """Validate warehouse and cluster invariants for every added or upgraded key."""
    for key in sorted(batch_keys):
        r = final_state[key]
        kind = _classify_override_row(r)
        src_sys, src_id = key
        tgt_sys = r["target_source_system"].lower()
        tgt_id = r["target_source_player_id"]

        _validate_canonical_ids_exist(
            kind=kind,
            src_sys=src_sys,
            src_id=src_id,
            tgt_sys=tgt_sys,
            tgt_id=tgt_id,
            ctx=ctx,
            errors=errors,
        )
        if kind == "wtt_link":
            _validate_wtt_link_invariants(
                key=key,
                target_ittf=r["target_ittf_id"],
                graph=graph,
                ctx=ctx,
                errors=errors,
            )
        elif kind == "intra_merge":
            _validate_intra_merge_invariants(
                key=key,
                tgt_id=tgt_id,
                final_state=final_state,
                graph=graph,
                errors=errors,
            )
        elif kind == "cross_link":
            _validate_cross_link_invariants(
                key=key,
                tgt_key=(tgt_sys, tgt_id),
                final_state=final_state,
                graph=graph,
                ctx=ctx,
                warnings=warnings,
                errors=errors,
            )


def _classify_manual_ittf_ids(
    manual_ittf_ids_requested: set[str],
    ctx: LiveIdentityContext,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return ``(missing_ittf_ids, raw_only_ittf_ids)`` for manual ITTF lookups."""
    if not manual_ittf_ids_requested or (
        ctx.known_wtt_genders is None and ctx.known_raw_wtt_genders is None
    ):
        return (), ()
    known_marts = ctx.known_wtt_genders or {}
    known_raw = ctx.known_raw_wtt_genders or {}
    missing: list[str] = []
    raw_only: list[str] = []
    for mid in sorted(manual_ittf_ids_requested):
        if mid in known_marts:
            continue
        if mid in known_raw:
            raw_only.append(mid)
        else:
            missing.append(mid)
    return tuple(missing), tuple(raw_only)
