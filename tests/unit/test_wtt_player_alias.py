"""Unit tests for WTT duplicate player alias parsing and validation."""

from __future__ import annotations

from typing import Any

from tt_stats.review_ui.match_sponsor_actions import (
    WttAliasBatchRow,
    _parse_strict_ittf_id,
    dismiss_wtt_duplicate_action,
    save_wtt_alias_batch,
    save_wtt_player_alias_action,
)


class _DummyConn:
    """Minimal stand-in that rejects unexpected SQL calls on early failure."""

    def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Unexpected database query on invalid input")


def test_parse_strict_ittf_id_rejects_non_ascii_zero_and_overflow() -> None:
    assert _parse_strict_ittf_id("134910") == 134910
    assert _parse_strict_ittf_id(" 205789 ") == 205789
    assert _parse_strict_ittf_id("") is None
    assert _parse_strict_ittf_id("0") is None
    assert _parse_strict_ittf_id("0123") is None
    assert _parse_strict_ittf_id("-5") is None
    assert _parse_strict_ittf_id("²") is None
    assert _parse_strict_ittf_id("\uff11\uff13\uff14\uff19\uff11\uff10") is None
    assert _parse_strict_ittf_id("9" * 20) is None


def test_wtt_alias_actions_reject_bad_ids_before_db() -> None:
    conn = _DummyConn()
    for bad in ("²", "\uff11\uff13\uff14\uff19\uff11\uff10", "9" * 20, "0", "abc"):
        res = save_wtt_player_alias_action(
            conn,  # type: ignore[arg-type]
            alias_ittf_id=bad,
            canonical_ittf_id="134910",
        )
        assert not res.ok
        assert "positive ASCII" in res.message

        dres = dismiss_wtt_duplicate_action(
            conn,  # type: ignore[arg-type]
            id_a=bad,
            id_b="134910",
        )
        assert not dres.ok
        assert "positive ASCII" in dres.message

    same = dismiss_wtt_duplicate_action(
        conn,  # type: ignore[arg-type]
        id_a="134910",
        id_b="134910",
    )
    assert not same.ok


def test_wtt_alias_batch_noop_and_validation_before_db() -> None:
    conn = _DummyConn()
    res, failed = save_wtt_alias_batch(
        conn,  # type: ignore[arg-type]
        [
            WttAliasBatchRow(action_type="", id_a="134910", id_b="205789"),
        ],
    )
    assert res.ok
    assert failed == ()
    assert "No WTT duplicate pairs" in res.message

    res2, failed2 = save_wtt_alias_batch(
        conn,  # type: ignore[arg-type]
        [
            WttAliasBatchRow(
                action_type="",
                id_a="134910",
                id_b="205789",
                note="forgot to pick an action",
            ),
        ],
    )
    assert not res2.ok
    assert failed2 == (0,)
    assert "choose a decision" in res2.message

    res3, failed3 = save_wtt_alias_batch(
        conn,  # type: ignore[arg-type]
        [
            WttAliasBatchRow(action_type="bogus", id_a="134910", id_b="205789"),
            WttAliasBatchRow(action_type="keep_a", id_a="134910", id_b="134910"),
        ],
    )
    assert not res3.ok
    assert failed3 == (0, 1)


def test_wtt_alias_batch_detects_conflicts_and_chains_before_db() -> None:
    conn = _DummyConn()
    # Chain: 200 -> 100 and 300 -> 200 (200 is both alias and canonical).
    res, failed = save_wtt_alias_batch(
        conn,  # type: ignore[arg-type]
        [
            WttAliasBatchRow(action_type="keep_a", id_a="100", id_b="200"),
            WttAliasBatchRow(action_type="keep_a", id_a="200", id_b="300"),
        ],
    )
    assert not res.ok
    assert failed == (0, 1)
    assert "both be merged away and kept as canonical" in res.message

    # Merge + dismiss on the exact same pair in one batch.
    res2, failed2 = save_wtt_alias_batch(
        conn,  # type: ignore[arg-type]
        [
            WttAliasBatchRow(action_type="keep_a", id_a="100", id_b="200"),
            WttAliasBatchRow(action_type="dismiss", id_a="100", id_b="200"),
        ],
    )
    assert not res2.ok
    assert failed2 == (0, 1)
    assert "both merge and mark Not same person" in res2.message

    # Same alias mapped to two different canonical IDs.
    res3, failed3 = save_wtt_alias_batch(
        conn,  # type: ignore[arg-type]
        [
            WttAliasBatchRow(action_type="keep_a", id_a="100", id_b="300"),
            WttAliasBatchRow(action_type="keep_a", id_a="200", id_b="300"),
        ],
    )
    assert not res3.ok
    assert failed3 == (0, 1)
    assert "multiple canonical IDs" in res3.message


def test_wtt_dups_template_uses_batch_save_bar_not_per_row_submit() -> None:
    from pathlib import Path

    tpl = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "tt_stats"
        / "review_ui"
        / "templates"
        / "to_fix.html"
    ).read_text(encoding="utf-8")
    section = tpl.split("{% if section == 'wtt_dups' %}", 1)[1]
    assert 'action="/actions/wtt-alias/save-all"' in section
    assert 'form="wtt-alias-save-all"' in section
    assert 'action="/actions/wtt-alias/save"' not in section
    assert 'action="/actions/wtt-alias/dismiss"' not in section
