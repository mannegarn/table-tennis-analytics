"""Unit tests for Step 6 score, format, and event sponsor validation helpers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from tt_stats.review_ui import match_sponsor_actions as msa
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
