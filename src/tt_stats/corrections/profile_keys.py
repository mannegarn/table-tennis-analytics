"""Promote non-ITTF ``corrections.player_profile`` rows onto new canonical keys.

Runs after ``dbt build`` so that when a league-only player with a manual
profile override is intra-league merged, linked to a higher-priority anchor
league, or matched to WTT/ITTF (manually or automatically), their manual
``dob``, ``hand``, ``grip``, and ``style`` overrides move automatically onto
the surviving canonical key without being orphaned or overwritten.

Exact birth dates are never logged.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.corrections.repository import (
    list_corrections,
    revert_correction,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot

logger = get_logger(__name__)

_ID_MAP_TABLE_RE = re.compile(r"^int_([a-z0-9_]+)_player_id_map$")
_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PROFILE_FIELDS: tuple[str, ...] = ("dob", "hand", "grip", "style", "country_code")
_PREFERRED_RAW_ID_COLS: tuple[str, ...] = (
    "permanent_player_id",
    "person_id",
    "player_id",
)
EXIT_CODE_PROMOTED = 10

ProfileKey = tuple[str, str]  # ("ittf", ittf_id) or (source_system, player_id)


@dataclass(frozen=True, slots=True)
class ProfileKeySyncResult:
    """Summary of one ``corrections.player_profile`` key-promotion pass."""

    checked_rows: int
    promoted_rows: int
    merged_rows: int
    wrote_snapshot: bool
    skipped_reason: str | None = None


def _regclass_exists(conn: Connection[Any], qualified_name: str) -> bool:
    row = conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL AS exists;", (qualified_name,)
    ).fetchone()
    return bool(row and row["exists"])


def _discover_id_map_tables(
    conn: Connection[Any],
) -> list[tuple[str, str, str, str, str]]:
    """Return ``(league, schema, table, raw_id_col, canonical_id_col)`` tuples."""
    rows = conn.execute(
        """
        SELECT table_schema, table_name, column_name
        FROM information_schema.columns
        WHERE table_schema LIKE 'intermediate_%'
          AND table_name LIKE 'int_%_player_id_map'
        ORDER BY table_schema, table_name, ordinal_position;
        """
    ).fetchall()

    cols_by_table: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        key = (str(r["table_schema"]), str(r["table_name"]))
        cols_by_table.setdefault(key, []).append(str(r["column_name"]))

    discovered: list[tuple[str, str, str, str, str]] = []
    for (schema, table), cols in sorted(cols_by_table.items()):
        match = _ID_MAP_TABLE_RE.match(table)
        if not match:
            continue
        league = match.group(1)
        canonical_col = f"canonical_{league}_player_id"
        if canonical_col not in cols:
            continue
        preferred = [
            c for c in _PREFERRED_RAW_ID_COLS if c in cols and c != canonical_col
        ]
        if preferred:
            raw_col = preferred[0]
        else:
            raw_candidates = [
                c
                for c in cols
                if c != canonical_col
                and c.endswith("_id")
                and not c.endswith("_sk")
                and not c.endswith("_team_id")
                and not c.startswith(("season_", "resolved_"))
                and _SAFE_IDENT_RE.match(c)
            ]
            if not raw_candidates:
                continue
            raw_col = raw_candidates[0]
        discovered.append((league, schema, table, raw_col, canonical_col))
    return discovered


def _fetch_redirects(
    conn: Connection[Any],
    source_keys: Sequence[tuple[str, str]],
) -> tuple[
    dict[tuple[str, str], ProfileKey],
    dict[str, int],
    set[tuple[str, str]],
]:
    """Resolve raw or canonical ``(source_system, player_id)`` to target keys."""
    if not source_keys:
        return {}, {}, set()

    redirects: dict[tuple[str, str], ProfileKey] = {}
    priorities: dict[str, int] = {}
    canonical_sources: set[tuple[str, str]] = set()

    # 1. Cross-league and WTT redirects from intermediate.int_player_identity.
    pair_tokens = [f"{src}:{pid}" for src, pid in source_keys]
    cross_rows = conn.execute(
        """
        SELECT
            source_system,
            source_priority,
            canonical_source_player_id,
            anchor_source_system,
            anchor_source_player_id,
            ittf_id
        FROM intermediate.int_player_identity
        WHERE source_system || ':' || canonical_source_player_id = ANY(%s)
          AND (
              ittf_id IS NOT NULL
              OR anchor_source_system <> source_system
              OR anchor_source_player_id <> canonical_source_player_id
          );
        """,
        (pair_tokens,),
    ).fetchall()
    for r in cross_rows:
        src = str(r["source_system"])
        priorities[src] = int(r["source_priority"])
        orig = (src, str(r["canonical_source_player_id"]))
        canonical_sources.add(orig)
        if r["ittf_id"]:
            redirects[orig] = ("ittf", str(r["ittf_id"]))
        else:
            redirects[orig] = (
                str(r["anchor_source_system"]),
                str(r["anchor_source_player_id"]),
            )

    # 2. Intra-league raw-ID redirects discovered dynamically across leagues.
    ids_by_league: dict[str, list[str]] = {}
    for src, pid in source_keys:
        ids_by_league.setdefault(src, []).append(pid)

    for league, schema, table, raw_col, canonical_col in _discover_id_map_tables(conn):
        pids = ids_by_league.get(league)
        if not pids:
            continue
        query = sql.SQL(
            """
            SELECT DISTINCT
                m.{raw_col}::text AS raw_id,
                m.{canonical_col}::text AS canonical_id,
                COALESCE(i.source_priority, 999) AS source_priority,
                i.anchor_source_system,
                i.anchor_source_player_id,
                i.ittf_id
            FROM {map_tbl} AS m
            LEFT JOIN intermediate.int_player_identity AS i
                ON i.source_system = %s
               AND m.{canonical_col}::text = i.canonical_source_player_id
            WHERE m.{raw_col}::text = ANY(%s)
              AND (
                  i.ittf_id IS NOT NULL
                  OR (
                      i.anchor_source_system IS NOT NULL
                      AND (
                          i.anchor_source_system <> %s
                          OR i.anchor_source_player_id <> m.{raw_col}::text
                      )
                  )
                  OR m.{canonical_col}::text <> m.{raw_col}::text
              );
            """
        ).format(
            raw_col=sql.Identifier(raw_col),
            canonical_col=sql.Identifier(canonical_col),
            map_tbl=sql.Identifier(schema, table),
        )
        for r in conn.execute(query, (league, pids, league)).fetchall():
            priorities.setdefault(league, int(r["source_priority"]))
            raw_id = str(r["raw_id"])
            canonical_id = str(r["canonical_id"])
            orig = (league, raw_id)
            if raw_id == canonical_id:
                canonical_sources.add(orig)
            if r["ittf_id"]:
                redirects[orig] = ("ittf", str(r["ittf_id"]))
            elif r["anchor_source_system"] is not None:
                redirects[orig] = (
                    str(r["anchor_source_system"]),
                    str(r["anchor_source_player_id"]),
                )
            else:
                redirects[orig] = (league, canonical_id)

    return redirects, priorities, canonical_sources


def sync_profile_override_keys(
    conn: Connection[Any],
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> ProfileKeySyncResult:
    """Promote active non-ITTF ``corrections.player_profile`` rows onto new keys."""
    if not _regclass_exists(conn, "corrections.player_profile"):
        return ProfileKeySyncResult(
            checked_rows=0,
            promoted_rows=0,
            merged_rows=0,
            wrote_snapshot=False,
            skipped_reason="corrections.player_profile does not exist yet",
        )
    if not _regclass_exists(conn, "intermediate.int_player_identity"):
        return ProfileKeySyncResult(
            checked_rows=0,
            promoted_rows=0,
            merged_rows=0,
            wrote_snapshot=False,
            skipped_reason="intermediate.int_player_identity not built yet",
        )

    active_rows = list_corrections(conn, "player_profile", status="active")
    source_rows = [r for r in active_rows if r.get("ittf_id") is None]
    ittf_rows = [r for r in active_rows if r.get("ittf_id") is not None]
    if not source_rows and not ittf_rows:
        return ProfileKeySyncResult(
            checked_rows=0,
            promoted_rows=0,
            merged_rows=0,
            wrote_snapshot=False,
        )

    source_keys = [
        (str(r["source_system"]), str(r["source_player_id"])) for r in source_rows
    ]
    redirects, priorities, canonical_sources = (
        _fetch_redirects(conn, source_keys) if source_keys else ({}, {}, set())
    )
    if ittf_rows and _regclass_exists(conn, "corrections.wtt_player_alias"):
        ittf_ids = [
            int(str(r["ittf_id"])) for r in ittf_rows if str(r["ittf_id"]).isdigit()
        ]
        if ittf_ids:
            alias_rows = conn.execute(
                """
                SELECT alias_ittf_id::text AS alias_id,
                       canonical_ittf_id::text AS canonical_id
                FROM corrections.wtt_player_alias
                WHERE status = 'active' AND alias_ittf_id = ANY(%s);
                """,
                (ittf_ids,),
            ).fetchall()
            for ar in alias_rows:
                redirects[("ittf", str(ar["alias_id"]))] = (
                    "ittf",
                    str(ar["canonical_id"]),
                )

    def _row_orig_key(row: Mapping[str, Any]) -> ProfileKey:
        if row.get("ittf_id") is not None:
            return ("ittf", str(row["ittf_id"]))
        return (str(row["source_system"]), str(row["source_player_id"]))

    checked_total = len(source_rows) + len(ittf_rows)
    to_promote = [r for r in active_rows if _row_orig_key(r) in redirects]
    if not to_promote:
        return ProfileKeySyncResult(
            checked_rows=checked_total,
            promoted_rows=0,
            merged_rows=0,
            wrote_snapshot=False,
        )

    # Sort deterministically: aliased WTT rows first, then higher-priority anchor
    # leagues, surviving canonical IDs ahead of merged-away raw duplicates, then ID.
    to_promote.sort(
        key=lambda r: (
            0
            if r.get("ittf_id") is not None
            else priorities.get(str(r["source_system"]), 999),
            0 if _row_orig_key(r) in canonical_sources else 1,
            _row_orig_key(r)[0],
            _row_orig_key(r)[1],
        )
    )

    active_by_key: dict[ProfileKey, Mapping[str, Any]] = {
        _row_orig_key(row): row for row in active_rows
    }

    promoted_count = 0
    merged_count = 0
    with conn.transaction():
        for src_row in to_promote:
            orig_key = _row_orig_key(src_row)
            target_key = redirects[orig_key]
            if target_key == orig_key:
                continue
            existing_target = active_by_key.get(target_key)

            merged_fields: dict[str, Any] = {}
            conflicting: list[str] = []
            for field in _PROFILE_FIELDS:
                tgt_val = existing_target.get(field) if existing_target else None
                src_val = src_row.get(field)
                if tgt_val is not None:
                    merged_fields[field] = tgt_val
                    if src_val is not None and src_val != tgt_val:
                        conflicting.append(field)
                else:
                    merged_fields[field] = src_val

            if conflicting:
                logger.warning(
                    "Conflicting %s while promoting player_profile %s:%s -> %s:%s; "
                    "kept target values.",
                    ", ".join(conflicting),
                    orig_key[0],
                    orig_key[1],
                    target_key[0],
                    target_key[1],
                )

            target_note = (
                existing_target.get("note") if existing_target else None
            ) or src_row.get("note")
            promote_note = target_note or (f"Promoted from {orig_key[0]}:{orig_key[1]}")

            payload: dict[str, Any] = {
                "ittf_id": target_key[1] if target_key[0] == "ittf" else None,
                "source_system": None if target_key[0] == "ittf" else target_key[0],
                "source_player_id": None if target_key[0] == "ittf" else target_key[1],
                **merged_fields,
                "note": promote_note,
            }

            save_res = save_correction(
                conn,
                "player_profile",
                payload,
                auto_export=False,
                audit_action="promote",
            )
            revert_correction(
                conn,
                "player_profile",
                int(src_row["correction_id"]),
                auto_export=False,
            )
            active_by_key[target_key] = {
                **payload,
                "correction_id": save_res.correction_id,
            }
            promoted_count += 1
            if existing_target is not None:
                merged_count += 1

    if promoted_count == 0:
        return ProfileKeySyncResult(
            checked_rows=checked_total,
            promoted_rows=0,
            merged_rows=0,
            wrote_snapshot=False,
        )

    export_res = export_snapshot(conn, snapshot_path=snapshot_path)
    logger.info(
        "corrections_profile_keys_synced",
        extra={
            "checked": checked_total,
            "promoted": promoted_count,
            "merged": merged_count,
            "wrote_snapshot": export_res.wrote_file,
        },
    )
    return ProfileKeySyncResult(
        checked_rows=checked_total,
        promoted_rows=promoted_count,
        merged_rows=merged_count,
        wrote_snapshot=export_res.wrote_file,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point for ``tt-corrections-sync-profile-keys``."""
    configure_logging()
    parser = argparse.ArgumentParser(
        description=(
            "Promote active non-ITTF corrections.player_profile rows onto "
            "resolved WTT or cross-league anchor keys."
        )
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT_PATH,
        help=f"Snapshot JSON path to update (default: {DEFAULT_SNAPSHOT_PATH})",
    )
    parser.add_argument(
        "--exit-code-promoted",
        action="store_true",
        help=(
            f"Return exit code {EXIT_CODE_PROMOTED} when one or more rows were "
            "promoted so Makefile targets can refresh *_dim_players."
        ),
    )
    args = parser.parse_args(argv)
    try:
        with get_connection() as conn:
            res = sync_profile_override_keys(conn, snapshot_path=args.snapshot)
    except CorrectionError as exc:
        logger.error("Profile key promotion failed: %s", exc)
        print(f"Error: {exc}")  # noqa: T201
        return 1
    except Exception as exc:
        logger.error("Profile key promotion failed: %s", type(exc).__name__)
        print(f"Error: {type(exc).__name__}")  # noqa: T201
        return 1

    if res.skipped_reason:
        print(f"Skipped profile key sync: {res.skipped_reason}")  # noqa: T201
    elif res.promoted_rows > 0:
        print(  # noqa: T201
            f"Promoted {res.promoted_rows} player_profile override(s) "
            f"({res.merged_rows} merged into existing target)."
        )
        if args.exit_code_promoted:
            return EXIT_CODE_PROMOTED
    else:
        print(  # noqa: T201
            f"All {res.checked_rows} non-ITTF player_profile override(s) "
            "already on canonical keys."
        )
    return 0
