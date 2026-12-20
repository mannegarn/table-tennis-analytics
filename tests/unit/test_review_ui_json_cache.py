"""The review UI reuses parsed dbt JSON only until dbt rewrites the file."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tt_stats.players.identity_review import WarningQuerySpec
from tt_stats.review_ui import data as review_data


def _write_run_results(path: Path, status: str, *, bump_ns: int = 0) -> None:
    payload = {
        "metadata": {"generated_at": "2026-12-20T00:00:00Z"},
        "results": [
            {
                "unique_id": "test.tt_stats.warn_example",
                "status": status,
                "failures": 1,
                "message": "Got 1 result",
            }
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    if bump_ns:
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + bump_ns))


def test_dbt_summary_is_reused_then_refreshed_after_a_new_build(
    tmp_path: Path,
) -> None:
    rr = tmp_path / "run_results.json"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"nodes": {}}), encoding="utf-8")
    _write_run_results(rr, "warn")

    first = review_data._cached_dbt_run_results(rr, manifest)
    assert first.warned == 1
    assert review_data._cached_dbt_run_results(rr, manifest) is first

    # A new build: same size, newer mtime. The cache must not hide it.
    _write_run_results(rr, "fail", bump_ns=5_000_000_000)
    second = review_data._cached_dbt_run_results(rr, manifest)
    assert second.failed == 1
    assert second.warned == 0


def test_missing_run_results_is_never_cached(tmp_path: Path) -> None:
    rr = tmp_path / "run_results.json"
    manifest = tmp_path / "manifest.json"
    assert review_data._cached_dbt_run_results(rr, manifest).state == "missing"
    _write_run_results(rr, "warn")
    assert review_data._cached_dbt_run_results(rr, manifest).warned == 1


def test_identity_queries_reused_until_manifest_changes_and_errors_not_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = tmp_path / "manifest.json"
    calls: list[Path] = []
    fail = {"on": True}

    def fake_load(*, manifest_path: Path, **_: Any) -> list[WarningQuerySpec]:
        calls.append(manifest_path)
        if fail["on"]:
            raise RuntimeError("manifest broken")
        return [WarningQuerySpec("wtt_match", "n", None, "select 1")]

    monkeypatch.setattr(review_data, "load_identity_warning_queries", fake_load)

    manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError):
        review_data._cached_identity_warning_queries(manifest)
    fail["on"] = False
    specs = review_data._cached_identity_warning_queries(manifest)
    assert len(specs) == 1
    assert review_data._cached_identity_warning_queries(manifest) is specs
    assert len(calls) == 2

    st = manifest.stat()
    os.utime(manifest, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    review_data._cached_identity_warning_queries(manifest)
    assert len(calls) == 3
