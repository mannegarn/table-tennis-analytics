"""Unit and ADR 0019 parity tests for Step 5 identity actions and redirects."""

from __future__ import annotations

import pytest
from starlette.datastructures import FormData

from tt_stats.players.identity_review import (
    LiveIdentityContext,
    plan_identity_override_updates,
)
from tt_stats.review_ui.app import (
    _build_templates,
    _parse_identity_batch,
    _safe_redirect_path,
)
from tt_stats.review_ui.identity_actions import (
    format_duplicate_pair_key,
    validate_identity_candidate,
    validate_identity_undo,
)


def _sample_context() -> LiveIdentityContext:
    return LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3},
        known_ittf_by_key={
            ("ttbl", "m_known"): "100001",
            ("ttbl_damen", "f_known"): "200001",
            ("tleague", "tl_known"): "100002",
        },
        known_wtt_blocked_keys={("ttbl", "m_blocked")},
        existing_canonical_ids={
            "ttbl": {"m_1", "m_2", "m_known", "m_blocked", "m_dup"},
            "ttbl_damen": {"f_1", "f_2", "f_known"},
            "tleague": {"tl_1", "tl_2", "tl_f1", "tl_f2", "tl_known"},
        },
        known_linked_anchor_by_key={
            ("tleague", "tl_1"): ("ttbl", "m_1"),
            ("tleague", "tl_f1"): ("ttbl_damen", "f_1"),
        },
        known_gender_by_key={
            ("ttbl", "m_1"): "M",
            ("ttbl", "m_2"): "M",
            ("ttbl", "m_known"): "M",
            ("ttbl", "m_blocked"): "M",
            ("ttbl", "m_dup"): "M",
            ("ttbl_damen", "f_1"): "F",
            ("ttbl_damen", "f_2"): "F",
            ("ttbl_damen", "f_known"): "F",
            ("tleague", "tl_1"): "M",
            ("tleague", "tl_2"): "M",
            ("tleague", "tl_f1"): "F",
            ("tleague", "tl_f2"): "F",
            ("tleague", "tl_known"): "M",
        },
        known_wtt_genders={
            "100001": "M",
            "100002": "M",
            "100003": "M",
            "200001": "F",
            "200002": "F",
        },
        known_raw_wtt_genders={
            "100001": "M",
            "100002": "M",
            "100003": "M",
            "200001": "F",
            "200002": "F",
            "300001": "M",  # raw-only (not yet in marts_wtt)
        },
        identity_table_exists=True,
    )


def _review_row(**overrides: str) -> dict[str, str]:
    base = {
        "review_type": "wtt_match",
        "decision": "yes",
        "manual_ittf_id": "",
        "source_system": "ttbl",
        "source_id": "m_2",
        "source_name": "Player Source",
        "source_country": "GER",
        "source_dob": "",
        "source_details": "",
        "target_system": "wtt",
        "target_id": "100003",
        "target_name": "Player Target",
        "target_country": "GER",
        "target_dob": "",
        "target_details": "",
        "gender": "M",
        "match_reason": "name_country",
        "suggested_action": "link_to_wtt",
        "same_country": "true",
        "override_preview": "",
        "notes": "parity test",
    }
    base.update(overrides)
    return base


def test_parity_with_plan_identity_override_updates_valid_and_invalid() -> None:
    """UI validator matches plan_identity_override_updates on core ADR 0019 cases."""
    ctx = _sample_context()

    # 1. Valid WTT link.
    plan_ok = plan_identity_override_updates([_review_row()], [], context=ctx)
    ui_ok = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_ittf_id": "100003",
            "note": "parity test",
        },
        [],
        context=ctx,
    )
    assert not plan_ok.errors
    assert ui_ok.ok
    assert ui_ok.kind == "wtt_link"

    # 2. Same-league ITTF collision rejected by both.
    plan_col = plan_identity_override_updates(
        [_review_row(target_id="100001")], [], context=ctx
    )
    ui_col = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_ittf_id": "100001",
        },
        [],
        context=ctx,
    )
    assert plan_col.errors
    assert not ui_col.ok
    assert any("Same-league ITTF collision" in e for e in ui_col.errors)

    # 3. Transitive same-league ITTF collision (ttbl:m_1 linked to tleague:tl_1;
    #    setting ittf=100002 collides with tleague:tl_known which already has 100002).
    plan_trans = plan_identity_override_updates(
        [_review_row(source_id="m_1", target_id="100002")], [], context=ctx
    )
    ui_trans = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_1",
            "target_ittf_id": "100002",
        },
        [],
        context=ctx,
    )
    assert plan_trans.errors
    assert not ui_trans.ok
    assert any("Transitive same-league ITTF collision" in e for e in ui_trans.errors)

    # 4. Gender mismatch on WTT link rejected by both.
    plan_gen = plan_identity_override_updates(
        [_review_row(source_id="m_2", target_id="200002")], [], context=ctx
    )
    ui_gen = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_ittf_id": "200002",
        },
        [],
        context=ctx,
    )
    assert plan_gen.errors
    assert not ui_gen.ok
    assert any("Gender mismatch" in e for e in ui_gen.errors)

    # 5. WTT-blocked player cannot receive WTT link in either.
    plan_blk = plan_identity_override_updates(
        [_review_row(source_id="m_blocked", target_id="100003")], [], context=ctx
    )
    ui_blk = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_blocked",
            "target_ittf_id": "100003",
        },
        [],
        context=ctx,
    )
    assert plan_blk.errors
    assert not ui_blk.ok
    assert any("WTT-blocked" in e for e in ui_blk.errors)

    # 6. Dual-block upgrade: existing wtt_block + new cross_block -> dual_block.
    existing_wtt_block = [
        {
            "source_system": "tleague",
            "source_player_id": "tl_2",
            "target_ittf_id": "NONE",
            "target_source_system": "",
            "target_source_player_id": "",
            "notes": "not in WTT",
        }
    ]
    plan_dual = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                decision="no",
                source_system="tleague",
                source_id="tl_2",
                target_system="ttbl",
                target_id="m_2",
                suggested_action="link_lower_to_higher",
                notes="not ttbl player",
            )
        ],
        existing_wtt_block,
        context=ctx,
    )
    ui_dual = validate_identity_candidate(
        {
            "source_system": "tleague",
            "source_player_id": "tl_2",
            "target_source_system": "NONE",
            "target_source_player_id": "NONE",
            "note": "not ttbl player",
        },
        existing_wtt_block,
        context=ctx,
    )
    assert not plan_dual.errors
    assert ("tleague", "tl_2") in plan_dual.upgrades
    assert ui_dual.ok
    assert ui_dual.upgraded_to_dual_block
    assert ui_dual.normalized_row is not None
    assert ui_dual.normalized_row["target_ittf_id"] == "NONE"
    assert ui_dual.normalized_row["target_source_system"] == "NONE"
    assert ui_dual.normalized_row["target_source_player_id"] == "NONE"
    assert ui_dual.normalized_row["note"] == "not in WTT; not ttbl player"

    # 7. Invalid cross-league anchor direction (higher -> lower) rejected by both.
    plan_dir = plan_identity_override_updates(
        [
            _review_row(
                review_type="cross_league_match",
                decision="yes",
                source_system="ttbl",
                source_id="m_2",
                target_system="tleague",
                target_id="tl_2",
                suggested_action="link_lower_to_higher",
            )
        ],
        [],
        context=ctx,
    )
    ui_dir = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_source_system": "tleague",
            "target_source_player_id": "tl_2",
        },
        [],
        context=ctx,
    )
    assert plan_dir.errors
    assert not ui_dir.ok
    assert any("higher priority" in e for e in ui_dir.errors)

    # 8. Cross-league chain rejected by both.
    existing_cross = [
        {
            "source_system": "ttbl_damen",
            "source_player_id": "f_2",
            "target_ittf_id": "",
            "target_source_system": "ttbl",
            "target_source_player_id": "m_2",
            "notes": "existing chain base",
        }
    ]
    ui_chain = validate_identity_candidate(
        {
            "source_system": "tleague",
            "source_player_id": "tl_f2",
            "target_source_system": "ttbl_damen",
            "target_source_player_id": "f_2",
        },
        existing_cross,
        context=ctx,
    )
    assert not ui_chain.ok
    assert any("Chained cross-league redirect" in e for e in ui_chain.errors)

    # 9. Intra-league merge self-loop & chain rejected.
    ui_self = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_source_system": "ttbl",
            "target_source_player_id": "m_2",
        },
        [],
        context=ctx,
    )
    assert not ui_self.ok
    assert any("Self-loop" in e for e in ui_self.errors)

    existing_intra = [
        {
            "source_system": "ttbl",
            "source_player_id": "m_dup",
            "target_ittf_id": "",
            "target_source_system": "ttbl",
            "target_source_player_id": "m_2",
            "notes": "merged dup",
        }
    ]
    ui_intra_chain = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_source_system": "ttbl",
            "target_source_player_id": "m_1",
        },
        existing_intra,
        context=ctx,
    )
    assert not ui_intra_chain.ok
    assert any("already a target" in e for e in ui_intra_chain.errors)


def test_cross_league_gender_and_unfetched_wtt_and_edit_before_rebuild() -> None:
    """Validate UI-specific checks: cross gender, unfetched WTT, edit before dbt."""
    ctx = _sample_context()

    # Cross-league gender mismatch rejected.
    bad_gender = validate_identity_candidate(
        {
            "source_system": "tleague",
            "source_player_id": "tl_2",  # M
            "target_source_system": "ttbl_damen",
            "target_source_player_id": "f_2",  # F
        },
        [],
        context=ctx,
    )
    assert not bad_gender.ok
    assert any("Gender mismatch" in e for e in bad_gender.errors)

    # Unfetched manual WTT ID is allowed and flagged for make refresh-all.
    unfetched = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_ittf_id": "999887",
        },
        [],
        context=ctx,
    )
    assert unfetched.ok
    assert unfetched.unfetched_wtt_id == "999887"
    assert any("make refresh-all" in w for w in unfetched.warnings)

    # Raw-only WTT ID is allowed with rebuild warning (and still checks gender!).
    raw_ok = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_ittf_id": "300001",
        },
        [],
        context=ctx,
    )
    assert raw_ok.ok
    assert raw_ok.unfetched_wtt_id is None
    assert any("raw data" in w for w in raw_ok.warnings)

    raw_bad_gender = validate_identity_candidate(
        {
            "source_system": "ttbl_damen",
            "source_player_id": "f_2",
            "target_ittf_id": "300001",  # M in raw
        },
        [],
        context=ctx,
    )
    assert not raw_bad_gender.ok
    assert any("Gender mismatch" in e for e in raw_bad_gender.errors)

    # Editing an active WTT block directly into a WTT link (before dbt rebuild).
    edit_unblock = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_blocked",
            "target_ittf_id": "100003",
        },
        [
            {
                "source_system": "ttbl",
                "source_player_id": "m_blocked",
                "target_ittf_id": "NONE",
                "target_source_system": "",
                "target_source_player_id": "",
                "notes": "was blocked",
            }
        ],
        context=ctx,
        allow_replace_key=True,
    )
    assert edit_unblock.ok

    # Editing an anchor's WTT link when linked child only inherited old ITTF ID.
    ctx_inherited = LiveIdentityContext(
        source_priorities=ctx.source_priorities,
        known_ittf_by_key={
            ("ttbl", "m_1"): "100001",
            ("tleague", "tl_1"): "100001",  # inherited from m_1
        },
        known_wtt_blocked_keys=set(),
        existing_canonical_ids=ctx.existing_canonical_ids,
        known_linked_anchor_by_key={("tleague", "tl_1"): ("ttbl", "m_1")},
        known_gender_by_key=ctx.known_gender_by_key,
        known_wtt_genders=ctx.known_wtt_genders,
        known_raw_wtt_genders=ctx.known_raw_wtt_genders,
        identity_table_exists=True,
    )
    edit_anchor = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_1",
            "target_ittf_id": "100003",
        },
        [
            {
                "source_system": "ttbl",
                "source_player_id": "m_1",
                "target_ittf_id": "100001",
                "target_source_system": "",
                "target_source_player_id": "",
                "notes": "old link",
            }
        ],
        context=ctx_inherited,
        own_ittf_by_key={("ttbl", "m_1"): "100001"},  # child has no own_ittf_id
        allow_replace_key=True,
    )
    assert edit_anchor.ok

    # Editing an already-merged intra-league row whose source is only in raw IDs.
    edit_intra_note = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "raw_merged_away",
            "target_source_system": "ttbl",
            "target_source_player_id": "m_2",
            "note": "updated note",
        },
        [
            {
                "source_system": "ttbl",
                "source_player_id": "raw_merged_away",
                "target_ittf_id": "",
                "target_source_system": "ttbl",
                "target_source_player_id": "m_2",
                "notes": "old note",
            }
        ],
        context=ctx,
        known_raw_ids={"ttbl": {"raw_merged_away", "m_2"}},
        allow_replace_key=True,
    )
    assert edit_intra_note.ok


def test_format_duplicate_pair_key_and_safe_redirect_path() -> None:
    """Pair keys sort in C order; unsafe redirects fall back cleanly."""
    assert format_duplicate_pair_key("p_20", "p_02") == "p_02|p_20"
    assert format_duplicate_pair_key("B", "a") == "B|a"  # ASCII/C order: 'B' < 'a'

    with pytest.raises(ValueError, match="identical"):
        format_duplicate_pair_key("p1", "p1")
    with pytest.raises(ValueError, match="Invalid player ID"):
        format_duplicate_pair_key("p1|bad", "p2")

    assert _safe_redirect_path("/?section=identity&f=old") == "/?section=identity"
    assert (
        _safe_redirect_path("/done?table=player_identity&status=all&f=abc")
        == "/done?table=player_identity&status=all"
    )
    assert _safe_redirect_path("https://evil.example/steal", "/done") == "/done"
    assert _safe_redirect_path("//evil.example/steal", "/done") == "/done"
    assert _safe_redirect_path("/\\evil.example", "/done") == "/done"
    assert _safe_redirect_path("javascript:alert(1)", "/") == "/"
    assert _safe_redirect_path("/done\r\nSet-Cookie: x=1", "/") == "/"
    assert _safe_redirect_path("/done\x00evil", "/") == "/"
    assert _safe_redirect_path("/static/style.css", "/") == "/"
    assert _safe_redirect_path("/actions/identity/save", "/done") == "/done"


def test_adr0019_blockers_secondary_wtt_shared_gender_raw_gender_and_3league() -> None:
    """Regression tests for Blockers 1-4 and Important 5-8 from blind review."""
    ctx = _sample_context()

    # Blocker 1a: cross-link from WTT-matched secondary to unmatched unblocked anchor.
    sec_wtt = validate_identity_candidate(
        {
            "source_system": "tleague",
            "source_player_id": "tl_known",  # has ittf=100002
            "target_source_system": "ttbl",
            "target_source_player_id": "m_2",  # unmatched, not blocked
        },
        [],
        context=ctx,
        own_ittf_by_key={("tleague", "tl_known"): "100002"},
        has_live_db_state=True,
    )
    assert not sec_wtt.ok
    assert any("set target_ittf_id=100002 on ttbl:m_2" in e for e in sec_wtt.errors)

    # Blocker 1b: undoing anchor's wtt_link while linked child has own_ittf_id.
    anchor_row = {
        "source_system": "ttbl",
        "source_player_id": "m_1",
        "target_ittf_id": "100001",
        "target_source_system": "",
        "target_source_player_id": "",
        "notes": "anchor link",
    }
    undo_errs = validate_identity_undo(
        anchor_row,
        [anchor_row],
        context=ctx,
        manual_match_methods={("ttbl", "m_1"): "manual_override"},
        own_ittf_by_key={
            ("ttbl", "m_1"): "100001",
            ("tleague", "tl_1"): "100001",
        },
        has_live_db_state=True,
    )
    assert undo_errs
    assert any("secondary_wtt_conflict_with_anchor" in e for e in undo_errs)

    # Blocker 1c: editing anchor wtt_link to cross_block while child has own_ittf_id.
    edit_orphan = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_1",
            "target_source_system": "NONE",
            "target_source_player_id": "NONE",
        },
        [anchor_row],
        context=ctx,
        manual_match_methods={("ttbl", "m_1"): "manual_override"},
        own_ittf_by_key={
            ("ttbl", "m_1"): "100001",
            ("tleague", "tl_1"): "100001",
        },
        has_live_db_state=True,
        allow_replace_key=True,
    )
    assert not edit_orphan.ok
    assert any("secondary_wtt_conflict_with_anchor" in e for e in edit_orphan.errors)

    # Blocker 2: shared unfetched or NULL-gender WTT ID across M and F leagues.
    shared_unfetched = validate_identity_candidate(
        {
            "source_system": "ttbl_damen",
            "source_player_id": "f_2",
            "target_ittf_id": "999111",
        },
        [
            {
                "source_system": "ttbl",
                "source_player_id": "m_2",
                "target_ittf_id": "999111",
                "target_source_system": "",
                "target_source_player_id": "",
                "notes": "male player",
            }
        ],
        context=ctx,
        own_ittf_by_key={},
        has_live_db_state=True,
    )
    assert not shared_unfetched.ok
    assert any("Cross-league gender mismatch" in e for e in shared_unfetched.errors)

    # Blocker 3: mixed-gender raw ID edit (already merged raw M -> canonical F).
    raw_gender_bad = validate_identity_candidate(
        {
            "source_system": "tleague",
            "source_player_id": "raw_male_merged",
            "target_source_system": "tleague",
            "target_source_player_id": "tl_f2",  # F
        },
        [],
        context=ctx,
        known_raw_ids={"tleague": {"raw_male_merged", "tl_2", "tl_f2"}},
        known_raw_genders={("tleague", "raw_male_merged"): "M"},
        allow_replace_key=True,
    )
    assert not raw_gender_bad.ok
    assert any("Gender mismatch" in e for e in raw_gender_bad.errors)

    # Blocker 4: 3-league transitive cluster (ettu -> tleague -> ttbl).
    ctx3 = LiveIdentityContext(
        source_priorities={"ttbl": 1, "ttbl_damen": 2, "tleague": 3, "ettu": 4},
        known_ittf_by_key={
            ("ttbl", "m_1"): "100001",
            ("tleague", "tl_1"): "100001",
            ("ettu", "e_other"): "100001",
        },
        known_wtt_blocked_keys=set(),
        existing_canonical_ids={
            "ttbl": {"m_1"},
            "tleague": {"tl_1"},
            "ettu": {"e_1", "e_2", "e_other"},
        },
        known_linked_anchor_by_key={("tleague", "tl_1"): ("ttbl", "m_1")},
        known_gender_by_key={
            ("ttbl", "m_1"): "M",
            ("tleague", "tl_1"): "M",
            ("ettu", "e_1"): "M",
            ("ettu", "e_2"): "M",
            ("ettu", "e_other"): "M",
        },
        known_wtt_genders={"100001": "M"},
        known_raw_wtt_genders={"100001": "M"},
        identity_table_exists=True,
    )
    # Transitive same-league ITTF collision in ettu via depth-2 root ttbl:m_1.
    ettu_ittf_col = validate_identity_candidate(
        {
            "source_system": "ettu",
            "source_player_id": "e_1",
            "target_source_system": "tleague",
            "target_source_player_id": "tl_1",
        },
        [],
        context=ctx3,
        own_ittf_by_key={("ttbl", "m_1"): "100001", ("ettu", "e_other"): "100001"},
        has_live_db_state=True,
    )
    assert not ettu_ittf_col.ok
    assert any(
        "Transitive same-league ITTF collision" in e for e in ettu_ittf_col.errors
    )

    # Transitive same-league root-anchor collision (e_1 -> m_1, e_2 -> tl_1).
    ettu_root_col = validate_identity_candidate(
        {
            "source_system": "ettu",
            "source_player_id": "e_2",
            "target_source_system": "tleague",
            "target_source_player_id": "tl_1",
        },
        [
            {
                "source_system": "ettu",
                "source_player_id": "e_1",
                "target_ittf_id": "",
                "target_source_system": "ttbl",
                "target_source_player_id": "m_1",
                "notes": "linked to root",
            }
        ],
        context=ctx3,
        own_ittf_by_key={},
        has_live_db_state=True,
    )
    assert not ettu_root_col.ok
    assert any("Same-league anchor collision" in e for e in ettu_root_col.errors)

    # Important 5: pre-rebuild undo of manual_cross_league frees inherited ITTF ID.
    pre_rebuild_ok = validate_identity_candidate(
        {
            "source_system": "tleague",
            "source_player_id": "tl_2",
            "target_ittf_id": "100001",
        },
        [],  # tl_1's manual_cross_league to ttbl:m_1 was just undone!
        context=LiveIdentityContext(
            source_priorities=ctx.source_priorities,
            known_ittf_by_key={
                ("ttbl", "m_1"): "100001",
                ("tleague", "tl_1"): "100001",
            },
            known_wtt_blocked_keys=set(),
            existing_canonical_ids=ctx.existing_canonical_ids,
            known_linked_anchor_by_key={("tleague", "tl_1"): ("ttbl", "m_1")},
            known_gender_by_key=ctx.known_gender_by_key,
            known_wtt_genders=ctx.known_wtt_genders,
            known_raw_wtt_genders=ctx.known_raw_wtt_genders,
            identity_table_exists=True,
        ),
        manual_match_methods={("tleague", "tl_1"): "manual_cross_league"},
        own_ittf_by_key={("ttbl", "m_1"): "100001"},
        has_live_db_state=True,
    )
    assert pre_rebuild_ok.ok

    # Important 6: empty raw WTT profile (received_count = 0) rejected.
    empty_raw = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_2",
            "target_ittf_id": "777777",
        },
        [],
        context=ctx,
        empty_raw_wtt_ids={"777777"},
        own_ittf_by_key={},
        has_live_db_state=True,
    )
    assert not empty_raw.ok
    assert any("empty profile" in e for e in empty_raw.errors)

    # Important 8: intra_merge blocked when active dismissal exists for pair.
    dup_blocked = validate_identity_candidate(
        {
            "source_system": "ttbl",
            "source_player_id": "m_dup",
            "target_source_system": "ttbl",
            "target_source_player_id": "m_2",
        },
        [],
        context=ctx,
        active_dup_dismissal_pairs={("ttbl", "m_2|m_dup")},
        own_ittf_by_key={},
        has_live_db_state=True,
    )
    assert not dup_blocked.ok
    assert any("active dismissal" in e for e in dup_blocked.errors)


def test_parse_identity_batch_supports_cross_intra_and_four_digit_indices() -> None:
    """Batch parser reads WTT, cross-league, and intra-league fields cleanly."""
    form = FormData(
        [
            ("i0-action_type", "wtt_approve"),
            ("i0-source_system", "pl_superliga"),
            ("i0-source_player_id", "4420"),
            ("i0-target_ittf_id", "131879"),
            ("i0-source_name", "Manush SHAH"),
            ("i0-target_name", "SHAH Manush"),
            ("i10-action_type", "cross_link"),
            ("i10-source_system", "pl_superliga"),
            ("i10-source_player_id", "7770"),
            ("i10-target_source_system", "tleague"),
            ("i10-target_source_player_id", "30173"),
            ("i10-suggested_action", "link_lower_to_higher"),
            ("i10-note", "same club"),
            ("i1000-action_type", "intra_merge_reverse"),
            ("i1000-source_system", "pl_superliga"),
            ("i1000-source_player_id", "7838"),
            ("i1000-target_source_system", "pl_superliga"),
            ("i1000-target_source_player_id", "4420"),
            ("ignored-field", "skip"),
        ]
    )
    rows, order = _parse_identity_batch(form)
    assert order == [0, 10, 1000]
    assert len(rows) == 3
    assert rows[0].action_type == "wtt_approve"
    assert rows[0].target_ittf_id == "131879"
    assert rows[1].action_type == "cross_link"
    assert rows[1].target_source_system == "tleague"
    assert rows[1].target_source_player_id == "30173"
    assert rows[1].suggested_action == "link_lower_to_higher"
    assert rows[1].note == "same club"
    assert rows[2].action_type == "intra_merge_reverse"
    assert rows[2].source_player_id == "7838"
    assert rows[2].target_source_player_id == "4420"


def test_to_fix_identity_save_bar_renders_without_wtt_rows() -> None:
    """Cross- and intra-league rows share identity-save-all even with 0 WTT rows."""
    templates = _build_templates()
    tmpl = templates.env.get_template("to_fix.html")
    ctx: dict[str, object] = {
        "active_tab": "to_fix",
        "csrf_token": "tok",
        "host_label": "127.0.0.1:8505",
        "current_url": "/?section=identity",
        "flash": None,
        "pending_badge": 2,
        "section": "identity",
        "table_labels": {},
        "log_action_labels": {},
        "correction_tables": (),
        "available_leagues": ("ttbl", "pl_superliga"),
        "sponsor_brands": (),
        "result_codes": (),
        "league_result_codes": (),
        "disciplines": (),
        "round_codes": (),
        "match_formats": (),
        "scoring_rules": (),
        "hands": (),
        "grips": (),
        "styles": (),
        "today_iso": "2026-12-23",
        "freshness": {
            "build_failed": False,
            "missing_core_relations": (),
            "bad_manual_wtt_id_set": frozenset(),
            "active_counts_by_table": {},
            "built_at_utc": None,
            "last_run_was_partial": False,
            "flagged_manual_wtt_ids": frozenset(),
            "sources": (),
            "needs_rebuild": False,
        },
        "metadata": {"league_score_configs": ()},
        "dashboard": {
            "actionable_total": 2,
            "build_errors": (),
            "identity_error": None,
            "identity_count": 2,
            "identity_saved_count": 0,
            "unmatched_anchors_count": 0,
            "identity_wtt": (),
            "identity_cross_league": (
                {
                    "source_system": "pl_superliga",
                    "source_id": "7770",
                    "source_name": "Kana HANAI",
                    "source_dob": "2001",
                    "source_country": "JPN",
                    "source_details": "",
                    "target_system": "tleague",
                    "target_id": "30173",
                    "target_name": "HANAI Kana",
                    "target_dob": "2001",
                    "target_country": "JPN",
                    "target_details": "",
                    "target_org": "",
                    "gender": "F",
                    "target_gender": "F",
                    "match_reason": "name_tokens",
                    "same_country": "true",
                    "suggested_action": "link_lower_to_higher",
                    "sibling_count": "1",
                    "saved_correction_id": "",
                    "saved_summary": "",
                    "saved_table": "",
                    "saved_unfetched": "",
                },
            ),
            "identity_intra_league": (
                {
                    "source_system": "pl_superliga",
                    "source_id": "7838",
                    "source_name": "Manush SHAH",
                    "source_dob": "2001",
                    "source_country": "IND",
                    "source_details": "MERGE_AWAY; 2 matches",
                    "target_system": "pl_superliga",
                    "target_id": "4420",
                    "target_name": "Manush Utpalbhai SHAH",
                    "target_dob": "2001",
                    "target_country": "IND",
                    "target_details": "KEEP; 10 matches",
                    "target_org": "",
                    "gender": "M",
                    "target_gender": "M",
                    "match_reason": "subset",
                    "same_country": "true",
                    "suggested_action": "",
                    "sibling_count": "1",
                    "saved_correction_id": "",
                    "saved_summary": "",
                    "saved_table": "",
                    "saved_unfetched": "",
                },
            ),
            "scores_count": 0,
            "scores_saved_count": 0,
            "score_error_count": 0,
            "score_groups": (),
            "sponsors_error": None,
            "sponsors_count": 0,
            "pending_sponsors": (),
            "profiles_saved_count": 0,
            "profile_counts": {"tab_count": 0},
            "profile_include_unrated": False,
            "pending_profiles": (),
            "pending_profiles_total": 0,
            "health_checked": False,
            "health_count": 0,
        },
    }
    html = tmpl.render(**ctx)
    assert 'id="identity-save-all"' in html
    assert 'action="/actions/identity/save-all"' in html
    assert 'action="/actions/identity/save"' not in html
    assert 'form="identity-save-all" name="i0-action_type" value="cross_link"' in html
    assert 'form="identity-save-all" name="i0-action_type" value="cross_block"' in html
    assert 'form="identity-save-all" name="i1-action_type" value="intra_merge"' in html
    assert (
        'form="identity-save-all" name="i1-action_type" value="intra_merge_reverse"'
        in html
    )
    assert (
        'form="identity-save-all" name="i1-action_type" value="intra_dismiss"' in html
    )
