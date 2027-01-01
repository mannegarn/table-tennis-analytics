"""Formatting, Markdown escaping, read-only SQL checks, and DOB redaction.

These pure helpers keep timestamps in UTC, prevent multiline values or unescaped
pipes from breaking Markdown tables, ensure sampled dbt SQL is strictly
read-only, and redact birth-date columns before they can reach logs or reports.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from tt_stats.health_sections.models import (
    _PIPE_ESCAPE_RE,
    _READONLY_SQL_START_RE,
    _SENSITIVE_SAMPLE_COLUMNS,
    _URL_RE,
)


def _as_utc(value: datetime) -> datetime:
    """Normalize naive or offset-aware datetimes to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _fmt_int(value: int | None) -> str:
    """Format an integer with thousands separators, or ``-`` if None."""
    if value is None:
        return "-"
    return f"{value:,}"


def _fmt_ts(value: datetime | None) -> str:
    """Format a timestamp in UTC as ``YYYY-MM-DD HH:MM UTC``."""
    if value is None:
        return "-"
    return _as_utc(value).strftime("%Y-%m-%d %H:%M UTC")


def _fmt_retry_after(retry_after: datetime | None, now: datetime) -> str:
    """Format a cooldown retry timestamp relative to ``now``."""
    if retry_after is None:
        return "ready (older than 7d)"
    retry_utc = _as_utc(retry_after)
    now_utc = _as_utc(now)
    formatted = retry_utc.strftime("%Y-%m-%d %H:%M UTC")
    if retry_utc <= now_utc:
        return f"{formatted} (ready)"
    return formatted


def _md_cell(value: object, *, max_len: int | None = None) -> str:
    """Normalize a value into a safe single-line Markdown table cell."""
    if value is None:
        return "-"
    text = " ".join(str(value).split())
    if not text:
        return "-"
    if max_len is not None and len(text) > max_len:
        text = text[:max_len] if max_len <= 3 else text[: max_len - 3].rstrip() + "..."
    # Escape unescaped pipes after truncation; keep already-escaped \| intact.
    return _PIPE_ESCAPE_RE.sub(
        lambda m: m.group(1) + ("|" if len(m.group(1)) % 2 else "\\|"),
        text,
    )


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Render a GitHub-flavored Markdown table."""
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in headers) + " |"
    body_lines = ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join([header_line, sep_line, *body_lines])


def _normalize_failure_reason(error: str | None, http_status: int | None) -> str:
    """Group noisy fetch error strings into a short human-readable bucket."""
    if error is None or not error.strip():
        return f"HTTP {http_status}" if http_status is not None else "Unknown error"
    text = " ".join(error.split())
    if text.startswith("HTTP request failed:") and http_status is not None:
        return f"HTTP {http_status}"
    if text.startswith("Response was not valid JSON"):
        return "Response was not valid JSON"
    cleaned = _URL_RE.sub("", text).strip(" :;-")
    if not cleaned:
        return f"HTTP {http_status}" if http_status is not None else "Request failed"
    if len(cleaned) > 80:
        return cleaned[:77].rstrip() + "..."
    return cleaned


def _clean_readonly_select(compiled_code: str | None) -> str | None:
    """Return stripped SQL if it starts with ``SELECT`` or ``WITH``, else None."""
    if not compiled_code:
        return None
    stripped = compiled_code.strip().rstrip(";").strip()
    if not stripped:
        return None
    first_code_lines: list[str] = []
    for line in stripped.splitlines():
        line_str = line.strip()
        if not line_str or line_str.startswith("--"):
            continue
        first_code_lines.append(line_str)
        break
    if not first_code_lines:
        return None
    if not _READONLY_SQL_START_RE.match(first_code_lines[0]):
        return None
    return stripped


def _is_sensitive_column(col_name: str) -> bool:
    """Return True for birth-date columns (including aliased ``*_dob``)."""
    lowered = col_name.strip().lower()
    return (
        lowered in _SENSITIVE_SAMPLE_COLUMNS
        or lowered.endswith("_dob")
        or "birth_date" in lowered
        or "date_of_birth" in lowered
        or "birthdate" in lowered
    )
