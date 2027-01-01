"""Warehouse candidate lookups, live identity context, and override persistence.

This module bridges compiled dbt warning queries and PostgreSQL tables:

- :func:`load_identity_warning_queries` reads ``dbt/target/manifest.json`` to
  find active compiled SQL for WTT match candidates, cross-league match
  candidates, and each league's ``players_possible_duplicates`` test.
- :func:`_fetch_live_identity_context` snapshots source priorities, canonical
  IDs, WTT links, WTT block flags, cross-league cluster anchors, and player
  genders from ``intermediate.int_player_identity`` plus WTT mart/catalog/raw
  tables inside a read-only transaction with a 15-second timeout.
- :func:`_fetch_unmatched_lookup_rows` and
  :func:`_fetch_league_player_enrichment` read optional manual-lookup anchors
  and per-league metadata (hand, style, season counts, latest team/club).
- :func:`_read_overrides_from_db` and :func:`_apply_plan_to_db` read and write
  ``corrections.player_identity`` and export ``data/corrections/snapshot.json``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.repository import list_corrections, save_correction
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    _clean_readonly_select,
    load_dbt_manifest_info,
)
from tt_stats.players.identity_planning.models import (
    _INT_MODEL_RE,
    _INTRA_ATTR_COLS,
    _INTRA_COUNT_COLS,
    _INTRA_TEAM_COLS,
    _READONLY_TIMEOUT_MS,
    _SAFE_IDENT_RE,
    ApplyPlan,
    LiveIdentityContext,
    OverrideKey,
    WarningQuerySpec,
    _clean_text,
    _facade_attr,
    _format_birth_date_or_year,
)

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# dbt manifest warning-query discovery
# ---------------------------------------------------------------------------


def _resolve_compiled_sql(node: Mapping[str, Any], dbt_dir: Path) -> str | None:
    """Return read-only compiled SQL from a manifest test node's file or inline code."""
    clean_select = _facade_attr("_clean_readonly_select", _clean_readonly_select)
    compiled_path = node.get("compiled_path")
    if isinstance(compiled_path, str) and compiled_path.strip():
        resolved_root = dbt_dir.resolve()
        full_path = (dbt_dir / compiled_path.strip()).resolve()
        if full_path.is_relative_to(resolved_root) and full_path.exists():
            cleaned: str | None = clean_select(full_path.read_text(encoding="utf-8"))
            if cleaned is not None:
                return cleaned
    compiled_code = node.get("compiled_code")
    if isinstance(compiled_code, str) and compiled_code.strip():
        res: str | None = clean_select(compiled_code)
        return res
    return None


def _extract_league_from_attached_node(
    node: Mapping[str, Any],
    nodes: Mapping[str, Mapping[str, Any]],
) -> str | None:
    """Extract ``<league>`` when a test is attached to ``int_<league>_players``."""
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
    manifest_loader = _facade_attr("load_dbt_manifest_info", load_dbt_manifest_info)
    nodes, _ = manifest_loader(manifest_path)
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


# ---------------------------------------------------------------------------
# Read-only PostgreSQL warehouse queries
# ---------------------------------------------------------------------------


def _configure_readonly_transaction(conn: Connection[Any]) -> None:
    """Mark the current transaction read-only and bound query runtime."""
    conn.execute("SET TRANSACTION READ ONLY;")
    conn.execute(
        sql.SQL("SET LOCAL statement_timeout = {};").format(
            sql.Literal(_READONLY_TIMEOUT_MS)
        )
    )


def _execute_readonly_query(
    conn: Connection[Any],
    sql_text: str,
) -> list[dict[str, Any]]:
    """Run a compiled SELECT query in a read-only transaction with timeout."""
    query = sql.SQL(sql_text)
    with conn.transaction():
        _configure_readonly_transaction(conn)
        rows = conn.execute(query).fetchall()
    return [dict(r) for r in rows]


def _read_identity_table_snapshot(
    conn: Connection[Any],
    *,
    priorities: dict[str, int],
    known_ittf: dict[OverrideKey, str],
    known_blocked: set[OverrideKey],
    canonical_ids: dict[str, set[str]],
    linked_anchors: dict[OverrideKey, OverrideKey],
    known_genders: dict[OverrideKey, str],
) -> bool:
    """Populate in-memory maps from ``intermediate.int_player_identity`` if built."""
    reg = conn.execute(
        "select to_regclass('intermediate.int_player_identity') is not null as ok"
    ).fetchone()
    if not reg or not bool(reg["ok"]):
        return False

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
    return True


def _read_wtt_gender_maps(
    conn: Connection[Any],
    *,
    known_wtt_genders: dict[str, str],
    known_raw_wtt_genders: dict[str, str],
) -> None:
    """Populate WTT player gender maps from marts, catalog, and raw WTT tables."""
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

    with conn.transaction():
        _configure_readonly_transaction(conn)
        identity_table_exists = _read_identity_table_snapshot(
            conn,
            priorities=priorities,
            known_ittf=known_ittf,
            known_blocked=known_blocked,
            canonical_ids=canonical_ids,
            linked_anchors=linked_anchors,
            known_genders=known_genders,
        )
        _read_wtt_gender_maps(
            conn,
            known_wtt_genders=known_wtt_genders,
            known_raw_wtt_genders=known_raw_wtt_genders,
        )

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
        _configure_readonly_transaction(conn)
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
        # excl_clause is strictly one of two hardcoded SQL literals above.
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
        _configure_readonly_transaction(conn)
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


# ---------------------------------------------------------------------------
# corrections.player_identity persistence
# ---------------------------------------------------------------------------


def _read_overrides_from_db(conn: Connection[Any]) -> list[dict[str, str]]:
    """Read active ``corrections.player_identity`` rows in legacy override shape."""
    list_fn = _facade_attr("list_corrections", list_corrections)
    rows = list_fn(conn, "player_identity", status="active")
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
    """Persist planned identity rows to ``corrections.player_identity`` and snapshot."""
    rows_to_save = [*plan.appends, *plan.upgrades.values()]
    if not rows_to_save:
        return
    save_fn = _facade_attr("save_correction", save_correction)
    export_fn = _facade_attr("export_snapshot", export_snapshot)
    with conn.transaction():
        for row in rows_to_save:
            save_fn(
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
    export_fn(conn, snapshot_path=snapshot_path)
