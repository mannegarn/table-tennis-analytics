"""CSV parsing, spreadsheet lock detection, and atomic file writers.

Handles two CSV formats used by the command-line identity review workflow:

1. ``logs/player_identity_review.csv`` (local, gitignored): written as UTF-8
   with BOM (``utf-8-sig``) so Excel opens non-ASCII player names cleanly.
2. ``player_identity_overrides.csv`` (optional legacy CSV target): read and
   written strictly as plain UTF-8 without BOM, preserving existing records
   (including quoted multiline notes) and line endings on in-place block
   upgrades.
"""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from tt_stats.players.identity_planning.models import (
    OVERRIDE_FIELDNAMES,
    REVIEW_FIELDNAMES,
    ApplyPlan,
    ReviewKey,
    _clean_text,
)


def _find_lock_files(csv_path: Path) -> list[Path]:
    """Return existing LibreOffice (``.~lock.*#``) or Excel (``~$*``) locks."""
    candidates = (
        csv_path.parent / f".~lock.{csv_path.name}#",
        csv_path.parent / f"~${csv_path.name}",
    )
    return [p for p in candidates if p.exists()]


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    """Atomically write bytes with a clear message when Excel locks the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_bytes(data)
        tmp_path.replace(path)
    except PermissionError as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Cannot write {path}; close it in Excel or LibreOffice and retry."
        ) from exc
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _preservation_key(row: Mapping[str, str]) -> ReviewKey:
    """Build a stable key for preserving decisions and notes across CSV refreshes.

    Intra-league duplicate pairs sort ``(source_id, target_id)`` so the pair is
    recognized even when new profile enrichment flips the suggested keep side.
    """
    review_type = _clean_text(row.get("review_type"))
    src_sys = _clean_text(row.get("source_system")).lower()
    src_id = _clean_text(row.get("source_id"))
    tgt_sys = _clean_text(row.get("target_system")).lower()
    tgt_id = _clean_text(row.get("target_id"))
    if review_type == "intra_league_dup" and src_sys == tgt_sys:
        lo_id, hi_id = sorted((src_id, tgt_id))
        return (review_type, src_sys, lo_id, tgt_sys, hi_id)
    return (review_type, src_sys, src_id, tgt_sys, tgt_id)


def _split_csv_records_exact(text: str) -> list[str]:
    """Split CSV text into exact logical records, preserving embedded newlines."""
    records: list[str] = []
    start = 0
    in_quotes = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            if in_quotes and i + 1 < n and text[i + 1] == '"':
                i += 2
                continue
            in_quotes = not in_quotes
        elif not in_quotes:
            if ch == "\r":
                end = i + 2 if i + 1 < n and text[i + 1] == "\n" else i + 1
                records.append(text[start:end])
                start = end
                i = end
                continue
            if ch == "\n":
                end = i + 1
                records.append(text[start:end])
                start = end
        i += 1
    if start < n:
        records.append(text[start:])
    return records


def _read_csv_with_header_check(
    path: Path,
    *,
    encoding: str,
    expected_fields: tuple[str, ...],
) -> tuple[list[dict[str, str]], list[str], str]:
    """Read a CSV, validating exact header columns and preserving line endings."""
    raw_bytes = path.read_bytes()
    newline = "\r\n" if raw_bytes.count(b"\r\n") > raw_bytes.count(b"\n") / 2 else "\n"
    text = raw_bytes.decode(encoding)
    raw_records = _split_csv_records_exact(text)
    stream = io.StringIO(text, newline="")
    reader = csv.DictReader(stream)
    fieldnames = tuple(reader.fieldnames or ())
    if fieldnames != expected_fields:
        joined = ",".join(fieldnames)
        hint = ""
        if len(fieldnames) == 1 and ";" in fieldnames[0]:
            hint = " (file appears semicolon-delimited; re-save as comma-delimited CSV)"
        raise ValueError(
            f"Unexpected header in {path}: got [{joined}], "
            f"expected [{','.join(expected_fields)}]{hint}"
        )
    rows: list[dict[str, str]] = []
    for raw_row in reader:
        if None in raw_row:
            raise ValueError(
                f"Malformed CSV row in {path} (extra unquoted comma): "
                f"review_type={raw_row.get('review_type', '')!r} "
                f"source_system={raw_row.get('source_system', '')!r}"
            )
        if any(raw_row.get(k) is None for k in expected_fields):
            raise ValueError(
                f"Malformed CSV row in {path} (missing column(s)): "
                f"expected {len(expected_fields)} columns."
            )
        cleaned = {k: _clean_text(raw_row.get(k)) for k in expected_fields}
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows, raw_records, newline


def read_review_csv(path: Path) -> list[dict[str, str]]:
    """Read an existing ``player_identity_review.csv`` (UTF-8 with/without BOM)."""
    if not path.exists():
        return []
    rows, _, _ = _read_csv_with_header_check(
        path,
        encoding="utf-8-sig",
        expected_fields=REVIEW_FIELDNAMES,
    )
    return rows


def render_review_csv(rows: Sequence[Mapping[str, str]]) -> bytes:
    """Serialize review rows as Excel-friendly UTF-8 with BOM (LF newlines)."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=REVIEW_FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _clean_text(row.get(k)) for k in REVIEW_FIELDNAMES})
    return buf.getvalue().encode("utf-8-sig")


def read_overrides_csv(
    path: Path,
) -> tuple[list[dict[str, str]], list[str], str]:
    """Read ``player_identity_overrides.csv`` as plain UTF-8 (no BOM allowed)."""
    if not path.exists():
        header = ",".join(OVERRIDE_FIELDNAMES) + "\n"
        return [], [header], "\n"
    raw_bytes = path.read_bytes()
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ValueError(
            f"{path} contains a UTF-8 BOM; re-save it as plain UTF-8 without BOM."
        )
    return _read_csv_with_header_check(
        path,
        encoding="utf-8",
        expected_fields=OVERRIDE_FIELDNAMES,
    )


def _format_override_line(row: Mapping[str, str], newline: str) -> str:
    """Serialize one override dict as a single CSV record string."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=OVERRIDE_FIELDNAMES, lineterminator=newline)
    writer.writerow({k: _clean_text(row.get(k)) for k in OVERRIDE_FIELDNAMES})
    return buf.getvalue()


def _apply_plan_to_text(
    raw_lines: Sequence[str],
    newline: str,
    plan: ApplyPlan,
) -> bytes:
    """Update only upgraded lines in place and append new rows cleanly."""
    if not raw_lines:
        out_lines = [",".join(OVERRIDE_FIELDNAMES) + newline]
    else:
        out_lines = list(raw_lines)
        if not out_lines[-1].endswith(("\n", "\r")):
            out_lines[-1] = out_lines[-1] + newline

    if plan.upgrades:
        updated_lines = [out_lines[0]]
        for raw_record in out_lines[1:]:
            parsed = next(csv.reader(io.StringIO(raw_record, newline="")), [])
            if len(parsed) >= 2:
                key = (parsed[0].strip().lower(), parsed[1].strip())
                if key in plan.upgrades:
                    updated_lines.append(
                        _format_override_line(plan.upgrades[key], newline)
                    )
                    continue
            updated_lines.append(raw_record)
        out_lines = updated_lines

    for row in plan.appends:
        out_lines.append(_format_override_line(row, newline))

    return "".join(out_lines).encode("utf-8")
