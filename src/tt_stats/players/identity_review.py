"""Build a local flagged-match review CSV and apply decisions to overrides.

Workflow:
    1. ``make player-identity-review`` runs the dbt warning queries listed in
       ``dbt/target/manifest.json`` (WTT candidates, non-WTT cross-league
       candidates, and every league's ``players_possible_duplicates`` test)
       and writes ``logs/player_identity_review.csv`` (gitignored).
    2. Open the CSV in Excel or LibreOffice, enter ``yes`` or ``no`` in the
       ``decision`` column, and save.
    3. ``make player-identity-apply`` validates every decision against existing
       overrides and live warehouse state, then writes approved rows into
       ``corrections.player_identity`` (read by dbt through
       ``staging_corrections.player_identity_overrides``). A CSV is written
       instead only when an overrides CSV path is passed.

Exact birth dates appear only in the local gitignored review CSV so a human can
verify pairs side by side. Birth dates are never written to logs, error
messages, or generated ``notes``.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.corrections.repository import list_corrections, save_correction
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    _clean_readonly_select,
    load_dbt_manifest_info,
)

logger = get_logger(__name__)

DEFAULT_REVIEW_CSV_PATH = project_root() / "logs" / "player_identity_review.csv"
DEFAULT_OVERRIDES_CSV_PATH = (
    project_root() / "dbt" / "seeds" / "player_identity_overrides.csv"
)

REVIEW_FIELDNAMES: tuple[str, ...] = (
    "review_type",
    "decision",
    "manual_ittf_id",
    "source_system",
    "source_id",
    "source_name",
    "source_country",
    "source_dob",
    "source_details",
    "target_system",
    "target_id",
    "target_name",
    "target_country",
    "target_dob",
    "target_details",
    "gender",
    "match_reason",
    "suggested_action",
    "same_country",
    "override_preview",
    "notes",
)

OVERRIDE_FIELDNAMES: tuple[str, ...] = (
    "source_system",
    "source_player_id",
    "target_ittf_id",
    "target_source_system",
    "target_source_player_id",
    "notes",
)

_FLOAT_ID_RE = re.compile(r"^(?:\d+\.0+|\d+\.\d+[eE][+-]?\d+|\d+[eE]\+\d+)$")
_ITTF_ID_RE = re.compile(r"^[1-9][0-9]*$")
_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_INT_MODEL_RE = re.compile(r"^int_([a-z0-9_]+)_players$")
_VALID_DECISIONS = frozenset({"yes", "no"})
_VALID_REVIEW_TYPES = frozenset(
    {"wtt_match", "cross_league_match", "intra_league_dup", "manual_lookup"}
)
_READONLY_TIMEOUT_MS = "15000ms"

_INTRA_COUNT_COLS = (
    "permanent_id_count",
    "league_id_count",
    "person_id_count",
    "season_count",
    "source_id_count",
)
_INTRA_ATTR_COLS = (
    "dob",
    "birth_year",
    "hand",
    "grip",
    "style",
    "nationality",
    "country_code",
    "height_cm",
    "weight_kg",
    "equipment_sponsor",
)
_INTRA_TEAM_COLS = (
    "latest_team_name",
    "latest_team_name_ja",
    "latest_club_name",
    "latest_club",
    "latest_affiliation_raw",
)

ReviewKey = tuple[str, str, str, str, str]
OverrideKey = tuple[str, str]


@dataclass(frozen=True)
class WarningQuerySpec:
    """One compiled dbt warning query discovered from ``manifest.json``."""

    review_type: str
    node_name: str
    league: str | None
    sql_text: str


@dataclass(frozen=True)
class LiveIdentityContext:
    """Read-only warehouse context used for ranking and conflict checks."""

    source_priorities: dict[str, int]
    known_ittf_by_key: dict[OverrideKey, str]
    known_wtt_blocked_keys: set[OverrideKey]
    existing_canonical_ids: dict[str, set[str]]
    known_linked_anchor_by_key: dict[OverrideKey, OverrideKey] | None = None
    known_gender_by_key: dict[OverrideKey, str] | None = None
    known_wtt_genders: dict[str, str] | None = None
    known_raw_wtt_genders: dict[str, str] | None = None
    identity_table_exists: bool = True


@dataclass(frozen=True)
class ApplyPlan:
    """Planned deterministic mutations to ``player_identity_overrides.csv``."""

    appends: list[dict[str, str]]
    upgrades: dict[OverrideKey, dict[str, str]]
    skipped_existing: int
    skipped_redundant_no: int
    warnings: list[str]
    errors: list[str]
    missing_ittf_ids: tuple[str, ...] = ()
    raw_only_ittf_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewSyncResult:
    """Summary returned by ``sync_identity_review_csv``."""

    csv_path: Path
    total_rows: int
    wtt_rows: int
    cross_league_rows: int
    intra_league_rows: int
    preserved_decisions: int
    wrote_file: bool
    manual_lookup_rows: int = 0


@dataclass(frozen=True)
class ApplyResult:
    """Summary returned by ``apply_identity_review_csv``."""

    overrides_path: Path | None
    added_rows: int
    upgraded_rows: int
    skipped_existing: int
    dry_run: bool
    wrote_file: bool
    fetched_ittf_ids: tuple[str, ...] = ()


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _format_dob(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return _clean_text(value)


def _format_birth_date_or_year(dob_value: Any, birth_year_value: Any) -> str:
    """Format an exact DOB when present, falling back to a 4-digit birth year."""
    dob_str = _format_dob(dob_value)
    if dob_str:
        return dob_str
    if isinstance(birth_year_value, int) and not isinstance(birth_year_value, bool):
        if 1900 <= birth_year_value <= 2100:
            return str(birth_year_value)
        return ""
    year_str = _clean_text(birth_year_value)
    if len(year_str) == 4 and year_str.isascii() and year_str.isdigit():
        year_int = int(year_str)
        if 1900 <= year_int <= 2100:
            return year_str
    return ""


def _id_sort_key(player_id: str) -> tuple[int, int, str]:
    """Order integer IDs numerically before falling back to lexicographic order."""
    cleaned = _clean_text(player_id)
    if cleaned.isascii() and cleaned.isdigit():
        return (0, int(cleaned), cleaned)
    return (1, 0, cleaned)


def _same_country(left: str, right: str) -> str:
    if not left or not right:
        return ""
    return "true" if left.upper() == right.upper() else "false"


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
    """Stable match key for preserving ``decision``/``notes`` across refreshes."""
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
    """Read a CSV validating exact header columns and preserving line ending."""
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
    """Read ``player_identity_overrides.csv`` as plain UTF-8 (no BOM written)."""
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
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=OVERRIDE_FIELDNAMES, lineterminator=newline)
    writer.writerow({k: _clean_text(row.get(k)) for k in OVERRIDE_FIELDNAMES})
    return buf.getvalue()


def _resolve_compiled_sql(node: Mapping[str, Any], dbt_dir: Path) -> str | None:
    compiled_path = node.get("compiled_path")
    if isinstance(compiled_path, str) and compiled_path.strip():
        resolved_root = dbt_dir.resolve()
        full_path = (dbt_dir / compiled_path.strip()).resolve()
        if full_path.is_relative_to(resolved_root) and full_path.exists():
            cleaned = _clean_readonly_select(full_path.read_text(encoding="utf-8"))
            if cleaned is not None:
                return cleaned
    compiled_code = node.get("compiled_code")
    if isinstance(compiled_code, str) and compiled_code.strip():
        return _clean_readonly_select(compiled_code)
    return None


def _extract_league_from_attached_node(
    node: Mapping[str, Any],
    nodes: Mapping[str, Mapping[str, Any]],
) -> str | None:
    attached = node.get("attached_node")
    if not isinstance(attached, str):
        return None
    target = nodes.get(attached)
    model_name = (
        str(target.get("name") or "") if target else attached.rsplit(".", 1)[-1]
    )
    match = _INT_MODEL_RE.match(model_name)
    return match.group(1) if match else None


def load_identity_warning_queries(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    dbt_dir: Path | None = None,
) -> list[WarningQuerySpec]:
    """Load compiled SQL for all active player-identity warning tests."""
    if not manifest_path.exists():
        raise RuntimeError(
            f"Missing {manifest_path}. Run `make dbt-build` or `uv run dbt compile` "
            "inside dbt/ first."
        )
    resolved_dbt_dir = dbt_dir if dbt_dir is not None else manifest_path.parent.parent
    nodes, _ = load_dbt_manifest_info(manifest_path)
    if not nodes:
        raise RuntimeError(
            f"Could not read test nodes from {manifest_path}. "
            "Run `uv run dbt compile --project-dir dbt --profiles-dir dbt`."
        )

    specs: list[WarningQuerySpec] = []
    missing_compiled: list[str] = []

    for node in nodes.values():
        if node.get("resource_type") != "test":
            continue
        config = node.get("config")
        if isinstance(config, Mapping) and config.get("enabled", True) is False:
            continue
        name = str(node.get("name") or "")
        meta = node.get("test_metadata")
        meta_name = str(meta.get("name") or "") if isinstance(meta, Mapping) else ""

        review_type: str | None = None
        league: str | None = None
        if name == "warn_int_player_identity_unmatched_candidates":
            review_type = "wtt_match"
        elif name == "warn_int_player_identity_cross_league_candidates":
            review_type = "cross_league_match"
        elif meta_name == "players_possible_duplicates":
            review_type = "intra_league_dup"
            league = _extract_league_from_attached_node(node, nodes)
        else:
            continue

        sql_text = _resolve_compiled_sql(node, resolved_dbt_dir)
        if sql_text is None:
            missing_compiled.append(name)
            continue
        specs.append(
            WarningQuerySpec(
                review_type=review_type,
                node_name=name,
                league=league,
                sql_text=sql_text,
            )
        )

    if missing_compiled:
        names = ", ".join(sorted(missing_compiled))
        raise RuntimeError(
            f"Compiled SQL missing for: {names}. "
            "Run `uv run dbt compile --project-dir dbt --profiles-dir dbt` "
            "(or `make dbt-build`) first."
        )

    found_types = {s.review_type for s in specs}
    missing_core = {"wtt_match", "cross_league_match"} - found_types
    if not specs or missing_core:
        raise RuntimeError(
            f"Expected identity warning tests missing from {manifest_path}: "
            f"{sorted(missing_core) if missing_core else 'none found'}. "
            "Run `make dbt-build` or `uv run dbt compile` inside dbt/ first."
        )

    order = {"wtt_match": 0, "cross_league_match": 1, "intra_league_dup": 2}
    specs.sort(key=lambda s: (order[s.review_type], s.league or "", s.node_name))
    return specs


def _execute_readonly_query(
    conn: Connection[Any],
    sql_text: str,
) -> list[dict[str, Any]]:
    """Run a compiled SELECT query in a read-only transaction with timeout."""
    query = sql.SQL(sql_text)
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        rows = conn.execute(query).fetchall()
    return [dict(r) for r in rows]


def _fetch_live_identity_context(conn: Connection[Any]) -> LiveIdentityContext:
    """Read live priorities, WTT links, blocks, anchors, genders, and IDs."""
    priorities: dict[str, int] = {}
    known_ittf: dict[OverrideKey, str] = {}
    known_blocked: set[OverrideKey] = set()
    canonical_ids: dict[str, set[str]] = defaultdict(set)
    linked_anchors: dict[OverrideKey, OverrideKey] = {}
    known_genders: dict[OverrideKey, str] = {}
    known_wtt_genders: dict[str, str] = {}
    known_raw_wtt_genders: dict[str, str] = {}
    identity_table_exists = False

    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        reg = conn.execute(
            "select to_regclass('intermediate.int_player_identity') is not null as ok"
        ).fetchone()
        if reg and bool(reg["ok"]):
            identity_table_exists = True
            rows = conn.execute(
                """
                select
                    source_system,
                    source_priority,
                    canonical_source_player_id,
                    ittf_id,
                    gender,
                    is_wtt_blocked,
                    is_cross_league_linked,
                    anchor_source_system,
                    anchor_source_player_id
                from intermediate.int_player_identity
                """
            ).fetchall()
            for r in rows:
                src = _clean_text(r["source_system"]).lower()
                pid = _clean_text(r["canonical_source_player_id"])
                if not src or not pid:
                    continue
                priorities[src] = int(r["source_priority"])
                canonical_ids[src].add(pid)
                gender = _clean_text(r.get("gender"))
                if gender:
                    known_genders[(src, pid)] = gender
                ittf_id = _clean_text(r["ittf_id"])
                if ittf_id:
                    known_ittf[(src, pid)] = ittf_id
                if bool(r["is_wtt_blocked"]):
                    known_blocked.add((src, pid))
                if bool(r["is_cross_league_linked"]):
                    anc_sys = _clean_text(r["anchor_source_system"]).lower()
                    anc_id = _clean_text(r["anchor_source_player_id"])
                    if anc_sys and anc_id:
                        linked_anchors[(src, pid)] = (anc_sys, anc_id)

        wtt_reg = conn.execute(
            "select to_regclass('marts_wtt.dim_players') is not null as ok"
        ).fetchone()
        if wtt_reg and bool(wtt_reg["ok"]):
            wtt_rows = conn.execute(
                "select ittf_id, gender from marts_wtt.dim_players"
            ).fetchall()
            for wr in wtt_rows:
                wid = _clean_text(wr.get("ittf_id"))
                if wid:
                    known_wtt_genders[wid] = _clean_text(wr.get("gender"))

        catalog_reg = conn.execute(
            "select to_regclass('intermediate_wtt.int_wtt_player_catalog') "
            "is not null as ok"
        ).fetchone()
        if catalog_reg and bool(catalog_reg["ok"]):
            cat_rows = conn.execute(
                "select ittf_id, gender from intermediate_wtt.int_wtt_player_catalog"
            ).fetchall()
            for cr in cat_rows:
                cid = _clean_text(cr.get("ittf_id"))
                if cid and cid not in known_wtt_genders:
                    known_wtt_genders[cid] = _clean_text(cr.get("gender"))

        raw_reg = conn.execute(
            "select to_regclass('ingest_wtt.player_details_raw') is not null as ok"
        ).fetchone()
        if raw_reg and bool(raw_reg["ok"]):
            raw_rows = conn.execute(
                """
                select
                    player_id::text as ittf_id,
                    payload -> 'Result' -> 0 ->> 'Gender' as gender
                from ingest_wtt.player_details_raw
                where received_count > 0
                """
            ).fetchall()
            for rr in raw_rows:
                rid = _clean_text(rr.get("ittf_id"))
                if rid:
                    known_raw_wtt_genders[rid] = _clean_text(rr.get("gender"))

        dir_reg = conn.execute(
            "select to_regclass('ingest_wtt.player_directory_raw') is not null as ok"
        ).fetchone()
        if dir_reg and bool(dir_reg["ok"]):
            dir_rows = conn.execute(
                """
                select
                    player_id::text as ittf_id,
                    payload ->> 'Gender' as gender
                from ingest_wtt.player_directory_raw
                """
            ).fetchall()
            for dr in dir_rows:
                did = _clean_text(dr.get("ittf_id"))
                if did and did not in known_raw_wtt_genders:
                    known_raw_wtt_genders[did] = _clean_text(dr.get("gender"))

    if not identity_table_exists:
        logger.warning(
            "intermediate.int_player_identity does not exist yet; run "
            "`make dbt-build` before applying overrides."
        )

    return LiveIdentityContext(
        source_priorities=priorities,
        known_ittf_by_key=known_ittf,
        known_wtt_blocked_keys=known_blocked,
        existing_canonical_ids=dict(canonical_ids),
        known_linked_anchor_by_key=linked_anchors,
        known_gender_by_key=known_genders,
        known_wtt_genders=known_wtt_genders,
        known_raw_wtt_genders=known_raw_wtt_genders,
        identity_table_exists=identity_table_exists,
    )


def _fetch_unmatched_lookup_rows(conn: Connection[Any]) -> list[dict[str, str]]:
    """Return one ``manual_lookup`` row per unmatched, unblocked cluster anchor."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        reg = conn.execute(
            "select to_regclass('intermediate.int_player_identity') is not null as ok"
        ).fetchone()
        if not reg or not bool(reg["ok"]):
            return []
        has_excl = bool(
            conn.execute(
                """
                select 1
                from information_schema.columns
                where
                    table_schema = 'intermediate'
                    and table_name = 'int_player_identity'
                    and column_name = 'is_mart_excluded'
                limit 1
                """
            ).fetchone()
        )
        excl_clause = "and not coalesce(is_mart_excluded, false)" if has_excl else ""
        # excl_clause is strictly one of two hardcoded literals above.
        rows = conn.execute(
            f"""
            select
                source_system,
                canonical_source_player_id,
                source_full_name,
                source_name_ja,
                source_country_code_ioc,
                source_dob,
                source_birth_year,
                gender
            from intermediate.int_player_identity
            where
                not is_wtt_matched
                and not is_wtt_blocked
                {excl_clause}
                and source_system = anchor_source_system
                and canonical_source_player_id = anchor_source_player_id
            order by source_priority, source_full_name, canonical_source_player_id
            """  # noqa: S608
        ).fetchall()
    result: list[dict[str, str]] = []
    for r in rows:
        details = []
        name_ja = _clean_text(r.get("source_name_ja"))
        if name_ja:
            details.append(f"ja={name_ja}")
        result.append(
            {
                "review_type": "manual_lookup",
                "decision": "",
                "manual_ittf_id": "",
                "source_system": _clean_text(r.get("source_system")).lower(),
                "source_id": _clean_text(r.get("canonical_source_player_id")),
                "source_name": _clean_text(r.get("source_full_name")),
                "source_country": _clean_text(r.get("source_country_code_ioc")),
                "source_dob": _format_birth_date_or_year(
                    r.get("source_dob"), r.get("source_birth_year")
                ),
                "source_details": "; ".join(details),
                "target_system": "wtt",
                "target_id": "",
                "target_name": "",
                "target_country": "",
                "target_dob": "",
                "target_details": "",
                "gender": _clean_text(r.get("gender")),
                "match_reason": "unmatched_cluster_anchor",
                "suggested_action": "enter_manual_ittf_id",
                "same_country": "",
                "override_preview": "manual_ittf_id: ittf=<id>",
                "notes": "",
            }
        )
    return result


def _fetch_league_player_enrichment(
    conn: Connection[Any],
    league: str,
    player_ids: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """Fetch optional enrichment columns from ``int_<league>_players``."""
    if not player_ids or not _SAFE_IDENT_RE.match(league):
        return {}
    schema_name = f"intermediate_{league}"
    table_name = f"int_{league}_players"
    id_col = f"canonical_{league}_player_id"

    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        cols_rows = conn.execute(
            """
            select column_name
            from information_schema.columns
            where table_schema = %s and table_name = %s
            """,
            (schema_name, table_name),
        ).fetchall()
        available = {str(r["column_name"]) for r in cols_rows}
        if id_col not in available:
            return {}

        wanted = [
            id_col,
            *(
                c
                for c in (*_INTRA_ATTR_COLS, *_INTRA_COUNT_COLS, *_INTRA_TEAM_COLS)
                if c in available
            ),
        ]
        query = sql.SQL("select {} from {}.{} where {} = any(%s)").format(
            sql.SQL(", ").join(sql.Identifier(c) for c in wanted),
            sql.Identifier(schema_name),
            sql.Identifier(table_name),
            sql.Identifier(id_col),
        )
        rows = conn.execute(query, (list(player_ids),)).fetchall()
    return {_clean_text(r[id_col]): dict(r) for r in rows}


def _build_override_ref_sets(
    existing_overrides: Sequence[Mapping[str, str]],
) -> tuple[set[OverrideKey], set[OverrideKey]]:
    sources: set[OverrideKey] = set()
    targets: set[OverrideKey] = set()
    for row in existing_overrides:
        src_sys = _clean_text(row.get("source_system")).lower()
        src_id = _clean_text(row.get("source_player_id"))
        if src_sys and src_id:
            sources.add((src_sys, src_id))
        tgt_sys = _clean_text(row.get("target_source_system")).lower()
        tgt_id = _clean_text(row.get("target_source_player_id"))
        if tgt_sys and tgt_id and tgt_sys != "none" and tgt_id.lower() != "none":
            targets.add((tgt_sys, tgt_id))
    return sources, targets


def _intra_rank_key(
    league: str,
    player_id: str,
    has_dob: bool,
    profile: Mapping[str, Any],
    override_sources: set[OverrideKey],
    override_targets: set[OverrideKey],
) -> tuple[int, int, int, int, int, str]:
    """Higher tuple (except tie-break) means prefer keeping this ID."""
    key = (league, player_id)
    is_target = 1 if key in override_targets else 0
    is_source = 1 if key in override_sources else 0
    dob_flag = 1 if has_dob or profile.get("dob") is not None else 0
    attr_count = sum(
        1 for col in _INTRA_ATTR_COLS if _clean_text(profile.get(col)) != ""
    )
    id_count = sum(
        int(profile[col])
        for col in _INTRA_COUNT_COLS
        if isinstance(profile.get(col), int) and not isinstance(profile.get(col), bool)
    )
    return (is_target, is_source, dob_flag, attr_count, id_count, player_id)


def _format_intra_details(
    profile: Mapping[str, Any],
    has_dob: bool,
    is_override_target: bool,
    is_override_source: bool,
) -> str:
    parts: list[str] = []
    if is_override_target:
        parts.append("override_target")
    if is_override_source:
        parts.append("has_override")
    parts.append(
        "has_dob"
        if (has_dob or profile.get("dob") is not None)
        else (
            f"birth_year={_clean_text(profile.get('birth_year'))}"
            if _clean_text(profile.get("birth_year"))
            else "no_dob"
        )
    )
    for col in ("hand", "grip", "style"):
        val = _clean_text(profile.get(col))
        if val:
            parts.append(val)
    for col in _INTRA_COUNT_COLS:
        val_raw = profile.get(col)
        if isinstance(val_raw, int) and not isinstance(val_raw, bool):
            parts.append(f"{col}={val_raw}")
    for col in _INTRA_TEAM_COLS:
        val = _clean_text(profile.get(col))
        if val:
            parts.append(f"team={val}")
            break
    return "; ".join(parts)


def _intra_match_reason(row: Mapping[str, Any]) -> str:
    reasons: list[str] = []
    d1 = _format_dob(row.get("player_1_dob"))
    d2 = _format_dob(row.get("player_2_dob"))
    c1 = _clean_text(row.get("player_1_country"))
    c2 = _clean_text(row.get("player_2_country"))
    if d1 and d2 and d1 == d2 and c1 and c2 and c1.upper() == c2.upper():
        reasons.append("dob_country")
    e1 = _clean_text(row.get("player_1_extra_name"))
    e2 = _clean_text(row.get("player_2_extra_name"))
    if e1 and e2 and e1 == e2:
        reasons.append("extra_exact_name")
    fuzzy = _clean_text(row.get("fuzzy_match_reason"))
    if not reasons and fuzzy:
        reasons.append(fuzzy)
    if not reasons:
        reasons.append("name_tokens")
    return "+".join(reasons)


def _build_wtt_review_row(r: Mapping[str, Any]) -> dict[str, str]:
    src_sys = _clean_text(r.get("source_system")).lower()
    src_id = _clean_text(r.get("canonical_source_player_id"))
    src_country = _clean_text(r.get("source_country_code_ioc"))
    tgt_id = _clean_text(r.get("candidate_ittf_id"))
    tgt_country = _clean_text(r.get("candidate_wtt_country"))
    tgt_org = _clean_text(r.get("candidate_wtt_org"))
    src_details = []
    name_ja = _clean_text(r.get("source_name_ja"))
    if name_ja:
        src_details.append(f"ja={name_ja}")
    tgt_details = []
    if tgt_org:
        tgt_details.append(f"org={tgt_org}")
    sql_same_country = r.get("same_country")
    if isinstance(sql_same_country, bool):
        same_country_str = "true" if sql_same_country else "false"
    elif src_country and (tgt_country or tgt_org):
        targets = {c.upper() for c in (tgt_country, tgt_org) if c}
        same_country_str = "true" if src_country.upper() in targets else "false"
    else:
        same_country_str = _same_country(src_country, tgt_country)
    return {
        "review_type": "wtt_match",
        "decision": "",
        "source_system": src_sys,
        "source_id": src_id,
        "source_name": _clean_text(r.get("source_full_name")),
        "source_country": src_country,
        "source_dob": _format_birth_date_or_year(
            r.get("source_dob"), r.get("source_birth_year")
        ),
        "source_details": "; ".join(src_details),
        "target_system": "wtt",
        "target_id": tgt_id,
        "target_name": _clean_text(r.get("candidate_wtt_name")),
        "target_country": tgt_country,
        "target_dob": _format_dob(r.get("candidate_wtt_dob")),
        "target_details": "; ".join(tgt_details),
        "gender": _clean_text(r.get("gender")),
        "match_reason": _clean_text(r.get("match_reason")),
        "suggested_action": "link_to_wtt",
        "same_country": same_country_str,
        "override_preview": f"yes: ittf={tgt_id} | no: NONE (WTT only)",
        "notes": "",
    }


def _build_cross_league_review_row(r: Mapping[str, Any]) -> dict[str, str]:
    hi_sys = _clean_text(r.get("higher_source_system")).lower()
    hi_id = _clean_text(r.get("higher_player_id"))
    hi_name = _clean_text(r.get("higher_full_name"))
    hi_dob = _format_birth_date_or_year(r.get("higher_dob"), r.get("higher_birth_year"))
    hi_country = _clean_text(r.get("higher_country_ioc"))
    hi_ittf = _clean_text(r.get("higher_ittf_id"))

    lo_sys = _clean_text(r.get("lower_source_system")).lower()
    lo_id = _clean_text(r.get("lower_player_id"))
    lo_name = _clean_text(r.get("lower_full_name"))
    lo_dob = _format_birth_date_or_year(r.get("lower_dob"), r.get("lower_birth_year"))
    lo_country = _clean_text(r.get("lower_country_ioc"))
    lo_ittf = _clean_text(r.get("lower_ittf_id"))
    lo_size = _clean_text(r.get("lower_cluster_size"))

    action = _clean_text(r.get("suggested_action"))
    same_c = _same_country(hi_country, lo_country)

    if action == "set_target_ittf_id_on_lower":
        return {
            "review_type": "cross_league_match",
            "decision": "",
            "source_system": lo_sys,
            "source_id": lo_id,
            "source_name": lo_name,
            "source_country": lo_country,
            "source_dob": lo_dob,
            "source_details": f"cluster_size={lo_size}" if lo_size else "",
            "target_system": "wtt",
            "target_id": hi_ittf,
            "target_name": hi_name,
            "target_country": hi_country,
            "target_dob": hi_dob,
            "target_details": f"via {hi_sys}:{hi_id} (ittf={hi_ittf})",
            "gender": _clean_text(r.get("gender")),
            "match_reason": _clean_text(r.get("match_reason")),
            "suggested_action": action,
            "same_country": same_c,
            "override_preview": f"yes: ittf={hi_ittf} (no: manual)",
            "notes": "",
        }
    if action == "set_target_ittf_id_on_higher":
        return {
            "review_type": "cross_league_match",
            "decision": "",
            "source_system": hi_sys,
            "source_id": hi_id,
            "source_name": hi_name,
            "source_country": hi_country,
            "source_dob": hi_dob,
            "source_details": "higher-priority anchor",
            "target_system": "wtt",
            "target_id": lo_ittf,
            "target_name": lo_name,
            "target_country": lo_country,
            "target_dob": lo_dob,
            "target_details": (
                f"via {lo_sys}:{lo_id} (ittf={lo_ittf}, cluster_size={lo_size})"
            ),
            "gender": _clean_text(r.get("gender")),
            "match_reason": _clean_text(r.get("match_reason")),
            "suggested_action": action,
            "same_country": same_c,
            "override_preview": f"yes: ittf={lo_ittf} (no: manual)",
            "notes": "",
        }
    if action == "repoint_lower_cluster_members_to_higher":
        preview = "manual only (multi-member cluster)"
    else:
        preview = f"yes: {hi_sys}:{hi_id} | no: NONE/NONE (global)"

    lo_details = f"cluster_size={lo_size}" if lo_size else ""
    hi_details = f"ittf={hi_ittf}" if hi_ittf else ""
    return {
        "review_type": "cross_league_match",
        "decision": "",
        "source_system": lo_sys,
        "source_id": lo_id,
        "source_name": lo_name,
        "source_country": lo_country,
        "source_dob": lo_dob,
        "source_details": lo_details,
        "target_system": hi_sys,
        "target_id": hi_id,
        "target_name": hi_name,
        "target_country": hi_country,
        "target_dob": hi_dob,
        "target_details": hi_details,
        "gender": _clean_text(r.get("gender")),
        "match_reason": _clean_text(r.get("match_reason")),
        "suggested_action": action,
        "same_country": same_c,
        "override_preview": preview,
        "notes": "",
    }


def _build_intra_league_review_row(
    league: str,
    r: Mapping[str, Any],
    profiles: Mapping[str, Mapping[str, Any]],
    override_sources: set[OverrideKey],
    override_targets: set[OverrideKey],
) -> dict[str, str]:
    p1_id = _clean_text(r.get("player_1_id"))
    p2_id = _clean_text(r.get("player_2_id"))
    p1_prof = profiles.get(p1_id, {})
    p2_prof = profiles.get(p2_id, {})
    p1_exact_dob = _format_dob(r.get("player_1_dob") or p1_prof.get("dob"))
    p2_exact_dob = _format_dob(r.get("player_2_dob") or p2_prof.get("dob"))
    p1_dob = _format_birth_date_or_year(p1_exact_dob, p1_prof.get("birth_year"))
    p2_dob = _format_birth_date_or_year(p2_exact_dob, p2_prof.get("birth_year"))
    p1_rank = _intra_rank_key(
        league, p1_id, bool(p1_exact_dob), p1_prof, override_sources, override_targets
    )
    p2_rank = _intra_rank_key(
        league, p2_id, bool(p2_exact_dob), p2_prof, override_sources, override_targets
    )

    # Compare without final player_id tie-break so smaller ID stays on keep side
    # (numerically for integer IDs like Polish/ETTU IDs, lexicographically else).
    keep_p1 = (
        p1_rank[:-1] > p2_rank[:-1]
        if p1_rank[:-1] != p2_rank[:-1]
        else _id_sort_key(p1_id) < _id_sort_key(p2_id)
    )
    p1_country = _clean_text(
        r.get("player_1_country")
        or p1_prof.get("nationality")
        or p1_prof.get("country_code")
    )
    p2_country = _clean_text(
        r.get("player_2_country")
        or p2_prof.get("nationality")
        or p2_prof.get("country_code")
    )
    if keep_p1:
        keep_id, keep_name, keep_dob, keep_exact_dob, keep_country, keep_prof = (
            p1_id,
            _clean_text(r.get("player_1_name")),
            p1_dob,
            bool(p1_exact_dob),
            p1_country,
            p1_prof,
        )
        drop_id, drop_name, drop_dob, drop_exact_dob, drop_country, drop_prof = (
            p2_id,
            _clean_text(r.get("player_2_name")),
            p2_dob,
            bool(p2_exact_dob),
            p2_country,
            p2_prof,
        )
    else:
        keep_id, keep_name, keep_dob, keep_exact_dob, keep_country, keep_prof = (
            p2_id,
            _clean_text(r.get("player_2_name")),
            p2_dob,
            bool(p2_exact_dob),
            p2_country,
            p2_prof,
        )
        drop_id, drop_name, drop_dob, drop_exact_dob, drop_country, drop_prof = (
            p1_id,
            _clean_text(r.get("player_1_name")),
            p1_dob,
            bool(p1_exact_dob),
            p1_country,
            p1_prof,
        )

    drop_details = _format_intra_details(
        drop_prof,
        drop_exact_dob,
        (league, drop_id) in override_targets,
        (league, drop_id) in override_sources,
    )
    keep_details = _format_intra_details(
        keep_prof,
        keep_exact_dob,
        (league, keep_id) in override_targets,
        (league, keep_id) in override_sources,
    )
    return {
        "review_type": "intra_league_dup",
        "decision": "",
        "source_system": league,
        "source_id": drop_id,
        "source_name": drop_name,
        "source_country": drop_country,
        "source_dob": drop_dob,
        "source_details": f"MERGE_AWAY; {drop_details}",
        "target_system": league,
        "target_id": keep_id,
        "target_name": keep_name,
        "target_country": keep_country,
        "target_dob": keep_dob,
        "target_details": f"KEEP; {keep_details}",
        "gender": _clean_text(r.get("gender")),
        "match_reason": _intra_match_reason(r),
        "suggested_action": "merge_source_into_target",
        "same_country": _same_country(drop_country, keep_country),
        "override_preview": f"yes: merge into {league}:{keep_id} (no: unsupported)",
        "notes": "",
    }


def merge_review_rows(
    fresh_rows: Sequence[Mapping[str, str]],
    existing_rows: Sequence[Mapping[str, str]],
    *,
    keep_unmatched_manual: bool = False,
    wtt_matched_keys: set[OverrideKey] | None = None,
) -> tuple[list[dict[str, str]], int, list[str]]:
    """Preserve prior ``decision``, ``manual_ittf_id``, and ``notes`` on refresh."""
    prev_by_key: dict[ReviewKey, dict[str, str]] = {}
    prev_cross_by_src: dict[OverrideKey, list[tuple[ReviewKey, dict[str, str]]]] = (
        defaultdict(list)
    )
    warnings: list[str] = []

    for row in existing_rows:
        cleaned = {k: _clean_text(row.get(k)) for k in REVIEW_FIELDNAMES}
        key = _preservation_key(cleaned)
        existing_prev = prev_by_key.get(key)
        if existing_prev is not None:
            warnings.append(
                f"Duplicate existing review row for {cleaned['review_type']} "
                f"{cleaned['source_system']}:{cleaned['source_id']} -> "
                f"{cleaned['target_system']}:{cleaned['target_id']}; "
                "kept non-empty decision/manual_ittf_id/notes."
            )
            if not existing_prev["decision"] and cleaned["decision"]:
                existing_prev["decision"] = cleaned["decision"]
            if not existing_prev["manual_ittf_id"] and cleaned["manual_ittf_id"]:
                existing_prev["manual_ittf_id"] = cleaned["manual_ittf_id"]
            if not existing_prev["notes"] and cleaned["notes"]:
                existing_prev["notes"] = cleaned["notes"]
            continue
        prev_by_key[key] = cleaned
        if cleaned["review_type"] == "cross_league_match":
            prev_cross_by_src[
                (cleaned["source_system"].lower(), cleaned["source_id"])
            ].append((key, cleaned))

    fresh_keys = {
        _preservation_key({k: _clean_text(f.get(k)) for k in REVIEW_FIELDNAMES})
        for f in fresh_rows
    }
    matched_keys: set[ReviewKey] = set()
    preserved_count = 0
    merged: list[dict[str, str]] = []

    for fresh in fresh_rows:
        row = {k: _clean_text(fresh.get(k)) for k in REVIEW_FIELDNAMES}
        key = _preservation_key(row)
        prev = prev_by_key.get(key)
        if prev is not None:
            matched_keys.add(key)
            has_prior = bool(
                prev["decision"] or prev["manual_ittf_id"] or prev["notes"]
            )
            if (
                row["review_type"] == "intra_league_dup"
                and prev["source_id"] != row["source_id"]
                and has_prior
            ):
                warnings.append(
                    f"Recommended keep direction flipped for {row['source_system']} "
                    f"pair ({row['source_id']}, {row['target_id']}); cleared prior "
                    "decision and kept notes."
                )
                row["notes"] = prev["notes"]
                if prev["notes"]:
                    preserved_count += 1
            elif (
                row["review_type"] == "cross_league_match"
                and prev["suggested_action"] != row["suggested_action"]
                and has_prior
            ):
                warnings.append(
                    f"Suggested action changed for {row['source_system']}:"
                    f"{row['source_id']} ({prev['suggested_action']} -> "
                    f"{row['suggested_action']}); cleared prior decision "
                    "and kept notes."
                )
                row["manual_ittf_id"] = prev["manual_ittf_id"]
                row["notes"] = prev["notes"]
                if prev["notes"] or prev["manual_ittf_id"]:
                    preserved_count += 1
            else:
                row["decision"] = prev["decision"]
                row["manual_ittf_id"] = prev["manual_ittf_id"]
                row["notes"] = prev["notes"]
                if has_prior:
                    preserved_count += 1
        elif row["review_type"] == "cross_league_match":
            unmatched_prevs = [
                p
                for p_key, p in prev_cross_by_src.get(
                    (row["source_system"].lower(), row["source_id"]),
                    [],
                )
                if p_key not in fresh_keys
            ]
            if len(unmatched_prevs) == 1 and unmatched_prevs[0]["notes"]:
                row["notes"] = unmatched_prevs[0]["notes"]
                preserved_count += 1
                warnings.append(
                    f"Target changed for cross-league row {row['source_system']}:"
                    f"{row['source_id']}; kept prior notes and cleared decision."
                )
        merged.append(row)

    matched_wtt = wtt_matched_keys or set()
    for key, prev in prev_by_key.items():
        if key in matched_keys:
            continue
        has_prior = bool(prev["decision"] or prev["manual_ittf_id"] or prev["notes"])
        if not has_prior:
            continue
        src_key = (prev["source_system"].lower(), prev["source_id"])
        if (
            keep_unmatched_manual
            and prev["review_type"] == "manual_lookup"
            and src_key not in matched_wtt
        ):
            merged.append(prev)
            preserved_count += 1
            continue
        warnings.append(
            f"Removed resolved review row {prev['review_type']} "
            f"{prev['source_system']}:{prev['source_id']} -> "
            f"{prev['target_system']}:{prev['target_id']} "
            f"(had decision={prev['decision']!r}, "
            f"manual_ittf_id={prev['manual_ittf_id']!r})."
        )

    return merged, preserved_count, warnings


def _default_note(
    row: Mapping[str, str],
    decision: str,
    *,
    manual_ittf_id: str = "",
) -> str:
    """Build a short note containing NO birth dates."""
    user_note = _clean_text(row.get("notes"))
    if user_note:
        return user_note
    src_name = row["source_name"] or row["source_id"]
    if manual_ittf_id:
        return f"{src_name} -> WTT {manual_ittf_id} (manual ITTF lookup)"
    rtype = row["review_type"]
    tgt_name = row["target_name"] or row["target_id"]
    if rtype == "wtt_match":
        if decision == "yes":
            return f"{src_name} -> {tgt_name} (reviewed match)"
        return f"{src_name}: confirmed not WTT {row['target_id']} ({tgt_name})"
    if rtype == "cross_league_match":
        if decision == "yes":
            return f"{src_name} -> {tgt_name} ({row['suggested_action']})"
        return (
            f"{src_name}: confirmed not {row['target_system']} {row['target_id']} "
            f"({tgt_name})"
        )
    return f"{src_name} duplicate ID -> {row['target_id']}"


def _classify_override_row(row: Mapping[str, str]) -> str:
    ittf = _clean_text(row.get("target_ittf_id"))
    tgt_sys = _clean_text(row.get("target_source_system")).lower()
    tgt_id = _clean_text(row.get("target_source_player_id"))
    src_sys = _clean_text(row.get("source_system")).lower()
    if ittf.upper() == "NONE" and tgt_sys == "none" and tgt_id.lower() == "none":
        return "dual_block"
    if ittf.upper() == "NONE" and not tgt_sys and not tgt_id:
        return "wtt_block"
    if not ittf and tgt_sys == "none" and tgt_id.lower() == "none":
        return "cross_block"
    if ittf and not tgt_sys and not tgt_id:
        return "wtt_link"
    if not ittf and tgt_sys == src_sys and tgt_id:
        return "intra_merge"
    if not ittf and tgt_sys and tgt_sys != src_sys and tgt_id:
        return "cross_link"
    return "invalid"


def _same_override_effect(a: Mapping[str, str], b: Mapping[str, str]) -> bool:
    return (
        _clean_text(a.get("source_system")).lower()
        == _clean_text(b.get("source_system")).lower()
        and _clean_text(a.get("source_player_id"))
        == _clean_text(b.get("source_player_id"))
        and _clean_text(a.get("target_ittf_id")) == _clean_text(b.get("target_ittf_id"))
        and _clean_text(a.get("target_source_system")).lower()
        == _clean_text(b.get("target_source_system")).lower()
        and _clean_text(a.get("target_source_player_id"))
        == _clean_text(b.get("target_source_player_id"))
    )


def _merge_notes(existing_note: str, new_note: str) -> str:
    if not existing_note:
        return new_note
    if not new_note:
        return existing_note
    existing_parts = [p.strip() for p in existing_note.split(";")]
    if new_note.strip() in existing_parts:
        return existing_note
    return f"{existing_note}; {new_note}"


def plan_identity_override_updates(
    review_rows: Sequence[Mapping[str, str]],
    existing_overrides: Sequence[Mapping[str, str]],
    *,
    context: LiveIdentityContext | None = None,
) -> ApplyPlan:
    """Validate review decisions and produce deterministic override updates."""
    ctx = context or LiveIdentityContext({}, {}, set(), {})
    warnings: list[str] = []
    errors: list[str] = []
    skipped_existing = 0
    skipped_redundant_no = 0

    existing_by_key: dict[OverrideKey, dict[str, str]] = {}
    for row in existing_overrides:
        key = (
            _clean_text(row.get("source_system")).lower(),
            _clean_text(row.get("source_player_id")),
        )
        if key[0] and key[1]:
            if key in existing_by_key:
                errors.append(
                    f"Duplicate existing override key in "
                    f"corrections.player_identity: {key[0]}:{key[1]}."
                )
            existing_by_key[key] = {
                k: _clean_text(row.get(k)) for k in OVERRIDE_FIELDNAMES
            }

    normalized_reviews: list[dict[str, str]] = []
    for idx, raw in enumerate(review_rows, start=2):
        row = {k: _clean_text(raw.get(k)) for k in REVIEW_FIELDNAMES}
        decision = row["decision"].lower()
        row["decision"] = decision
        if row["review_type"] not in _VALID_REVIEW_TYPES:
            errors.append(f"Line {idx}: unknown review_type {row['review_type']!r}.")
            continue
        for id_field in ("source_id", "target_id"):
            if row[id_field] and _FLOAT_ID_RE.match(row[id_field]):
                errors.append(
                    f"Line {idx}: {id_field} {row[id_field]!r} looks corrupted by "
                    "Excel (.0 or scientific notation). Format ID columns as Text "
                    "and retry."
                )
        manual_ittf_id = row["manual_ittf_id"]
        if manual_ittf_id:
            if not _ITTF_ID_RE.match(manual_ittf_id):
                errors.append(
                    f"Line {idx}: invalid manual_ittf_id {manual_ittf_id!r} for "
                    f"{row['source_system']}:{row['source_id']} "
                    "(must be a positive integer ITTF ID)."
                )
                continue
            if row["review_type"] == "intra_league_dup":
                errors.append(
                    f"Line {idx}: cannot set manual_ittf_id on intra_league_dup row "
                    f"{row['source_system']}:{row['source_id']} vs {row['target_id']} "
                    "(ambiguous which ID gets it). Put it on a manual_lookup row."
                )
                continue
            if decision == "no":
                errors.append(
                    f"Line {idx}: cannot set both decision='no' and "
                    f"manual_ittf_id={manual_ittf_id!r} for "
                    f"{row['source_system']}:{row['source_id']}."
                )
                continue
            if not row["source_system"] or not row["source_id"]:
                errors.append(
                    f"Line {idx}: missing source_system/source_id for "
                    f"manual_ittf_id={manual_ittf_id!r}."
                )
                continue
        if decision and decision not in _VALID_DECISIONS:
            errors.append(
                f"Line {idx}: invalid decision {row['decision']!r} "
                f"for {row['source_system']}:{row['source_id']} "
                "(use yes, no, or leave blank)."
            )
            continue
        if decision and row["review_type"] == "manual_lookup":
            errors.append(
                f"Line {idx}: manual_lookup row {row['source_system']}:"
                f"{row['source_id']} does not use decision={decision!r}; "
                "enter an ID in manual_ittf_id instead."
            )
            continue
        if decision and (
            not row["source_system"]
            or not row["source_id"]
            or not row["target_system"]
            or not row["target_id"]
        ):
            errors.append(
                f"Line {idx}: missing source/target system or ID for "
                f"{row['review_type']} decision {decision!r}."
            )
            continue
        if (
            decision == "yes"
            and row["target_id"].upper() == "NONE"
            and row["review_type"] in ("wtt_match", "cross_league_match")
        ):
            errors.append(
                f"Line {idx}: cannot apply 'yes' with target_id='NONE' "
                f"for {row['source_system']}:{row['source_id']}."
            )
            continue
        normalized_reviews.append(row)

    # Index sibling decisions for WTT and link_lower_to_higher cross-league rows.
    wtt_siblings: dict[OverrideKey, list[dict[str, str]]] = defaultdict(list)
    cross_siblings: dict[OverrideKey, list[dict[str, str]]] = defaultdict(list)
    for row in normalized_reviews:
        key = (row["source_system"].lower(), row["source_id"])
        if row["review_type"] == "wtt_match":
            wtt_siblings[key].append(row)
        elif (
            row["review_type"] == "cross_league_match"
            and row["suggested_action"] == "link_lower_to_higher"
        ):
            cross_siblings[key].append(row)

    # Gather desired actions per override key before checking global invariants.
    desired_by_key: dict[OverrideKey, list[dict[str, str]]] = defaultdict(list)
    manual_ittf_ids_requested: set[str] = set()
    for row in normalized_reviews:
        decision = row["decision"]
        manual_ittf_id = row["manual_ittf_id"]
        if not decision and not manual_ittf_id:
            continue
        rtype = row["review_type"]
        src_sys = row["source_system"].lower()
        src_id = row["source_id"]
        tgt_sys = row["target_system"].lower()
        tgt_id = row["target_id"]
        key = (src_sys, src_id)

        if manual_ittf_id:
            manual_ittf_ids_requested.add(manual_ittf_id)
            desired_by_key[key].append(
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": manual_ittf_id,
                    "target_source_system": "",
                    "target_source_player_id": "",
                    "notes": _default_note(
                        row, decision, manual_ittf_id=manual_ittf_id
                    ),
                }
            )
            if not decision:
                continue
        if rtype == "manual_lookup":
            continue
        note = _default_note(row, decision)

        if rtype == "wtt_match":
            if decision == "yes":
                desired_by_key[key].append(
                    {
                        "source_system": src_sys,
                        "source_player_id": src_id,
                        "target_ittf_id": tgt_id,
                        "target_source_system": "",
                        "target_source_player_id": "",
                        "notes": note,
                    }
                )
            else:
                sibs = wtt_siblings[key]
                if any(s["decision"] == "yes" or s["manual_ittf_id"] for s in sibs):
                    skipped_redundant_no += 1
                    continue
                if any(s["decision"] == "" for s in sibs):
                    errors.append(
                        f"Cannot block WTT for {src_sys}:{src_id}: another WTT "
                        "candidate row for this player is still blank. Mark all "
                        "candidates no (or mark the real match yes)."
                    )
                    continue
                desired_by_key[key].append(
                    {
                        "source_system": src_sys,
                        "source_player_id": src_id,
                        "target_ittf_id": "NONE",
                        "target_source_system": "",
                        "target_source_player_id": "",
                        "notes": note,
                    }
                )
        elif rtype == "cross_league_match":
            action = row["suggested_action"]
            if action == "repoint_lower_cluster_members_to_higher":
                errors.append(
                    f"Cannot auto-apply multi-member cluster row {src_sys}:{src_id} "
                    f"-> {tgt_sys}:{tgt_id} ({action}); edit "
                    "corrections.player_identity via `make review-ui`."
                )
                continue
            if action in (
                "set_target_ittf_id_on_lower",
                "set_target_ittf_id_on_higher",
            ):
                if decision == "no":
                    errors.append(
                        f"Cannot apply 'no' to {src_sys}:{src_id} ({action}): "
                        "blocking here would globally hide either all WTT matches "
                        "or all cross-league matches. Leave blank or add the "
                        "specific NONE block in `make review-ui`."
                    )
                    continue
                desired_by_key[key].append(
                    {
                        "source_system": src_sys,
                        "source_player_id": src_id,
                        "target_ittf_id": tgt_id,
                        "target_source_system": "",
                        "target_source_player_id": "",
                        "notes": note,
                    }
                )
            elif action == "link_lower_to_higher":
                if decision == "yes":
                    desired_by_key[key].append(
                        {
                            "source_system": src_sys,
                            "source_player_id": src_id,
                            "target_ittf_id": "",
                            "target_source_system": tgt_sys,
                            "target_source_player_id": tgt_id,
                            "notes": note,
                        }
                    )
                else:
                    sibs = cross_siblings[key]
                    if any(s["decision"] == "yes" for s in sibs):
                        skipped_redundant_no += 1
                        continue
                    if any(s["decision"] == "" for s in sibs):
                        errors.append(
                            f"Cannot apply cross-league NONE/NONE block for "
                            f"{src_sys}:{src_id}: another cross-league candidate "
                            "for this player is still blank."
                        )
                        continue
                    warnings.append(
                        f"Cross-league 'no' on {src_sys}:{src_id} adds a global "
                        "NONE/NONE block for that player's cluster."
                    )
                    desired_by_key[key].append(
                        {
                            "source_system": src_sys,
                            "source_player_id": src_id,
                            "target_ittf_id": "",
                            "target_source_system": "NONE",
                            "target_source_player_id": "NONE",
                            "notes": note,
                        }
                    )
            else:
                errors.append(
                    f"Unknown suggested_action {action!r} for {src_sys}:{src_id}."
                )
        elif rtype == "intra_league_dup":
            if decision == "no":
                errors.append(
                    f"Cannot apply 'no' to intra_league_dup {src_sys}:{src_id} vs "
                    f"{tgt_id}: players_possible_duplicates has no block sentinel "
                    "in dbt yet. Leave blank (or keep 'no' as a note in the review "
                    "CSV; dbt will continue warning on this pair)."
                )
                continue
            desired_by_key[key].append(
                {
                    "source_system": src_sys,
                    "source_player_id": src_id,
                    "target_ittf_id": "",
                    "target_source_system": src_sys,
                    "target_source_player_id": tgt_id,
                    "notes": note,
                }
            )

    # Collapse per-key actions (identical effects, block merges, dual blocks).
    collapsed_batch: dict[OverrideKey, dict[str, str]] = {}
    for key, actions in desired_by_key.items():
        kinds = {_classify_override_row(a) for a in actions}
        if len(actions) == 1:
            collapsed_batch[key] = actions[0]
        elif (
            all(_same_override_effect(actions[0], a) for a in actions[1:])
            or kinds <= {"wtt_block"}
            or kinds <= {"cross_block"}
        ):
            note = ""
            for a in actions:
                note = _merge_notes(note, a["notes"])
            collapsed_batch[key] = {**actions[0], "notes": note}
        elif kinds <= {"wtt_block", "cross_block", "dual_block"}:
            note = ""
            for a in actions:
                note = _merge_notes(note, a["notes"])
            collapsed_batch[key] = {
                "source_system": key[0],
                "source_player_id": key[1],
                "target_ittf_id": "NONE",
                "target_source_system": "NONE",
                "target_source_player_id": "NONE",
                "notes": note,
            }
        else:
            errors.append(
                f"Conflicting decisions in review CSV for {key[0]}:{key[1]} "
                f"({', '.join(sorted(kinds))}). Keep only one action per player."
            )

    # Reconcile batch against existing overrides (idempotent skips & upgrades).
    appends: list[dict[str, str]] = []
    upgrades: dict[OverrideKey, dict[str, str]] = {}
    final_state: dict[OverrideKey, dict[str, str]] = dict(existing_by_key)

    for key in sorted(collapsed_batch):
        cand = collapsed_batch[key]
        existing = existing_by_key.get(key)
        if existing is None:
            appends.append(cand)
            final_state[key] = cand
            continue
        if _same_override_effect(existing, cand):
            skipped_existing += 1
            continue
        ex_kind = _classify_override_row(existing)
        ca_kind = _classify_override_row(cand)
        if ex_kind == "dual_block" and ca_kind in ("wtt_block", "cross_block"):
            skipped_existing += 1
            continue
        if {ex_kind, ca_kind} in (
            {"wtt_block", "cross_block"},
            {"wtt_block", "dual_block"},
            {"cross_block", "dual_block"},
        ):
            upgraded = {
                "source_system": key[0],
                "source_player_id": key[1],
                "target_ittf_id": "NONE",
                "target_source_system": "NONE",
                "target_source_player_id": "NONE",
                "notes": _merge_notes(existing["notes"], cand["notes"]),
            }
            upgrades[key] = upgraded
            final_state[key] = upgraded
        else:
            errors.append(
                f"Conflict for {key[0]}:{key[1]}: already overridden in "
                f"corrections.player_identity as {ex_kind} "
                f"(target_ittf_id={existing['target_ittf_id']!r}, "
                f"target_source={existing['target_source_system']}:"
                f"{existing['target_source_player_id']}); review CSV asks "
                f"for {ca_kind}."
            )

    # Validate global invariants across existing + planned overrides (plus live DB).
    batch_keys = {
        (r["source_system"].lower(), r["source_player_id"]) for r in appends
    } | set(upgrades)
    all_override_sources = set(existing_by_key)
    all_override_targets: set[OverrideKey] = set()
    for r in existing_by_key.values():
        ts = r["target_source_system"].lower()
        ti = r["target_source_player_id"]
        if ts and ti and ts != "none" and ti.lower() != "none":
            all_override_targets.add((ts, ti))

    # Build effective cross-league links (live auto-links + existing/batch overrides).
    effective_cross_links: dict[OverrideKey, OverrideKey] = {}
    for src_key, anc_key in (ctx.known_linked_anchor_by_key or {}).items():
        override_row = final_state.get(src_key)
        if override_row is not None and _classify_override_row(override_row) in (
            "cross_block",
            "dual_block",
            "wtt_link",
            "cross_link",
        ):
            continue
        effective_cross_links[src_key] = anc_key
    for src_key, r in final_state.items():
        if _classify_override_row(r) == "cross_link":
            effective_cross_links[src_key] = (
                r["target_source_system"].lower(),
                r["target_source_player_id"],
            )

    children_by_anchor: dict[OverrideKey, set[OverrideKey]] = defaultdict(set)
    anchor_claims: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for (src_sys, src_id), (anc_sys, anc_id) in effective_cross_links.items():
        children_by_anchor[(anc_sys, anc_id)].add((src_sys, src_id))
        anchor_claims[(src_sys, anc_sys, anc_id)].add(src_id)

    # Effective ITTF ID per player, propagating across cross-league clusters.
    effective_ittf_by_key: dict[OverrideKey, str] = {}
    for src_key, ittf_id in ctx.known_ittf_by_key.items():
        override_row = final_state.get(src_key)
        if override_row is not None and _classify_override_row(override_row) in (
            "wtt_link",
            "wtt_block",
            "dual_block",
        ):
            continue
        effective_ittf_by_key[src_key] = ittf_id
    for src_key, r in final_state.items():
        if _classify_override_row(r) == "wtt_link":
            effective_ittf_by_key[src_key] = r["target_ittf_id"]

    ittf_claims: dict[tuple[str, str], set[str]] = defaultdict(set)
    for (src_sys, src_id), ittf_id in effective_ittf_by_key.items():
        ittf_claims[(src_sys, ittf_id)].add(src_id)
    for (src_sys, src_id), (anc_sys, anc_id) in effective_cross_links.items():
        inherited_ittf = effective_ittf_by_key.get((anc_sys, anc_id), "")
        if inherited_ittf:
            ittf_claims[(src_sys, inherited_ittf)].add(src_id)

    for key in sorted(batch_keys):
        r = final_state[key]
        kind = _classify_override_row(r)
        src_sys, src_id = key
        tgt_sys = r["target_source_system"].lower()
        tgt_id = r["target_source_player_id"]
        tgt_key = (tgt_sys, tgt_id)

        known_src_ids = ctx.existing_canonical_ids.get(src_sys)
        if known_src_ids and src_id not in known_src_ids:
            errors.append(
                f"Unknown canonical player ID {src_sys}:{src_id} "
                "(not found in intermediate.int_player_identity)."
            )
        if kind == "cross_link":
            known_tgt_ids = ctx.existing_canonical_ids.get(tgt_sys)
            if known_tgt_ids and tgt_id not in known_tgt_ids:
                errors.append(
                    f"Unknown target canonical player ID {tgt_sys}:{tgt_id} "
                    "(not found in intermediate.int_player_identity)."
                )
        elif kind == "intra_merge":
            known_tgt_ids = ctx.existing_canonical_ids.get(src_sys)
            if known_tgt_ids and tgt_id not in known_tgt_ids:
                errors.append(
                    f"Unknown target canonical player ID {src_sys}:{tgt_id} "
                    "(not found in intermediate.int_player_identity)."
                )

        if kind == "wtt_link":
            target_ittf = r["target_ittf_id"]
            if key in ctx.known_wtt_blocked_keys:
                errors.append(
                    f"Cannot link WTT-blocked {src_sys}:{src_id} (or its cluster) "
                    f"to WTT {target_ittf}."
                )
            wtt_genders = ctx.known_wtt_genders or {}
            raw_genders = ctx.known_raw_wtt_genders or {}
            wtt_gender = wtt_genders.get(target_ittf) or raw_genders.get(target_ittf)
            src_gender = (ctx.known_gender_by_key or {}).get(key, "")
            if wtt_gender and src_gender and wtt_gender != src_gender:
                errors.append(
                    f"Gender mismatch for {src_sys}:{src_id} ({src_gender}) -> "
                    f"WTT {target_ittf} ({wtt_gender})."
                )
            claimants = ittf_claims[(src_sys, target_ittf)]
            if len(claimants) > 1:
                errors.append(
                    f"Same-league ITTF collision for {src_sys} -> ittf "
                    f"{target_ittf}: claimed by {sorted(claimants)}."
                )
            for child_sys, child_id in sorted(children_by_anchor.get(key, ())):
                child_ittf = ctx.known_ittf_by_key.get((child_sys, child_id), "")
                if child_ittf and child_ittf != target_ittf:
                    errors.append(
                        f"Cannot set ittf={target_ittf} on {src_sys}:{src_id}: "
                        f"linked player {child_sys}:{child_id} already has "
                        f"ittf={child_ittf}."
                    )
                child_claimants = ittf_claims[(child_sys, target_ittf)]
                if len(child_claimants) > 1:
                    errors.append(
                        f"Transitive same-league ITTF collision for {child_sys} -> "
                        f"ittf {target_ittf}: claimed by "
                        f"{sorted(child_claimants)}."
                    )
        elif kind == "intra_merge":
            if src_id == tgt_id:
                errors.append(f"Self-loop rejected for {src_sys}:{src_id}.")
            if key in all_override_targets:
                errors.append(
                    f"Cannot merge away {src_sys}:{src_id}: it is already a target "
                    "of an existing override."
                )
            for other_key, other_r in final_state.items():
                if other_key == key:
                    continue
                if _classify_override_row(other_r) == "intra_merge" and other_key == (
                    src_sys,
                    tgt_id,
                ):
                    errors.append(
                        f"Intra-league chain rejected: {src_sys}:{src_id} -> "
                        f"{tgt_id} -> {other_r['target_source_player_id']}."
                    )
                if (
                    _classify_override_row(other_r) == "intra_merge"
                    and other_key[0] == src_sys
                    and other_r["target_source_player_id"] == src_id
                    and other_key not in all_override_sources
                ):
                    errors.append(
                        f"Intra-league chain rejected in batch: {other_key[1]} -> "
                        f"{src_id} -> {tgt_id}."
                    )
                if (
                    _classify_override_row(other_r) == "cross_link"
                    and (
                        other_r["target_source_system"].lower(),
                        other_r["target_source_player_id"],
                    )
                    == key
                ):
                    errors.append(
                        f"Cannot merge away {src_sys}:{src_id}: targeted by "
                        f"cross-league link from {other_key[0]}:{other_key[1]}."
                    )
        elif kind == "cross_link":
            if (
                src_sys in ctx.source_priorities
                and tgt_sys in ctx.source_priorities
                and ctx.source_priorities[tgt_sys] >= ctx.source_priorities[src_sys]
            ):
                errors.append(
                    f"Invalid anchor direction for {src_sys}:{src_id} -> "
                    f"{tgt_sys}:{tgt_id} (target must be higher priority)."
                )
            claimants = anchor_claims[(src_sys, tgt_sys, tgt_id)]
            if len(claimants) > 1:
                errors.append(
                    f"Same-league anchor collision for {src_sys} -> "
                    f"{tgt_sys}:{tgt_id}: claimed by {sorted(claimants)}."
                )
            tgt_row = final_state.get(tgt_key)
            if tgt_row is not None and _classify_override_row(tgt_row) in (
                "cross_link",
                "intra_merge",
            ):
                errors.append(
                    f"Chained cross-league redirect rejected: {src_sys}:{src_id} -> "
                    f"{tgt_sys}:{tgt_id} (target already redirects)."
                )
            # Check if a cross-league link chains INTO this row.
            for other_key, other_r in final_state.items():
                if (
                    _classify_override_row(other_r) == "cross_link"
                    and (
                        other_r["target_source_system"].lower(),
                        other_r["target_source_player_id"],
                    )
                    == key
                ):
                    errors.append(
                        f"Chained cross-league redirect rejected: "
                        f"{other_key[0]}:{other_key[1]} -> {src_sys}:{src_id} -> "
                        f"{tgt_sys}:{tgt_id}."
                    )
            src_blocked = key in ctx.known_wtt_blocked_keys
            tgt_kind = _classify_override_row(tgt_row) if tgt_row is not None else ""
            tgt_blocked = tgt_key in ctx.known_wtt_blocked_keys or tgt_kind in (
                "wtt_block",
                "dual_block",
            )
            tgt_ittf = effective_ittf_by_key.get(tgt_key, "")
            own_src_ittf = ctx.known_ittf_by_key.get(key, "")
            if tgt_ittf and own_src_ittf and own_src_ittf != tgt_ittf:
                errors.append(
                    f"Cannot link {src_sys}:{src_id} (ittf={own_src_ittf}) to "
                    f"{tgt_sys}:{tgt_id} (ittf={tgt_ittf}): conflicting ITTF IDs."
                )
            if tgt_ittf:
                claimants = ittf_claims[(src_sys, tgt_ittf)]
                if len(claimants) > 1:
                    errors.append(
                        f"Transitive same-league ITTF collision for {src_sys} -> "
                        f"ittf {tgt_ittf}: claimed by {sorted(claimants)}."
                    )
            if src_blocked and tgt_ittf:
                errors.append(
                    f"Cannot link WTT-blocked {src_sys}:{src_id} to WTT-matched "
                    f"{tgt_sys}:{tgt_id} (ittf={tgt_ittf})."
                )
            elif src_blocked:
                warnings.append(
                    f"WTT block on {src_sys}:{src_id} will also block "
                    f"{tgt_sys}:{tgt_id}'s cluster from WTT suggestions."
                )
            elif tgt_blocked:
                warnings.append(
                    f"WTT block on {tgt_sys}:{tgt_id} will also block "
                    f"{src_sys}:{src_id}'s cluster from WTT suggestions."
                )

    missing_ittf_ids: list[str] = []
    raw_only_ittf_ids: list[str] = []
    if manual_ittf_ids_requested and (
        ctx.known_wtt_genders is not None or ctx.known_raw_wtt_genders is not None
    ):
        known_marts = ctx.known_wtt_genders or {}
        known_raw = ctx.known_raw_wtt_genders or {}
        for mid in sorted(manual_ittf_ids_requested):
            if mid in known_marts:
                continue
            if mid in known_raw:
                raw_only_ittf_ids.append(mid)
            else:
                missing_ittf_ids.append(mid)

    return ApplyPlan(
        appends=appends,
        upgrades=upgrades,
        skipped_existing=skipped_existing,
        skipped_redundant_no=skipped_redundant_no,
        warnings=warnings,
        errors=errors,
        missing_ittf_ids=tuple(missing_ittf_ids),
        raw_only_ittf_ids=tuple(raw_only_ittf_ids),
    )


def _apply_plan_to_text(
    raw_lines: Sequence[str],
    newline: str,
    plan: ApplyPlan,
) -> bytes:
    """Update only upgraded lines in-place and append new rows cleanly."""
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


def _read_overrides_from_db(conn: Connection[Any]) -> list[dict[str, str]]:
    """Read active ``corrections.player_identity`` rows in legacy override shape."""
    rows = list_corrections(conn, "player_identity", status="active")
    return [
        {
            "source_system": str(r.get("source_system") or ""),
            "source_player_id": str(r.get("source_player_id") or ""),
            "target_ittf_id": str(r.get("target_ittf_id") or ""),
            "target_source_system": str(r.get("target_source_system") or ""),
            "target_source_player_id": str(r.get("target_source_player_id") or ""),
            "notes": str(r.get("note") or ""),
        }
        for r in rows
    ]


def _apply_plan_to_db(
    conn: Connection[Any],
    plan: ApplyPlan,
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> None:
    """Persist planned identity rows to ``corrections.player_identity``."""
    rows_to_save = [*plan.appends, *plan.upgrades.values()]
    if not rows_to_save:
        return
    with conn.transaction():
        for row in rows_to_save:
            save_correction(
                conn,
                "player_identity",
                {
                    "source_system": _clean_text(row.get("source_system")),
                    "source_player_id": _clean_text(row.get("source_player_id")),
                    "target_ittf_id": _clean_text(row.get("target_ittf_id")) or None,
                    "target_source_system": (
                        _clean_text(row.get("target_source_system")) or None
                    ),
                    "target_source_player_id": (
                        _clean_text(row.get("target_source_player_id")) or None
                    ),
                    "note": _clean_text(row.get("notes")) or None,
                },
                auto_export=False,
            )
    export_snapshot(conn, snapshot_path=snapshot_path)


def sync_identity_review_csv(
    *,
    review_csv_path: Path = DEFAULT_REVIEW_CSV_PATH,
    overrides_csv_path: Path | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    include_unmatched: bool = False,
    conn: Connection[Any] | None = None,
) -> ReviewSyncResult:
    """Generate or refresh ``logs/player_identity_review.csv``."""
    locks = _find_lock_files(review_csv_path)
    if locks:
        raise RuntimeError(
            f"Review CSV is locked ({', '.join(p.name for p in locks)}). "
            "Close it in Excel or LibreOffice and retry."
        )

    if (
        overrides_csv_path is not None
        and overrides_csv_path.exists()
        and run_results_path.exists()
        and overrides_csv_path.stat().st_mtime > run_results_path.stat().st_mtime
    ):
        logger.warning(
            "%s is newer than %s; run `make dbt-build` before trusting "
            "fresh candidates.",
            overrides_csv_path.name,
            run_results_path.name,
        )

    specs = load_identity_warning_queries(manifest_path=manifest_path)
    existing_review = read_review_csv(review_csv_path)
    csv_overrides: list[dict[str, str]] | None = None
    if overrides_csv_path is not None:
        csv_overrides, _, _ = read_overrides_csv(overrides_csv_path)

    def _run_queries(
        active_conn: Connection[Any],
    ) -> tuple[list[dict[str, str]], set[OverrideKey]]:
        existing_overrides = (
            csv_overrides
            if csv_overrides is not None
            else _read_overrides_from_db(active_conn)
        )
        override_sources, override_targets = _build_override_ref_sets(
            existing_overrides
        )
        fresh: list[dict[str, str]] = []
        for spec in specs:
            rows = _execute_readonly_query(active_conn, spec.sql_text)
            if spec.review_type == "wtt_match":
                fresh.extend(_build_wtt_review_row(r) for r in rows)
            elif spec.review_type == "cross_league_match":
                fresh.extend(_build_cross_league_review_row(r) for r in rows)
            elif spec.review_type == "intra_league_dup":
                league = spec.league
                if not league:
                    logger.warning(
                        "Skipping %s: could not infer league from attached_node.",
                        spec.node_name,
                    )
                    continue
                player_ids = sorted(
                    {
                        _clean_text(r.get("player_1_id"))
                        for r in rows
                        if _clean_text(r.get("player_1_id"))
                    }
                    | {
                        _clean_text(r.get("player_2_id"))
                        for r in rows
                        if _clean_text(r.get("player_2_id"))
                    }
                )
                profiles = _fetch_league_player_enrichment(
                    active_conn, league, player_ids
                )
                fresh.extend(
                    _build_intra_league_review_row(
                        league, r, profiles, override_sources, override_targets
                    )
                    for r in rows
                )
        if include_unmatched:
            fresh.extend(_fetch_unmatched_lookup_rows(active_conn))
        wtt_matched: set[OverrideKey] = set()
        if not include_unmatched and any(
            r.get("review_type") == "manual_lookup" for r in existing_review
        ):
            live_ctx = _fetch_live_identity_context(active_conn)
            wtt_matched = set(live_ctx.known_ittf_by_key)
        return fresh, wtt_matched

    if conn is None:
        try:
            with get_connection() as managed_conn:
                fresh_rows, wtt_matched_keys = _run_queries(managed_conn)
        except Exception as exc:
            raise RuntimeError(
                "Could not connect to or query PostgreSQL for identity review."
            ) from exc
    else:
        fresh_rows, wtt_matched_keys = _run_queries(conn)

    merged_rows, preserved, warnings = merge_review_rows(
        fresh_rows,
        existing_review,
        keep_unmatched_manual=not include_unmatched,
        wtt_matched_keys=wtt_matched_keys,
    )
    for warning in warnings:
        logger.warning("%s", warning)

    rendered = render_review_csv(merged_rows)
    previous = review_csv_path.read_bytes() if review_csv_path.exists() else b""
    wrote = rendered != previous
    if wrote:
        _write_bytes_atomic(review_csv_path, rendered)

    wtt_count = sum(1 for r in merged_rows if r["review_type"] == "wtt_match")
    cross_count = sum(
        1 for r in merged_rows if r["review_type"] == "cross_league_match"
    )
    intra_count = sum(1 for r in merged_rows if r["review_type"] == "intra_league_dup")
    lookup_count = sum(1 for r in merged_rows if r["review_type"] == "manual_lookup")
    logger.info(
        "Wrote %s: %d total (%d wtt_match, %d cross_league_match, "
        "%d intra_league_dup, %d manual_lookup; %d preserved decisions/notes)",
        review_csv_path,
        len(merged_rows),
        wtt_count,
        cross_count,
        intra_count,
        lookup_count,
        preserved,
    )
    return ReviewSyncResult(
        csv_path=review_csv_path,
        total_rows=len(merged_rows),
        wtt_rows=wtt_count,
        cross_league_rows=cross_count,
        intra_league_rows=intra_count,
        preserved_decisions=preserved,
        wrote_file=wrote,
        manual_lookup_rows=lookup_count,
    )


def _default_fetch_wtt_players(player_ids: Sequence[str]) -> int:
    from tt_stats.players.collect import main as collect_players_main

    return collect_players_main(["--player-ids", *player_ids])


def apply_identity_review_csv(
    *,
    review_csv_path: Path = DEFAULT_REVIEW_CSV_PATH,
    overrides_csv_path: Path | None = None,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    dry_run: bool = False,
    fetch_missing: bool = False,
    conn: Connection[Any] | None = None,
    fetch_players_fn: Any = None,
) -> ApplyResult:
    """Validate and apply decisions and manual ITTF IDs into Postgres or CSV."""
    if not review_csv_path.exists():
        raise RuntimeError(
            f"Missing {review_csv_path}. Run `make player-identity-review` first."
        )

    review_locks = _find_lock_files(review_csv_path)
    if review_locks:
        logger.warning(
            "%s appears open (%s); make sure your latest decisions are saved.",
            review_csv_path.name,
            ", ".join(p.name for p in review_locks),
        )

    raw_lines: list[str] = []
    newline = "\n"
    csv_overrides: list[dict[str, str]] | None = None
    target_label = (
        str(overrides_csv_path)
        if overrides_csv_path is not None
        else "corrections.player_identity"
    )
    if overrides_csv_path is not None:
        overrides_locks = _find_lock_files(overrides_csv_path)
        if overrides_locks:
            names = ", ".join(p.name for p in overrides_locks)
            if dry_run:
                logger.warning(
                    "%s is currently locked (%s).", overrides_csv_path.name, names
                )
            else:
                raise RuntimeError(
                    f"Overrides CSV is locked ({names}). "
                    "Close it in Excel or LibreOffice and retry."
                )
        csv_overrides, raw_lines, newline = read_overrides_csv(overrides_csv_path)

    review_rows = read_review_csv(review_csv_path)

    def _load_ctx_and_overrides() -> tuple[LiveIdentityContext, list[dict[str, str]]]:
        if conn is None:
            try:
                with get_connection() as managed_conn:
                    ctx = _fetch_live_identity_context(managed_conn)
                    ov = (
                        csv_overrides
                        if csv_overrides is not None
                        else _read_overrides_from_db(managed_conn)
                    )
                    return ctx, ov
            except Exception as exc:
                raise RuntimeError(
                    "Could not connect to PostgreSQL to validate live identity state."
                ) from exc
        ctx = _fetch_live_identity_context(conn)
        ov = (
            csv_overrides
            if csv_overrides is not None
            else _read_overrides_from_db(conn)
        )
        return ctx, ov

    context, existing_overrides = _load_ctx_and_overrides()
    if not context.identity_table_exists and not dry_run:
        raise RuntimeError(
            "intermediate.int_player_identity does not exist yet. "
            "Run `make dbt-build` before applying overrides."
        )

    plan = plan_identity_override_updates(
        review_rows,
        existing_overrides,
        context=context,
    )
    for warning in plan.warnings:
        logger.warning("%s", warning)
    if plan.errors:
        for error in plan.errors:
            logger.error("%s", error)
        raise RuntimeError(
            f"Refused to update {target_label}: "
            f"{len(plan.errors)} validation error(s) found."
        )

    fetched_ids: tuple[str, ...] = ()
    if plan.missing_ittf_ids:
        joined_ids = " ".join(plan.missing_ittf_ids)
        if not fetch_missing:
            raise RuntimeError(
                f"Manual ITTF ID(s) not yet in WTT tables: {joined_ids}. "
                f"Fetch them first with: make player-details-collect "
                f'PLAYER_IDS="{joined_ids}" '
                "(or re-run with `make player-identity-apply FETCH_MISSING=1`)."
            )
        if dry_run:
            logger.info(
                "Dry run: --fetch-missing would fetch WTT player ID(s): %s",
                joined_ids,
            )
        else:
            fetcher = fetch_players_fn or _default_fetch_wtt_players
            exit_code = int(fetcher(list(plan.missing_ittf_ids)))
            if exit_code != 0:
                raise RuntimeError(
                    f"Failed to fetch missing WTT player ID(s): {joined_ids} "
                    f"(collector exited {exit_code})."
                )
            fetched_ids = plan.missing_ittf_ids
            context, existing_overrides = _load_ctx_and_overrides()
            plan = plan_identity_override_updates(
                review_rows,
                existing_overrides,
                context=context,
            )
            for warning in plan.warnings:
                logger.warning("%s", warning)
            if plan.errors:
                for error in plan.errors:
                    logger.error("%s", error)
                raise RuntimeError(
                    f"Refused to update {target_label}: "
                    f"{len(plan.errors)} validation error(s) after fetching WTT."
                )
            if plan.missing_ittf_ids:
                still_missing = " ".join(plan.missing_ittf_ids)
                raise RuntimeError(
                    "WTT returned no profile for manual ITTF ID(s): "
                    f"{still_missing}. Refused to write an unknown target_ittf_id "
                    f"to {target_label}."
                )

    if plan.raw_only_ittf_ids:
        logger.warning(
            "Manual ITTF ID(s) are in ingest_wtt.player_details_raw but not yet in "
            "marts_wtt.dim_players (%s); run `make dbt-build` right after applying.",
            " ".join(plan.raw_only_ittf_ids),
        )

    if not plan.appends and not plan.upgrades:
        logger.info(
            "No new override changes to apply (%d already applied, %d redundant no).",
            plan.skipped_existing,
            plan.skipped_redundant_no,
        )
        return ApplyResult(
            overrides_path=overrides_csv_path,
            added_rows=0,
            upgraded_rows=0,
            skipped_existing=plan.skipped_existing,
            dry_run=dry_run,
            wrote_file=False,
            fetched_ittf_ids=fetched_ids,
        )

    if dry_run:
        logger.info(
            "Dry run: would add %d row(s) and upgrade %d row(s) in %s "
            "(%d already applied).",
            len(plan.appends),
            len(plan.upgrades),
            target_label,
            plan.skipped_existing,
        )
        for row in plan.appends:
            logger.info(
                "  ADD %s:%s -> ittf=%r target=%s:%s",
                row["source_system"],
                row["source_player_id"],
                row["target_ittf_id"],
                row["target_source_system"],
                row["target_source_player_id"],
            )
        for row in plan.upgrades.values():
            logger.info(
                "  UPGRADE %s:%s -> NONE/NONE/NONE",
                row["source_system"],
                row["source_player_id"],
            )
        return ApplyResult(
            overrides_path=overrides_csv_path,
            added_rows=len(plan.appends),
            upgraded_rows=len(plan.upgrades),
            skipped_existing=plan.skipped_existing,
            dry_run=True,
            wrote_file=False,
            fetched_ittf_ids=fetched_ids,
        )

    if overrides_csv_path is not None:
        updated_bytes = _apply_plan_to_text(raw_lines, newline, plan)
        _write_bytes_atomic(overrides_csv_path, updated_bytes)
    elif conn is not None:
        _apply_plan_to_db(conn, plan, snapshot_path=snapshot_path)
    else:
        with get_connection() as managed_conn:
            _apply_plan_to_db(managed_conn, plan, snapshot_path=snapshot_path)

    logger.info(
        "Updated %s: +%d added, %d upgraded (%d already applied). "
        "Next: run `make rebuild-all` (or `make dbt-build`).",
        target_label,
        len(plan.appends),
        len(plan.upgrades),
        plan.skipped_existing,
    )
    return ApplyResult(
        overrides_path=overrides_csv_path,
        added_rows=len(plan.appends),
        upgraded_rows=len(plan.upgrades),
        skipped_existing=plan.skipped_existing,
        dry_run=False,
        wrote_file=True,
        fetched_ittf_ids=fetched_ids,
    )


def review_main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-player-identity-review``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Write flagged player-identity warning rows to a local review CSV."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_REVIEW_CSV_PATH,
        help=f"Output review CSV path (default: {DEFAULT_REVIEW_CSV_PATH}).",
    )
    parser.add_argument(
        "--overrides",
        type=Path,
        default=None,
        help=(
            "Optional legacy overrides CSV path; omit to read "
            "PostgreSQL corrections.player_identity."
        ),
    )
    parser.add_argument(
        "--include-unmatched",
        action="store_true",
        help="Also include all unmatched, unblocked league-only cluster anchors.",
    )
    args = parser.parse_args(argv)
    try:
        sync_identity_review_csv(
            review_csv_path=args.output,
            overrides_csv_path=args.overrides,
            include_unmatched=args.include_unmatched,
        )
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 1
    except ValueError as exc:
        logger.error("%s", exc)
        return 1
    return 0


def apply_main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-player-identity-apply``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Apply decisions and manual ITTF IDs from review CSV to overrides."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_REVIEW_CSV_PATH,
        help=f"Input review CSV path (default: {DEFAULT_REVIEW_CSV_PATH}).",
    )
    parser.add_argument(
        "--overrides",
        type=Path,
        default=None,
        help=(
            "Optional legacy overrides CSV path; omit to read/write "
            "PostgreSQL corrections.player_identity."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and log planned changes without modifying overrides.",
    )
    parser.add_argument(
        "--fetch-missing",
        action="store_true",
        help="Fetch manual ITTF IDs missing from WTT tables before writing overrides.",
    )
    args = parser.parse_args(argv)
    try:
        apply_identity_review_csv(
            review_csv_path=args.input,
            overrides_csv_path=args.overrides,
            dry_run=args.dry_run,
            fetch_missing=args.fetch_missing,
        )
    except (RuntimeError, ValueError) as exc:
        logger.error("%s", exc)
        return 1
    return 0
