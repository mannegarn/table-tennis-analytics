"""Public facade for the static HTML repository status report generator.

Implementation lives in focused modules under ``tt_stats.repo_status_sections``:
- ``models``: file classification tables, colors, and frozen report dataclasses
- ``code_collectors``: line counters, Python AST analyzer, dbt and artifact stats
- ``git_collectors``: tracked-file listing, commit history, streaks, and churn
- ``warehouse_collectors``: read-only PostgreSQL catalog size and row estimates
- ``html_primitives``: CSS stylesheet, HTML escaping, cards, bars, and SVG charts
- ``render_html``: section renderers and full HTML document assembly
- ``cli``: top-level snapshot orchestrator and ``tt-repo-status`` CLI entry point

All public symbols and internal helpers imported by tests remain re-exported here.
"""

from __future__ import annotations

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.repo_status_sections.cli import (
    _build_parser,
    collect_repo_status,
    main,
)
from tt_stats.repo_status_sections.code_collectors import (
    _analyze_python_files,
    _build_checklist,
    _classify_area,
    _classify_language,
    _collect_artifact_stats,
    _collect_dbt_stats,
    _count_cli_scripts,
    _count_generic_lines,
    _count_make_targets,
    _count_python_lines,
    _count_yaml_tests,
    _is_binary,
    _is_dataclass_decorator,
    _is_lockfile,
    count_file_lines,
)
from tt_stats.repo_status_sections.git_collectors import (
    _collect_git_stats,
    _compute_longest_streak,
    _list_tracked_files,
    _run_git,
)
from tt_stats.repo_status_sections.html_primitives import (
    REPORT_CSS,
    _esc,
    _layer_color,
    _render_bar_row,
    _render_card,
    _render_stacked_language_bar,
    _render_svg_bar_chart,
)
from tt_stats.repo_status_sections.models import (
    AREA_META,
    BINARY_EXTENSIONS,
    DBT_TEST_PATTERNS,
    DEFAULT_OUTPUT_PATH,
    EXTENSION_LANGUAGES,
    GENERATED_RELPATHS,
    LANGUAGE_COLORS,
    LOCKFILE_NAMES,
    MAKE_TARGET_RE,
    MARKER_FILENAMES,
    SCHEMA_LAYERS,
    SPECIAL_FILENAMES,
    TODO_RE,
    AreaStats,
    ArtifactStats,
    ChecklistItem,
    DbStats,
    DbtStats,
    ExcludedStats,
    FileChurn,
    FileEntry,
    FunctionEntry,
    GitStats,
    LanguageStats,
    MonthCommits,
    PythonStats,
    RepoStatus,
    SchemaDbStats,
    TableDbStats,
    _fmt_bytes,
    _fmt_int,
    _fmt_pct,
    _fmt_ratio,
)
from tt_stats.repo_status_sections.render_html import (
    _render_db_section,
    _render_git_section,
    _render_scale_section,
    render_html,
)
from tt_stats.repo_status_sections.warehouse_collectors import (
    _collect_db_stats,
    _schema_layer,
    collect_db_stats_from_connection,
)

logger = get_logger(__name__)

__all__ = [
    "AREA_META",
    "BINARY_EXTENSIONS",
    "DBT_TEST_PATTERNS",
    "DEFAULT_OUTPUT_PATH",
    "EXTENSION_LANGUAGES",
    "GENERATED_RELPATHS",
    "LANGUAGE_COLORS",
    "LOCKFILE_NAMES",
    "MAKE_TARGET_RE",
    "MARKER_FILENAMES",
    "REPORT_CSS",
    "SCHEMA_LAYERS",
    "SPECIAL_FILENAMES",
    "TODO_RE",
    "AreaStats",
    "ArtifactStats",
    "ChecklistItem",
    "DbStats",
    "DbtStats",
    "ExcludedStats",
    "FileChurn",
    "FileEntry",
    "FunctionEntry",
    "GitStats",
    "LanguageStats",
    "MonthCommits",
    "PythonStats",
    "RepoStatus",
    "SchemaDbStats",
    "TableDbStats",
    "_analyze_python_files",
    "_build_checklist",
    "_build_parser",
    "_classify_area",
    "_classify_language",
    "_collect_artifact_stats",
    "_collect_db_stats",
    "_collect_dbt_stats",
    "_collect_git_stats",
    "_compute_longest_streak",
    "_count_cli_scripts",
    "_count_generic_lines",
    "_count_make_targets",
    "_count_python_lines",
    "_count_yaml_tests",
    "_esc",
    "_fmt_bytes",
    "_fmt_int",
    "_fmt_pct",
    "_fmt_ratio",
    "_is_binary",
    "_is_dataclass_decorator",
    "_is_lockfile",
    "_layer_color",
    "_list_tracked_files",
    "_render_bar_row",
    "_render_card",
    "_render_db_section",
    "_render_git_section",
    "_render_scale_section",
    "_render_stacked_language_bar",
    "_render_svg_bar_chart",
    "_run_git",
    "_schema_layer",
    "collect_db_stats_from_connection",
    "collect_repo_status",
    "configure_logging",
    "count_file_lines",
    "get_connection",
    "main",
    "project_root",
    "render_html",
]


if __name__ == "__main__":
    raise SystemExit(main())
