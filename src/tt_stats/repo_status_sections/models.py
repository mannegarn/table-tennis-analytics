"""Constants, lookup tables, formatting helpers, and dataclasses for repo status.

All collectors populate frozen dataclasses defined here so HTML rendering works
purely from an in-memory ``RepoStatus`` snapshot without touching disk or SQL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tt_stats.core.config import project_root

DEFAULT_OUTPUT_PATH = project_root() / "Guidance_files" / "repo-status.html"

# Files excluded from primary code-line totals so lockfiles and binaries do not
# distort language or area breakdowns.
LOCKFILE_NAMES: frozenset[str] = frozenset(
    {
        "uv.lock",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
    }
)

MARKER_FILENAMES: frozenset[str] = frozenset(
    {
        ".gitkeep",
        "py.typed",
    }
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".svg",
        ".pdf",
        ".parquet",
        ".zip",
        ".gz",
        ".tar",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".mp4",
        ".webm",
        ".bin",
    }
)

GENERATED_RELPATHS: frozenset[str] = frozenset(
    {
        "docs/repo-status.html",
    }
)

# Language and pipeline-area classification mappings.
EXTENSION_LANGUAGES: dict[str, str] = {
    ".py": "Python",
    ".pyi": "Python",
    ".sql": "SQL",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".css": "CSS",
    ".html": "HTML",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".md": "Markdown",
    ".toml": "TOML",
    ".json": "JSON",
    ".sh": "Shell",
    ".ipynb": "Notebook",
    ".csv": "CSV",
    ".txt": "Text",
    ".cfg": "Config",
    ".ini": "Config",
}

SPECIAL_FILENAMES: dict[str, str] = {
    "Makefile": "Makefile",
    "Dockerfile": "Dockerfile",
    ".gitignore": "Config",
    ".gitattributes": "Config",
    ".env.example": "Config",
    ".sqlfluff": "Config",
    ".sqlfluffignore": "Config",
    ".gitleaksignore": "Config",
    ".python-version": "Config",
    "LICENSE": "Text",
}

LANGUAGE_COLORS: dict[str, str] = {
    "Python": "#3572A5",
    "SQL": "#e38c00",
    "TypeScript": "#3178c6",
    "YAML": "#cb171e",
    "Markdown": "#6e7781",
    "CSS": "#663399",
    "HTML": "#e34c26",
    "JSON": "#292929",
    "TOML": "#9c4221",
    "Makefile": "#427819",
    "JavaScript": "#f1e05a",
    "Shell": "#89e051",
    "Notebook": "#da5b0b",
    "CSV": "#237346",
    "Config": "#8b949e",
    "Text": "#a0aec0",
}

AREA_META: list[tuple[str, str]] = [
    ("src", "Python collectors, core library, analytics & reporting"),
    ("dbt", "SQL warehouse models, macros, tests & YAML schemas"),
    ("db", "Numbered PostgreSQL migrations & database init"),
    ("app", "Live Streamlit dashboard & data exporters"),
    ("web", "Static TypeScript web demo (Vite)"),
    ("tests", "Unit & integration test suites + fixtures"),
    ("docs", "Architecture docs, ADRs & data summary"),
    (".github", "GitHub Actions CI & automation workflows"),
    ("config", "Root project config, Makefile, Docker & tooling"),
    ("other", "Other tracked files"),
]

SCHEMA_LAYERS: dict[str, str] = {
    "ingest_": "ingest",
    "staging_": "staging",
    "intermediate": "intermediate",
    "marts": "marts",
    "analytics": "analytics",
    "seeds": "seeds",
    "public": "system",
}

DBT_TEST_PATTERNS: tuple[str, ...] = (
    "data_tests:",
    "tests:",
    "not_null",
    "unique",
    "accepted_values",
    "relationships",
    "expression_is_true",
    "unique_combination_of_columns",
)

TODO_RE = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b", re.IGNORECASE)
MAKE_TARGET_RE = re.compile(r"^([a-zA-Z0-9][a-zA-Z0-9_-]*):(?!=)")


# --- Immutable report dataclasses ---


@dataclass(frozen=True)
class LanguageStats:
    """Line and file counts grouped by language."""

    language: str
    files: int = 0
    total_lines: int = 0
    blank_lines: int = 0
    comment_lines: int = 0
    code_lines: int = 0


@dataclass(frozen=True)
class AreaStats:
    """Line and file counts grouped by repository area."""

    area: str
    description: str
    files: int = 0
    total_lines: int = 0
    code_lines: int = 0


@dataclass(frozen=True)
class FileEntry:
    """Metrics for a single tracked text file."""

    relpath: str
    language: str
    area: str
    total_lines: int
    blank_lines: int
    comment_lines: int
    code_lines: int


@dataclass(frozen=True)
class FunctionEntry:
    """Metadata for a single Python function or method."""

    name: str
    relpath: str
    line_count: int
    start_line: int


@dataclass(frozen=True)
class PythonStats:
    """AST-derived metrics across tracked Python files."""

    files: int
    source_code_lines: int
    test_code_lines: int
    functions: int
    async_functions: int
    methods: int
    classes: int
    dataclasses: int
    total_defs: int
    typed_return_defs: int
    avg_func_lines: float
    longest_functions: list[FunctionEntry]
    test_files: int
    test_functions: int
    top_imports: list[tuple[str, int]]
    todo_count: int


@dataclass(frozen=True)
class DbtStats:
    """Structure counts for the dbt project."""

    staging_models: int
    intermediate_models: int
    marts_models: int
    macros: int
    singular_tests: int
    yaml_files: int
    generic_test_refs: int
    local_seed_files: int
    source_folders: list[str]


@dataclass(frozen=True)
class ChecklistItem:
    """Fact-checked engineering capability entry."""

    label: str
    detail: str
    present: bool


@dataclass(frozen=True)
class ArtifactStats:
    """Local exported data snapshot counts (metadata only)."""

    parquet_files: int
    parquet_rows: int
    parquet_bytes: int
    web_json_files: int
    web_json_bytes: int


@dataclass(frozen=True)
class SchemaDbStats:
    """PostgreSQL catalog stats aggregated by schema."""

    schema: str
    layer: str
    tables: int
    views: int
    matviews: int
    rows_est: int
    total_bytes: int
    table_bytes: int
    index_bytes: int


@dataclass(frozen=True)
class TableDbStats:
    """PostgreSQL catalog stats for one base table."""

    schema: str
    table: str
    rows_est: int
    total_bytes: int
    table_bytes: int
    index_bytes: int
    toast_bytes: int


@dataclass(frozen=True)
class DbStats:
    """Summary of PostgreSQL warehouse size and objects."""

    available: bool
    error: str = ""
    database: str = ""
    version: str = ""
    total_bytes: int = 0
    total_tables: int = 0
    total_views: int = 0
    total_matviews: int = 0
    total_rows_est: int = 0
    migrations_applied: int | None = None
    schemas: list[SchemaDbStats] = field(default_factory=list)
    largest_tables: list[TableDbStats] = field(default_factory=list)


@dataclass(frozen=True)
class MonthCommits:
    """Commit count for a single YYYY-MM month."""

    month: str
    commits: int


@dataclass(frozen=True)
class FileChurn:
    """Number of commits touching a tracked file."""

    relpath: str
    commits: int


@dataclass(frozen=True)
class GitStats:
    """Git history summary metrics."""

    available: bool
    total_commits: int = 0
    first_date: str = ""
    last_date: str = ""
    span_days: int = 0
    active_days: int = 0
    longest_streak_days: int = 0
    avg_per_active_day: float = 0.0
    busiest_weekday: str = ""
    busiest_hour: int = 0
    contributors: int = 0
    monthly_commits: list[MonthCommits] = field(default_factory=list)
    weekday_counts: list[tuple[str, int]] = field(default_factory=list)
    hour_counts: list[int] = field(default_factory=lambda: [0] * 24)
    top_churn_files: list[FileChurn] = field(default_factory=list)


@dataclass(frozen=True)
class ExcludedStats:
    """Counts of tracked files excluded from main code totals."""

    lockfiles: int
    lockfile_lines: int
    binary_files: int
    marker_files: int
    generated_files: int


@dataclass(frozen=True)
class RepoStatus:
    """Full snapshot rendered into the static HTML repo status page."""

    generated_at: str
    total_tracked_files: int
    counted_files: int
    total_lines: int
    blank_lines: int
    comment_lines: int
    code_lines: int
    languages: list[LanguageStats]
    areas: list[AreaStats]
    largest_files: list[FileEntry]
    python: PythonStats
    dbt: DbtStats
    excluded: ExcludedStats
    cli_scripts: int
    make_targets: int
    migration_files: int
    adr_count: int
    workflow_files: int
    checklist: list[ChecklistItem]
    artifacts: ArtifactStats
    db: DbStats
    git: GitStats


# --- Human-readable number formatters ---


def _fmt_int(value: int) -> str:
    """Format an integer with thousands separators."""
    return f"{value:,}"


def _fmt_pct(part: int, total: int) -> str:
    """Format ``part / total`` as a one-decimal percentage string."""
    if total <= 0:
        return "0.0%"
    return f"{(part / total) * 100:.1f}%"


def _fmt_bytes(num_bytes: int) -> str:
    """Format a byte count using base-1024 units (B, KB, MB, GB, TB)."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{value:.1f} TB"


def _fmt_ratio(numerator: int, denominator: int) -> str:
    """Format a ratio as ``N.NNx`` (for example test lines vs source lines)."""
    if denominator <= 0:
        return "0.00x"
    return f"{numerator / denominator:.2f}x"
