"""Unit tests for ``tt_stats.summary`` facade and ``tt_stats.summary_sections``."""

from __future__ import annotations

import ast
import tokenize
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from tt_stats import summary
from tt_stats.summary_sections import (
    INGEST_RUN_SOURCES,
    MART_SOURCE_LABELS,
    SOURCE_COVERAGE_BUILDERS,
    WAREHOUSE_SCHEMAS,
    _format_ingest_run_rows,
    build_marts_and_ratings_section,
    build_table_inventory_section,
    format_span,
    render_ingest_run_history,
    render_source_coverage,
)
from tt_stats.summary_sections.sources_asia_americas import build_usa_section
from tt_stats.summary_sections.sources_europe import (
    build_germany_dm_section,
    build_ttbl_damen_section,
)


class _FakeResult:
    """Minimal psycopg cursor result stub for read-only helper tests."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _QueuedFakeConnection:
    """Fake psycopg connection returning queued row lists in call order."""

    def __init__(self, responses: list[list[dict[str, Any]]]) -> None:
        self._responses = list(responses)
        self.queries: list[Any] = []

    def execute(self, query: Any) -> _FakeResult:
        self.queries.append(query)
        if not self._responses:
            raise AssertionError(f"Unexpected extra query: {query!r}")
        return _FakeResult(self._responses.pop(0))


def test_summary_facade_reexports_expected_symbols() -> None:
    """Every public and helper symbol remains accessible on tt_stats.summary."""
    expected = {
        "DEFAULT_OUTPUT_PATH",
        "WAREHOUSE_SCHEMAS",
        "_coverage_row",
        "_fetch_all",
        "_fetch_one",
        "_field_completeness_rows",
        "_fmt_int",
        "_fmt_pair",
        "_fmt_pct",
        "_format_ingest_run_rows",
        "_md_table",
        "_parse_args",
        "_regclass_exists",
        "build_summary_markdown",
        "main",
        "write_summary",
    }
    for name in expected:
        assert hasattr(summary, name), f"Missing {name} on tt_stats.summary"


def test_write_summary_and_cli_respect_facade_monkeypatches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Monkeypatching get_connection and build_summary_markdown on summary works."""
    sentinel_conn = object()
    seen_conns: list[object] = []

    @contextmanager
    def _fake_get_connection() -> Any:
        yield sentinel_conn

    def _fake_build(conn: Any) -> str:
        seen_conns.append(conn)
        return "# Stub Summary\n"

    monkeypatch.setattr(summary, "get_connection", _fake_get_connection)
    monkeypatch.setattr(summary, "build_summary_markdown", _fake_build)

    out_file = tmp_path / "nested" / "summary.md"
    assert summary.main(["--output", str(out_file)]) == 0
    assert seen_conns == [sentinel_conn]
    assert out_file.read_text(encoding="utf-8") == "# Stub Summary\n"
    assert f"Summary written to {out_file}" in capsys.readouterr().out


def test_table_inventory_respects_monkeypatched_warehouse_schemas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Patching tt_stats.summary.WAREHOUSE_SCHEMAS updates inventory queries."""
    monkeypatch.setattr(summary, "WAREHOUSE_SCHEMAS", ("custom_schema",))
    conn = _QueuedFakeConnection(
        [
            [
                {
                    "schema_name": "custom_schema",
                    "table_name": "demo_table",
                    "total_size": "16 kB",
                }
            ],
            [{"exact_rows": 1234}],
        ]
    )
    rendered = build_table_inventory_section(conn)  # type: ignore[arg-type]
    assert "`custom_schema.demo_table`" in rendered
    assert "1,234" in rendered
    assert "16 kB" in rendered


def test_format_span_variants() -> None:
    """format_span preserves exact truthy vs non-None and separator semantics."""
    assert format_span("2022", "2026") == "2022 to 2026"
    assert format_span(2020, 2026, sep="..") == "2020..2026"
    assert format_span(None, 2026, empty="none") == "none"
    assert format_span("", "2026", empty="none", require_truthy=True) == "none"
    assert format_span(0, 5, require_truthy=False) == "0 to 5"
    assert format_span(0, 5, empty="none", require_truthy=True) == "none"


def test_format_ingest_run_rows_handles_null_timestamp_and_timezone() -> None:
    """_format_ingest_run_rows converts timestamps to UTC and tolerates None."""
    cet = timezone(timedelta(hours=2))
    rows = _format_ingest_run_rows(
        [
            {
                "endpoint": "ep_a",
                "total_runs": 10,
                "succeeded": 8,
                "failed": 2,
                "last_finished_at": datetime(2026, 5, 1, 14, 30, tzinfo=cet),
            },
            {
                "endpoint": "ep_b",
                "total_runs": 0,
                "succeeded": 0,
                "failed": 0,
                "last_finished_at": None,
            },
        ]
    )
    assert rows[0] == ["ep_a", "10", "8 (80.0%)", "2 (20.0%)", "2026-05-01 12:30 UTC"]
    assert rows[1] == ["ep_b", "0", "0 (0.0%)", "0 (0.0%)", "-"]


def test_render_helpers_produce_gfm_sections() -> None:
    """Section render helpers emit expected headings and Markdown tables."""
    cov = render_source_coverage(
        "Demo League",
        "ingest_demo",
        [["Seasons", "3", "span: 2024 to 2026"]],
    )
    assert cov.startswith("## Demo League Ingestion Coverage (`ingest_demo`)\n\n")
    assert "| Entity / Check | Count | Notes |" in cov

    hist = render_ingest_run_history(
        "Demo Ingestion Run History (`ingest_demo.ingest_runs`)",
        [
            {
                "endpoint": "demo_match",
                "total_runs": 1,
                "succeeded": 1,
                "failed": 0,
                "last_finished_at": datetime(2026, 1, 2, 3, 4, tzinfo=UTC),
            }
        ],
    )
    assert "## Demo Ingestion Run History (`ingest_demo.ingest_runs`)" in hist
    assert "| demo_match | 1 | 1 (100.0%) | 0 (0.0%) | 2026-01-02 03:04 UTC |" in hist


def test_optional_sections_return_none_when_unmigrated_or_unbuilt() -> None:
    """Optional schemas and unbuilt marts/ratings return None instead of crashing."""
    conn_gdm = _QueuedFakeConnection([[{"exists": False}]])
    assert build_germany_dm_section(conn_gdm) is None  # type: ignore[arg-type]

    conn_usa = _QueuedFakeConnection([[{"exists": False}]])
    assert build_usa_section(conn_usa) is None  # type: ignore[arg-type]

    conn_marts = _QueuedFakeConnection([[{"exists": False}], [{"exists": False}]])
    assert build_marts_and_ratings_section(conn_marts) is None  # type: ignore[arg-type]


def test_ttbl_damen_section_guards_clicktt_tables_with_regclass() -> None:
    """TTBL Damen coverage renders cleanly before and after migration 064."""
    base_stats = {
        "seasons_discovered": 6,
        "min_season": "2021-2022",
        "max_season": "2026-2027",
        "group_targets": 41,
        "groups_fetched": 41,
        "groups_pending": 6,
        "matches_fetched": 399,
        "matches_pending": 0,
    }
    conn_pre064 = _QueuedFakeConnection(
        [
            [base_stats],
            [{"exists": False}],
        ]
    )
    pre_md = build_ttbl_damen_section(conn_pre064)  # type: ignore[arg-type]
    assert "TTBL Damen" in pre_md
    assert "clicktt_groups_raw" not in pre_md

    conn_post064 = _QueuedFakeConnection(
        [
            [base_stats],
            [{"exists": True}],
            [{"exists": True}],
            [{"exists": True}],
            [{"exists": True}],
            [
                {
                    "clicktt_groups_fetched": 13,
                    "clicktt_groups_pending": 6,
                    "clicktt_matches_fetched": 91,
                    "clicktt_matches_pending_new": 2,
                    "clicktt_matches_pending_overlap": 4,
                }
            ],
        ]
    )
    post_md = build_ttbl_damen_section(conn_post064)  # type: ignore[arg-type]
    assert "`ingest_ttbl_damen.clicktt_groups_raw`" in post_md
    assert "`ingest_ttbl_damen.clicktt_matches_raw`" in post_md
    assert "2 pending (+4 overlap)" in post_md


def test_marts_and_ratings_handles_missing_glicko_config_fields() -> None:
    """Glicko metadata without config or timestamp renders safe fallback values."""
    conn = _QueuedFakeConnection(
        [
            [{"exists": True}],  # marts.fct_senior_singles_matches
            [{"exists": True}],  # analytics.glicko_run_metadata
            [
                {
                    "dim_events": 10,
                    "dim_players": 20,
                    "dim_matches": 30,
                    "senior_singles_matches": 5,
                    "senior_singles_games": 18,
                }
            ],
            [
                {"source_system": "wtt", "match_count": 3},
                {"source_system": "uk", "match_count": 2},
            ],
            [
                {
                    "run_id": 7,
                    "computed_at": None,
                    "matches_rated": 5,
                    "players_rated": 4,
                    "config": None,
                }
            ],
        ]
    )
    section = build_marts_and_ratings_section(conn)  # type: ignore[arg-type]
    assert section is not None
    assert "WTT: 3" in section
    assert "UK: 2" in section
    assert "TTBL: 0" in section
    assert "`run_id=7` at -" in section
    assert "mode=`-`, rd_decay=`off`" in section


def test_schema_and_source_registries_stay_aligned() -> None:
    """Registries for schemas, coverage builders, ingest runs, and marts align."""
    assert len(WAREHOUSE_SCHEMAS) == len(set(WAREHOUSE_SCHEMAS))
    assert len(SOURCE_COVERAGE_BUILDERS) == 19
    assert len(INGEST_RUN_SOURCES) == 20
    assert len(MART_SOURCE_LABELS) == 20

    schema_set = set(WAREHOUSE_SCHEMAS)
    for ingest_schema, _, _ in INGEST_RUN_SOURCES:
        assert ingest_schema in schema_set

    for source_code, _ in MART_SOURCE_LABELS:
        assert f"ingest_{source_code}" in schema_set
        assert f"marts_{source_code}" in schema_set


def test_summary_modules_have_docstrings_size_bounds_and_no_em_dashes() -> None:
    """Every summary module stays focused, documented, and free of em dashes."""
    pkg_dir = Path(summary.__file__).resolve().parent
    files = [
        pkg_dir / "summary.py",
        *sorted((pkg_dir / "summary_sections").glob("*.py")),
    ]
    assert len(files) >= 7

    summary_lines = len(
        (pkg_dir / "summary.py").read_text(encoding="utf-8").splitlines()
    )
    assert 80 <= summary_lines <= 150

    for path in files:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        doc = ast.get_docstring(tree)
        assert doc, f"Missing module docstring in {path.name}"

        # Check all docstrings and comments for em dashes.
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                node_doc = ast.get_docstring(node) or ""
                assert "\u2014" not in node_doc, f"Em dash in docstring in {path.name}"
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = (node.end_lineno or node.lineno) - node.lineno + 1
                assert span <= 160, f"{path.name}:{node.name} is {span} lines (>160)"

        for tok in tokenize.generate_tokens(StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                assert "\u2014" not in tok.string, (
                    f"Em dash in comment at {path.name}:{tok.start[0]}"
                )
