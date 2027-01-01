"""Top-level snapshot orchestrator and CLI entry point for ``tt-repo-status``.

Collaborators are looked up on ``tt_stats.repo_status`` when loaded so unit
tests monkeypatching helpers on the facade module intercept calls at runtime.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tt_stats.core.config import project_root
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.repo_status_sections.code_collectors import (
    _analyze_python_files,
    _build_checklist,
    _classify_area,
    _classify_language,
    _collect_artifact_stats,
    _collect_dbt_stats,
    _count_cli_scripts,
    _count_make_targets,
    _is_binary,
    _is_lockfile,
    count_file_lines,
)
from tt_stats.repo_status_sections.git_collectors import (
    _collect_git_stats,
    _list_tracked_files,
)
from tt_stats.repo_status_sections.models import (
    AREA_META,
    DEFAULT_OUTPUT_PATH,
    GENERATED_RELPATHS,
    MARKER_FILENAMES,
    AreaStats,
    ExcludedStats,
    FileEntry,
    LanguageStats,
    RepoStatus,
)
from tt_stats.repo_status_sections.render_html import render_html
from tt_stats.repo_status_sections.warehouse_collectors import _collect_db_stats

logger = get_logger("tt_stats.repo_status")


def _resolve(name: str, default: Any) -> Any:
    """Look up ``name`` on ``tt_stats.repo_status`` first for monkeypatch support."""
    facade = sys.modules.get("tt_stats.repo_status")
    if facade is not None:
        return getattr(facade, name, default)
    return default


def collect_repo_status(repo_root: Path, *, skip_db: bool = False) -> RepoStatus:
    """Gather all repository, Python, dbt, artifact, git, and database metrics."""
    list_tracked_fn = _resolve("_list_tracked_files", _list_tracked_files)
    count_lines_fn = _resolve("count_file_lines", count_file_lines)

    tracked_files = list_tracked_fn(repo_root)
    entries: list[FileEntry] = []
    python_entries: list[FileEntry] = []

    lockfiles = 0
    lockfile_lines = 0
    binary_files = 0
    marker_files = 0
    generated_files = 0

    for relpath in tracked_files:
        if relpath in GENERATED_RELPATHS:
            generated_files += 1
            continue
        if Path(relpath).name in MARKER_FILENAMES:
            marker_files += 1
            continue
        if _is_binary(relpath):
            binary_files += 1
            continue
        full_path = repo_root / relpath
        if not full_path.is_file():
            continue
        try:
            text = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _is_lockfile(relpath):
            lockfiles += 1
            lockfile_lines += len(text.splitlines())
            continue

        language = _classify_language(relpath)
        area = _classify_area(relpath)
        total, blank, comment, code = count_lines_fn(text, language)
        entry = FileEntry(
            relpath=relpath,
            language=language,
            area=area,
            total_lines=total,
            blank_lines=blank,
            comment_lines=comment,
            code_lines=code,
        )
        entries.append(entry)
        if language == "Python":
            python_entries.append(entry)

    languages = _aggregate_languages(entries)
    areas = _aggregate_areas(entries)
    largest_files = sorted(
        (e for e in entries if e.area in {"src", "app", "web", "dbt", "db"}),
        key=lambda e: e.code_lines,
        reverse=True,
    )[:10]

    analyze_py_fn = _resolve("_analyze_python_files", _analyze_python_files)
    collect_dbt_fn = _resolve("_collect_dbt_stats", _collect_dbt_stats)
    cli_scripts_fn = _resolve("_count_cli_scripts", _count_cli_scripts)
    make_targets_fn = _resolve("_count_make_targets", _count_make_targets)
    checklist_fn = _resolve("_build_checklist", _build_checklist)
    artifacts_fn = _resolve("_collect_artifact_stats", _collect_artifact_stats)
    db_stats_fn = _resolve("_collect_db_stats", _collect_db_stats)
    git_stats_fn = _resolve("_collect_git_stats", _collect_git_stats)

    py_stats = analyze_py_fn(repo_root, python_entries)
    dbt_stats = collect_dbt_fn(repo_root, tracked_files)
    migration_files = sum(
        1
        for p in tracked_files
        if p.startswith("db/migrations/") and p.endswith(".sql")
    )
    adr_count = sum(
        1
        for p in tracked_files
        if p.startswith("docs/adr/")
        and p.endswith(".md")
        and Path(p).name.lower() != "readme.md"
    )
    workflow_files = sum(
        1
        for p in tracked_files
        if p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml"))
    )
    cli_scripts = cli_scripts_fn(repo_root)
    make_targets = make_targets_fn(repo_root)
    checklist = checklist_fn(
        repo_root,
        tracked_files,
        dbt_stats,
        py_stats,
        migration_files,
        adr_count,
        workflow_files,
    )
    artifacts = artifacts_fn(repo_root)
    db_stats = db_stats_fn(skip_db=skip_db)
    git_stats = git_stats_fn(repo_root)

    return RepoStatus(
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        total_tracked_files=len(tracked_files),
        counted_files=len(entries),
        total_lines=sum(e.total_lines for e in entries),
        blank_lines=sum(e.blank_lines for e in entries),
        comment_lines=sum(e.comment_lines for e in entries),
        code_lines=sum(e.code_lines for e in entries),
        languages=languages,
        areas=areas,
        largest_files=largest_files,
        python=py_stats,
        dbt=dbt_stats,
        excluded=ExcludedStats(
            lockfiles=lockfiles,
            lockfile_lines=lockfile_lines,
            binary_files=binary_files,
            marker_files=marker_files,
            generated_files=generated_files,
        ),
        cli_scripts=cli_scripts,
        make_targets=make_targets,
        migration_files=migration_files,
        adr_count=adr_count,
        workflow_files=workflow_files,
        checklist=checklist,
        artifacts=artifacts,
        db=db_stats,
        git=git_stats,
    )


def _aggregate_languages(entries: Sequence[FileEntry]) -> list[LanguageStats]:
    """Group file line counts by language sorted descending by code lines."""
    lang_acc: dict[str, list[int]] = {}
    for entry in entries:
        bucket = lang_acc.setdefault(entry.language, [0, 0, 0, 0, 0])
        bucket[0] += 1
        bucket[1] += entry.total_lines
        bucket[2] += entry.blank_lines
        bucket[3] += entry.comment_lines
        bucket[4] += entry.code_lines
    return sorted(
        (
            LanguageStats(
                language=lang,
                files=v[0],
                total_lines=v[1],
                blank_lines=v[2],
                comment_lines=v[3],
                code_lines=v[4],
            )
            for lang, v in lang_acc.items()
        ),
        key=lambda s: s.code_lines,
        reverse=True,
    )


def _aggregate_areas(entries: Sequence[FileEntry]) -> list[AreaStats]:
    """Group file line counts by pipeline area sorted descending by code lines."""
    area_desc = dict(AREA_META)
    area_acc: dict[str, list[int]] = {}
    for entry in entries:
        bucket = area_acc.setdefault(entry.area, [0, 0, 0])
        bucket[0] += 1
        bucket[1] += entry.total_lines
        bucket[2] += entry.code_lines
    return sorted(
        (
            AreaStats(
                area=area,
                description=area_desc.get(area, ""),
                files=v[0],
                total_lines=v[1],
                code_lines=v[2],
            )
            for area, v in area_acc.items()
        ),
        key=lambda a: a.code_lines,
        reverse=True,
    )


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``tt-repo-status``."""
    parser = argparse.ArgumentParser(
        description=(
            "Generate a static HTML repo status snapshot in docs/repo-status.html."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Destination HTML path (default: docs/repo-status.html)",
    )
    parser.add_argument(
        "--skip-db",
        action="store_true",
        help="Skip PostgreSQL catalog queries",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-repo-status``."""
    configure_fn = _resolve("configure_logging", configure_logging)
    parser_fn = _resolve("_build_parser", _build_parser)
    root_fn = _resolve("project_root", project_root)
    collect_fn = _resolve("collect_repo_status", collect_repo_status)
    render_fn = _resolve("render_html", render_html)

    configure_fn()
    args = parser_fn().parse_args(argv)
    repo_root = root_fn()
    status = collect_fn(repo_root, skip_db=args.skip_db)
    output_path: Path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_fn(status), encoding="utf-8")
    logger.info("Repo status report written to %s", output_path)
    print(f"Repo status report written to {output_path}")  # noqa: T201
    return 0
