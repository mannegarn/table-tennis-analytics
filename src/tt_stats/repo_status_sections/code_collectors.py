"""Filesystem, Python AST, dbt project, CLI/Makefile, and artifact collectors.

These helpers inspect tracked repository text files and local exported Parquet
or JSON metadata without executing project code or reading private seed values.
"""

from __future__ import annotations

import ast
import io
import tokenize
import tomllib
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tt_stats.core.logging_config import get_logger
from tt_stats.repo_status_sections.models import (
    BINARY_EXTENSIONS,
    DBT_TEST_PATTERNS,
    EXTENSION_LANGUAGES,
    LOCKFILE_NAMES,
    MAKE_TARGET_RE,
    SPECIAL_FILENAMES,
    TODO_RE,
    ArtifactStats,
    ChecklistItem,
    DbtStats,
    FileEntry,
    FunctionEntry,
    PythonStats,
)

logger = get_logger("tt_stats.repo_status")


# --- File classification and line counting ---


def _classify_language(relpath: str) -> str:
    """Map a relative file path to its display language bucket."""
    path = Path(relpath)
    if path.name in SPECIAL_FILENAMES:
        return SPECIAL_FILENAMES[path.name]
    if path.name.startswith(".env"):
        return "Config"
    return EXTENSION_LANGUAGES.get(path.suffix.lower(), "Other")


def _classify_area(relpath: str) -> str:
    """Map a relative file path to its top-level pipeline area."""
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
    """Return True when the file is a package-manager lockfile."""
    return Path(relpath).name in LOCKFILE_NAMES


def _is_binary(relpath: str) -> bool:
    """Return True when the file extension denotes a binary asset."""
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


# --- Python AST analysis ---


def _is_dataclass_decorator(decorator: ast.expr) -> bool:
    """Return True when an AST decorator node applies ``@dataclass``."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Name):
        return target.id == "dataclass"
    if isinstance(target, ast.Attribute):
        return target.attr == "dataclass"
    return False


def _analyze_python_files(
    repo_root: Path,
    python_entries: Sequence[FileEntry],
) -> PythonStats:
    """Parse tracked Python files with ``ast`` to count defs, types, and tests."""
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


# --- dbt, CLI, Makefile, checklist, and exported artifact counters ---


def _count_yaml_tests(obj: object) -> int:
    """Recursively count ``data_tests`` and ``tests`` list entries in dbt YAML."""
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
    """Count dbt SQL models by layer, macros, singular tests, and YAML tests."""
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
    """Count console script entry points declared in ``pyproject.toml``."""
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
    """Count unique named targets defined in the root ``Makefile``."""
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
    """Compare what is actually built in tracked files against production norms."""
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
    """Inspect file sizes and Parquet row metadata for exported front-end data."""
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
