"""Multi-league transitive cluster resolution for ADR 0019 identity validation.

Domestic league players can link upward in priority order across 2, 3, or N
leagues (for example ``ettu -> tleague -> ttbl``). Every cluster has one highest
priority root anchor:
- Any WTT block (``target_ittf_id = 'NONE'``) on a member silences WTT matching
  across the entire cluster.
- An unblocked root anchor's ITTF ID propagates down to every linked child in
  the cluster.
- A linked child with its own automatic ITTF ID must agree with an unblocked
  root anchor's ITTF ID (mirroring dbt's ``secondary_wtt_conflict_with_anchor``
  rule in ``assert_int_player_identity_conflicts``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping

from tt_stats.players.identity_review import (
    LiveIdentityContext,
    OverrideKey,
    _classify_override_row,
)
from tt_stats.review_ui.identity_ops.common import _ResolvedClusterState


def _build_effective_cross_links(
    final_state: Mapping[OverrideKey, Mapping[str, str]],
    *,
    context: LiveIdentityContext,
    methods: Mapping[OverrideKey, str],
) -> dict[OverrideKey, OverrideKey]:
    """Combine non-superseded automatic cross-league links with active overrides."""
    effective_cross_links: dict[OverrideKey, OverrideKey] = {}
    for src_k, anc_k in (context.known_linked_anchor_by_key or {}).items():
        if methods.get(src_k) == "manual_cross_league":
            # Active manual cross_link rows are re-added from final_state below;
            # reverted or edited-away manual links must not stay stale.
            continue
        override_row = final_state.get(src_k)
        if override_row is not None and _classify_override_row(override_row) in (
            "cross_block",
            "dual_block",
            "wtt_link",
            "cross_link",
            "intra_merge",
        ):
            continue
        effective_cross_links[src_k] = anc_k

    for src_k, row in final_state.items():
        if _classify_override_row(row) == "cross_link":
            effective_cross_links[src_k] = (
                row["target_source_system"].lower(),
                row["target_source_player_id"],
            )
    return effective_cross_links


def _resolve_root_anchors(
    effective_cross_links: Mapping[OverrideKey, OverrideKey],
) -> tuple[
    dict[OverrideKey, OverrideKey],
    dict[OverrideKey, set[OverrideKey]],
    dict[OverrideKey, set[OverrideKey]],
    dict[tuple[str, str, str], set[str]],
]:
    """Walk cross-league edges to find each node's transitive root anchor."""
    all_linked_nodes = set(effective_cross_links) | set(effective_cross_links.values())
    root_anchor: dict[OverrideKey, OverrideKey] = {}
    for node in all_linked_nodes:
        cur = node
        visited: set[OverrideKey] = {cur}
        while cur in effective_cross_links:
            nxt = effective_cross_links[cur]
            if nxt in visited:
                break
            visited.add(nxt)
            cur = nxt
        root_anchor[node] = cur

    cluster_members: dict[OverrideKey, set[OverrideKey]] = defaultdict(set)
    children_by_root: dict[OverrideKey, set[OverrideKey]] = defaultdict(set)
    anchor_claims: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for node, root in root_anchor.items():
        cluster_members[root].add(node)
        if node != root:
            children_by_root[root].add(node)
            anchor_claims[(node[0], root[0], root[1])].add(node[1])

    return (
        root_anchor,
        dict(cluster_members),
        dict(children_by_root),
        dict(anchor_claims),
    )


def _resolve_cluster_state(
    final_state: Mapping[OverrideKey, Mapping[str, str]],
    *,
    context: LiveIdentityContext,
    manual_match_methods: Mapping[OverrideKey, str] | None = None,
    own_ittf_by_key: Mapping[OverrideKey, str] | None = None,
    has_live_db_state: bool = False,
) -> _ResolvedClusterState:
    """Compute transitive root anchors, ITTF inheritance, and WTT blocks."""
    methods = manual_match_methods or {}

    # 1. Effective direct cross-league links (live non-manual + active overrides).
    effective_cross_links = _build_effective_cross_links(
        final_state,
        context=context,
        methods=methods,
    )

    # 2. Resolve transitive root anchors across 2, 3, or N leagues.
    (
        root_anchor,
        cluster_members,
        children_by_root,
        anchor_claims,
    ) = _resolve_root_anchors(effective_cross_links)

    # 3. Effective WTT blocks (active overrides + synthetic fallback when live DB
    #    state is absent), propagated across entire transitive clusters.
    own_wtt_blocked: set[OverrideKey] = {
        k
        for k, r in final_state.items()
        if _classify_override_row(r) in ("wtt_block", "dual_block")
    }
    if not has_live_db_state and own_ittf_by_key is None:
        own_wtt_blocked.update(context.known_wtt_blocked_keys)

    effective_wtt_blocked: set[OverrideKey] = set(own_wtt_blocked)
    for members in cluster_members.values():
        if any(m in own_wtt_blocked for m in members):
            effective_wtt_blocked.update(members)

    # 4. Own (non-inherited) effective ITTF IDs, then transitive cluster inheritance.
    base_ittf = (
        own_ittf_by_key if own_ittf_by_key is not None else context.known_ittf_by_key
    )
    own_effective_ittf: dict[OverrideKey, str] = {}
    for src_k, ittf_id in base_ittf.items():
        if methods.get(src_k) == "manual_override":
            continue
        override_row = final_state.get(src_k)
        if override_row is not None and _classify_override_row(override_row) in (
            "wtt_link",
            "wtt_block",
            "dual_block",
            "intra_merge",
        ):
            continue
        own_effective_ittf[src_k] = ittf_id

    for src_k, row in final_state.items():
        if _classify_override_row(row) == "wtt_link":
            own_effective_ittf[src_k] = row["target_ittf_id"]

    effective_ittf_by_key: dict[OverrideKey, str] = {}
    for src_k, ittf_id in own_effective_ittf.items():
        if src_k in effective_wtt_blocked or src_k in effective_cross_links:
            continue
        effective_ittf_by_key[src_k] = ittf_id

    for node, root in root_anchor.items():
        if node == root or root in effective_wtt_blocked:
            continue
        inherited = effective_ittf_by_key.get(root, "")
        if inherited:
            effective_ittf_by_key[node] = inherited

    ittf_claims: dict[tuple[str, str], set[str]] = defaultdict(set)
    ittf_claimants_all: dict[str, set[OverrideKey]] = defaultdict(set)
    for (s_sys, s_id), ittf_id in effective_ittf_by_key.items():
        ittf_claims[(s_sys, ittf_id)].add(s_id)
        ittf_claimants_all[ittf_id].add((s_sys, s_id))

    return _ResolvedClusterState(
        effective_cross_links=effective_cross_links,
        root_anchor=root_anchor,
        cluster_members=cluster_members,
        children_by_root=children_by_root,
        anchor_claims=anchor_claims,
        own_effective_ittf=own_effective_ittf,
        effective_ittf_by_key=effective_ittf_by_key,
        ittf_claims=dict(ittf_claims),
        ittf_claimants_all=dict(ittf_claimants_all),
        effective_wtt_blocked=effective_wtt_blocked,
    )


def _check_anchor_secondary_wtt_conflicts(
    anchor_key: OverrideKey,
    cluster: _ResolvedClusterState,
    *,
    errors: list[str],
) -> None:
    """Enforce ``assert_int_player_identity_conflicts`` secondary WTT agreement."""
    root = cluster.root_anchor.get(anchor_key, anchor_key)
    if root in cluster.effective_wtt_blocked:
        return
    root_ittf = cluster.effective_ittf_by_key.get(root, "")
    for child_k in sorted(cluster.children_by_root.get(root, ())):
        child_own = cluster.own_effective_ittf.get(child_k, "")
        if not child_own:
            continue
        if not root_ittf:
            errors.append(
                f"Cannot leave anchor {root[0]}:{root[1]} without an ITTF ID "
                f"while linked player {child_k[0]}:{child_k[1]} has own "
                f"ittf={child_own} (would fail secondary_wtt_conflict_with_anchor)."
            )
        elif child_own != root_ittf:
            errors.append(
                f"Cannot set ittf={root_ittf} on {root[0]}:{root[1]}: "
                f"linked player {child_k[0]}:{child_k[1]} already has "
                f"ittf={child_own}."
            )
