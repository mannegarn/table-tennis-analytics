"""Unit tests for Step 6 score, format, and event sponsor validation helpers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from starlette.datastructures import FormData

from tt_stats.review_ui import match_sponsor_actions as msa
from tt_stats.review_ui.app import (
    FlashMessage,
    _build_templates,
    _form_restore_fields,
    _parse_score_batch,
)
from tt_stats.review_ui.data import (
    DiscoveredLeagueScoreConfig,
    ReviewMetadata,
    _league_score_clears_warning,
)
from tt_stats.review_ui.match_sponsor_actions import (
    _auto_format_override_id,
    _derived_games_warning,
    _is_standard_11pt_set,
    _parse_optional_bool,
    _parse_pos_int,
    _validate_league_score_payload,
    normalize_game_scores,
)


def test_normalize_game_scores_league_and_wtt() -> None:
    """Spaces around commas normalize cleanly; OMIT is league-only; int16 bounded."""
    val, err = normalize_game_scores("11-7, 9-11, 11-5, 11-8", allow_omit=True)
    assert err is None
    assert val == "11-7,9-11,11-5,11-8"

    omit_val, omit_err = normalize_game_scores(" omit ", allow_omit=True)
    assert omit_err is None
    assert omit_val == "OMIT"

    wtt_omit, wtt_err = normalize_game_scores("OMIT", allow_omit=False)
    assert wtt_omit is None
    assert wtt_err is not None

    bad_val, bad_err = normalize_game_scores("11-7, bad", allow_omit=True)
    assert bad_val is None
    assert bad_err is not None

    ctrl_val, ctrl_err = normalize_game_scores("11-7\n11-8", allow_omit=True)
    assert ctrl_val is None
    assert ctrl_err is not None

    big_val, big_err = normalize_game_scores("99999-0", allow_omit=True)
    assert big_val is None
    assert big_err is not None
    assert "32767" in big_err


def test_parse_pos_int_and_standard_11pt_rules() -> None:
    """Integer bounds reject int32 overflow and 11pt validation matches dbt."""
    val, err = _parse_pos_int("2147483647", "event_id")
    assert val == 2_147_483_647
    assert err is None

    over_val, over_err = _parse_pos_int("2147483648", "event_id")
    assert over_val is None
    assert over_err is not None

    huge_val, huge_err = _parse_pos_int("99999999999999999999999", "event_id")
    assert huge_val is None
    assert huge_err is not None

    assert _is_standard_11pt_set(11, 9) is True
    assert _is_standard_11pt_set(14, 12) is True
    assert _is_standard_11pt_set(11, 0) is True
    assert _is_standard_11pt_set(11, 10) is False
    assert _is_standard_11pt_set(12, 9) is False
    assert _is_standard_11pt_set(10, 8) is False


def test_league_score_clears_warning_matches_dbt_predicates() -> None:
    """Only overrides satisfying dbt exclusion predicates mark warnings as saved."""
    assert (
        _league_score_clears_warning(
            "non_standard_set_scores",
            {"overall_scores": "3-1", "results_game_scores": None, "result_code": None},
        )
        is False
    )
    assert (
        _league_score_clears_warning(
            "non_standard_set_scores",
            {
                "overall_scores": None,
                "results_game_scores": "OMIT",
                "result_code": None,
            },
        )
        is True
    )
    assert (
        _league_score_clears_warning(
            "non_standard_set_scores",
            {"overall_scores": None, "results_game_scores": None, "result_code": "WO"},
        )
        is True
    )
    assert (
        _league_score_clears_warning(
            "senior_singles_suspected_defaults",
            {
                "overall_scores": "3-0",
                "results_game_scores": "11-5,11-0,11-0",
                "result_code": "PLAYED",
            },
        )
        is False
    )
    assert (
        _league_score_clears_warning(
            "senior_singles_suspected_defaults",
            {"overall_scores": None, "results_game_scores": None, "result_code": "WO"},
        )
        is True
    )


def test_derived_games_warning_handles_wtt_padding_and_defaults() -> None:
    """Mismatch warns on non-default scores while ignoring 0-0 placeholders."""
    assert _derived_games_warning("3-1", "10-12,11-6,11-6,11-4,0-0") is None
    assert _derived_games_warning("3-0", "OMIT") is None
    assert _derived_games_warning("0-3 WO", "11-0,11-0,11-0") is None

    warn = _derived_games_warning("3-1", "11-5,11-6,11-7")
    assert warn is not None
    assert "3-0" in warn


def test_auto_format_override_id_and_optional_bool() -> None:
    """Auto-generated format IDs satisfy DB regex and avoid long-slug collisions."""
    doc_oid = _auto_format_override_id(
        event_id=2410,
        discipline="singles",
        is_team_rubber=None,
        round_code=None,
        document_code="TTEMSINGLES-----------RND2001100----------",
    )
    assert doc_oid.startswith("ev_2410_")
    assert doc_oid == doc_oid.lower()

    long_a = _auto_format_override_id(
        event_id=2410,
        discipline="singles",
        is_team_rubber=None,
        round_code=None,
        document_code="A" * 60 + "_1",
    )
    long_b = _auto_format_override_id(
        event_id=2410,
        discipline="singles",
        is_team_rubber=None,
        round_code=None,
        document_code="A" * 60 + "_2",
    )
    assert long_a != long_b

    scope_oid = _auto_format_override_id(
        event_id=2345,
        discipline="singles",
        is_team_rubber=True,
        round_code="GROUP",
        document_code=None,
    )
    assert scope_oid == "ev_2345_team_singles_group"

    assert _parse_optional_bool("") == (None, None)
    assert _parse_optional_bool("true") == (True, None)
    assert _parse_optional_bool("false") == (False, None)
    bad_b, bad_err = _parse_optional_bool("maybe")
    assert bad_b is None
    assert bad_err is not None


def _ettu_review_metadata() -> ReviewMetadata:
    return ReviewMetadata(
        manifest_available=True,
        discovered_sources=("wtt", "ttbl", "ttbl_damen", "tleague", "ettu"),
        league_score_configs=(
            DiscoveredLeagueScoreConfig(
                league="ettu",
                staging_rubbers_model="stg_ettu__rubbers",
                staging_schema="staging_ettu",
                tie_id_column="tie_id",
                rubber_ordinal_column="rubber_number",
                unassigned_player_policy="disallow_all",
                check_finished=True,
                default_result_code_sql="CASE WHEN is_walkover THEN 'WO' END",
                expected_winning_games=None,
                require_defaulting_side_without_winner=False,
                require_winner_side=False,
                require_standard_11pt_games=False,
            ),
        ),
    )


def test_ettu_draw_and_best_of_league_score_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review UI enforces DRAW and multi-format best_of rules matching dbt."""
    meta = _ettu_review_metadata()
    conn = MagicMock()
    monkeypatch.setattr(
        msa,
        "_has_active_suspected_default_dismissal",
        lambda *_args, **_kwargs: False,
    )

    fixed3_rubber = {
        "rubber_id": "63860",
        "discipline": "singles",
        "game_state": "Finished",
        "home_player_1_id": "101",
        "away_player_1_id": "102",
        "stg_tie_id": "63859",
        "stg_rubber_ordinal": 2,
        "match_format": "fixed_3_games",
        "best_of": None,
        "scheduled_games": 3,
        "upstream_default_result_code": None,
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_args, **_kwargs: (fixed3_rubber, None),
    )

    # Valid 1-1 DRAW on fixed_3_games passes cleanly.
    ok_payload, ok_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ettu",
        match_key="63860",
        overall_scores_raw="1-1",
        results_game_scores_raw="11-9,8-11",
        result_code_raw="DRAW",
        note_raw="Verified 1-1 draw",
    )
    assert ok_errs == ()
    assert ok_payload is not None

    # Blank overall_scores + non-tied derived games fails DRAW.
    _, untied_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ettu",
        match_key="63860",
        overall_scores_raw="",
        results_game_scores_raw="11-9,11-8,9-11",
        result_code_raw="DRAW",
        note_raw="Bad draw",
    )
    assert any("tied" in e.lower() for e in untied_errs)

    # overall_scores=1-1 + derived 2-0 fails DRAW as hard error (not warning).
    _, mismatch_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ettu",
        match_key="63860",
        overall_scores_raw="1-1",
        results_game_scores_raw="11-9,11-8",
        result_code_raw="DRAW",
        note_raw="Mismatched draw",
    )
    assert any("does not match derived game winners" in e for e in mismatch_errs)

    # overall_scores=2-2 exceeds scheduled_games=3 on fixed_3_games.
    _, overflow_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ettu",
        match_key="63860",
        overall_scores_raw="2-2",
        results_game_scores_raw="OMIT",
        result_code_raw="DRAW",
        note_raw="Overflow draw",
    )
    assert any("exceeds scheduled_games=3" in e for e in overflow_errs)

    # Multi-format ETTU best_of_5 rejects PLAYED 2-1 and rejects DRAW.
    bo5_rubber = {
        **fixed3_rubber,
        "rubber_id": "40977",
        "match_format": "best_of_5",
        "best_of": 5,
        "scheduled_games": None,
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_args, **_kwargs: (bo5_rubber, None),
    )
    _, bo5_played_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ettu",
        match_key="40977",
        overall_scores_raw="2-1",
        result_code_raw="PLAYED",
        note_raw="Short Bo5",
    )
    assert any("winner must have 3 games" in e for e in bo5_played_errs)

    _, bo5_draw_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ettu",
        match_key="40977",
        overall_scores_raw="2-2",
        result_code_raw="DRAW",
        note_raw="Bo5 draw",
    )
    assert any("DRAW is not allowed" in e for e in bo5_draw_errs)


def test_mltt_cross_gender_and_sudden_death_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MLTT rejects cross-gender overrides and non-11pt sudden-death game scores."""
    mltt_cfg = DiscoveredLeagueScoreConfig(
        league="mltt",
        staging_rubbers_model="stg_mltt__rubbers",
        staging_schema="staging_mltt",
        tie_id_column="tie_id",
        rubber_ordinal_column="rubber_number",
        unassigned_player_policy="disallow_all",
        check_finished=True,
        exclude_cross_gender=True,
        expected_winning_games=None,
        require_defaulting_side_without_winner=True,
        require_winner_side=False,
        require_standard_11pt_games=False,
    )
    meta = ReviewMetadata(
        manifest_available=True,
        warning_tests=(),
        league_score_configs=(mltt_cfg,),
        discovered_sources=("mltt",),
    )
    conn = MagicMock()

    base_mltt = {
        "rubber_id": "tie-1:4",
        "discipline": "singles",
        "game_state": "Finished",
        "is_cross_gender": False,
        "home_player_1_id": "p1",
        "away_player_1_id": "p2",
        "stg_tie_id": "tie-1",
        "stg_rubber_ordinal": 4,
        "match_format": "fixed_3_games",
        "best_of": None,
        "scheduled_games": 3,
        "max_points_per_game": 11,
        "advantage_per_game": 1,
        "sudden_death_point": 11,
        "upstream_default_result_code": "PLAYED",
    }

    # Cross-gender MLTT singles rubber is rejected by exclude_cross_gender.
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_args, **_kwargs: ({**base_mltt, "is_cross_gender": True}, None),
    )
    _, xg_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="mltt",
        match_key="tie-1:4",
        overall_scores_raw="2-1",
        results_game_scores_raw="11-10,8-11,11-9",
        result_code_raw="PLAYED",
        note_raw="Cross-gender override attempt",
    )
    assert any("cross-gender" in e.lower() for e in xg_errs)

    # Same-gender MLTT singles accepts 11-10 Golden Point sudden death.
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_args, **_kwargs: (base_mltt, None),
    )
    ok_payload, ok_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="mltt",
        match_key="tie-1:4",
        overall_scores_raw="2-1",
        results_game_scores_raw="11-10,9-11,11-6",
        result_code_raw="PLAYED",
        note_raw="Verified Golden Point game",
    )
    assert ok_errs == ()
    assert ok_payload is not None

    # Deuce 12-10 and incomplete 9-7 violate MLTT 11-point sudden-death rules.
    for bad_scores in ("12-10,11-8,9-11", "9-7,11-8,11-5"):
        _, bad_errs, _ = _validate_league_score_payload(
            conn,
            metadata=meta,
            source_system="mltt",
            match_key="tie-1:4",
            overall_scores_raw="2-1",
            results_game_scores_raw=bad_scores,
            result_code_raw="PLAYED",
            note_raw="Invalid MLTT game score",
        )
        assert any("sudden-death" in e.lower() for e in bad_errs), bad_scores

    # DRAW also validates sudden-death game scores.
    _, bad_draw_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="mltt",
        match_key="tie-1:4",
        overall_scores_raw="1-1",
        results_game_scores_raw="12-10,8-11",
        result_code_raw="DRAW",
        note_raw="Invalid MLTT draw score",
    )
    assert any("sudden-death" in e.lower() for e in bad_draw_errs)


def test_parse_score_batch_and_to_fix_scores_save_bar_markup() -> None:
    """Score batch parser and template wire all score groups to scores-save-all."""
    form = FormData(
        [
            ("s0-action_type", "WO"),
            ("s0-source_system", "pl_superliga"),
            ("s0-check_name", "senior_singles_suspected_defaults"),
            ("s0-match_key", "7608:1"),
            ("s0-item_key", "7608:1"),
            ("s0-note", "injury"),
            ("s1000-action_type", "dismiss"),
            ("s1000-source_system", "ettu"),
            ("s1000-check_name", "senior_singles_suspected_defaults"),
            ("s1000-match_key", "9001"),
            ("s1000-item_key", "9001"),
            ("ignored", "val"),
        ]
    )
    rows, order = _parse_score_batch(form)
    assert order == [0, 1000]
    assert len(rows) == 2
    assert rows[0].action_type == "WO"
    assert rows[0].source_system == "pl_superliga"
    assert rows[0].match_key == "7608:1"
    assert rows[0].note == "injury"
    assert rows[1].action_type == "dismiss"
    assert rows[1].source_system == "ettu"
    assert rows[1].item_key == "9001"

    templates = _build_templates()
    tmpl = templates.env.get_template("to_fix.html")
    ctx: dict[str, object] = {
        "active_tab": "to_fix",
        "csrf_token": "tok",
        "host_label": "127.0.0.1:8505",
        "current_url": "/?section=scores",
        "flash": None,
        "pending_badge": 3,
        "section": "scores",
        "table_labels": {},
        "log_action_labels": {},
        "correction_tables": (),
        "available_leagues": ("pl_superliga", "ettu"),
        "sponsor_brands": (),
        "result_codes": (),
        "league_result_codes": ("PLAYED", "WO", "RET", "INJ", "DSQ", "DNS"),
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
            "actionable_total": 3,
            "build_errors": (),
            "identity_error": None,
            "identity_count": 0,
            "identity_saved_count": 0,
            "unmatched_anchors_count": 0,
            "identity_wtt": (),
            "identity_cross_league": (),
            "identity_intra_league": (),
            "scores_count": 3,
            "scores_saved_count": 0,
            "score_error_count": 0,
            "score_groups": (
                {
                    "error": None,
                    "source_system": "pl_superliga",
                    "source_label": "PL Superliga",
                    "check_name": "senior_singles_suspected_defaults",
                    "node_name": "test_pl_defaults",
                    "description": "",
                    "columns": ("rubber_id",),
                    "key_columns": ("rubber_id",),
                    "rows": ({"rubber_id": "7608:1"},),
                    "row_meta": (
                        {
                            "players": "Alice vs Bob",
                            "match_key": "7608:1",
                            "item_key": "7608:1",
                            "can_override_score": True,
                            "saved_correction_id": "",
                            "saved_summary": "",
                            "saved_table": "",
                            "existing_override_summary": "",
                            "existing_result_code": "",
                            "existing_overall_scores": "",
                            "existing_results_game_scores": "",
                            "existing_note": "",
                            "discipline": "singles",
                            "event_id": "",
                        },
                    ),
                    "truncated": False,
                },
                {
                    "error": None,
                    "source_system": "wtt",
                    "source_label": "WTT",
                    "check_name": "non_standard_set_scores",
                    "node_name": "test_wtt_nonstd",
                    "description": "",
                    "columns": ("document_code",),
                    "key_columns": ("document_code",),
                    "rows": ({"document_code": "DOC1"},),
                    "row_meta": (
                        {
                            "players": "",
                            "match_key": "DOC1",
                            "item_key": "2400:DOC1",
                            "can_override_score": True,
                            "saved_correction_id": "",
                            "saved_summary": "",
                            "saved_table": "",
                            "existing_override_summary": "",
                            "existing_result_code": "",
                            "existing_overall_scores": "",
                            "existing_results_game_scores": "",
                            "existing_note": "",
                            "discipline": "singles",
                            "event_id": "2400",
                        },
                    ),
                    "truncated": False,
                },
                {
                    "error": None,
                    "source_system": "pl_superliga",
                    "source_label": "PL Superliga",
                    "check_name": "non_standard_set_scores",
                    "node_name": "test_pl_nonstd",
                    "description": "",
                    "columns": ("rubber_id",),
                    "key_columns": ("rubber_id",),
                    "rows": ({"rubber_id": "5528:3"}, {"rubber_id": "5528:5"}),
                    "row_meta": (
                        {
                            "players": "Alice vs Carol",
                            "match_key": "5528:3",
                            "item_key": "5528:3",
                            "can_override_score": True,
                            "saved_correction_id": "",
                            "saved_summary": "",
                            "saved_table": "",
                            "existing_override_summary": "",
                            "existing_result_code": "",
                            "existing_overall_scores": "",
                            "existing_results_game_scores": "",
                            "existing_note": "",
                            "discipline": "singles",
                            "event_id": "",
                        },
                        {
                            "players": "",
                            "match_key": "5528:5",
                            "item_key": "5528:5",
                            "can_override_score": False,
                            "saved_correction_id": "",
                            "saved_summary": "",
                            "saved_table": "",
                            "existing_override_summary": "",
                            "existing_result_code": "",
                            "existing_overall_scores": "",
                            "existing_results_game_scores": "",
                            "existing_note": "",
                            "discipline": "doubles",
                            "event_id": "",
                        },
                    ),
                    "truncated": False,
                },
            ),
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
    assert html.count('id="scores-save-all"') == 1
    assert 'action="/actions/score/save-all"' in html
    assert 'action="/actions/score/dismiss"' not in html
    assert 'form="scores-save-all" name="s0-action_type" value="WO"' in html
    assert 'form="scores-save-all" name="s0-action_type" value="RET"' in html
    assert 'form="scores-save-all" name="s0-action_type" value="DSQ"' in html
    assert 'form="scores-save-all" name="s0-action_type" value="INJ"' in html
    assert 'form="scores-save-all" name="s0-action_type" value="dismiss"' in html
    assert 'form="scores-save-all" name="s1-action_type" value="dismiss"' in html
    # League singles non_standard_set_scores gets Skip/Dismiss only (no WO/RET).
    assert 'form="scores-save-all" name="s2-action_type" value="dismiss"' in html
    assert 'form="scores-save-all" name="s2-action_type" value="WO"' not in html
    assert 'form="scores-save-all" name="s3-action_type" value="dismiss"' in html

    # Verify save-bar ok / err flash states and date-like match/item key restore.
    ctx_ok = {
        **ctx,
        "flash": FlashMessage(
            kind="ok",
            message="Updated database with 2 score checks (2 marked WO).",
            origin="/actions/score/save-all",
        ),
    }
    html_ok = tmpl.render(**ctx_ok)
    assert "save-bar is-saved" in html_ok
    assert "Updated database with 2 score checks (2 marked WO)." in html_ok

    ctx_err = {
        **ctx,
        "flash": FlashMessage(
            kind="err",
            message="Nothing was saved.",
            origin="/actions/score/save-all",
        ),
    }
    html_err = tmpl.render(**ctx_err)
    assert "save-bar is-error" in html_err
    assert "Not saved. Nothing was changed" in html_err

    # Date-like server score keys stay restorable while date-like notes stay stripped.
    restored = dict(
        _form_restore_fields(
            FormData(
                [
                    ("s0-match_key", "2026-03-14:1"),
                    ("s0-item_key", "2026-03-14:1"),
                    ("s0-action_type", "WO"),
                    ("s0-note", "born 1998-05-17"),
                ]
            )
        )
    )
    assert restored.get("s0-match_key") == "2026-03-14:1"
    assert restored.get("s0-item_key") == "2026-03-14:1"
    assert restored.get("s0-action_type") == "WO"
    assert "s0-note" not in restored


def test_tier_b_league_rejects_game_scores_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tier B leagues (allow_game_scores=False, e.g. Ukraine) reject game points."""
    meta = ReviewMetadata(
        manifest_available=True,
        discovered_sources=("wtt", "ukraine"),
        league_score_configs=(
            DiscoveredLeagueScoreConfig(
                league="ukraine",
                staging_rubbers_model="stg_ukraine__rubbers",
                staging_schema="staging_ukraine",
                tie_id_column="tie_id",
                rubber_ordinal_column="rubber_ordinal",
                unassigned_player_policy="disallow_non_default",
                check_finished=True,
                default_result_code_sql=(
                    "CASE WHEN is_walkover THEN 'WO' ELSE 'PLAYED' END"
                ),
                expected_winning_games=None,
                require_defaulting_side_without_winner=False,
                require_winner_side=False,
                require_standard_11pt_games=False,
                exclude_cross_gender=True,
                allow_game_scores=False,
            ),
        ),
    )
    fake_rubber = {
        "rubber_id": "M-1",
        "stg_tie_id": "T-1",
        "stg_rubber_ordinal": 1,
        "discipline": "singles",
        "game_state": "Finished",
        "home_player_1_id": "P-1",
        "away_player_1_id": "P-2",
        "is_cross_gender": False,
        "upstream_default_result_code": None,
        "match_format": "best_of_5",
        "best_of": 5,
        "scheduled_games": None,
    }
    monkeypatch.setattr(
        msa,
        "_has_active_suspected_default_dismissal",
        lambda *_a, **_k: False,
    )
    monkeypatch.setattr(
        msa, "_fetch_staging_rubber", lambda *_a, **_k: (fake_rubber, None)
    )
    conn = MagicMock()

    # Providing per-game point scores must be rejected cleanly on Tier B sources.
    payload, errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ukraine",
        match_key="M-1",
        overall_scores_raw="3-1",
        results_game_scores_raw="11-8,9-11,11-6,11-7",
        result_code_raw="PLAYED",
        note_raw="Fix set score",
    )
    assert payload is None
    assert errs
    assert any(
        "set-score" in msg.lower()
        or "game score" in msg.lower()
        or "tier b" in msg.lower()
        for msg in errs
    )

    # Overall set-score-only override (without game points) passes cleanly.
    ok_payload, ok_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="ukraine",
        match_key="M-1",
        overall_scores_raw="3-1",
        results_game_scores_raw="",
        result_code_raw="PLAYED",
        note_raw="Fix set score",
    )
    assert ok_errs == ()
    assert ok_payload is not None
    assert ok_payload["overall_scores"] == "3-1"
    assert ok_payload["results_game_scores"] is None


def test_russia_mixed_plnt_first_to_7_sd_and_fntr_standard_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Russia validates PLNT 10-10 SD + 7-pt Game 5 and FNTR standard 11-pt win-by-2."""
    russia_cfg = DiscoveredLeagueScoreConfig(
        league="russia",
        staging_rubbers_model="stg_russia__rubbers",
        staging_schema="staging_russia",
        tie_id_column="tie_id",
        rubber_ordinal_column="rubber_number",
        unassigned_player_policy="disallow_all",
        check_finished=True,
        exclude_cross_gender=True,
        expected_winning_games=None,
        require_defaulting_side_without_winner=False,
        require_winner_side=False,
        require_standard_11pt_games=False,
    )
    meta = ReviewMetadata(
        manifest_available=True,
        warning_tests=(),
        league_score_configs=(russia_cfg,),
        discovered_sources=("russia",),
    )
    conn = MagicMock()
    monkeypatch.setattr(
        msa,
        "_has_active_suspected_default_dismissal",
        lambda *_a, **_k: False,
    )

    plnt_rubber = {
        "rubber_id": "plnt:29904",
        "discipline": "singles",
        "game_state": "Finished",
        "is_cross_gender": False,
        "home_player_1_id": "9",
        "away_player_1_id": "35151",
        "stg_tie_id": "plnt:5981",
        "stg_rubber_ordinal": 1,
        "match_format": "best_of_5",
        "best_of": 5,
        "scheduled_games": None,
        "max_points_per_game": 11,
        "advantage_per_game": 1,
        "sudden_death_point": 11,
        "decider_game_rule": "first_to_7_sd",
        "upstream_default_result_code": "PLAYED",
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_a, **_k: (plnt_rubber, None),
    )

    # Valid PLNT 5-set match: Games 1-4 allow 11-10 SD, Game 5 is 7-6 SD.
    ok_payload, ok_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="russia",
        match_key="plnt:29904",
        overall_scores_raw="3-2",
        results_game_scores_raw="11-10,9-11,11-8,10-11,7-6",
        result_code_raw="PLAYED",
        note_raw="Verified PLNT 5-setter",
    )
    assert ok_errs == ()
    assert ok_payload is not None

    # Invalid PLNT Game 5 (11-9 or 8-6) must fail 7-pt sudden-death decider rules.
    for bad_decider in (
        "11-9,9-11,11-8,8-11,11-9",
        "11-9,9-11,11-8,8-11,8-6",
    ):
        _, bad_errs, _ = _validate_league_score_payload(
            conn,
            metadata=meta,
            source_system="russia",
            match_key="plnt:29904",
            overall_scores_raw="3-2",
            results_game_scores_raw=bad_decider,
            result_code_raw="PLAYED",
            note_raw="Bad PLNT decider",
        )
        assert any("7-point sudden-death decider" in e for e in bad_errs), bad_decider

    # Invalid PLNT Game 1 (12-10 deuce) must fail 11-point sudden-death validation.
    _, deuce_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="russia",
        match_key="plnt:29904",
        overall_scores_raw="3-0",
        results_game_scores_raw="12-10,11-8,11-7",
        result_code_raw="PLAYED",
        note_raw="Invalid deuce in PLNT",
    )
    assert any("11-point sudden-death" in e for e in deuce_errs)

    # FNTR standard 11-pt win-by-2 (sudden_death_point=None, decider='standard'):
    # accepts 12-10 deuce and rejects 11-10 sudden death.
    fntr_rubber = {
        **plnt_rubber,
        "rubber_id": "fntr-ko:207984",
        "stg_tie_id": "fntr-ko:207984",
        "advantage_per_game": 2,
        "sudden_death_point": None,
        "decider_game_rule": "standard",
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_a, **_k: (fntr_rubber, None),
    )

    fntr_ok, fntr_ok_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="russia",
        match_key="fntr-ko:207984",
        overall_scores_raw="3-1",
        results_game_scores_raw="12-10,9-11,14-12,11-7",
        result_code_raw="PLAYED",
        note_raw="Verified FNTR deuce set",
    )
    assert fntr_ok_errs == ()
    assert fntr_ok is not None

    _, fntr_bad_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="russia",
        match_key="fntr-ko:207984",
        overall_scores_raw="3-0",
        results_game_scores_raw="11-10,11-8,11-7",
        result_code_raw="PLAYED",
        note_raw="Invalid FNTR 11-10",
    )
    assert any("standard 11-point win-by-2" in e for e in fntr_bad_errs)

    # First-to-6 sudden-death decider (e.g. Polish Superliga / ETTU) also validates.
    six_pt_rubber = {
        **fntr_rubber,
        "rubber_id": "pl:100:1",
        "stg_tie_id": "pl:100",
        "decider_game_rule": "first_to_6_sd",
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_a, **_k: (six_pt_rubber, None),
    )
    ok_6, errs_6, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="russia",
        match_key="pl:100:1",
        overall_scores_raw="3-2",
        results_game_scores_raw="11-9,9-11,11-8,8-11,6-5",
        result_code_raw="PLAYED",
        note_raw="Valid 6-pt decider",
    )
    assert errs_6 == ()
    assert ok_6 is not None

    _, bad_6_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="russia",
        match_key="pl:100:1",
        overall_scores_raw="3-2",
        results_game_scores_raw="11-9,9-11,11-8,8-11,7-5",
        result_code_raw="PLAYED",
        note_raw="Invalid 6-pt decider",
    )
    assert any("6-point sudden-death decider" in e for e in bad_6_errs)


def test_korea_first_to_6_deuce_decider_and_standard_non_deciders_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Korea KTTP validates 6-pt win-by-2 deciders and 11-pt non-deciders."""
    korea_cfg = DiscoveredLeagueScoreConfig(
        league="korea",
        staging_rubbers_model="stg_korea__rubbers",
        staging_schema="staging_korea",
        tie_id_column="tie_id",
        rubber_ordinal_column="rubber_number",
        unassigned_player_policy="disallow_all",
        check_finished=True,
        exclude_cross_gender=True,
        expected_winning_games=None,
        require_defaulting_side_without_winner=False,
        require_winner_side=False,
        require_standard_11pt_games=False,
    )
    meta = ReviewMetadata(
        manifest_available=True,
        warning_tests=(),
        league_score_configs=(korea_cfg,),
        discovered_sources=("korea",),
    )
    conn = MagicMock()
    monkeypatch.setattr(
        msa,
        "_has_active_suspected_default_dismissal",
        lambda *_a, **_k: False,
    )

    kttp_rubber = {
        "rubber_id": "kttp:23-T:83:4-1",
        "discipline": "singles",
        "game_state": "Finished",
        "is_cross_gender": False,
        "home_player_1_id": "kttp:643",
        "away_player_1_id": "kttp:701",
        "stg_tie_id": "kttp:23-T:83:4-1",
        "stg_rubber_ordinal": 1,
        "match_format": "best_of_5",
        "best_of": 5,
        "scheduled_games": None,
        "max_points_per_game": 11,
        "advantage_per_game": 2,
        "sudden_death_point": None,
        "decider_game_rule": "first_to_6_deuce",
        "upstream_default_result_code": "PLAYED",
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_a, **_k: (kttp_rubber, None),
    )

    # Valid KTTP Game 5 deciders: 6-4, 7-5, 8-6, 11-9 (with standard 11-pt Games 1-4).
    for good_decider in ("6-4", "7-5", "8-6", "11-9"):
        ok_payload, ok_errs, _ = _validate_league_score_payload(
            conn,
            metadata=meta,
            source_system="korea",
            match_key="kttp:23-T:83:4-1",
            overall_scores_raw="3-2",
            results_game_scores_raw=f"11-8,9-11,12-10,8-11,{good_decider}",
            result_code_raw="PLAYED",
            note_raw="Verified KTTP 5-setter",
        )
        assert ok_errs == (), good_decider
        assert ok_payload is not None

    # Invalid KTTP Game 5 deciders: 6-5 (not win-by-2), 7-4 (past 6 by >2), 11-8.
    for bad_decider in ("6-5", "7-4", "11-8"):
        _, bad_errs, _ = _validate_league_score_payload(
            conn,
            metadata=meta,
            source_system="korea",
            match_key="kttp:23-T:83:4-1",
            overall_scores_raw="3-2",
            results_game_scores_raw=f"11-8,9-11,11-9,8-11,{bad_decider}",
            result_code_raw="PLAYED",
            note_raw="Invalid KTTP decider",
        )
        assert any("6-point win-by-2 decider" in e for e in bad_errs), bad_decider

    # Non-decider games must still enforce standard 11-point win-by-2 rules.
    for bad_non_decider in (
        "6-4,11-8,11-7",
        "11-10,11-8,11-7",
    ):
        _, non_dec_errs, _ = _validate_league_score_payload(
            conn,
            metadata=meta,
            source_system="korea",
            match_key="kttp:23-T:83:4-1",
            overall_scores_raw="3-0",
            results_game_scores_raw=bad_non_decider,
            result_code_raw="PLAYED",
            note_raw="Invalid non-decider",
        )
        assert any("standard 11-point win-by-2" in e for e in non_dec_errs), (
            bad_non_decider
        )

    # KSOC standard 11-pt win-by-2 decider rejects 6-4 in Game 5 and accepts 12-10.
    ksoc_rubber = {
        **kttp_rubber,
        "rubber_id": "ksoc:202514180:09A11:T:091001",
        "stg_tie_id": "ksoc:202514180:09A11:T:091001",
        "decider_game_rule": "standard",
    }
    monkeypatch.setattr(
        msa,
        "_fetch_staging_rubber",
        lambda *_a, **_k: (ksoc_rubber, None),
    )
    ksoc_ok, ksoc_ok_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="korea",
        match_key="ksoc:202514180:09A11:T:091001",
        overall_scores_raw="3-2",
        results_game_scores_raw="11-8,9-11,11-9,8-11,12-10",
        result_code_raw="PLAYED",
        note_raw="Verified KSOC 5-setter",
    )
    assert ksoc_ok_errs == ()
    assert ksoc_ok is not None

    _, ksoc_bad_errs, _ = _validate_league_score_payload(
        conn,
        metadata=meta,
        source_system="korea",
        match_key="ksoc:202514180:09A11:T:091001",
        overall_scores_raw="3-2",
        results_game_scores_raw="11-8,9-11,11-9,8-11,6-4",
        result_code_raw="PLAYED",
        note_raw="Invalid KSOC Game 5",
    )
    assert any("standard 11-point win-by-2" in e for e in ksoc_bad_errs)
