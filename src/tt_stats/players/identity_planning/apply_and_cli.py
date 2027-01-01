"""End-to-end review CSV generation, override application, and CLI entry points.

Coordinates the local review workflow:

- :func:`sync_identity_review_csv` executes compiled dbt warning queries
  against PostgreSQL, enriches intra-league duplicate pairs, preserves any
  prior decisions or notes from ``logs/player_identity_review.csv``, and writes
  the refreshed CSV atomically.
- :func:`apply_identity_review_csv` reads decisions and manual ITTF IDs, builds
  an :class:`ApplyPlan` against live warehouse state, optionally fetches
  missing WTT profiles when ``fetch_missing=True``, and writes approved rows to
  ``corrections.player_identity`` (plus ``data/corrections/snapshot.json``) or
  to an explicit legacy overrides CSV path.
- :func:`review_main` and :func:`apply_main` power the
  ``tt-player-identity-review`` and ``tt-player-identity-apply`` CLI scripts.

All external connection and helper hooks are resolved dynamically through
:func:`_facade_attr` so ``unittest.mock.patch`` and ``monkeypatch.setattr`` on
``tt_stats.players.identity_review`` take effect at runtime.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH
from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_RUN_RESULTS_PATH,
)
from tt_stats.players.identity_planning.csv_io import (
    _apply_plan_to_text,
    _find_lock_files,
    _write_bytes_atomic,
    read_overrides_csv,
    read_review_csv,
    render_review_csv,
)
from tt_stats.players.identity_planning.models import (
    DEFAULT_REVIEW_CSV_PATH,
    ApplyPlan,
    ApplyResult,
    LiveIdentityContext,
    OverrideKey,
    ReviewSyncResult,
    WarningQuerySpec,
    _build_override_ref_sets,
    _clean_text,
    _facade_attr,
)
from tt_stats.players.identity_planning.planner import plan_identity_override_updates
from tt_stats.players.identity_planning.queries import (
    _apply_plan_to_db,
    _execute_readonly_query,
    _fetch_league_player_enrichment,
    _fetch_live_identity_context,
    _fetch_unmatched_lookup_rows,
    _read_overrides_from_db,
    load_identity_warning_queries,
)
from tt_stats.players.identity_planning.review_rows import (
    _build_cross_league_review_row,
    _build_intra_league_review_row,
    _build_wtt_review_row,
    merge_review_rows,
)

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Review CSV generation (make player-identity-review)
# ---------------------------------------------------------------------------


def _collect_fresh_review_rows(
    active_conn: Connection[Any],
    *,
    specs: Sequence[WarningQuerySpec],
    csv_overrides: list[dict[str, str]] | None,
    include_unmatched: bool,
    existing_review: Sequence[Mapping[str, str]],
) -> tuple[list[dict[str, str]], set[OverrideKey]]:
    """Run all warning queries and return fresh candidate rows plus WTT-matched keys."""
    read_db_overrides_fn = _facade_attr(
        "_read_overrides_from_db", _read_overrides_from_db
    )
    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    existing_overrides = (
        csv_overrides
        if csv_overrides is not None
        else read_db_overrides_fn(active_conn)
    )
    override_sources, override_targets = _build_override_ref_sets(existing_overrides)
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
            profiles = _fetch_league_player_enrichment(active_conn, league, player_ids)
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
        live_ctx = fetch_ctx_fn(active_conn)
        wtt_matched = set(live_ctx.known_ittf_by_key)
    return fresh, wtt_matched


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

    load_specs_fn = _facade_attr(
        "load_identity_warning_queries", load_identity_warning_queries
    )
    read_review_fn = _facade_attr("read_review_csv", read_review_csv)
    read_overrides_fn = _facade_attr("read_overrides_csv", read_overrides_csv)
    write_atomic_fn = _facade_attr("_write_bytes_atomic", _write_bytes_atomic)

    specs = load_specs_fn(manifest_path=manifest_path)
    existing_review = read_review_fn(review_csv_path)
    csv_overrides: list[dict[str, str]] | None = None
    if overrides_csv_path is not None:
        csv_overrides, _, _ = read_overrides_fn(overrides_csv_path)

    if conn is None:
        conn_fn = _facade_attr("get_connection", get_connection)
        try:
            with conn_fn() as managed_conn:
                fresh_rows, wtt_matched_keys = _collect_fresh_review_rows(
                    managed_conn,
                    specs=specs,
                    csv_overrides=csv_overrides,
                    include_unmatched=include_unmatched,
                    existing_review=existing_review,
                )
        except Exception as exc:
            raise RuntimeError(
                "Could not connect to or query PostgreSQL for identity review."
            ) from exc
    else:
        fresh_rows, wtt_matched_keys = _collect_fresh_review_rows(
            conn,
            specs=specs,
            csv_overrides=csv_overrides,
            include_unmatched=include_unmatched,
            existing_review=existing_review,
        )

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
        write_atomic_fn(review_csv_path, rendered)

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


# ---------------------------------------------------------------------------
# Override plan application (make player-identity-apply)
# ---------------------------------------------------------------------------


def _default_fetch_wtt_players(player_ids: Sequence[str]) -> int:
    """Invoke the WTT player-details collector for specific manual ITTF IDs."""
    from tt_stats.players.collect import main as collect_players_main

    return collect_players_main(["--player-ids", *player_ids])


def _prepare_overrides_csv_target(
    overrides_csv_path: Path | None,
    *,
    dry_run: bool,
) -> tuple[list[dict[str, str]] | None, list[str], str, str]:
    """Validate optional legacy overrides CSV locks and read its raw records."""
    if overrides_csv_path is None:
        return None, [], "\n", "corrections.player_identity"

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
    read_overrides_fn = _facade_attr("read_overrides_csv", read_overrides_csv)
    csv_overrides, raw_lines, newline = read_overrides_fn(overrides_csv_path)
    return csv_overrides, raw_lines, newline, str(overrides_csv_path)


def _load_context_and_overrides(
    conn: Connection[Any] | None,
    csv_overrides: list[dict[str, str]] | None,
) -> tuple[LiveIdentityContext, list[dict[str, str]]]:
    """Fetch live identity context and active overrides from Postgres or CSV."""
    fetch_ctx_fn = _facade_attr(
        "_fetch_live_identity_context", _fetch_live_identity_context
    )
    read_db_overrides_fn = _facade_attr(
        "_read_overrides_from_db", _read_overrides_from_db
    )
    if conn is None:
        conn_fn = _facade_attr("get_connection", get_connection)
        try:
            with conn_fn() as managed_conn:
                ctx = fetch_ctx_fn(managed_conn)
                ov = (
                    csv_overrides
                    if csv_overrides is not None
                    else read_db_overrides_fn(managed_conn)
                )
                return ctx, ov
        except Exception as exc:
            raise RuntimeError(
                "Could not connect to PostgreSQL to validate live identity state."
            ) from exc

    ctx = fetch_ctx_fn(conn)
    ov = csv_overrides if csv_overrides is not None else read_db_overrides_fn(conn)
    return ctx, ov


def _resolve_missing_manual_ittf_ids(
    plan: ApplyPlan,
    *,
    review_rows: Sequence[Mapping[str, str]],
    target_label: str,
    dry_run: bool,
    fetch_missing: bool,
    fetch_players_fn: Any,
    reload_fn: Callable[[], tuple[LiveIdentityContext, list[dict[str, str]]]],
) -> tuple[ApplyPlan, tuple[str, ...]]:
    """Verify manual ITTF IDs exist in WTT tables, fetching missing ones if opted in."""
    if not plan.missing_ittf_ids:
        return plan, ()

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
        return plan, ()

    default_fetcher = _facade_attr(
        "_default_fetch_wtt_players", _default_fetch_wtt_players
    )
    fetcher = fetch_players_fn or default_fetcher
    exit_code = int(fetcher(list(plan.missing_ittf_ids)))
    if exit_code != 0:
        raise RuntimeError(
            f"Failed to fetch missing WTT player ID(s): {joined_ids} "
            f"(collector exited {exit_code})."
        )
    fetched_ids = plan.missing_ittf_ids
    context, existing_overrides = reload_fn()
    plan_fn = _facade_attr(
        "plan_identity_override_updates", plan_identity_override_updates
    )
    refreshed_plan: ApplyPlan = plan_fn(
        review_rows, existing_overrides, context=context
    )
    for warning in refreshed_plan.warnings:
        logger.warning("%s", warning)
    if refreshed_plan.errors:
        for error in refreshed_plan.errors:
            logger.error("%s", error)
        raise RuntimeError(
            f"Refused to update {target_label}: "
            f"{len(refreshed_plan.errors)} validation error(s) after fetching WTT."
        )
    if refreshed_plan.missing_ittf_ids:
        still_missing = " ".join(refreshed_plan.missing_ittf_ids)
        raise RuntimeError(
            "WTT returned no profile for manual ITTF ID(s): "
            f"{still_missing}. Refused to write an unknown target_ittf_id "
            f"to {target_label}."
        )
    return refreshed_plan, fetched_ids


def _log_dry_run_plan(plan: ApplyPlan, target_label: str) -> None:
    """Log planned additions and dual-block upgrades without writing changes."""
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

    csv_overrides, raw_lines, newline, target_label = _prepare_overrides_csv_target(
        overrides_csv_path,
        dry_run=dry_run,
    )
    read_review_fn = _facade_attr("read_review_csv", read_review_csv)
    review_rows = read_review_fn(review_csv_path)
    context, existing_overrides = _load_context_and_overrides(conn, csv_overrides)
    if not context.identity_table_exists and not dry_run:
        raise RuntimeError(
            "intermediate.int_player_identity does not exist yet. "
            "Run `make dbt-build` before applying overrides."
        )

    plan_fn = _facade_attr(
        "plan_identity_override_updates", plan_identity_override_updates
    )
    plan: ApplyPlan = plan_fn(review_rows, existing_overrides, context=context)
    for warning in plan.warnings:
        logger.warning("%s", warning)
    if plan.errors:
        for error in plan.errors:
            logger.error("%s", error)
        raise RuntimeError(
            f"Refused to update {target_label}: "
            f"{len(plan.errors)} validation error(s) found."
        )

    plan, fetched_ids = _resolve_missing_manual_ittf_ids(
        plan,
        review_rows=review_rows,
        target_label=target_label,
        dry_run=dry_run,
        fetch_missing=fetch_missing,
        fetch_players_fn=fetch_players_fn,
        reload_fn=lambda: _load_context_and_overrides(conn, csv_overrides),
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
        _log_dry_run_plan(plan, target_label)
        return ApplyResult(
            overrides_path=overrides_csv_path,
            added_rows=len(plan.appends),
            upgraded_rows=len(plan.upgrades),
            skipped_existing=plan.skipped_existing,
            dry_run=True,
            wrote_file=False,
            fetched_ittf_ids=fetched_ids,
        )

    apply_db_fn = _facade_attr("_apply_plan_to_db", _apply_plan_to_db)
    write_atomic_fn = _facade_attr("_write_bytes_atomic", _write_bytes_atomic)
    if overrides_csv_path is not None:
        updated_bytes = _apply_plan_to_text(raw_lines, newline, plan)
        write_atomic_fn(overrides_csv_path, updated_bytes)
    elif conn is not None:
        apply_db_fn(conn, plan, snapshot_path=snapshot_path)
    else:
        conn_fn = _facade_attr("get_connection", get_connection)
        with conn_fn() as managed_conn:
            apply_db_fn(managed_conn, plan, snapshot_path=snapshot_path)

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


# ---------------------------------------------------------------------------
# Command-line entry points
# ---------------------------------------------------------------------------


def review_main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-player-identity-review``."""
    configure_fn = _facade_attr("configure_logging", configure_logging)
    configure_fn()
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
    sync_fn = _facade_attr("sync_identity_review_csv", sync_identity_review_csv)
    try:
        sync_fn(
            review_csv_path=args.output,
            overrides_csv_path=args.overrides,
            include_unmatched=args.include_unmatched,
        )
    except (RuntimeError, ValueError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


def apply_main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-player-identity-apply``."""
    configure_fn = _facade_attr("configure_logging", configure_logging)
    configure_fn()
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
    apply_fn = _facade_attr("apply_identity_review_csv", apply_identity_review_csv)
    try:
        apply_fn(
            review_csv_path=args.input,
            overrides_csv_path=args.overrides,
            dry_run=args.dry_run,
            fetch_missing=args.fetch_missing,
        )
    except (RuntimeError, ValueError) as exc:
        logger.error("%s", exc)
        return 1
    return 0
