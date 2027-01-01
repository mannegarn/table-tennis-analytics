"""Public CLI and re-export facade for player-identity review and planning.

Workflow:
    1. ``make player-identity-review`` discovers compiled dbt warning queries
       from ``dbt/target/manifest.json`` (WTT candidates, non-WTT cross-league
       candidates, and each league's ``players_possible_duplicates`` test) and
       writes ``logs/player_identity_review.csv`` (gitignored).
    2. A human reviewer inspects pairs in ``make review-ui`` or in a spreadsheet
       (entering ``yes``, ``no``, or a positive integer ``manual_ittf_id``).
       Players are never merged automatically by name alone: manual merges link
       a player to a WTT ID, merge duplicate IDs onto a canonical kept ID inside
       one league, or link a lower-priority league ID onto a higher-priority
       anchor; manual splits write ``'NONE'`` block sentinels.
    3. ``make player-identity-apply`` validates decisions against live warehouse
       state and writes approved overrides to ``corrections.player_identity``
       (backed up to ``data/corrections/snapshot.json``).

Exact birth dates appear only in the local gitignored review CSV for side-by-side
human verification and are never written to logs, errors, or generated notes.
Implementation lives under :mod:`tt_stats.players.identity_planning`.
"""

from __future__ import annotations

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
from tt_stats.players.identity_planning import (
    _FLOAT_ID_RE,
    _INT_MODEL_RE,
    _INTRA_ATTR_COLS,
    _INTRA_COUNT_COLS,
    _INTRA_TEAM_COLS,
    _ITTF_ID_RE,
    _READONLY_TIMEOUT_MS,
    _SAFE_IDENT_RE,
    _VALID_DECISIONS,
    _VALID_REVIEW_TYPES,
    DEFAULT_OVERRIDES_CSV_PATH,
    DEFAULT_REVIEW_CSV_PATH,
    OVERRIDE_FIELDNAMES,
    REVIEW_FIELDNAMES,
    ApplyPlan,
    ApplyResult,
    LiveIdentityContext,
    OverrideKey,
    ReviewKey,
    ReviewSyncResult,
    WarningQuerySpec,
    _apply_plan_to_db,
    _apply_plan_to_text,
    _build_cross_league_review_row,
    _build_intra_league_review_row,
    _build_override_ref_sets,
    _build_wtt_review_row,
    _classify_override_row,
    _clean_text,
    _default_fetch_wtt_players,
    _default_note,
    _execute_readonly_query,
    _extract_league_from_attached_node,
    _fetch_league_player_enrichment,
    _fetch_live_identity_context,
    _fetch_unmatched_lookup_rows,
    _find_lock_files,
    _format_birth_date_or_year,
    _format_dob,
    _format_intra_details,
    _format_override_line,
    _id_sort_key,
    _intra_match_reason,
    _intra_rank_key,
    _merge_notes,
    _preservation_key,
    _read_csv_with_header_check,
    _read_overrides_from_db,
    _resolve_compiled_sql,
    _same_country,
    _same_override_effect,
    _split_csv_records_exact,
    _write_bytes_atomic,
    apply_identity_review_csv,
    apply_main,
    load_identity_warning_queries,
    merge_review_rows,
    plan_identity_override_updates,
    read_overrides_csv,
    read_review_csv,
    render_review_csv,
    review_main,
    sync_identity_review_csv,
)

logger = get_logger(__name__)

__all__ = [
    "DEFAULT_MANIFEST_PATH",
    "DEFAULT_OVERRIDES_CSV_PATH",
    "DEFAULT_REVIEW_CSV_PATH",
    "DEFAULT_RUN_RESULTS_PATH",
    "DEFAULT_SNAPSHOT_PATH",
    "OVERRIDE_FIELDNAMES",
    "REVIEW_FIELDNAMES",
    "_FLOAT_ID_RE",
    "_INTRA_ATTR_COLS",
    "_INTRA_COUNT_COLS",
    "_INTRA_TEAM_COLS",
    "_INT_MODEL_RE",
    "_ITTF_ID_RE",
    "_READONLY_TIMEOUT_MS",
    "_SAFE_IDENT_RE",
    "_VALID_DECISIONS",
    "_VALID_REVIEW_TYPES",
    "ApplyPlan",
    "ApplyResult",
    "LiveIdentityContext",
    "OverrideKey",
    "ReviewKey",
    "ReviewSyncResult",
    "WarningQuerySpec",
    "_apply_plan_to_db",
    "_apply_plan_to_text",
    "_build_cross_league_review_row",
    "_build_intra_league_review_row",
    "_build_override_ref_sets",
    "_build_wtt_review_row",
    "_classify_override_row",
    "_clean_readonly_select",
    "_clean_text",
    "_default_fetch_wtt_players",
    "_default_note",
    "_execute_readonly_query",
    "_extract_league_from_attached_node",
    "_fetch_league_player_enrichment",
    "_fetch_live_identity_context",
    "_fetch_unmatched_lookup_rows",
    "_find_lock_files",
    "_format_birth_date_or_year",
    "_format_dob",
    "_format_intra_details",
    "_format_override_line",
    "_id_sort_key",
    "_intra_match_reason",
    "_intra_rank_key",
    "_merge_notes",
    "_preservation_key",
    "_read_csv_with_header_check",
    "_read_overrides_from_db",
    "_resolve_compiled_sql",
    "_same_country",
    "_same_override_effect",
    "_split_csv_records_exact",
    "_write_bytes_atomic",
    "apply_identity_review_csv",
    "apply_main",
    "configure_logging",
    "export_snapshot",
    "get_connection",
    "list_corrections",
    "load_dbt_manifest_info",
    "load_identity_warning_queries",
    "logger",
    "merge_review_rows",
    "plan_identity_override_updates",
    "project_root",
    "read_overrides_csv",
    "read_review_csv",
    "render_review_csv",
    "review_main",
    "save_correction",
    "sync_identity_review_csv",
]
