"""Git tracked-file listing, commit history, streak, and file-churn collectors.

All commands invoke ``git`` read-only inside ``repo_root`` and degrade cleanly
to ``GitStats(available=False)`` if ``git`` is missing or the clone has no log.
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from tt_stats.repo_status_sections.code_collectors import _is_lockfile
from tt_stats.repo_status_sections.models import (
    GENERATED_RELPATHS,
    FileChurn,
    GitStats,
    MonthCommits,
)


def _resolve(name: str, default: Any) -> Any:
    """Resolve ``name`` on ``tt_stats.repo_status`` when loaded for monkeypatches."""
    facade = sys.modules.get("tt_stats.repo_status")
    if facade is not None:
        return getattr(facade, name, default)
    return default


def _run_git(repo_root: Path, args: Sequence[str]) -> str | None:
    """Run a read-only ``git`` command and return stdout, or None on error."""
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
    """Return relative paths of all git-tracked files in ``repo_root``."""
    run_git_fn = _resolve("_run_git", _run_git)
    output = run_git_fn(repo_root, ["ls-files", "-z"])
    if output is None:
        return []
    return [entry for entry in output.split("\0") if entry]


def _compute_longest_streak(days: Sequence[date]) -> int:
    """Return the longest run of consecutive calendar days with commits."""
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
    """Summarize commit totals, monthly cadence, active days, and top file churn."""
    run_git_fn = _resolve("_run_git", _run_git)
    raw = run_git_fn(repo_root, ["log", "--format=%aI\t%aE"])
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

    churn_raw = run_git_fn(repo_root, ["log", "--format=", "--name-only"])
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
