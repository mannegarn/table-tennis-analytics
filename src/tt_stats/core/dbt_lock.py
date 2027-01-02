"""File-locked dbt CLI wrapper with contention reporting and failure summaries.

Serializes concurrent dbt runs against the local PostgreSQL warehouse using an
OS advisory lock (``fcntl.flock``) on ``dbt/logs/.dbt.lock``. Because the kernel
releases ``flock`` automatically whenever the holding process exits or crashes,
crashed runs never leave stale lockfiles behind.

Console entry point: ``tt-dbt-run`` (invoked by ``Makefile`` ``dbt-*`` targets).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from tt_stats.core.config import project_root
from tt_stats.core.logging_config import configure_logging, get_logger

logger = get_logger(__name__)

# Distinct non-zero exit codes so callers can tell lock contention or interrupts
# apart from dbt's own return codes (1 = test/model failure, 2 = runtime error).
LOCK_BUSY_EXIT_CODE = 75
MISSING_EXECUTABLE_EXIT_CODE = 127
INTERRUPT_EXIT_CODE = 130

DEFAULT_POLL_INTERVAL_SECONDS = 0.2
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30.0
DEFAULT_MAX_SUMMARY_ITEMS = 15
DEFAULT_MAX_LOG_FALLBACK_BYTES = 64 * 1024
DEFAULT_MESSAGE_MAX_LEN = 220

CONCURRENCY_RACE_PATTERNS: tuple[str, ...] = (
    "does not exist",
    "deadlock detected",
    "tuple concurrently updated",
    "cannot drop",
    "already exists",
)

_TRUTHY_ENV_VALUES: frozenset[str] = frozenset({"1", "true", "yes"})
_FALSEY_ENV_VALUES: frozenset[str] = frozenset({"0", "false", "no", "off"})

_NODE_PREFIXES: tuple[str, ...] = (
    "test.tt_stats.",
    "model.tt_stats.",
    "seed.tt_stats.",
    "snapshot.tt_stats.",
)
_TRAILING_HASH_RE = re.compile(r"\.[0-9a-f]{10}$")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_DBT_LOG_LINE_RE = re.compile(
    r"^\d{2}:\d{2}:\d{2}\.\d+\s+\[(?P<level>\w+)\s*\]\s+\[[^\]]+\]:\s?(?P<msg>.*)$"
)
_DBT_ERROR_KEYWORDS: tuple[str, ...] = (
    "database error",
    "compilation error",
    "runtime error",
    "failure in ",
    "encountered an error",
    "parsing error",
    "error:",
)


@dataclass(frozen=True, slots=True)
class LockMetadata:
    """Metadata written into ``dbt/logs/.dbt.lock`` while a run holds the lock."""

    pid: int | None
    command: str | None
    started_at_utc: str | None
    cwd: str | None

    def to_json(self) -> str:
        """Serialize metadata as a compact UTF-8 JSON line."""
        return (
            json.dumps(
                {
                    "pid": self.pid,
                    "command": self.command,
                    "started_at_utc": self.started_at_utc,
                    "cwd": self.cwd,
                },
                sort_keys=True,
            )
            + "\n"
        )

    @classmethod
    def from_json(cls, raw: str) -> LockMetadata | None:
        """Parse lock metadata JSON, returning None when empty or malformed."""
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict):
            return None
        raw_pid = parsed.get("pid")
        pid = (
            raw_pid
            if isinstance(raw_pid, int) and not isinstance(raw_pid, bool)
            else None
        )
        command = parsed.get("command")
        started = parsed.get("started_at_utc")
        cwd = parsed.get("cwd")
        return cls(
            pid=pid,
            command=command if isinstance(command, str) and command.strip() else None,
            started_at_utc=(
                started if isinstance(started, str) and started.strip() else None
            ),
            cwd=cwd if isinstance(cwd, str) and cwd.strip() else None,
        )


@dataclass(frozen=True, slots=True)
class ParsedCliArgs:
    """Wrapper options and verbatim dbt CLI arguments."""

    no_wait: bool
    lock_file: Path | None
    dbt_args: tuple[str, ...]
    show_help: bool = False


@dataclass(frozen=True, slots=True)
class DbtFailureItem:
    """One failed or errored node extracted from ``run_results.json``."""

    status: str
    node: str
    message: str
    failures: int | None = None


@dataclass(frozen=True, slots=True)
class DbtFailureSummary:
    """Structured failure summary rendered to stderr after a non-zero dbt exit."""

    source: Literal["run_results", "dbt_log", "none"]
    items: tuple[DbtFailureItem, ...] = ()
    log_lines: tuple[str, ...] = ()
    counts: Mapping[str, int] = field(default_factory=dict)
    matched_race_patterns: tuple[str, ...] = ()


class LockBusyError(RuntimeError):
    """Raised when ``no_wait`` is set and another dbt process holds the lock."""

    def __init__(self, lock_path: Path, holder: LockMetadata | None) -> None:
        self.lock_path = lock_path
        self.holder = holder
        super().__init__(f"dbt lock is held by another process: {lock_path}")


# --- Small helpers ----------------------------------------------------------


def _write_stderr(text: str) -> None:
    """Write user-facing CLI diagnostics directly to stderr without buffering."""
    sys.stderr.write(text)
    sys.stderr.flush()


def _is_truthy_env(value: str | None) -> bool:
    """Return True when an environment variable holds a truthy flag value."""
    if value is None:
        return False
    return value.strip().lower() in _TRUTHY_ENV_VALUES


def _is_falsey_env(value: str | None) -> bool:
    """Return True when an environment variable holds an explicit falsey value."""
    if value is None:
        return False
    return value.strip().lower() in _FALSEY_ENV_VALUES


def _coarse_wall_time() -> float:
    """Return wall-clock seconds aligned with Linux filesystem mtime granularity."""
    clock_id = getattr(time, "CLOCK_REALTIME_COARSE", None)
    if clock_id is not None:
        return time.clock_gettime(clock_id)
    return time.time()


def _format_duration(seconds: float) -> str:
    """Render an elapsed duration in short plain English (e.g. '2m 15s')."""
    whole = max(0, round(seconds))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _strip_ansi(text: str) -> str:
    """Remove terminal ANSI color escape sequences from text."""
    return _ANSI_ESCAPE_RE.sub("", text)


def _shorten_dbt_node(unique_id: str) -> str:
    """Strip common dbt prefixes and trailing schema-test hash from a node ID."""
    shortened = unique_id
    for prefix in _NODE_PREFIXES:
        if shortened.startswith(prefix):
            shortened = shortened[len(prefix) :]
            break
    return _TRAILING_HASH_RE.sub("", shortened)


def _truncate_message(text: str, max_len: int = DEFAULT_MESSAGE_MAX_LEN) -> str:
    """Collapse whitespace, strip ANSI codes, and cap length cleanly."""
    cleaned = " ".join(_strip_ansi(text).split())
    if len(cleaned) <= max_len:
        return cleaned
    return f"{cleaned[: max_len - 3].rstrip()}..."


def _stat_signature(path: Path) -> tuple[int, int, int] | None:
    """Return ``(st_mtime_ns, st_size, st_ino)`` if ``path`` exists, else None."""
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


# --- CLI parsing and path resolution ----------------------------------------


def _usage_text() -> str:
    """Return concise CLI usage instructions."""
    return (
        "Usage: tt-dbt-run [--no-wait] [--lock-file PATH] [--] <dbt args...>\n"
        "\n"
        "Runs dbt while holding an OS file lock on dbt/logs/.dbt.lock.\n"
        "Set DBT_LOCK_NO_WAIT=1 (or pass --no-wait) to fail fast if busy.\n"
    )


def parse_cli_args(argv: Sequence[str]) -> ParsedCliArgs:
    """Split optional ``tt-dbt-run`` flags from verbatim ``dbt`` arguments.

    When ``--`` is present, only tokens before the first ``--`` are parsed as
    wrapper flags and everything after it is forwarded untouched to ``dbt``.
    Without ``--``, known leading wrapper flags are consumed until the first
    unrecognized token, which starts the verbatim ``dbt`` command.
    """
    tokens = list(argv)
    if not tokens:
        return ParsedCliArgs(no_wait=False, lock_file=None, dbt_args=())

    if "--" in tokens:
        sep = tokens.index("--")
        wrapper_tokens = tokens[:sep]
        dbt_tokens = tokens[sep + 1 :]
    else:
        wrapper_tokens = []
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok in ("-h", "--help", "--no-wait"):
                wrapper_tokens.append(tok)
                idx += 1
            elif tok == "--lock-file":
                wrapper_tokens.append(tok)
                if idx + 1 < len(tokens):
                    wrapper_tokens.append(tokens[idx + 1])
                    idx += 2
                else:
                    idx += 1
            elif tok.startswith("--lock-file="):
                wrapper_tokens.append(tok)
                idx += 1
            else:
                break
        dbt_tokens = tokens[idx:]

    no_wait = False
    lock_file: Path | None = None
    show_help = False

    w_idx = 0
    while w_idx < len(wrapper_tokens):
        tok = wrapper_tokens[w_idx]
        if tok in ("-h", "--help"):
            show_help = True
            w_idx += 1
        elif tok == "--no-wait":
            no_wait = True
            w_idx += 1
        elif tok == "--lock-file":
            if w_idx + 1 >= len(wrapper_tokens):
                raise ValueError("--lock-file requires a path argument")
            lock_file = Path(wrapper_tokens[w_idx + 1])
            w_idx += 2
        elif tok.startswith("--lock-file="):
            raw_path = tok.split("=", 1)[1]
            if not raw_path:
                raise ValueError("--lock-file requires a non-empty path")
            lock_file = Path(raw_path)
            w_idx += 1
        else:
            raise ValueError(f"Unknown tt-dbt-run option before '--': {tok}")

    return ParsedCliArgs(
        no_wait=no_wait,
        lock_file=lock_file,
        dbt_args=tuple(dbt_tokens),
        show_help=show_help,
    )


def _extract_dbt_flag_value(dbt_args: Sequence[str], flag_name: str) -> str | None:
    """Extract the last value passed for ``--flag value`` or ``--flag=value``."""
    found: str | None = None
    prefix = f"{flag_name}="
    idx = 0
    while idx < len(dbt_args):
        token = dbt_args[idx]
        if token == flag_name and idx + 1 < len(dbt_args):
            found = dbt_args[idx + 1]
            idx += 2
            continue
        if token.startswith(prefix):
            found = token[len(prefix) :]
        idx += 1
    return found


def is_write_json_disabled(
    dbt_args: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Return True when ``dbt`` is configured not to write ``run_results.json``."""
    resolved_env = os.environ if env is None else env
    disabled = _is_falsey_env(resolved_env.get("DBT_WRITE_JSON"))
    idx = 0
    while idx < len(dbt_args):
        arg = dbt_args[idx]
        if arg == "--no-write-json":
            disabled = True
        elif arg == "--write-json":
            if idx + 1 < len(dbt_args) and _is_falsey_env(dbt_args[idx + 1]):
                disabled = True
                idx += 2
                continue
            disabled = False
        elif arg.startswith("--write-json="):
            val = arg.split("=", 1)[1]
            disabled = _is_falsey_env(val)
        idx += 1
    return disabled


def resolve_dbt_paths(
    dbt_args: Sequence[str],
    *,
    repo_root: Path | None = None,
    lock_file_override: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[Path, Path, Path]:
    """Resolve ``(lock_path, run_results_path, dbt_log_path)`` for a dbt run."""
    resolved_env = os.environ if env is None else env
    root = project_root() if repo_root is None else repo_root

    raw_project_dir = _extract_dbt_flag_value(
        dbt_args, "--project-dir"
    ) or resolved_env.get("DBT_PROJECT_DIR")
    if raw_project_dir:
        project_dir = Path(raw_project_dir).expanduser()
        if not project_dir.is_absolute():
            project_dir = (Path.cwd() / project_dir).resolve()
    else:
        project_dir = (root / "dbt").resolve()

    raw_target = _extract_dbt_flag_value(dbt_args, "--target-path") or resolved_env.get(
        "DBT_TARGET_PATH"
    )
    if raw_target:
        target_dir = Path(raw_target).expanduser()
        if not target_dir.is_absolute():
            target_dir = (project_dir / target_dir).resolve()
    else:
        target_dir = project_dir / "target"

    raw_log_dir = _extract_dbt_flag_value(dbt_args, "--log-path") or resolved_env.get(
        "DBT_LOG_PATH"
    )
    if raw_log_dir:
        log_dir = Path(raw_log_dir).expanduser()
        if not log_dir.is_absolute():
            log_dir = (project_dir / log_dir).resolve()
    else:
        log_dir = project_dir / "logs"

    if lock_file_override is not None:
        lock_path = lock_file_override.expanduser()
        if not lock_path.is_absolute():
            lock_path = (Path.cwd() / lock_path).resolve()
    elif resolved_env.get("DBT_LOCK_FILE"):
        env_lock = Path(resolved_env["DBT_LOCK_FILE"]).expanduser()
        lock_path = (
            env_lock if env_lock.is_absolute() else (Path.cwd() / env_lock).resolve()
        )
    else:
        lock_path = project_dir / "logs" / ".dbt.lock"

    return lock_path, target_dir / "run_results.json", log_dir / "dbt.log"


def _resolve_dbt_executable() -> str:
    """Prefer the active virtualenv's ``dbt`` binary, falling back to PATH."""
    venv_dbt = Path(sys.executable).parent / "dbt"
    if venv_dbt.is_file() and os.access(venv_dbt, os.X_OK):
        return str(venv_dbt)
    return shutil.which("dbt") or "dbt"


# --- OS advisory locking (fcntl.flock) --------------------------------------


def _read_metadata_from_fd(
    fd: int, *, retry_delay: float = 0.05
) -> LockMetadata | None:
    """Read holder JSON directly from the open lock fd (immune to path unlink)."""
    for attempt in range(2):
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            chunks: list[bytes] = []
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if sum(len(part) for part in chunks) >= 65_536:
                    break
            raw = b"".join(chunks).decode("utf-8", errors="replace")
        except OSError:
            return None
        parsed = LockMetadata.from_json(raw)
        if parsed is not None:
            return parsed
        if attempt == 0 and retry_delay > 0:
            time.sleep(retry_delay)
    return None


def _write_metadata_to_fd(fd: int, metadata: LockMetadata) -> None:
    """Write holder JSON into the locked fd and flush it to disk."""
    payload = metadata.to_json().encode("utf-8")
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    written = 0
    while written < len(payload):
        written += os.write(fd, payload[written:])
    os.fsync(fd)


def _elapsed_from_iso(started_at_utc: str | None, *, now: datetime) -> str | None:
    """Compute a human-readable elapsed duration from an ISO-8601 UTC timestamp."""
    if not started_at_utc:
        return None
    try:
        parsed = datetime.fromisoformat(started_at_utc.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    elapsed = (now - parsed.astimezone(UTC)).total_seconds()
    return _format_duration(elapsed)


def _format_holder_lines(
    lock_path: Path,
    holder: LockMetadata | None,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Build plain-English diagnostic lines describing the active lock holder."""
    resolved_now = datetime.now(tz=UTC) if now is None else now
    lines = [f"Another dbt run is already active (lock: {lock_path})."]
    if holder is None:
        lines.append("  Holder details: unavailable (lock file is empty or unreadable)")
        return lines

    pid_str = str(holder.pid) if holder.pid is not None else "unknown"
    elapsed = _elapsed_from_iso(holder.started_at_utc, now=resolved_now)
    if holder.started_at_utc and elapsed is not None:
        started_str = f"{holder.started_at_utc} ({elapsed} ago)"
    elif holder.started_at_utc:
        started_str = holder.started_at_utc
    else:
        started_str = "unknown"
    cmd_str = holder.command or "unknown"

    lines.append(f"  Holder PID: {pid_str}")
    lines.append(f"  Started:    {started_str}")
    lines.append(f"  Command:    {cmd_str}")
    return lines


def _format_heartbeat_line(
    waited_seconds: float,
    holder: LockMetadata | None,
    *,
    now: datetime | None = None,
) -> str:
    """Build a single-line heartbeat update while waiting in line."""
    resolved_now = datetime.now(tz=UTC) if now is None else now
    waited_str = _format_duration(waited_seconds)
    if holder is None:
        return f"Still waiting for dbt lock (waited {waited_str})...\n"
    pid_str = str(holder.pid) if holder.pid is not None else "unknown"
    elapsed = _elapsed_from_iso(holder.started_at_utc, now=resolved_now)
    running_part = f", running {elapsed}" if elapsed is not None else ""
    return (
        f"Still waiting for dbt lock (waited {waited_str}; "
        f"active PID {pid_str}{running_part})...\n"
    )


def _try_flock_nonblocking(fd: int) -> bool:
    """Try to acquire an exclusive non-blocking ``flock`` on ``fd``."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return False
        raise
    return True


def _fd_matches_path(fd: int, lock_path: Path) -> bool:
    """Return True when ``fd`` still points to the same inode as ``lock_path``."""
    try:
        path_stat = lock_path.stat()
        fd_stat = os.fstat(fd)
    except FileNotFoundError:
        return False
    return path_stat.st_ino == fd_stat.st_ino and path_stat.st_dev == fd_stat.st_dev


@contextmanager
def acquire_dbt_lock(
    lock_path: Path,
    *,
    command: str,
    no_wait: bool = False,
    poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
    heartbeat_interval: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    cwd: Path | None = None,
) -> Generator[LockMetadata]:
    """Acquire the exclusive ``dbt`` advisory lock and yield our lock metadata.

    Never unlinks ``lock_path`` on release (avoiding the POSIX flock unlink
    race). Truncates the lock file while still holding the lock before closing
    the file descriptor so a waiting process cannot read an old PID.
    """
    wait_started: float | None = None
    last_heartbeat: float | None = None
    announced_wait = False
    fd: int | None = None
    holds_lock = False

    try:
        while True:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)

            if _try_flock_nonblocking(fd):
                if not _fd_matches_path(fd, lock_path):
                    os.close(fd)
                    fd = None
                    continue
                break

            holder = _read_metadata_from_fd(fd)
            holder_extra: dict[str, Any] = {
                "lock_path": str(lock_path),
                "holder_pid": holder.pid if holder else None,
                "holder_started_at_utc": holder.started_at_utc if holder else None,
                "holder_command": holder.command if holder else None,
            }

            if no_wait:
                os.close(fd)
                fd = None
                lines = _format_holder_lines(lock_path, holder)
                lines.append(
                    "Exiting because DBT_LOCK_NO_WAIT / --no-wait is set. "
                    "Wait for the active run to finish, or unset "
                    "DBT_LOCK_NO_WAIT to wait in line."
                )
                _write_stderr("\n".join(lines) + "\n")
                logger.warning("dbt_lock_busy_no_wait", extra=holder_extra)
                raise LockBusyError(lock_path, holder)

            now_mono = time.monotonic()
            if wait_started is None:
                wait_started = now_mono
                last_heartbeat = now_mono

            if not announced_wait:
                lines = _format_holder_lines(lock_path, holder)
                hb_label = _format_duration(heartbeat_interval)
                lines.append(
                    f"Waiting in line for the dbt lock "
                    f"(press Ctrl-C to abort, updates every {hb_label})..."
                )
                _write_stderr("\n".join(lines) + "\n")
                logger.warning("dbt_lock_waiting", extra=holder_extra)
                announced_wait = True

            # Wait loop while keeping fd open so we keep waiting on the active
            # lock inode until the holder releases flock; only after acquiring
            # flock do we verify the inode matches lock_path (preventing a
            # waiter from racing ahead while dbt clean is still running).
            acquired = False
            while True:
                time.sleep(poll_interval)
                if _try_flock_nonblocking(fd):
                    if _fd_matches_path(fd, lock_path):
                        acquired = True
                    else:
                        os.close(fd)
                        fd = None
                    break

                now_mono = time.monotonic()
                if (
                    last_heartbeat is not None
                    and (now_mono - last_heartbeat) >= heartbeat_interval
                ):
                    current_holder = _read_metadata_from_fd(fd, retry_delay=0.0)
                    waited = now_mono - wait_started
                    _write_stderr(_format_heartbeat_line(waited, current_holder))
                    logger.info(
                        "dbt_lock_still_waiting",
                        extra={
                            "lock_path": str(lock_path),
                            "wait_seconds": round(waited, 2),
                            "holder_pid": (
                                current_holder.pid if current_holder else None
                            ),
                        },
                    )
                    last_heartbeat = now_mono

            if acquired:
                break

        if fd is None:
            raise RuntimeError(f"Failed to acquire dbt lock fd: {lock_path}")
        holds_lock = True
        metadata = LockMetadata(
            pid=os.getpid(),
            command=command,
            started_at_utc=datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            cwd=str(Path.cwd() if cwd is None else cwd),
        )
        _write_metadata_to_fd(fd, metadata)

        if wait_started is not None:
            waited_total = time.monotonic() - wait_started
            _write_stderr(
                f"Acquired dbt lock after waiting {_format_duration(waited_total)}. "
                "Starting dbt...\n"
            )
            logger.info(
                "dbt_lock_acquired_after_wait",
                extra={
                    "lock_path": str(lock_path),
                    "wait_seconds": round(waited_total, 2),
                    "command": command,
                },
            )
        else:
            logger.info(
                "dbt_lock_acquired",
                extra={"lock_path": str(lock_path), "command": command},
            )

        yield metadata
    finally:
        if fd is not None:
            if holds_lock:
                with contextlib.suppress(OSError):
                    os.lseek(fd, 0, os.SEEK_SET)
                    os.ftruncate(fd, 0)
            with contextlib.suppress(OSError):
                os.close(fd)


# --- Failure summary and concurrency hint -----------------------------------


def find_concurrency_race_patterns(texts: Sequence[str]) -> tuple[str, ...]:
    """Return distinct concurrency race patterns found across failure texts."""
    combined = "\n".join(_strip_ansi(t) for t in texts if t).lower()
    if not combined:
        return ()
    return tuple(
        pattern for pattern in CONCURRENCY_RACE_PATTERNS if pattern in combined
    )


def read_fresh_run_results(
    path: Path,
    *,
    run_started_at: float,
    previous_stat: tuple[int, int, int] | None = None,
) -> DbtFailureSummary | None:
    """Parse ``run_results.json`` only if it was freshly written by this run."""
    try:
        st = path.stat()
    except OSError:
        return None

    if st.st_mtime < run_started_at:
        return None

    current_sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    if previous_stat is not None and current_sig == previous_stat:
        return None

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(raw, dict):
        return None
    results = raw.get("results")
    if not isinstance(results, list):
        return None

    counts: dict[str, int] = {
        "pass": 0,
        "success": 0,
        "warn": 0,
        "fail": 0,
        "error": 0,
        "skipped": 0,
    }
    items: list[DbtFailureItem] = []

    for entry in results:
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status") or "").strip().lower()
        if status in counts:
            counts[status] += 1
        if status not in ("error", "fail"):
            continue
        unique_id = str(entry.get("unique_id") or "unknown")
        node = _shorten_dbt_node(unique_id)
        raw_failures = entry.get("failures")
        failures = (
            raw_failures
            if isinstance(raw_failures, int) and not isinstance(raw_failures, bool)
            else None
        )
        raw_msg = str(entry.get("message") or "")
        message = _truncate_message(raw_msg)
        if not message:
            if status == "fail" and failures is not None:
                message = f"Failed with {failures} failing rows"
            else:
                message = "dbt execution error"
        items.append(
            DbtFailureItem(
                status=status,
                node=node,
                message=message,
                failures=failures,
            )
        )

    if not items:
        return None

    severity = {"error": 0, "fail": 1}
    items.sort(key=lambda item: (severity.get(item.status, 9), item.node))
    matched = find_concurrency_race_patterns([item.message for item in items])
    return DbtFailureSummary(
        source="run_results",
        items=tuple(items),
        log_lines=(),
        counts=counts,
        matched_race_patterns=matched,
    )


def _extract_error_lines_from_dbt_log(text: str) -> tuple[str, ...]:
    """Extract concise error and failure lines (including continuations)."""
    cleaned_lines: list[str] = []
    seen: set[str] = set()
    in_error_block = False
    current_parts: list[str] = []

    def _flush_block() -> None:
        nonlocal current_parts
        if not current_parts:
            return
        merged = _truncate_message(" | ".join(current_parts), max_len=260)
        if merged and merged not in seen:
            seen.add(merged)
            cleaned_lines.append(merged)
        current_parts = []

    for raw_line in text.splitlines():
        line = _strip_ansi(raw_line).rstrip()
        match = _DBT_LOG_LINE_RE.match(line)
        if match:
            _flush_block()
            level = match.group("level").lower()
            msg = match.group("msg").strip()
            lower_msg = msg.lower()
            is_error = level == "error" or (
                level != "debug"
                and any(keyword in lower_msg for keyword in _DBT_ERROR_KEYWORDS)
            )
            if is_error and msg:
                in_error_block = True
                current_parts = [msg]
            else:
                in_error_block = False
            continue

        stripped = line.strip()
        if not stripped:
            _flush_block()
            in_error_block = False
            continue

        if in_error_block:
            lower_stripped = stripped.lower()
            if (
                lower_stripped.startswith("compiled code at ")
                or lower_stripped.startswith("line ")
                or set(stripped) == {"^"}
            ):
                continue
            current_parts.append(stripped)
        else:
            lower_stripped = stripped.lower()
            if any(keyword in lower_stripped for keyword in _DBT_ERROR_KEYWORDS) or any(
                pattern in lower_stripped for pattern in CONCURRENCY_RACE_PATTERNS
            ):
                condensed = _truncate_message(stripped, max_len=260)
                if condensed and condensed not in seen:
                    seen.add(condensed)
                    cleaned_lines.append(condensed)

    _flush_block()
    return tuple(cleaned_lines)


def read_fresh_dbt_log(
    path: Path,
    *,
    run_started_at: float,
    previous_log_stat: tuple[int, int, int] | None = None,
    max_bytes: int = DEFAULT_MAX_LOG_FALLBACK_BYTES,
) -> DbtFailureSummary | None:
    """Read error lines appended to ``dbt/logs/dbt.log`` during this run."""
    try:
        st = path.stat()
    except OSError:
        return None

    if st.st_mtime < run_started_at:
        return None

    current_sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    if previous_log_stat is not None and current_sig == previous_log_stat:
        return None

    start_offset = 0
    if previous_log_stat is not None:
        _, prev_size, prev_ino = previous_log_stat
        if st.st_ino == prev_ino and st.st_size >= prev_size:
            start_offset = prev_size

    new_bytes_len = st.st_size - start_offset
    if new_bytes_len <= 0:
        return None

    read_offset = st.st_size - max_bytes if new_bytes_len > max_bytes else start_offset
    try:
        with path.open("rb") as fh:
            fh.seek(read_offset)
            raw_bytes = fh.read(max_bytes)
    except OSError:
        return None

    decoded = raw_bytes.decode("utf-8", errors="replace")
    if read_offset > start_offset and "\n" in decoded:
        decoded = decoded.split("\n", 1)[1]

    error_lines = _extract_error_lines_from_dbt_log(decoded)
    if not error_lines:
        return None

    matched = find_concurrency_race_patterns(error_lines)
    return DbtFailureSummary(
        source="dbt_log",
        items=(),
        log_lines=error_lines,
        counts={},
        matched_race_patterns=matched,
    )


def build_failure_summary(
    *,
    run_results_path: Path,
    dbt_log_path: Path,
    run_started_at: float,
    write_json_disabled: bool,
    previous_run_results_stat: tuple[int, int, int] | None = None,
    previous_log_stat: tuple[int, int, int] | None = None,
) -> DbtFailureSummary:
    """Build a failure summary from fresh ``run_results.json`` or ``dbt.log``."""
    if not write_json_disabled:
        from_json = read_fresh_run_results(
            run_results_path,
            run_started_at=run_started_at,
            previous_stat=previous_run_results_stat,
        )
        if from_json is not None:
            return from_json

    from_log = read_fresh_dbt_log(
        dbt_log_path,
        run_started_at=run_started_at,
        previous_log_stat=previous_log_stat,
    )
    if from_log is not None:
        return from_log

    return DbtFailureSummary(source="none", counts={})


def format_failure_footer(
    summary: DbtFailureSummary,
    *,
    returncode: int,
    max_items: int = DEFAULT_MAX_SUMMARY_ITEMS,
) -> str:
    """Render a crisp plain-English failure summary footer for stderr."""
    lines = ["", f"--- dbt failure summary (exit code {returncode}) ---"]

    if summary.source == "run_results":
        err_n = summary.counts.get("error", 0)
        fail_n = summary.counts.get("fail", 0)
        skip_n = summary.counts.get("skipped", 0)
        lines.append(
            f"Totals: {err_n} error, {fail_n} failed, {skip_n} skipped "
            "(from run_results.json)."
        )
        for item in summary.items[:max_items]:
            label = item.status.upper()
            lines.append(f"  [{label}] {item.node}: {item.message}")
        remaining = len(summary.items) - max_items
        if remaining > 0:
            lines.append(
                f"  ... and {remaining} more "
                "(see dbt/target/run_results.json or run 'make health-report')."
            )
    elif summary.source == "dbt_log":
        lines.append("Failure lines from dbt/logs/dbt.log:")
        for log_line in summary.log_lines[:max_items]:
            lines.append(f"  - {log_line}")
        remaining = len(summary.log_lines) - max_items
        if remaining > 0:
            lines.append(f"  ... and {remaining} more lines in dbt/logs/dbt.log.")
    else:
        lines.append(
            "No fresh run_results.json or dbt.log error lines were written "
            "for this run. Check the dbt output above for details."
        )

    if summary.matched_race_patterns:
        matched_list = ", ".join(
            f'"{pattern}"' for pattern in summary.matched_race_patterns
        )
        lines.append("")
        lines.append(
            f"Hint: This error matches a Postgres concurrency conflict "
            f"(matched: {matched_list})."
        )
        lines.append(
            "Check if another dbt process bypassed tt-dbt-run "
            "(for example, raw 'uv run dbt ...') or if another tool modified "
            "the same schema. Re-run via 'make dbt-*' or 'uv run tt-dbt-run -- ...'."
        )

    lines.append("")
    return "\n".join(lines)


# --- Subprocess execution and CLI entry point -------------------------------


def run_dbt_command(
    dbt_args: Sequence[str],
    *,
    lock_path: Path,
    run_results_path: Path,
    dbt_log_path: Path,
    no_wait: bool = False,
    dbt_executable: str | None = None,
    poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
    heartbeat_interval: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    env: Mapping[str, str] | None = None,
) -> int:
    """Acquire the dbt lock, run ``dbt`` with live TTY output, and report errors."""
    dbt_bin = _resolve_dbt_executable() if dbt_executable is None else dbt_executable
    command_str = shlex.join(["dbt", *dbt_args])
    write_json_disabled = is_write_json_disabled(dbt_args, env=env)
    dbt_started = False

    try:
        with acquire_dbt_lock(
            lock_path,
            command=command_str,
            no_wait=no_wait,
            poll_interval=poll_interval,
            heartbeat_interval=heartbeat_interval,
        ):
            pre_results_stat = _stat_signature(run_results_path)
            pre_log_stat = _stat_signature(dbt_log_path)
            run_started_at = _coarse_wall_time()

            dbt_started = True
            try:
                # Local dbt executable with explicit argv list; shell=False.
                proc = subprocess.Popen([dbt_bin, *dbt_args])  # noqa: S603
            except FileNotFoundError:
                _write_stderr(f"Could not find dbt executable: {dbt_bin}\n")
                logger.error(
                    "dbt_executable_not_found",
                    extra={"executable": dbt_bin, "command": command_str},
                )
                return MISSING_EXECUTABLE_EXIT_CODE

            try:
                returncode = proc.wait()
            except KeyboardInterrupt:
                if proc.poll() is None:
                    with contextlib.suppress(OSError):
                        proc.terminate()
                    try:
                        proc.wait(timeout=5.0)
                    except (subprocess.TimeoutExpired, KeyboardInterrupt):
                        with contextlib.suppress(OSError):
                            proc.kill()
                        with contextlib.suppress(KeyboardInterrupt):
                            proc.wait()
                _write_stderr("\ndbt run interrupted.\n")
                logger.warning("dbt_run_interrupted", extra={"command": command_str})
                return INTERRUPT_EXIT_CODE

            if returncode != 0:
                summary = build_failure_summary(
                    run_results_path=run_results_path,
                    dbt_log_path=dbt_log_path,
                    run_started_at=run_started_at,
                    write_json_disabled=write_json_disabled,
                    previous_run_results_stat=pre_results_stat,
                    previous_log_stat=pre_log_stat,
                )
                _write_stderr(format_failure_footer(summary, returncode=returncode))
                logger.error(
                    "dbt_run_failed",
                    extra={
                        "returncode": returncode,
                        "command": command_str,
                        "summary_source": summary.source,
                        "error_count": summary.counts.get("error", 0),
                        "fail_count": summary.counts.get("fail", 0),
                        "failed_nodes": [item.node for item in summary.items[:10]],
                        "concurrency_hint_matches": list(summary.matched_race_patterns),
                    },
                )
            else:
                logger.info(
                    "dbt_run_succeeded",
                    extra={"command": command_str},
                )

            return returncode
    except LockBusyError:
        return LOCK_BUSY_EXIT_CODE
    except KeyboardInterrupt:
        if not dbt_started:
            _write_stderr("\nAborted while waiting for dbt lock.\n")
            logger.warning(
                "dbt_lock_wait_aborted",
                extra={"lock_path": str(lock_path), "command": command_str},
            )
        else:
            _write_stderr("\ndbt run interrupted.\n")
            logger.warning("dbt_run_interrupted", extra={"command": command_str})
        return INTERRUPT_EXIT_CODE


def _configure_cli_logging() -> None:
    """Configure file logging while keeping console diagnostics clean on stderr."""
    try:
        configure_logging(console_level="CRITICAL")
    except Exception:
        # Allow tt-dbt-run to work even when POSTGRES_PASSWORD / .env is absent.
        configure_logging(
            level="INFO",
            console_level="CRITICAL",
            json_output=False,
            log_to_file=False,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point for ``tt-dbt-run``."""
    _configure_cli_logging()
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    try:
        parsed = parse_cli_args(raw_argv)
    except ValueError as exc:
        _write_stderr(f"tt-dbt-run: {exc}\n\n{_usage_text()}")
        return 2

    if parsed.show_help:
        _write_stderr(_usage_text())
        return 0

    if not parsed.dbt_args:
        _write_stderr(_usage_text())
        return 2

    no_wait = parsed.no_wait or _is_truthy_env(os.environ.get("DBT_LOCK_NO_WAIT"))
    lock_path, run_results_path, dbt_log_path = resolve_dbt_paths(
        parsed.dbt_args,
        lock_file_override=parsed.lock_file,
    )
    return run_dbt_command(
        parsed.dbt_args,
        lock_path=lock_path,
        run_results_path=run_results_path,
        dbt_log_path=dbt_log_path,
        no_wait=no_wait,
    )


if __name__ == "__main__":
    raise SystemExit(main())
