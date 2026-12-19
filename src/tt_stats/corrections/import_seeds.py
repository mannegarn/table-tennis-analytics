"""One-time idempotent importer from the 8 override CSVs into ``corrections.*``.

Defaults to dry-run mode (reads CSVs and validates against PostgreSQL without
writing). Pass ``--apply`` (or ``make corrections-import-seeds APPLY=1``) to
atomically save all rows into ``corrections.*`` inside one transaction and
export ``data/corrections/snapshot.json``.

Exact birth dates are never printed or logged.
"""

from __future__ import annotations

import argparse
import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.core.config import project_root
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.corrections.repository import (
    _find_active_by_key,
    _normalize_row_data,
    _same_content,
    save_correction,
)
from tt_stats.corrections.schema import (
    DEFAULT_SNAPSHOT_PATH,
    CorrectionError,
    CorrectionValidationError,
    build_safe_row_key,
    clean_optional_text,
    get_table_spec,
)
from tt_stats.corrections.snapshot import export_snapshot

logger = get_logger(__name__)

DEFAULT_SEEDS_DIR = project_root() / "dbt" / "seeds"

UpstreamProfileKey = tuple[str, str]  # ("ittf", ittf_id) or (source_system, player_id)
UpstreamProfileValues = tuple[str, str, str, str]  # (dob_iso, hand, grip, style)


@dataclass(frozen=True, slots=True)
class TableImportSummary:
    """Per-source-file counts produced by ``import_override_seeds``."""

    csv_name: str
    table_name: str
    csv_rows: int
    candidates: int
    inserted: int
    replaced: int
    already_present: int
    skipped_empty: int
    skipped_warehouse_copy: int


@dataclass(frozen=True, slots=True)
class ImportSummary:
    """Overall result of importing all 8 override CSVs."""

    dry_run: bool
    seeds_dir: Path
    snapshot_path: Path
    tables: tuple[TableImportSummary, ...]
    wrote_snapshot: bool

    @property
    def total_candidates(self) -> int:
        return sum(t.candidates for t in self.tables)

    @property
    def total_inserted(self) -> int:
        return sum(t.inserted for t in self.tables)

    @property
    def total_replaced(self) -> int:
        return sum(t.replaced for t in self.tables)

    @property
    def total_already_present(self) -> int:
        return sum(t.already_present for t in self.tables)


@dataclass(frozen=True, slots=True)
class _PreparedTable:
    csv_name: str
    table_name: str
    csv_rows: int
    candidates: tuple[dict[str, Any], ...]
    skipped_empty: int
    skipped_warehouse_copy: int


def _read_seed_csv(
    path: Path,
    expected_headers: tuple[str, ...],
) -> list[dict[str, str]]:
    if not path.exists():
        return []
    raw_bytes = path.read_bytes()
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise CorrectionValidationError(
            f"{path.name} contains a UTF-8 BOM; re-save as plain UTF-8 without BOM."
        )
    text = raw_bytes.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    fieldnames = tuple(reader.fieldnames or ())
    if fieldnames != expected_headers:
        raise CorrectionValidationError(
            f"Unexpected header in {path.name}: got {list(fieldnames)}, "
            f"expected {list(expected_headers)}."
        )
    rows: list[dict[str, str]] = []
    for line_num, raw in enumerate(reader, start=2):
        if None in raw or any(raw.get(k) is None for k in expected_headers):
            raise CorrectionValidationError(
                f"Malformed CSV row on line {line_num} of {path.name}."
            )
        cleaned = {k: (raw[k] or "").strip() for k in expected_headers}
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows


def _fetch_upstream_profiles(
    conn: Connection[Any],
) -> dict[UpstreamProfileKey, UpstreamProfileValues]:
    """Load pre-override normalized player attributes from staging/intermediate.

    Matches ``wtt__dim_players.sql`` (including unprofiled WTT players who have
    ITTF profile attributes via FULL OUTER JOIN) and propagates linked domestic
    attributes across ``intermediate.int_player_identity`` in strict
    ``source_priority`` order (``ttbl -> ttbl_damen -> tleague -> ...``).
    """
    required = (
        "staging_wtt.stg_wtt_players",
        "marts_ittf.dim_player_profiles",
        "intermediate.int_player_identity",
        "intermediate_ttbl.int_ttbl_players",
        "intermediate_tleague.int_tleague_players",
    )
    for rel in required:
        row = conn.execute("SELECT to_regclass(%s) AS reg;", (rel,)).fetchone()
        if not row or row["reg"] is None:
            raise CorrectionValidationError(
                f"Missing warehouse relation {rel}; run `make dbt-build` before "
                "importing player_profile_overrides.csv (or pass --all-profiles "
                "in isolated tests)."
            )

    profiles: dict[UpstreamProfileKey, UpstreamProfileValues] = {}

    wtt_rows = conn.execute(
        """
        SELECT
            coalesce(p.player_id, i.player_id)::text AS ittf_id,
            p.dob,
            coalesce(
                CASE
                    WHEN p.handedness ~* '^right' THEN 'Right'
                    WHEN p.handedness ~* '^left' THEN 'Left'
                END,
                i.hand
            ) AS hand,
            coalesce(
                CASE
                    WHEN p.grip ~* '^(shake|handshake|clássico|fl$|st$)'
                        THEN 'Shakehand'
                    WHEN p.grip ~* '^penhold' THEN 'Penhold'
                END,
                i.grip
            ) AS grip,
            i.style
        FROM staging_wtt.stg_wtt_players AS p
        FULL OUTER JOIN marts_ittf.dim_player_profiles AS i
            ON p.player_id = i.player_id;
        """
    ).fetchall()
    for r in wtt_rows:
        dob_iso = r["dob"].isoformat() if r["dob"] is not None else ""
        profiles[("ittf", str(r["ittf_id"]))] = (
            dob_iso,
            str(r["hand"] or ""),
            str(r["grip"] or ""),
            str(r["style"] or ""),
        )

    domestic_sources: tuple[tuple[str, str, str, bool], ...] = (
        (
            "ttbl",
            "intermediate_ttbl.int_ttbl_players",
            "canonical_ttbl_player_id",
            False,
        ),
        (
            "tleague",
            "intermediate_tleague.int_tleague_players",
            "canonical_tleague_player_id",
            True,
        ),
    )
    for league, rel, id_col, has_style in domestic_sources:
        style_expr = "style" if has_style else "NULL::text AS style"
        dom_rows = conn.execute(
            f"SELECT {id_col}::text AS pid, dob, hand, grip, {style_expr} "  # noqa: S608
            f"FROM {rel};"
        ).fetchall()
        for r in dom_rows:
            dob_iso = r["dob"].isoformat() if r["dob"] is not None else ""
            profiles[(league, str(r["pid"]))] = (
                dob_iso,
                str(r["hand"] or ""),
                str(r["grip"] or ""),
                str(r["style"] or ""),
            )

    # Propagate linked domestic player attributes in strict anchor priority order.
    id_rows = conn.execute(
        """
        SELECT
            ittf_id,
            source_system,
            canonical_source_player_id,
            anchor_source_system,
            anchor_source_player_id
        FROM intermediate.int_player_identity
        ORDER BY source_priority ASC, canonical_source_player_id ASC;
        """
    ).fetchall()
    for r in id_rows:
        dom = profiles.get(
            (str(r["source_system"]), str(r["canonical_source_player_id"]))
        )
        if dom is None:
            continue
        if r["ittf_id"]:
            target_key: UpstreamProfileKey = ("ittf", str(r["ittf_id"]))
        elif r["anchor_source_system"] and r["anchor_source_player_id"]:
            target_key = (
                str(r["anchor_source_system"]),
                str(r["anchor_source_player_id"]),
            )
        else:
            continue
        existing = profiles.get(target_key, ("", "", "", ""))
        profiles[target_key] = (
            existing[0] or dom[0],
            existing[1] or dom[1],
            existing[2] or dom[2],
            existing[3] or dom[3],
        )

    return profiles


def _prepare_profile_candidates(
    csv_rows: Sequence[Mapping[str, str]],
    upstream_profiles: Mapping[UpstreamProfileKey, UpstreamProfileValues] | None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Filter placeholder & warehouse-copied profile rows, keeping manual diffs."""
    candidates: list[dict[str, Any]] = []
    skipped_empty = 0
    skipped_copy = 0

    for row in csv_rows:
        ittf = clean_optional_text(row.get("ittf_id"))
        src = clean_optional_text(row.get("source_system"))
        pid = clean_optional_text(row.get("source_player_id"))
        dob = clean_optional_text(row.get("dob"))
        hand = clean_optional_text(row.get("hand"))
        grip = clean_optional_text(row.get("grip"))
        style = clean_optional_text(row.get("style"))
        note = clean_optional_text(row.get("notes"))

        if ittf and (src or pid):
            raise CorrectionValidationError(
                "player_profile_overrides.csv row has both ittf_id and "
                "source_system/source_player_id populated."
            )

        if not any((dob, hand, grip, style)):
            skipped_empty += 1
            continue

        if upstream_profiles is not None:
            key: UpstreamProfileKey = (
                ("ittf", ittf) if ittf else ((src or "").lower(), pid or "")
            )
            up_dob, up_hand, up_grip, up_style = upstream_profiles.get(
                key, ("", "", "", "")
            )
            eff_dob = dob if (dob and dob != up_dob) else None
            eff_hand = hand if (hand and hand != up_hand) else None
            eff_grip = grip if (grip and grip != up_grip) else None
            eff_style = style if (style and style != up_style) else None
            if not any((eff_dob, eff_hand, eff_grip, eff_style)):
                skipped_copy += 1
                continue
        else:
            eff_dob, eff_hand, eff_grip, eff_style = dob, hand, grip, style

        candidates.append(
            {
                "ittf_id": ittf,
                "source_system": src.lower() if src else None,
                "source_player_id": pid,
                "dob": eff_dob,
                "hand": eff_hand,
                "grip": eff_grip,
                "style": eff_style,
                "note": note,
            }
        )

    return candidates, skipped_empty, skipped_copy


def _validate_batch_uniqueness(
    prepared: Sequence[_PreparedTable],
) -> None:
    """Validate all candidate rows up front and reject duplicate keys in CSVs."""
    seen_keys_by_table: dict[str, set[str]] = {}
    seen_wtt_format_docs: set[tuple[int, str]] = set()
    seen_wtt_format_scopes: set[tuple[int, str, str, str, str]] = set()

    for tbl in prepared:
        seen = seen_keys_by_table.setdefault(tbl.table_name, set())
        for candidate in tbl.candidates:
            normalized = _normalize_row_data(tbl.table_name, candidate)
            row_key = build_safe_row_key(tbl.table_name, normalized)
            if row_key in seen:
                raise CorrectionValidationError(
                    f"Duplicate key {row_key!r} found in {tbl.csv_name}."
                )
            seen.add(row_key)
            if tbl.table_name == "wtt_match_format":
                event_id = int(normalized["event_id"])
                doc = normalized.get("document_code")
                if doc is not None:
                    doc_key = (event_id, str(doc))
                    if doc_key in seen_wtt_format_docs:
                        raise CorrectionValidationError(
                            f"Duplicate document_code {doc!r} for event {event_id} "
                            f"in {tbl.csv_name}."
                        )
                    seen_wtt_format_docs.add(doc_key)
                scope_key = (
                    event_id,
                    str(normalized.get("discipline") or ""),
                    ""
                    if normalized.get("is_team_rubber") is None
                    else str(normalized["is_team_rubber"]).lower(),
                    str(normalized.get("round_code") or ""),
                    str(doc or ""),
                )
                if scope_key in seen_wtt_format_scopes:
                    raise CorrectionValidationError(
                        f"Duplicate match format scope for event {event_id} "
                        f"in {tbl.csv_name}."
                    )
                seen_wtt_format_scopes.add(scope_key)


def _prepare_all_tables(
    conn: Connection[Any],
    *,
    seeds_dir: Path,
    filter_warehouse_profile_copies: bool,
    upstream_profiles: Mapping[UpstreamProfileKey, UpstreamProfileValues] | None,
) -> list[_PreparedTable]:
    """Read and prepare all 8 CSVs before executing any database writes."""
    prepared: list[_PreparedTable] = []

    # 1. player_identity_overrides.csv
    pi_rows = _read_seed_csv(
        seeds_dir / "player_identity_overrides.csv",
        (
            "source_system",
            "source_player_id",
            "target_ittf_id",
            "target_source_system",
            "target_source_player_id",
            "notes",
        ),
    )
    prepared.append(
        _PreparedTable(
            csv_name="player_identity_overrides.csv",
            table_name="player_identity",
            csv_rows=len(pi_rows),
            candidates=tuple(
                {
                    "source_system": r["source_system"],
                    "source_player_id": r["source_player_id"],
                    "target_ittf_id": r["target_ittf_id"] or None,
                    "target_source_system": r["target_source_system"] or None,
                    "target_source_player_id": r["target_source_player_id"] or None,
                    "note": r["notes"] or None,
                }
                for r in pi_rows
            ),
            skipped_empty=0,
            skipped_warehouse_copy=0,
        )
    )

    # 2. player_profile_overrides.csv
    pp_rows = _read_seed_csv(
        seeds_dir / "player_profile_overrides.csv",
        (
            "ittf_id",
            "source_system",
            "source_player_id",
            "player_name",
            "country_code",
            "dob",
            "hand",
            "grip",
            "style",
            "notes",
        ),
    )
    resolved_upstream = (
        upstream_profiles
        if upstream_profiles is not None
        else (
            _fetch_upstream_profiles(conn)
            if filter_warehouse_profile_copies and pp_rows
            else None
        )
    )
    pp_candidates, pp_skipped_empty, pp_skipped_copy = _prepare_profile_candidates(
        pp_rows,
        resolved_upstream,
    )
    prepared.append(
        _PreparedTable(
            csv_name="player_profile_overrides.csv",
            table_name="player_profile",
            csv_rows=len(pp_rows),
            candidates=tuple(pp_candidates),
            skipped_empty=pp_skipped_empty,
            skipped_warehouse_copy=pp_skipped_copy,
        )
    )

    # 3. event_sponsors_manual.csv
    es_rows = _read_seed_csv(
        seeds_dir / "event_sponsors_manual.csv",
        (
            "event_id",
            "ball_sponsor",
            "table_sponsor",
            "start_date",
            "event_name",
            "table_sponsor_source",
        ),
    )
    es_candidates: list[dict[str, Any]] = []
    es_skipped_empty = 0
    for r in es_rows:
        ball = r["ball_sponsor"] or None
        table = r["table_sponsor"] or None
        if ball is None and table is None:
            es_skipped_empty += 1
            continue
        source = (r["table_sponsor_source"] or None) if table is not None else None
        es_candidates.append(
            {
                "event_id": r["event_id"],
                "ball_sponsor": ball,
                "table_sponsor": table,
                "table_sponsor_source": source,
                "note": None,
            }
        )
    prepared.append(
        _PreparedTable(
            csv_name="event_sponsors_manual.csv",
            table_name="event_sponsor",
            csv_rows=len(es_rows),
            candidates=tuple(es_candidates),
            skipped_empty=es_skipped_empty,
            skipped_warehouse_copy=0,
        )
    )

    # 4-6. League match score overrides (shared league_match_score table)
    league_score_specs: tuple[tuple[str, str, str, str], ...] = (
        ("ttbl_match_score_overrides.csv", "ttbl", "match_id", "rubber_index"),
        (
            "ttbl_damen_match_score_overrides.csv",
            "ttbl_damen",
            "meeting_id",
            "rubber_index",
        ),
        ("tleague_match_score_overrides.csv", "tleague", "tie_id", "rubber_number"),
    )
    for csv_name, source_system, tie_col, ord_col in league_score_specs:
        l_rows = _read_seed_csv(
            seeds_dir / csv_name,
            (
                "rubber_id",
                tie_col,
                ord_col,
                "overall_scores",
                "results_game_scores",
                "result_code",
                "notes",
            ),
        )
        prepared.append(
            _PreparedTable(
                csv_name=csv_name,
                table_name="league_match_score",
                csv_rows=len(l_rows),
                candidates=tuple(
                    {
                        "source_system": source_system,
                        "match_key": r["rubber_id"],
                        "tie_id": r[tie_col] or None,
                        "rubber_ordinal": r[ord_col] or None,
                        "overall_scores": r["overall_scores"] or None,
                        "results_game_scores": r["results_game_scores"] or None,
                        "result_code": r["result_code"] or None,
                        "note": r["notes"],
                    }
                    for r in l_rows
                ),
                skipped_empty=0,
                skipped_warehouse_copy=0,
            )
        )

    # 7. match_score_overrides.csv (WTT)
    ws_rows = _read_seed_csv(
        seeds_dir / "match_score_overrides.csv",
        ("event_id", "document_code", "overall_scores", "results_game_scores", "notes"),
    )
    prepared.append(
        _PreparedTable(
            csv_name="match_score_overrides.csv",
            table_name="wtt_match_score",
            csv_rows=len(ws_rows),
            candidates=tuple(
                {
                    "event_id": r["event_id"],
                    "document_code": r["document_code"],
                    "overall_scores": r["overall_scores"] or None,
                    "results_game_scores": r["results_game_scores"] or None,
                    "note": r["notes"],
                }
                for r in ws_rows
            ),
            skipped_empty=0,
            skipped_warehouse_copy=0,
        )
    )

    # 8. match_format_overrides.csv (WTT)
    wf_rows = _read_seed_csv(
        seeds_dir / "match_format_overrides.csv",
        (
            "override_id",
            "event_id",
            "discipline",
            "is_team_rubber",
            "round_code",
            "document_code",
            "match_format",
            "best_of",
            "scheduled_games",
            "scoring_rule",
            "notes",
        ),
    )
    prepared.append(
        _PreparedTable(
            csv_name="match_format_overrides.csv",
            table_name="wtt_match_format",
            csv_rows=len(wf_rows),
            candidates=tuple(
                {
                    "override_id": r["override_id"],
                    "event_id": r["event_id"],
                    "discipline": r["discipline"] or None,
                    "is_team_rubber": r["is_team_rubber"] or None,
                    "round_code": r["round_code"] or None,
                    "document_code": r["document_code"] or None,
                    "match_format": r["match_format"],
                    "best_of": r["best_of"] or None,
                    "scheduled_games": r["scheduled_games"] or None,
                    "scoring_rule": r["scoring_rule"],
                    "note": r["notes"],
                }
                for r in wf_rows
            ),
            skipped_empty=0,
            skipped_warehouse_copy=0,
        )
    )

    _validate_batch_uniqueness(prepared)
    return prepared


def import_override_seeds(
    conn: Connection[Any],
    *,
    seeds_dir: Path = DEFAULT_SEEDS_DIR,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    apply: bool = False,
    filter_warehouse_profile_copies: bool = True,
    upstream_profiles: Mapping[UpstreamProfileKey, UpstreamProfileValues] | None = None,
) -> ImportSummary:
    """Import all 8 override CSVs atomically into ``corrections.*``.

    In dry-run mode (default), inspects PostgreSQL read-only without taking
    locks or mutating any rows. With ``apply=True``, wraps all 8 CSV imports in
    a single PostgreSQL transaction (all-or-nothing) and atomically exports
    ``snapshot.json`` after commit.
    """
    prepared = _prepare_all_tables(
        conn,
        seeds_dir=seeds_dir,
        filter_warehouse_profile_copies=filter_warehouse_profile_copies,
        upstream_profiles=upstream_profiles,
    )

    summaries: list[TableImportSummary] = []

    if apply:
        with conn.transaction():
            for tbl in prepared:
                inserted = 0
                replaced = 0
                already_present = 0
                for candidate in tbl.candidates:
                    res = save_correction(
                        conn,
                        tbl.table_name,
                        candidate,
                        auto_export=False,
                    )
                    if res.action == "inserted":
                        inserted += 1
                    elif res.action == "replaced":
                        replaced += 1
                    else:
                        already_present += 1
                summaries.append(
                    TableImportSummary(
                        csv_name=tbl.csv_name,
                        table_name=tbl.table_name,
                        csv_rows=tbl.csv_rows,
                        candidates=len(tbl.candidates),
                        inserted=inserted,
                        replaced=replaced,
                        already_present=already_present,
                        skipped_empty=tbl.skipped_empty,
                        skipped_warehouse_copy=tbl.skipped_warehouse_copy,
                    )
                )
    else:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY;")
            for tbl in prepared:
                spec = get_table_spec(tbl.table_name)
                inserted = 0
                replaced = 0
                already_present = 0
                for candidate in tbl.candidates:
                    normalized = _normalize_row_data(tbl.table_name, candidate)
                    existing = _find_active_by_key(
                        conn, spec, normalized, for_update=False
                    )
                    if existing is None:
                        inserted += 1
                    elif _same_content(spec, existing, normalized):
                        already_present += 1
                    else:
                        replaced += 1
                summaries.append(
                    TableImportSummary(
                        csv_name=tbl.csv_name,
                        table_name=tbl.table_name,
                        csv_rows=tbl.csv_rows,
                        candidates=len(tbl.candidates),
                        inserted=inserted,
                        replaced=replaced,
                        already_present=already_present,
                        skipped_empty=tbl.skipped_empty,
                        skipped_warehouse_copy=tbl.skipped_warehouse_copy,
                    )
                )

    wrote_snapshot = False
    if apply:
        export_res = export_snapshot(conn, snapshot_path=snapshot_path)
        wrote_snapshot = export_res.wrote_file

    result = ImportSummary(
        dry_run=not apply,
        seeds_dir=seeds_dir,
        snapshot_path=snapshot_path,
        tables=tuple(summaries),
        wrote_snapshot=wrote_snapshot,
    )
    logger.info(
        "corrections_seed_import_completed",
        extra={
            "dry_run": result.dry_run,
            "candidates": result.total_candidates,
            "inserted": result.total_inserted,
            "replaced": result.total_replaced,
            "already_present": result.total_already_present,
            "wrote_snapshot": result.wrote_snapshot,
        },
    )
    return result


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point for ``tt-corrections-import-seeds``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description=(
            "Import the 8 dbt/seeds override CSVs into corrections.* "
            "(dry-run by default; pass --apply to write)."
        )
    )
    parser.add_argument(
        "--seeds-dir",
        type=Path,
        default=DEFAULT_SEEDS_DIR,
        help=f"Directory containing override CSVs (default: {DEFAULT_SEEDS_DIR})",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help=(
            "Snapshot JSON path to update on --apply "
            f"(default: {DEFAULT_SNAPSHOT_PATH})"
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write imported rows to PostgreSQL and export snapshot.json.",
    )
    parser.add_argument(
        "--all-profiles",
        action="store_true",
        help=(
            "Skip warehouse comparison when importing player_profile_overrides.csv "
            "(intended for isolated test runs only)."
        ),
    )
    args = parser.parse_args(argv)
    try:
        with get_connection() as conn:
            summary = import_override_seeds(
                conn,
                seeds_dir=args.seeds_dir,
                snapshot_path=args.snapshot,
                apply=args.apply,
                filter_warehouse_profile_copies=not args.all_profiles,
            )
    except CorrectionError as exc:
        logger.error("Seed import failed: %s", exc)
        print(f"Error: {exc}")  # noqa: T201
        return 1
    except Exception as exc:
        logger.error("Seed import failed (%s).", type(exc).__name__)
        print(f"Error: Seed import failed ({type(exc).__name__}).")  # noqa: T201
        return 1

    mode = "DRY RUN" if summary.dry_run else "APPLIED"
    verb = "would_insert" if summary.dry_run else "inserted"
    print(f"Corrections seed import ({mode}):")  # noqa: T201
    for t in summary.tables:
        extras: list[str] = []
        if t.skipped_empty:
            extras.append(f"skipped_empty={t.skipped_empty}")
        if t.skipped_warehouse_copy:
            extras.append(f"skipped_warehouse_copy={t.skipped_warehouse_copy}")
        extra_str = f" ({', '.join(extras)})" if extras else ""
        print(  # noqa: T201
            f"  {t.csv_name:38s} -> {t.table_name:18s} "
            f"csv={t.csv_rows:5d} {verb}={t.inserted:4d} "
            f"replaced={t.replaced:3d} existing={t.already_present:4d}{extra_str}"
        )
    print(  # noqa: T201
        f"Total: candidates={summary.total_candidates}, "
        f"{verb}={summary.total_inserted}, "
        f"replaced={summary.total_replaced}, existing={summary.total_already_present}"
    )
    if summary.dry_run:
        print("Re-run with --apply (or APPLY=1) to write rows and snapshot.json.")  # noqa: T201
    elif summary.wrote_snapshot:
        print(f"Snapshot written to {summary.snapshot_path}")  # noqa: T201
    return 0
