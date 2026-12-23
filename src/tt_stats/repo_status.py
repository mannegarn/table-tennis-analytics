"""Generate a self-contained static HTML repo status report in docs/repo-status.html."""

from __future__ import annotations

import argparse
import ast
import html
import io
import itertools
import re
import shutil
import subprocess
import tokenize
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger

logger = get_logger(__name__)

DEFAULT_OUTPUT_PATH = project_root() / "Guidance_files" / "repo-status.html"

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
    """Full snapshot rendered into docs/repo-status.html."""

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


def _fmt_int(value: int) -> str:
    return f"{value:,}"


def _fmt_pct(part: int, total: int) -> str:
    if total <= 0:
        return "0.0%"
    return f"{(part / total) * 100:.1f}%"


def _fmt_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{value:.1f} TB"


def _fmt_ratio(numerator: int, denominator: int) -> str:
    if denominator <= 0:
        return "0.00x"
    return f"{numerator / denominator:.2f}x"


def _classify_language(relpath: str) -> str:
    path = Path(relpath)
    if path.name in SPECIAL_FILENAMES:
        return SPECIAL_FILENAMES[path.name]
    if path.name.startswith(".env"):
        return "Config"
    return EXTENSION_LANGUAGES.get(path.suffix.lower(), "Other")


def _classify_area(relpath: str) -> str:
    parts = Path(relpath).parts
    if not parts:
        return "other"
    top = parts[0]
    if top in {"src", "dbt", "db", "app", "web", "tests", "docs", ".github"}:
        return top
    if len(parts) == 1 or top in {".devcontainer", ".streamlit", ".vscode"}:
        return "config"
    return "other"


def _is_lockfile(relpath: str) -> bool:
    return Path(relpath).name in LOCKFILE_NAMES


def _is_binary(relpath: str) -> bool:
    return Path(relpath).suffix.lower() in BINARY_EXTENSIONS


def _count_python_lines(text: str) -> tuple[int, int, int, int]:
    """Return (total, blank, comment, code) line counts for Python source."""
    lines = text.splitlines()
    total = len(lines)
    blank = sum(1 for line in lines if not line.strip())
    comment_line_nums: set[int] = set()
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                lineno = tok.start[0]
                if 1 <= lineno <= total and lines[lineno - 1].lstrip().startswith("#"):
                    comment_line_nums.add(lineno)
    except tokenize.TokenError:
        for idx, line in enumerate(lines, start=1):
            if line.lstrip().startswith("#"):
                comment_line_nums.add(idx)
    comment = len(comment_line_nums)
    code = max(total - blank - comment, 0)
    return total, blank, comment, code


def _count_generic_lines(text: str, language: str) -> tuple[int, int, int, int]:
    """Return (total, blank, comment, code) counts for non-Python text files."""
    lines = text.splitlines()
    total = len(lines)
    blank = 0
    comment = 0
    in_block = False
    block_end = ""

    for line in lines:
        stripped = line.strip()
        if not stripped:
            blank += 1
            continue

        if in_block:
            comment += 1
            if block_end in stripped:
                in_block = False
            continue

        if language == "SQL":
            if stripped.startswith("--") or stripped.startswith("{#"):
                comment += 1
                if stripped.startswith("{#") and "#}" not in stripped:
                    in_block = True
                    block_end = "#}"
            elif stripped.startswith("/*"):
                comment += 1
                if "*/" not in stripped:
                    in_block = True
                    block_end = "*/"
        elif language in {"TypeScript", "JavaScript", "CSS"}:
            if stripped.startswith("//"):
                comment += 1
            elif stripped.startswith("/*"):
                comment += 1
                if "*/" not in stripped:
                    in_block = True
                    block_end = "*/"
        elif language == "HTML":
            if stripped.startswith("<!--"):
                comment += 1
                if "-->" not in stripped:
                    in_block = True
                    block_end = "-->"
        elif language in {
            "YAML",
            "TOML",
            "Shell",
            "Makefile",
            "Dockerfile",
            "Config",
        } and stripped.startswith("#"):
            comment += 1

    code = max(total - blank - comment, 0)
    return total, blank, comment, code


def count_file_lines(text: str, language: str) -> tuple[int, int, int, int]:
    """Count total, blank, comment, and code lines for a text file."""
    if language == "Python":
        return _count_python_lines(text)
    return _count_generic_lines(text, language)


def _run_git(repo_root: Path, args: Sequence[str]) -> str | None:
    git_exe = shutil.which("git")
    if git_exe is None:
        return None
    try:
        result = subprocess.run(  # noqa: S603
            [git_exe, *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    return result.stdout


def _list_tracked_files(repo_root: Path) -> list[str]:
    output = _run_git(repo_root, ["ls-files", "-z"])
    if output is None:
        return []
    return [entry for entry in output.split("\0") if entry]


def _analyze_python_files(
    repo_root: Path,
    python_entries: Sequence[FileEntry],
) -> PythonStats:
    functions = 0
    async_functions = 0
    methods = 0
    classes = 0
    dataclasses = 0
    typed_return_defs = 0
    total_defs = 0
    func_lengths: list[int] = []
    all_funcs: list[FunctionEntry] = []
    test_files = 0
    test_functions = 0
    imports: Counter[str] = Counter()
    todo_count = 0
    source_code_lines = 0
    test_code_lines = 0

    for entry in python_entries:
        is_test = entry.area == "tests"
        if is_test:
            test_files += 1
            test_code_lines += entry.code_lines
        elif entry.area in {"src", "app"}:
            source_code_lines += entry.code_lines

        path = repo_root / entry.relpath
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        todo_count += len(TODO_RE.findall(source))

        try:
            tree = ast.parse(source, filename=entry.relpath)
        except SyntaxError:
            continue

        class_method_ids: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes += 1
                if any(_is_dataclass_decorator(dec) for dec in node.decorator_list):
                    dataclasses += 1
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        class_method_ids.add(id(item))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports[alias.name.split(".")[0]] += 1
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imports[node.module.split(".")[0]] += 1

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            total_defs += 1
            if node.returns is not None:
                typed_return_defs += 1
            if id(node) in class_method_ids:
                methods += 1
            elif isinstance(node, ast.AsyncFunctionDef):
                async_functions += 1
            else:
                functions += 1

            if is_test and node.name.startswith("test_"):
                test_functions += 1

            end_line = node.end_lineno or node.lineno
            line_count = max(end_line - node.lineno + 1, 1)
            func_lengths.append(line_count)
            if not is_test:
                all_funcs.append(
                    FunctionEntry(
                        name=node.name,
                        relpath=entry.relpath,
                        line_count=line_count,
                        start_line=node.lineno,
                    )
                )

    avg_func = (sum(func_lengths) / len(func_lengths)) if func_lengths else 0.0
    longest = sorted(all_funcs, key=lambda f: f.line_count, reverse=True)[:8]
    return PythonStats(
        files=len(python_entries),
        source_code_lines=source_code_lines,
        test_code_lines=test_code_lines,
        functions=functions,
        async_functions=async_functions,
        methods=methods,
        classes=classes,
        dataclasses=dataclasses,
        total_defs=total_defs,
        typed_return_defs=typed_return_defs,
        avg_func_lines=avg_func,
        longest_functions=longest,
        test_files=test_files,
        test_functions=test_functions,
        top_imports=imports.most_common(12),
        todo_count=todo_count,
    )


def _is_dataclass_decorator(decorator: ast.expr) -> bool:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Name):
        return target.id == "dataclass"
    if isinstance(target, ast.Attribute):
        return target.attr == "dataclass"
    return False


def _count_yaml_tests(obj: object) -> int:
    total = 0
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in ("data_tests", "tests") and isinstance(value, list):
                total += len(value)
            else:
                total += _count_yaml_tests(value)
    elif isinstance(obj, list):
        for item in obj:
            total += _count_yaml_tests(item)
    return total


def _collect_dbt_stats(repo_root: Path, tracked_files: Sequence[str]) -> DbtStats:
    staging_models = 0
    intermediate_models = 0
    marts_models = 0
    macros = 0
    singular_tests = 0
    yaml_files = 0
    generic_test_refs = 0
    source_folders: set[str] = set()

    yaml_mod: Any = None
    try:
        import yaml  # type: ignore[import-untyped]

        yaml_mod = yaml
    except ImportError:
        yaml_mod = None

    for relpath in tracked_files:
        if not relpath.startswith("dbt/"):
            continue
        parts = Path(relpath).parts
        suffix = Path(relpath).suffix.lower()

        if relpath.startswith("dbt/models/staging/") and suffix == ".sql":
            staging_models += 1
            if len(parts) >= 4:
                source_folders.add(parts[3])
        elif relpath.startswith("dbt/models/intermediate/") and suffix == ".sql":
            intermediate_models += 1
        elif relpath.startswith("dbt/models/marts/") and suffix == ".sql":
            marts_models += 1
        elif relpath.startswith("dbt/macros/") and suffix == ".sql":
            macros += 1
        elif relpath.startswith("dbt/tests/") and suffix == ".sql":
            singular_tests += 1

        if suffix in {".yml", ".yaml"}:
            yaml_files += 1
            if relpath.startswith("dbt/models/"):
                try:
                    content = (repo_root / relpath).read_text(
                        encoding="utf-8", errors="replace"
                    )
                except OSError:
                    continue
                if yaml_mod is not None:
                    try:
                        parsed = yaml_mod.safe_load(content)
                        generic_test_refs += _count_yaml_tests(parsed)
                        continue
                    except Exception:
                        logger.debug("Could not parse YAML %s", relpath)
                generic_test_refs += sum(
                    1
                    for line in content.splitlines()
                    if any(pat in line for pat in DBT_TEST_PATTERNS)
                )

    seeds_dir = repo_root / "dbt" / "seeds"
    local_seed_files = (
        sum(1 for p in seeds_dir.glob("*.csv") if p.is_file())
        if seeds_dir.exists()
        else 0
    )

    return DbtStats(
        staging_models=staging_models,
        intermediate_models=intermediate_models,
        marts_models=marts_models,
        macros=macros,
        singular_tests=singular_tests,
        yaml_files=yaml_files,
        generic_test_refs=generic_test_refs,
        local_seed_files=local_seed_files,
        source_folders=sorted(source_folders),
    )


def _count_cli_scripts(repo_root: Path) -> int:
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.exists():
        return 0
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return 0
    scripts = data.get("project", {}).get("scripts", {})
    return len(scripts) if isinstance(scripts, dict) else 0


def _count_make_targets(repo_root: Path) -> int:
    makefile = repo_root / "Makefile"
    if not makefile.exists():
        return 0
    try:
        lines = makefile.read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0
    targets: set[str] = set()
    for line in lines:
        match = MAKE_TARGET_RE.match(line)
        if match:
            targets.add(match.group(1))
    return len(targets)


def _build_checklist(
    repo_root: Path,
    tracked_files: Sequence[str],
    dbt_stats: DbtStats,
    py_stats: PythonStats,
    migration_files: int,
    adr_count: int,
    workflow_files: int,
) -> list[ChecklistItem]:
    tracked_set = set(tracked_files)
    lower_paths = {p.lower() for p in tracked_files}

    def has_any(keywords: tuple[str, ...]) -> bool:
        return any(kw in path for kw in keywords for path in lower_paths)

    has_precommit = ".pre-commit-config.yaml" in tracked_set
    has_ci = workflow_files > 0
    has_mypy_ruff_sqlfluff = all(
        name in tracked_set for name in ("pyproject.toml", ".sqlfluff")
    )
    has_streamlit = any(p.startswith("app/") and p.endswith(".py") for p in tracked_set)
    has_web = any(p.startswith("web/src/") and p.endswith(".ts") for p in tracked_set)
    has_integration = any(p.startswith("tests/integration/") for p in tracked_set)
    has_docker_compose = "docker-compose.yml" in tracked_set

    items: list[ChecklistItem] = [
        ChecklistItem(
            "Automated CI workflows",
            f"{workflow_files} workflow files in .github/workflows/",
            has_ci,
        ),
        ChecklistItem(
            "Linting, formatting, types & SQL lint",
            "ruff, mypy (strict defs), sqlfluff, pre-commit"
            if has_precommit and has_mypy_ruff_sqlfluff
            else "Config detected in repo root",
            has_precommit and has_mypy_ruff_sqlfluff,
        ),
        ChecklistItem(
            "Versioned SQL migrations",
            f"{migration_files} numbered files in db/migrations/",
            migration_files > 0,
        ),
        ChecklistItem(
            "Layered dbt warehouse + tests",
            f"{
                dbt_stats.staging_models
                + dbt_stats.intermediate_models
                + dbt_stats.marts_models
            }"
            f" models, {dbt_stats.singular_tests} singular SQL tests, "
            f"{len(dbt_stats.source_folders)} sources",
            dbt_stats.marts_models > 0,
        ),
        ChecklistItem(
            "Automated test suites",
            f"{py_stats.test_functions} Python test functions"
            + (" (unit + integration)" if has_integration else " (unit)"),
            py_stats.test_functions > 0,
        ),
        ChecklistItem(
            "Architecture Decision Records (ADRs)",
            f"{adr_count} ADRs in docs/adr/",
            adr_count > 0,
        ),
        ChecklistItem(
            "Dual front ends",
            "Streamlit dashboard (app/) + static TypeScript demo (web/)",
            has_streamlit and has_web,
        ),
        ChecklistItem(
            "Local containerised database",
            "docker-compose.yml runs PostgreSQL locally",
            has_docker_compose,
        ),
        ChecklistItem(
            "Workflow orchestrator / scheduler",
            "No Dagster, Airflow, or Prefect detected in tracked files",
            has_any(("dagster", "airflow", "prefect")),
        ),
        ChecklistItem(
            "Remote app hosting / autoscaling",
            "No Terraform, Kubernetes, or Helm configs detected",
            has_any(("terraform", "kubernetes", "k8s/", "helm/")),
        ),
        ChecklistItem(
            "Observability stack (metrics / alerts)",
            "Local health-report Markdown only; no Sentry/Prometheus/Grafana",
            has_any(("prometheus", "grafana", "sentry", "opentelemetry")),
        ),
        ChecklistItem(
            "User auth & multi-tenancy",
            "Public read-only dashboards; no login or RBAC backend",
            has_any(("oauth", "keycloak", "auth_service")),
        ),
        ChecklistItem(
            "Replicated HA database & backups",
            "Single local Postgres instance (manual/Drive backup workflow)",
            has_any(("pgbackrest", "patroni", "wal-g")),
        ),
    ]
    _ = repo_root
    return items


def _collect_artifact_stats(repo_root: Path) -> ArtifactStats:
    parquet_dir = repo_root / "app" / "data"
    parquet_files = 0
    parquet_rows = 0
    parquet_bytes = 0
    if parquet_dir.exists():
        pyarrow_parquet: Any = None
        try:
            import pyarrow.parquet as pq  # type: ignore[import-untyped]

            pyarrow_parquet = pq
        except ImportError:
            pyarrow_parquet = None
        for path in sorted(parquet_dir.glob("*.parquet")):
            if not path.is_file():
                continue
            parquet_files += 1
            parquet_bytes += path.stat().st_size
            if pyarrow_parquet is not None:
                try:
                    parquet_rows += int(pyarrow_parquet.read_metadata(path).num_rows)
                except Exception:
                    logger.debug("Could not read Parquet metadata for %s", path)

    web_data_dir = repo_root / "web" / "public" / "data"
    web_json_files = 0
    web_json_bytes = 0
    if web_data_dir.exists():
        for path in web_data_dir.rglob("*.json"):
            if path.is_file():
                web_json_files += 1
                web_json_bytes += path.stat().st_size

    return ArtifactStats(
        parquet_files=parquet_files,
        parquet_rows=parquet_rows,
        parquet_bytes=parquet_bytes,
        web_json_files=web_json_files,
        web_json_bytes=web_json_bytes,
    )


def _schema_layer(schema_name: str) -> str:
    for prefix, layer in SCHEMA_LAYERS.items():
        if schema_name.startswith(prefix):
            return layer
    return "other"


def collect_db_stats_from_connection(conn: Connection[Any]) -> DbStats:
    """Query read-only PostgreSQL catalog statistics."""
    info_row = conn.execute(
        """
        SELECT
            current_database() AS database_name,
            current_setting('server_version') AS server_version,
            pg_database_size(current_database())::bigint AS total_bytes
        """
    ).fetchone()
    if info_row is None:
        return DbStats(available=False, error="No database metadata returned")

    migrations_applied: int | None = None
    has_schema_version = conn.execute(
        """
        SELECT to_regclass('public.schema_version') IS NOT NULL AS exists
        """
    ).fetchone()
    if has_schema_version and has_schema_version["exists"]:
        mig_row = conn.execute(
            "SELECT count(*)::bigint AS cnt FROM public.schema_version"
        ).fetchone()
        if mig_row is not None:
            migrations_applied = int(mig_row["cnt"])

    schema_rows = conn.execute(
        """
        SELECT
            n.nspname AS schema_name,
            count(*) FILTER (WHERE c.relkind IN ('r', 'p'))::bigint AS tables,
            count(*) FILTER (WHERE c.relkind = 'v')::bigint AS views,
            count(*) FILTER (WHERE c.relkind = 'm')::bigint AS matviews,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm') THEN
                            COALESCE(
                                NULLIF(s.n_live_tup, 0),
                                GREATEST(c.reltuples, 0)::bigint
                            )
                        ELSE 0
                    END
                ),
                0
            )::bigint AS rows_est,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm')
                        THEN pg_total_relation_size(c.oid)
                        ELSE 0
                    END
                ),
                0
            )::bigint AS total_bytes,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm')
                        THEN pg_relation_size(c.oid)
                        ELSE 0
                    END
                ),
                0
            )::bigint AS table_bytes,
            COALESCE(
                sum(
                    CASE
                        WHEN c.relkind IN ('r', 'p', 'm')
                        THEN pg_indexes_size(c.oid)
                        ELSE 0
                    END
                ),
                0
            )::bigint AS index_bytes
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables AS s ON s.relid = c.oid
        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg_toast%'
          AND n.nspname NOT LIKE 'pg_temp%'
          AND c.relkind IN ('r', 'p', 'v', 'm')
        GROUP BY n.nspname
        ORDER BY total_bytes DESC, n.nspname ASC
        """
    ).fetchall()

    schemas = [
        SchemaDbStats(
            schema=str(r["schema_name"]),
            layer=_schema_layer(str(r["schema_name"])),
            tables=int(r["tables"]),
            views=int(r["views"]),
            matviews=int(r["matviews"]),
            rows_est=int(r["rows_est"]),
            total_bytes=int(r["total_bytes"]),
            table_bytes=int(r["table_bytes"]),
            index_bytes=int(r["index_bytes"]),
        )
        for r in schema_rows
    ]

    table_rows = conn.execute(
        """
        SELECT
            n.nspname AS schema_name,
            c.relname AS table_name,
            COALESCE(
                NULLIF(s.n_live_tup, 0),
                GREATEST(c.reltuples, 0)::bigint
            )::bigint AS rows_est,
            pg_total_relation_size(c.oid)::bigint AS total_bytes,
            pg_relation_size(c.oid)::bigint AS table_bytes,
            pg_indexes_size(c.oid)::bigint AS index_bytes,
            GREATEST(
                pg_total_relation_size(c.oid)
                - pg_relation_size(c.oid)
                - pg_indexes_size(c.oid),
                0
            )::bigint AS toast_bytes
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        LEFT JOIN pg_stat_user_tables AS s ON s.relid = c.oid
        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND n.nspname NOT LIKE 'pg_toast%'
          AND n.nspname NOT LIKE 'pg_temp%'
          AND c.relkind IN ('r', 'p', 'm')
        ORDER BY total_bytes DESC
        LIMIT 15
        """
    ).fetchall()

    largest_tables = [
        TableDbStats(
            schema=str(r["schema_name"]),
            table=str(r["table_name"]),
            rows_est=int(r["rows_est"]),
            total_bytes=int(r["total_bytes"]),
            table_bytes=int(r["table_bytes"]),
            index_bytes=int(r["index_bytes"]),
            toast_bytes=int(r["toast_bytes"]),
        )
        for r in table_rows
    ]

    return DbStats(
        available=True,
        database=str(info_row["database_name"]),
        version=str(info_row["server_version"]),
        total_bytes=int(info_row["total_bytes"]),
        total_tables=sum(s.tables for s in schemas),
        total_views=sum(s.views for s in schemas),
        total_matviews=sum(s.matviews for s in schemas),
        total_rows_est=sum(s.rows_est for s in schemas),
        migrations_applied=migrations_applied,
        schemas=schemas,
        largest_tables=largest_tables,
    )


def _collect_db_stats(*, skip_db: bool) -> DbStats:
    if skip_db:
        return DbStats(available=False, error="Skipped via --skip-db")
    try:
        with get_connection() as conn:
            return collect_db_stats_from_connection(conn)
    except Exception as exc:
        logger.warning("Database stats unavailable: %s", exc)
        return DbStats(available=False, error="PostgreSQL is not reachable")


def _compute_longest_streak(days: Sequence[date]) -> int:
    if not days:
        return 0
    unique_days = sorted(set(days))
    longest = 1
    current = 1
    for prev, curr in itertools.pairwise(unique_days):
        if curr - prev == timedelta(days=1):
            current += 1
            longest = max(longest, current)
        else:
            current = 1
    return longest


def _collect_git_stats(repo_root: Path) -> GitStats:
    raw = _run_git(repo_root, ["log", "--format=%aI\t%aE"])
    if raw is None or not raw.strip():
        return GitStats(available=False)

    dates: list[date] = []
    month_counts: Counter[str] = Counter()
    weekday_counter: Counter[int] = Counter()
    hour_counts = [0] * 24
    emails: set[str] = set()

    for line in raw.splitlines():
        parts = line.split("\t", 1)
        if not parts[0]:
            continue
        try:
            dt = datetime.fromisoformat(parts[0])
        except ValueError:
            continue
        d = dt.date()
        dates.append(d)
        month_counts[f"{d.year:04d}-{d.month:02d}"] += 1
        weekday_counter[d.weekday()] += 1
        hour_counts[dt.hour] += 1
        if len(parts) == 2 and parts[1]:
            emails.add(parts[1].lower())

    if not dates:
        return GitStats(available=False)

    total_commits = len(dates)
    first_dt = min(dates)
    last_dt = max(dates)
    span_days = (last_dt - first_dt).days + 1
    active_days = len(set(dates))
    longest_streak = _compute_longest_streak(dates)
    weekday_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    weekday_counts = [
        (name, weekday_counter[i]) for i, name in enumerate(weekday_names)
    ]
    busiest_weekday = max(weekday_counts, key=lambda pair: pair[1])[0]
    busiest_hour = max(range(24), key=lambda h: hour_counts[h])

    # Build contiguous monthly series from first commit month to last commit month.
    monthly_commits: list[MonthCommits] = []
    y, m = first_dt.year, first_dt.month
    while (y, m) <= (last_dt.year, last_dt.month):
        key = f"{y:04d}-{m:02d}"
        monthly_commits.append(MonthCommits(month=key, commits=month_counts[key]))
        m += 1
        if m > 12:
            m = 1
            y += 1

    churn_raw = _run_git(repo_root, ["log", "--format=", "--name-only"])
    churn_counter: Counter[str] = Counter()
    if churn_raw:
        for line in churn_raw.splitlines():
            path = line.strip()
            if path and path not in GENERATED_RELPATHS and not _is_lockfile(path):
                churn_counter[path] += 1
    top_churn = [
        FileChurn(relpath=path, commits=count)
        for path, count in churn_counter.most_common(10)
    ]

    return GitStats(
        available=True,
        total_commits=total_commits,
        first_date=first_dt.isoformat(),
        last_date=last_dt.isoformat(),
        span_days=span_days,
        active_days=active_days,
        longest_streak_days=longest_streak,
        avg_per_active_day=total_commits / active_days if active_days else 0.0,
        busiest_weekday=busiest_weekday,
        busiest_hour=busiest_hour,
        contributors=len(emails),
        monthly_commits=monthly_commits,
        weekday_counts=weekday_counts,
        hour_counts=hour_counts,
        top_churn_files=top_churn,
    )


def collect_repo_status(repo_root: Path, *, skip_db: bool = False) -> RepoStatus:
    """Gather all repository, Python, dbt, artifact, git, and database metrics."""
    tracked_files = _list_tracked_files(repo_root)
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
        total, blank, comment, code = count_file_lines(text, language)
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

    lang_acc: dict[str, list[int]] = {}
    for entry in entries:
        bucket = lang_acc.setdefault(entry.language, [0, 0, 0, 0, 0])
        bucket[0] += 1
        bucket[1] += entry.total_lines
        bucket[2] += entry.blank_lines
        bucket[3] += entry.comment_lines
        bucket[4] += entry.code_lines
    languages = sorted(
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

    area_desc = dict(AREA_META)
    area_acc: dict[str, list[int]] = {}
    for entry in entries:
        bucket = area_acc.setdefault(entry.area, [0, 0, 0])
        bucket[0] += 1
        bucket[1] += entry.total_lines
        bucket[2] += entry.code_lines
    areas = sorted(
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

    largest_files = sorted(
        (e for e in entries if e.area in {"src", "app", "web", "dbt", "db"}),
        key=lambda e: e.code_lines,
        reverse=True,
    )[:10]

    py_stats = _analyze_python_files(repo_root, python_entries)
    dbt_stats = _collect_dbt_stats(repo_root, tracked_files)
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
    cli_scripts = _count_cli_scripts(repo_root)
    make_targets = _count_make_targets(repo_root)
    checklist = _build_checklist(
        repo_root,
        tracked_files,
        dbt_stats,
        py_stats,
        migration_files,
        adr_count,
        workflow_files,
    )
    artifacts = _collect_artifact_stats(repo_root)
    db_stats = _collect_db_stats(skip_db=skip_db)
    git_stats = _collect_git_stats(repo_root)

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


def _esc(value: str) -> str:
    return html.escape(value, quote=True)


def _render_card(label: str, value: str, sub: str) -> str:
    return (
        '<div class="card">'
        f'<div class="card-label">{_esc(label)}</div>'
        f'<div class="card-value">{_esc(value)}</div>'
        f'<div class="card-sub">{_esc(sub)}</div>'
        "</div>"
    )


def _render_bar_row(
    label: str,
    value_label: str,
    pct: float,
    color: str,
    sub: str = "",
) -> str:
    width = max(min(pct, 100.0), 0.5 if pct > 0 else 0.0)
    sub_html = f'<span class="bar-sub">{_esc(sub)}</span>' if sub else ""
    return (
        '<div class="bar-row">'
        f'<div class="bar-meta"><span class="bar-name">{_esc(label)}{sub_html}</span>'
        f'<span class="bar-val">{_esc(value_label)}</span></div>'
        '<div class="bar-track">'
        f'<div class="bar-fill" style="width:{width:.2f}%;background:{color}"></div>'
        "</div></div>"
    )


def _render_stacked_language_bar(status: RepoStatus) -> str:
    segments: list[str] = []
    legend: list[str] = []
    total = max(status.code_lines, 1)
    for lang in status.languages:
        pct = (lang.code_lines / total) * 100
        if pct < 0.4:
            continue
        color = LANGUAGE_COLORS.get(lang.language, "#8b949e")
        title = f"{lang.language}: {_fmt_int(lang.code_lines)} code lines ({pct:.1f}%)"
        segments.append(
            f'<div class="stack-seg" style="width:{pct:.2f}%;background:{color}"'
            f' title="{_esc(title)}"></div>'
        )
        legend.append(
            '<span class="legend-item">'
            f'<i class="swatch" style="background:{color}"></i>'
            f"{_esc(lang.language)} <strong>{pct:.1f}%</strong></span>"
        )
    return (
        f'<div class="stack-bar">{"".join(segments)}</div>'
        f'<div class="legend">{"".join(legend)}</div>'
    )


def _render_svg_bar_chart(
    items: Sequence[tuple[str, int]],
    *,
    width: int = 640,
    height: int = 180,
    color: str = "#3178c6",
    label_every: int = 1,
    aria_label: str = "Bar chart",
) -> str:
    if not items:
        return '<p class="muted">No data.</p>'
    pad_l, pad_r, pad_t, pad_b = 34, 10, 18, 28
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    max_val = max((v for _, v in items), default=1) or 1
    n = len(items)
    slot = plot_w / n
    bar_w = max(slot * 0.68, 2.0)

    bars: list[str] = []
    for idx, (label, val) in enumerate(items):
        x = pad_l + idx * slot + (slot - bar_w) / 2
        h = (val / max_val) * plot_h
        y = pad_t + plot_h - h
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{h:.1f}"'
            f' rx="3" fill="{color}"><title>{_esc(label)}: {val}</title></rect>'
        )
        if val > 0 and n <= 12:
            bars.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{max(y - 4, 11):.1f}"'
                f' class="svg-val">{val}</text>'
            )
        if idx % label_every == 0 or idx == n - 1:
            bars.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{height - 8}"'
                f' class="svg-lbl">{_esc(label)}</text>'
            )

    axis = (
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}"'
        f' y2="{pad_t + plot_h}" class="svg-axis" />'
        f'<text x="{pad_l - 6}" y="{pad_t + 4}" class="svg-y">{max_val}</text>'
        f'<text x="{pad_l - 6}" y="{pad_t + plot_h}" class="svg-y">0</text>'
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart"'
        f' role="img" aria-label="{_esc(aria_label)}">'
        f"{axis}{''.join(bars)}</svg>"
    )


def _render_scale_section(status: RepoStatus) -> str:
    present_rows = []
    missing_rows = []
    for item in status.checklist:
        li = (
            "<li>"
            f'<span class="badge {"badge-yes" if item.present else "badge-no"}">'
            f"{'Built' if item.present else 'Not yet'}</span>"
            f"<div><strong>{_esc(item.label)}</strong>"
            f'<div class="muted small">{_esc(item.detail)}</div></div>'
            "</li>"
        )
        if item.present:
            present_rows.append(li)
        else:
            missing_rows.append(li)

    dbt_total = (
        status.dbt.staging_models
        + status.dbt.intermediate_models
        + status.dbt.marts_models
    )
    context_blurb = (
        f"This repo has {_fmt_int(status.code_lines)} lines of non-blank code "
        f"across {status.counted_files} tracked text files, "
        f"{dbt_total} dbt models, {status.migration_files} SQL migrations, "
        f"{status.cli_scripts} CLI commands, and "
        f"{_fmt_int(status.python.test_functions)} Python test functions. "
        "By scope and discipline, it sits solidly in serious solo/portfolio "
        "data-platform territory: larger and much better tested than a typical "
        "weekend script, while intentionally simpler than a multi-team cloud SaaS."
    )
    return (
        "<section>"
        "<h2>Scale check: home project vs production system</h2>"
        f'<p class="lead">{_esc(context_blurb)}</p>'
        '<div class="two-col">'
        '<div class="panel"><h3>What this repo actually has</h3>'
        f'<ul class="checklist">{"".join(present_rows)}</ul></div>'
        '<div class="panel"><h3>Not built yet (typical of big production systems)</h3>'
        f'<ul class="checklist">{"".join(missing_rows)}</ul></div>'
        "</div></section>"
    )


def _render_db_section(db: DbStats, artifacts: ArtifactStats) -> str:
    pq_sub = (
        f"{_fmt_int(artifacts.parquet_rows)} rows · "
        f"{_fmt_bytes(artifacts.parquet_bytes)}"
    )
    pq_card = _render_card(
        "Parquet files (app/data)", _fmt_int(artifacts.parquet_files), pq_sub
    )
    json_card = _render_card(
        "Web JSON (web/public/data)",
        _fmt_int(artifacts.web_json_files),
        _fmt_bytes(artifacts.web_json_bytes),
    )
    artifact_card = (
        '<div class="panel artifact-strip">'
        "<h3>Exported snapshots on disk (read by front ends)</h3>"
        f'<div class="mini-grid">{pq_card}{json_card}</div></div>'
    )
    if not db.available:
        return (
            "<section><h2>Database footprint (PostgreSQL)</h2>"
            f'<div class="notice">Database stats unavailable: {_esc(db.error)}. '
            "Start Docker Postgres and re-run <code>make repo-status</code> "
            "to include table and row counts.</div>"
            f"{artifact_card}</section>"
        )

    mig_sub = (
        f"{db.migrations_applied} migrations applied"
        if db.migrations_applied is not None
        else "catalog snapshot"
    )
    db_size_card = _render_card(
        "Database size",
        _fmt_bytes(db.total_bytes),
        f"{db.database} · Postgres {db.version}",
    )
    tables_card = _render_card(
        "Tables",
        _fmt_int(db.total_tables),
        f"{db.total_views} views · {db.total_matviews} matviews",
    )
    rows_card = _render_card(
        "Estimated rows",
        _fmt_int(db.total_rows_est),
        "from pg_stat_user_tables / pg_class",
    )
    schemas_card = _render_card("Schemas", _fmt_int(len(db.schemas)), mig_sub)
    cards = (
        f'<div class="cards">{db_size_card}{tables_card}{rows_card}{schemas_card}</div>'
    )

    schema_rows = []
    max_schema_bytes = max((s.total_bytes for s in db.schemas), default=1) or 1
    schema_bars = []
    for s in db.schemas:
        pct = (s.total_bytes / max_schema_bytes) * 100
        schema_bars.append(
            _render_bar_row(
                s.schema,
                f"{_fmt_bytes(s.total_bytes)} · {_fmt_int(s.rows_est)} rows",
                pct,
                _layer_color(s.layer),
                sub=f" · {s.layer}",
            )
        )
        schema_rows.append(
            "<tr>"
            f"<td><code>{_esc(s.schema)}</code></td>"
            f"<td>{_esc(s.layer)}</td>"
            f'<td class="num">{s.tables}</td>'
            f'<td class="num">{s.views}</td>'
            f'<td class="num">{_fmt_int(s.rows_est)}</td>'
            f'<td class="num">{_fmt_bytes(s.table_bytes)}</td>'
            f'<td class="num">{_fmt_bytes(s.index_bytes)}</td>'
            f'<td class="num"><strong>{_fmt_bytes(s.total_bytes)}</strong></td>'
            "</tr>"
        )

    table_rows = []
    for t in db.largest_tables:
        idx_share = _fmt_pct(t.index_bytes, t.total_bytes)
        table_rows.append(
            "<tr>"
            f"<td><code>{_esc(t.schema)}.{_esc(t.table)}</code></td>"
            f'<td class="num">{_fmt_int(t.rows_est)}</td>'
            f'<td class="num">{_fmt_bytes(t.table_bytes)}</td>'
            f'<td class="num">{_fmt_bytes(t.index_bytes)} ({idx_share})</td>'
            f'<td class="num">{_fmt_bytes(t.toast_bytes)}</td>'
            f'<td class="num"><strong>{_fmt_bytes(t.total_bytes)}</strong></td>'
            "</tr>"
        )

    return (
        "<section>"
        "<h2>Database footprint (PostgreSQL)</h2>"
        '<p class="muted small">Row counts are catalog estimates '
        "(<code>pg_stat_user_tables</code> / <code>pg_class</code>) for instant "
        "read-only reporting. Exact coverage counts live in "
        "<code>docs/data-summary.md</code>.</p>"
        f"{cards}"
        f'<div class="panel"><h3>Size by schema</h3>{"".join(schema_bars)}</div>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>Schema</th><th>Layer</th><th class='num'>Tables</th>"
        "<th class='num'>Views</th><th class='num'>Rows (est.)</th>"
        "<th class='num'>Heap</th><th class='num'>Indexes</th>"
        "<th class='num'>Total</th></tr></thead>"
        f"<tbody>{''.join(schema_rows)}</tbody></table></div>"
        '<div class="panel"><h3>Top 15 largest tables</h3>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>Table</th><th class='num'>Rows (est.)</th><th class='num'>Heap</th>"
        "<th class='num'>Indexes</th><th class='num'>TOAST</th>"
        "<th class='num'>Total</th></tr></thead>"
        f"<tbody>{''.join(table_rows)}</tbody></table></div></div>"
        f"{artifact_card}"
        "</section>"
    )


def _layer_color(layer: str) -> str:
    return {
        "ingest": "#e38c00",
        "staging": "#3178c6",
        "intermediate": "#663399",
        "marts": "#2da44e",
        "analytics": "#cf222e",
        "seeds": "#8b949e",
        "system": "#6e7781",
    }.get(layer, "#8b949e")


def _render_git_section(git: GitStats) -> str:
    if not git.available:
        return (
            "<section><h2>Git history &amp; momentum</h2>"
            '<div class="notice">Git history is unavailable (shallow clone or '
            "no commits found).</div></section>"
        )

    commits_card = _render_card(
        "Commits",
        _fmt_int(git.total_commits),
        f"{git.first_date} to {git.last_date}",
    )
    age_card = _render_card(
        "Repo age",
        f"{git.span_days} days",
        f"{git.active_days} active coding days",
    )
    streak_card = _render_card(
        "Longest streak",
        f"{git.longest_streak_days} days",
        f"{git.avg_per_active_day:.1f} commits / active day",
    )
    rhythm_card = _render_card(
        "Peak rhythm",
        git.busiest_weekday,
        f"most commits around {git.busiest_hour:02d}:00",
    )
    cards = (
        f'<div class="cards">{commits_card}{age_card}{streak_card}{rhythm_card}</div>'
    )

    monthly_items = [(m.month[2:], m.commits) for m in git.monthly_commits]
    monthly_svg = _render_svg_bar_chart(
        monthly_items,
        width=640,
        height=175,
        color="#2da44e",
        label_every=max(len(monthly_items) // 8, 1),
        aria_label="Commits per month",
    )
    weekday_svg = _render_svg_bar_chart(
        git.weekday_counts,
        width=320,
        height=165,
        color="#3178c6",
        aria_label="Commits by weekday",
    )
    hour_items = [(f"{h:02d}", count) for h, count in enumerate(git.hour_counts)]
    hour_svg = _render_svg_bar_chart(
        hour_items,
        width=480,
        height=165,
        color="#e38c00",
        label_every=3,
        aria_label="Commits by hour of day",
    )

    churn_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(c.relpath)}</code></td>"
        f'<td class="num">{c.commits}</td>'
        "</tr>"
        for c in git.top_churn_files
    )

    return (
        "<section>"
        "<h2>Git history &amp; momentum</h2>"
        f"{cards}"
        f'<div class="panel"><h3>Commits per month</h3>{monthly_svg}</div>'
        '<div class="two-col">'
        f'<div class="panel"><h3>Commits by weekday</h3>{weekday_svg}</div>'
        f'<div class="panel"><h3>Commits by hour (author timezone)</h3>{hour_svg}</div>'
        "</div>"
        '<div class="panel"><h3>Top 10 most-changed files (churn)</h3>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>File</th><th class='num'>Commits</th></tr></thead>"
        f"<tbody>{churn_rows}</tbody></table></div></div>"
        "</section>"
    )


def render_html(status: RepoStatus) -> str:
    """Render a RepoStatus snapshot into one self-contained HTML document."""
    py = status.python
    dbt = status.dbt
    dbt_models = dbt.staging_models + dbt.intermediate_models + dbt.marts_models
    test_ratio = _fmt_ratio(py.test_code_lines, py.source_code_lines)
    typed_pct = _fmt_pct(py.typed_return_defs, py.total_defs)

    top_card_items = [
        _render_card(
            "Lines of code",
            _fmt_int(status.code_lines),
            f"{_fmt_int(status.total_lines)} total incl. blanks & comments",
        ),
        _render_card(
            "Tracked text files",
            _fmt_int(status.counted_files),
            f"{len(status.languages)} languages · {status.total_tracked_files} tracked",
        ),
        _render_card(
            "Python defs",
            _fmt_int(py.total_defs),
            f"{py.classes} classes · {typed_pct} return-typed",
        ),
        _render_card(
            "dbt models",
            _fmt_int(dbt_models),
            f"{dbt.staging_models} stg · {dbt.intermediate_models} int "
            f"· {dbt.marts_models} mart",
        ),
        _render_card(
            "Tests & ratio",
            _fmt_int(py.test_functions),
            f"{test_ratio} test/src lines · {dbt.singular_tests} SQL tests",
        ),
        _render_card(
            "CLI & schema",
            _fmt_int(status.cli_scripts),
            f"{status.make_targets} make targets · {status.migration_files} migrations",
        ),
    ]
    top_cards = f'<div class="cards">{"".join(top_card_items)}</div>'

    lang_rows = "".join(
        "<tr>"
        f'<td><i class="swatch" style="background:'
        f'{LANGUAGE_COLORS.get(lang.language, "#8b949e")}"></i>'
        f"{_esc(lang.language)}</td>"
        f'<td class="num">{lang.files}</td>'
        f'<td class="num">{_fmt_int(lang.total_lines)}</td>'
        f'<td class="num">{_fmt_int(lang.blank_lines)}</td>'
        f'<td class="num">{_fmt_int(lang.comment_lines)}</td>'
        f'<td class="num"><strong>{_fmt_int(lang.code_lines)}</strong></td>'
        f'<td class="num">{_fmt_pct(lang.code_lines, status.code_lines)}</td>'
        "</tr>"
        for lang in status.languages
    )

    max_area_code = max((a.code_lines for a in status.areas), default=1) or 1
    area_bars = "".join(
        _render_bar_row(
            a.area,
            f"{_fmt_int(a.code_lines)} lines · {a.files} files",
            (a.code_lines / max_area_code) * 100,
            "#3178c6",
            sub=f" · {a.description}" if a.description else "",
        )
        for a in status.areas
    )

    largest_file_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(f.relpath)}</code></td>"
        f"<td>{_esc(f.language)}</td>"
        f'<td class="num">{_fmt_int(f.code_lines)}</td>'
        f'<td class="num">{_fmt_int(f.total_lines)}</td>'
        "</tr>"
        for f in status.largest_files
    )

    longest_fn_rows = "".join(
        "<tr>"
        f"<td><code>{_esc(fn.name)}()</code></td>"
        f"<td><code>{_esc(fn.relpath)}:{fn.start_line}</code></td>"
        f'<td class="num">{fn.line_count}</td>'
        "</tr>"
        for fn in py.longest_functions
    )

    import_pills = "".join(
        f'<span class="pill">{_esc(name)} <strong>{count}</strong></span>'
        for name, count in py.top_imports
    )

    excluded_note = (
        f"Excluded from code totals: {status.excluded.lockfiles} lockfiles "
        f"({_fmt_int(status.excluded.lockfile_lines)} lines), "
        f"{status.excluded.binary_files} binary assets, "
        f"{status.excluded.marker_files} empty marker files (.gitkeep, py.typed), "
        f"and {status.excluded.generated_files} generated report file(s). "
        "Private folders (such as Guidance_files/) and local dbt seeds are "
        "not tracked in git and are not read."
    )

    sources_sub = (
        ", ".join(dbt.source_folders) + f" · {dbt.local_seed_files} local CSV seeds"
    )
    dbt_summary_cards = (
        '<div class="mini-grid">'
        f"{_render_card('Macros', _fmt_int(dbt.macros), 'shared Jinja SQL helpers')}"
        + _render_card(
            "Singular SQL tests", _fmt_int(dbt.singular_tests), "dbt/tests/*.sql"
        )
        + _render_card(
            "YAML data tests",
            _fmt_int(dbt.generic_test_refs),
            f"parsed across {dbt.yaml_files} YAML files",
        )
        + _render_card(
            "Sources & seeds", _fmt_int(len(dbt.source_folders)), sources_sub
        )
        + "</div>"
    )

    py_cards = (
        '<div class="mini-grid">'
        + _render_card(
            "Functions / methods",
            _fmt_int(py.total_defs),
            f"{py.functions} fn · {py.async_functions} async · {py.methods} methods",
        )
        + _render_card("Classes", _fmt_int(py.classes), f"{py.dataclasses} dataclasses")
        + _render_card(
            "Avg def length",
            f"{py.avg_func_lines:.1f} lines",
            f"{typed_pct} have return annotations",
        )
        + _render_card(
            "TODO / FIXME",
            _fmt_int(py.todo_count),
            f"{py.test_files} test files · {py.test_functions} test_* defs",
        )
        + "</div>"
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PingPongStats Repo Status</title>
<style>
  :root {{
    color-scheme: light dark;
    --bg: #f6f8fa;
    --surface: #ffffff;
    --border: #d0d7de;
    --text: #1f2328;
    --muted: #656d76;
    --accent: #0969da;
    --yes-bg: #dafbe1;
    --yes-fg: #116329;
    --no-bg: #eaeef2;
    --no-fg: #57606a;
    --notice-bg: #fff8c5;
    --notice-border: #d4a72c;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0d1117;
      --surface: #161b22;
      --border: #30363d;
      --text: #e6edf3;
      --muted: #8b949e;
      --accent: #58a6ff;
      --yes-bg: #12261e;
      --yes-fg: #3fb950;
      --no-bg: #21262d;
      --no-fg: #8b949e;
      --notice-bg: #272115;
      --notice-border: #9e6a03;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }}
  .wrap {{
    max-width: 1120px;
    margin: 0 auto;
    padding: 32px 20px 64px;
  }}
  header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px 16px;
    margin-bottom: 20px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}
  h1 {{ margin: 0; font-size: 1.75rem; letter-spacing: -0.02em; }}
  h2 {{ margin: 36px 0 12px; font-size: 1.25rem; letter-spacing: -0.01em; }}
  h3 {{ margin: 0 0 12px; font-size: 0.98rem; color: var(--text); }}
  .lead {{ margin: 0 0 14px; color: var(--text); max-width: 78ch; }}
  .muted {{ color: var(--muted); }}
  .small {{ font-size: 0.85rem; }}
  .cards {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px;
    margin: 14px 0 18px;
  }}
  .mini-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px;
  }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }}
  .card-label {{
    font-size: 0.78rem;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }}
  .card-value {{
    font-size: 1.55rem;
    font-weight: 700;
    margin: 4px 0 2px;
    font-variant-numeric: tabular-nums;
  }}
  .card-sub {{ font-size: 0.8rem; color: var(--muted); }}
  .panel {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px 18px;
    margin: 14px 0;
  }}
  .artifact-strip {{ margin-top: 14px; }}
  .two-col {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 14px;
  }}
  .stack-bar {{
    display: flex;
    height: 14px;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid var(--border);
    background: var(--bg);
  }}
  .stack-seg {{ height: 100%; }}
  .legend {{
    display: flex;
    flex-wrap: wrap;
    gap: 8px 14px;
    margin-top: 10px;
    font-size: 0.84rem;
  }}
  .legend-item {{ display: inline-flex; align-items: center; gap: 6px; }}
  .swatch {{
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 3px;
    margin-right: 6px;
    vertical-align: middle;
  }}
  .legend-item .swatch {{ margin-right: 0; }}
  .bar-row {{ margin: 10px 0; }}
  .bar-meta {{
    display: flex;
    justify-content: space-between;
    gap: 10px;
    font-size: 0.88rem;
    margin-bottom: 4px;
  }}
  .bar-name {{ font-weight: 600; }}
  .bar-sub {{ font-weight: 400; color: var(--muted); font-size: 0.82rem; }}
  .bar-val {{
    color: var(--muted);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }}
  .bar-track {{
    height: 8px;
    border-radius: 999px;
    background: var(--bg);
    overflow: hidden;
  }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .table-wrap {{
    overflow-x: auto;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    margin: 14px 0;
  }}
  .panel .table-wrap {{ border: 0; margin: 0; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{
    padding: 9px 12px;
    text-align: left;
    border-bottom: 1px solid var(--border);
  }}
  tr:last-child td {{ border-bottom: 0; }}
  th {{
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--muted);
  }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  code {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.83rem;
  }}
  .checklist {{ list-style: none; padding: 0; margin: 0; }}
  .checklist li {{
    display: flex;
    gap: 10px;
    align-items: flex-start;
    padding: 8px 0;
    border-bottom: 1px solid var(--border);
  }}
  .checklist li:last-child {{ border-bottom: 0; }}
  .badge {{
    flex: 0 0 auto;
    font-size: 0.72rem;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 999px;
    margin-top: 2px;
  }}
  .badge-yes {{ background: var(--yes-bg); color: var(--yes-fg); }}
  .badge-no {{ background: var(--no-bg); color: var(--no-fg); }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .pill {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 0.82rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }}
  .notice {{
    background: var(--notice-bg);
    border: 1px solid var(--notice-border);
    border-radius: 10px;
    padding: 12px 14px;
    font-size: 0.9rem;
  }}
  .chart {{ width: 100%; height: auto; display: block; }}
  .svg-axis {{ stroke: var(--border); stroke-width: 1; }}
  .svg-lbl, .svg-y, .svg-val {{
    fill: var(--muted);
    font-size: 10px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }}
  .svg-lbl, .svg-val {{ text-anchor: middle; }}
  .svg-y {{ text-anchor: end; }}
  footer {{
    margin-top: 40px;
    padding-top: 14px;
    border-top: 1px solid var(--border);
    font-size: 0.82rem;
    color: var(--muted);
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>PingPongStats Repo Status</h1>
      <div class="muted small">
        Curiosity snapshot of codebase scale, database footprint, and git history.
        Not a KPI.
      </div>
    </div>
    <div class="muted small">Generated {_esc(status.generated_at)}</div>
  </header>

  {top_cards}
  <div class="panel">
    <h3>Language mix (by code lines)</h3>
    {_render_stacked_language_bar(status)}
  </div>

  {_render_scale_section(status)}

  <section>
    <h2>Code by language</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Language</th>
            <th class="num">Files</th>
            <th class="num">Total</th>
            <th class="num">Blank</th>
            <th class="num">Comment</th>
            <th class="num">Code</th>
            <th class="num">Share</th>
          </tr>
        </thead>
        <tbody>{lang_rows}</tbody>
      </table>
    </div>
    <p class="muted small">{_esc(excluded_note)}</p>
  </section>

  <section>
    <h2>Code by pipeline area</h2>
    <div class="panel">{area_bars}</div>
    <div class="panel">
      <h3>dbt warehouse layout</h3>
      {dbt_summary_cards}
    </div>
  </section>

  <section>
    <h2>Python &amp; codebase anatomy</h2>
    {py_cards}
    <div class="two-col">
      <div class="panel">
        <h3>Largest source files (code lines)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>File</th>
                <th>Lang</th>
                <th class="num">Code</th>
                <th class="num">Total</th>
              </tr>
            </thead>
            <tbody>{largest_file_rows}</tbody>
          </table>
        </div>
      </div>
      <div class="panel">
        <h3>Longest Python defs (excl. tests)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Function</th><th>Location</th><th class="num">Lines</th></tr>
            </thead>
            <tbody>{longest_fn_rows}</tbody>
          </table>
        </div>
      </div>
    </div>
    <div class="panel">
      <h3>Most-imported top-level Python modules (import statements)</h3>
      <div class="pills">{import_pills}</div>
    </div>
  </section>

  {_render_db_section(status.db, status.artifacts)}
  {_render_git_section(status.git)}

  <footer>
    Regenerate anytime with <code>make repo-status</code>
    (or <code>uv run tt-repo-status --skip-db</code> when Docker Postgres is stopped).
    Only aggregate code, git, and catalog counts are included.
  </footer>
</div>
</body>
</html>
"""


def _build_parser() -> argparse.ArgumentParser:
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
    configure_logging()
    args = _build_parser().parse_args(argv)
    repo_root = project_root()
    status = collect_repo_status(repo_root, skip_db=args.skip_db)
    output_path: Path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_html(status), encoding="utf-8")
    logger.info("Repo status report written to %s", output_path)
    print(f"Repo status report written to {output_path}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
