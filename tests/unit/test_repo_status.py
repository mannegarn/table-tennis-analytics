"""Unit tests for the static HTML repo status generator."""

from datetime import date
from pathlib import Path

from tt_stats.repo_status import (
    ArtifactStats,
    ChecklistItem,
    DbStats,
    DbtStats,
    ExcludedStats,
    FileEntry,
    FunctionEntry,
    GitStats,
    LanguageStats,
    PythonStats,
    RepoStatus,
    _analyze_python_files,
    _classify_area,
    _classify_language,
    _compute_longest_streak,
    _schema_layer,
    count_file_lines,
    render_html,
)


def test_classify_language_and_area() -> None:
    assert _classify_language("src/tt_stats/foo.py") == "Python"
    assert _classify_language("Makefile") == "Makefile"
    assert _classify_language(".env.example") == "Config"
    assert _classify_language("dbt/models/marts/core/fct.sql") == "SQL"
    assert _classify_language("web/src/main.ts") == "TypeScript"

    assert _classify_area("src/tt_stats/foo.py") == "src"
    assert _classify_area("dbt/models/wtt/a.sql") == "dbt"
    assert _classify_area(".github/workflows/ci.yml") == ".github"
    assert _classify_area("pyproject.toml") == "config"
    assert _classify_area("docker-compose.yml") == "config"
    assert _classify_area("notebooks/demo.ipynb") == "other"


def test_count_file_lines_python_sql_markdown() -> None:
    py_src = "# comment\n\ndef f():\n    return 1  # inline\n"
    assert count_file_lines(py_src, "Python") == (4, 1, 1, 2)

    sql_src = "-- single\n/* block\nend */\n{# jinja #}\nSELECT 1;\n"
    assert count_file_lines(sql_src, "SQL") == (5, 0, 4, 1)

    md_src = "# Heading\n\nBody text\n"
    assert count_file_lines(md_src, "Markdown") == (3, 1, 0, 2)


def test_compute_longest_streak() -> None:
    assert _compute_longest_streak([]) == 0
    days = [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 2),  # duplicate day should not double count
        date(2026, 12, 3),
        date(2026, 12, 6),
        date(2026, 12, 7),
    ]
    assert _compute_longest_streak(days) == 3


def test_schema_layer() -> None:
    assert _schema_layer("ingest_wtt") == "ingest"
    assert _schema_layer("staging_ttbl") == "staging"
    assert _schema_layer("intermediate_wtt") == "intermediate"
    assert _schema_layer("marts_core") == "marts"
    assert _schema_layer("analytics") == "analytics"
    assert _schema_layer("seeds") == "seeds"
    assert _schema_layer("public") == "system"
    assert _schema_layer("custom") == "other"


def test_analyze_python_files(tmp_path: Path) -> None:
    src_file = tmp_path / "src" / "mod.py"
    src_file.parent.mkdir(parents=True)
    src_file.write_text(
        "from dataclasses import dataclass\n"
        "\n"
        "@dataclass\n"
        "class Item:\n"
        "    def value(self) -> int:\n"
        "        return 1\n"
        "\n"
        "async def fetch() -> None:\n"
        "    pass\n"
        "\n"
        "# TODO: refine\n",
        encoding="utf-8",
    )
    test_file = tmp_path / "tests" / "test_mod.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text(
        "def test_ok() -> None:\n    assert True\n",
        encoding="utf-8",
    )

    entries = [
        FileEntry("src/mod.py", "Python", "src", 11, 2, 1, 8),
        FileEntry("tests/test_mod.py", "Python", "tests", 2, 0, 0, 2),
    ]
    stats = _analyze_python_files(tmp_path, entries)
    assert stats.files == 2
    assert stats.classes == 1
    assert stats.dataclasses == 1
    assert stats.methods == 1
    assert stats.async_functions == 1
    assert stats.test_functions == 1
    assert stats.typed_return_defs == 3
    assert stats.todo_count == 1
    assert stats.source_code_lines == 8
    assert stats.test_code_lines == 2


def test_render_html_escapes_and_handles_missing_db_and_git() -> None:
    status = RepoStatus(
        generated_at="2026-12-19 14:00 UTC",
        total_tracked_files=10,
        counted_files=8,
        total_lines=100,
        blank_lines=10,
        comment_lines=5,
        code_lines=85,
        languages=[LanguageStats("Python", 8, 100, 10, 5, 85)],
        areas=[],
        largest_files=[FileEntry("src/<bad>.py", "Python", "src", 10, 1, 0, 9)],
        python=PythonStats(
            files=8,
            source_code_lines=60,
            test_code_lines=25,
            functions=4,
            async_functions=1,
            methods=2,
            classes=1,
            dataclasses=1,
            total_defs=7,
            typed_return_defs=7,
            avg_func_lines=8.0,
            longest_functions=[FunctionEntry("<fn>", "src/a.py", 12, 1)],
            test_files=2,
            test_functions=3,
            top_imports=[("pathlib", 4)],
            todo_count=1,
        ),
        dbt=DbtStats(2, 1, 2, 1, 3, 2, 10, 0, ["wtt"]),
        excluded=ExcludedStats(1, 500, 1, 2, 0),
        cli_scripts=5,
        make_targets=12,
        migration_files=3,
        adr_count=2,
        workflow_files=1,
        checklist=[ChecklistItem("CI <test>", "detail", True)],
        artifacts=ArtifactStats(0, 0, 0, 0, 0),
        db=DbStats(available=False, error="Skipped via --skip-db"),
        git=GitStats(available=False),
    )

    output = render_html(status)
    assert "<!doctype html>" in output
    assert "Database stats unavailable: Skipped via --skip-db." in output
    assert "Git history is unavailable" in output
    assert "<bad>" not in output
    assert "&lt;bad&gt;" in output
    assert "&lt;fn&gt;()" in output
    assert "CI &lt;test&gt;" in output
