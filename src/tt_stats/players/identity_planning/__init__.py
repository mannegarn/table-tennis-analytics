"""Subpackage implementing player-identity review, validation, and override planning.

Module layout (strictly acyclic bottom-up dependency order):
- ``models``: constants, dataclasses, ``ReviewKey``/``OverrideKey`` types, row
  classification (``wtt_link``, ``intra_merge``, ``cross_link``, ``wtt_block``,
  ``cross_block``, ``dual_block``), note helpers, and dynamic facade lookup.
- ``csv_io``: spreadsheet lock-file checks, UTF-8/BOM CSV readers and writers,
  and line-preserving legacy override text updates.
- ``queries``: dbt manifest warning discovery, read-only PostgreSQL candidate
  and live-context queries, and ``corrections.player_identity`` persistence.
- ``review_rows``: candidate row formatting, intra-league canonical keep-ID
  ranking, and refresh decision preservation.
- ``cluster_validation``: effective cross-league cluster graph construction and
  warehouse invariant checks (canonical IDs, gender, collisions, chains, blocks).
- ``planner``: decision normalization, sibling completeness, batch collapsing,
  reconciliation against existing overrides, and ``plan_identity_override_updates``.
- ``apply_and_cli``: ``sync_identity_review_csv``, ``apply_identity_review_csv``,
  missing-WTT-profile fetch orchestration, and CLI entry points.
"""

from __future__ import annotations

from tt_stats.players.identity_planning.apply_and_cli import (
    _default_fetch_wtt_players,
    apply_identity_review_csv,
    apply_main,
    review_main,
    sync_identity_review_csv,
)
from tt_stats.players.identity_planning.csv_io import (
    _apply_plan_to_text,
    _find_lock_files,
    _format_override_line,
    _preservation_key,
    _read_csv_with_header_check,
    _split_csv_records_exact,
    _write_bytes_atomic,
    read_overrides_csv,
    read_review_csv,
    render_review_csv,
)
from tt_stats.players.identity_planning.models import (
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
    _build_override_ref_sets,
    _classify_override_row,
    _clean_text,
    _default_note,
    _format_birth_date_or_year,
    _format_dob,
    _id_sort_key,
    _merge_notes,
    _same_country,
    _same_override_effect,
)
from tt_stats.players.identity_planning.planner import plan_identity_override_updates
from tt_stats.players.identity_planning.queries import (
    _apply_plan_to_db,
    _execute_readonly_query,
    _extract_league_from_attached_node,
    _fetch_league_player_enrichment,
    _fetch_live_identity_context,
    _fetch_unmatched_lookup_rows,
    _read_overrides_from_db,
    _resolve_compiled_sql,
    load_identity_warning_queries,
)
from tt_stats.players.identity_planning.review_rows import (
    _build_cross_league_review_row,
    _build_intra_league_review_row,
    _build_wtt_review_row,
    _format_intra_details,
    _intra_match_reason,
    _intra_rank_key,
    merge_review_rows,
)

__all__ = [
    "DEFAULT_OVERRIDES_CSV_PATH",
    "DEFAULT_REVIEW_CSV_PATH",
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
    "load_identity_warning_queries",
    "merge_review_rows",
    "plan_identity_override_updates",
    "read_overrides_csv",
    "read_review_csv",
    "render_review_csv",
    "review_main",
    "sync_identity_review_csv",
]
