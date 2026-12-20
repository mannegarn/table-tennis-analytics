"""Unit tests for reading dbt ``run_results.json`` into the review UI banner."""

from __future__ import annotations

import json
from pathlib import Path

from tt_stats.review_ui.data import (
    FailedBuildNode,
    RunResultsSummary,
    _load_run_results,
    _node_short_name,
)


def _write(tmp_path: Path, payload: object) -> Path:
    path = tmp_path / "run_results.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_missing_or_broken_run_results_is_an_empty_summary(tmp_path: Path) -> None:
    assert _load_run_results(tmp_path / "absent.json") == RunResultsSummary()

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert _load_run_results(broken) == RunResultsSummary()

    assert _load_run_results(_write(tmp_path, ["not", "a", "dict"])) == (
        RunResultsSummary()
    )


def test_failed_errored_and_skipped_nodes_are_counted(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {
            "metadata": {"generated_at": "2026-12-20T00:36:40Z"},
            "results": [
                {
                    "unique_id": "test.tt_stats.assert_b.111",
                    "status": "fail",
                    "failures": 2,
                },
                {"unique_id": "model.tt_stats.int_x", "status": "error"},
                {"unique_id": "test.tt_stats.assert_a.222", "status": "error"},
                {"unique_id": "model.tt_stats.dim_players", "status": "skipped"},
                {"unique_id": "test.tt_stats.not_null_x.333", "status": "skipped"},
                {"unique_id": "test.tt_stats.warn_c.444", "status": "warn"},
                {"unique_id": "test.tt_stats.ok_d.555", "status": "pass"},
                {"unique_id": "model.tt_stats.ttbl__dim_players", "status": "success"},
                "not a dict",
            ],
        },
    )
    summary = _load_run_results(path)

    assert summary.generated_at == "2026-12-20T00:36:40Z"
    assert summary.skipped_count == 2
    # Tests first, then models, each sorted by name; warnings are not failures.
    assert summary.failed_nodes == (
        FailedBuildNode("assert_a", "test", "error", None),
        FailedBuildNode("assert_b", "test", "fail", 2),
        FailedBuildNode("int_x", "model", "error", None),
    )
    assert summary.attempted_models == frozenset(
        {"int_x", "dim_players", "ttbl__dim_players"}
    )
    assert summary.succeeded_models == frozenset({"ttbl__dim_players"})


def test_non_integer_failures_are_ignored(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {
            "results": [
                {"unique_id": "test.tt_stats.a.1", "status": "fail", "failures": True},
                {"unique_id": "test.tt_stats.b.2", "status": "fail", "failures": "9"},
            ]
        },
    )
    failures = [n.failures for n in _load_run_results(path).failed_nodes]
    assert failures == [None, None]


def test_node_short_name() -> None:
    assert _node_short_name("test.tt_stats.assert_x.abc123") == "assert_x"
    assert _node_short_name("model.tt_stats.dim_players") == "dim_players"
    assert _node_short_name("seed.tt_stats.round_codes") == "round_codes"
