"""Public read-only query facade for the local Review UI (`make review-ui`).

What this file owns:
- Re-exports every query helper, dataclass, and constant used by `app.py`,
  `routes/`, action validators, and unit/integration tests from one stable
  module path (`tt_stats.review_ui.data`).

Implementation modules under `tt_stats.review_ui.queries`:
- `common`: shared display labels, read-only SQL scopes, and cluster key lookups
- `metadata`: dynamic dbt `manifest.json` discovery and mtime-cached JSON loads
- `build_status`: top freshness banner and failed dbt step diagnostics
- `pending`: To Fix dashboard orchestration (identity, score warnings, health)
- `pending_profiles`: sponsor gaps, player bio gaps, and WTT duplicate pairs
- `history`: Saved fixes (`/done`) and DOB-redacted audit log (`/log`)
- `search`: Warehouse search (`/find`) across players, directory, events, matches

Design note on monkeypatching:
- Tests patch helpers on this facade (for example `monkeypatch.setattr(review_data,
  "load_identity_warning_queries", ...)`). Submodules in `queries/` look up
  those helpers via `sys.modules.get("tt_stats.review_ui.data")` at call time
  so facade monkeypatches keep intercepting calls without stale bindings.
"""

from __future__ import annotations

from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    _fetch_active_failures,
    _fetch_live_matches,
)
from tt_stats.players.identity_review import load_identity_warning_queries
from tt_stats.review_ui.queries.build_status import (
    BUILD_ERROR_FIX_KINDS,
    CORE_REVIEW_RELATIONS,
    BadManualWttId,
    BuildError,
    BuildErrorFix,
    BuildFreshness,
    FailedBuildNode,
    RunResultsSummary,
    SnapshotStatus,
    SourceFreshness,
    _load_run_results,
    _node_short_name,
    _parse_build_fix,
    fetch_build_freshness,
    load_build_errors,
)
from tt_stats.review_ui.queries.common import (
    FALLBACK_REVIEW_SOURCES,
    LOG_ACTION_LABELS,
    TABLE_LABELS,
    _escape_like,
    _readonly_scope,
    _regclass_exists,
    _run_readonly_query,
    describe_identity_fields,
    field_label,
    format_source_label,
    table_label,
)
from tt_stats.review_ui.queries.history import (
    DonePageData,
    DoneRowView,
    LogDiffItem,
    LogEntryView,
    LogPageData,
    _compute_log_diffs,
    fetch_done_page,
    fetch_log_page,
)
from tt_stats.review_ui.queries.metadata import (
    DiscoveredLeagueScoreConfig,
    DiscoveredWarningTest,
    ReviewMetadata,
    _cached_dbt_run_results,
    _cached_identity_warning_queries,
    discover_review_metadata,
)
from tt_stats.review_ui.queries.pending import (
    PendingDashboard,
    ScoreWarningGroup,
    _fetch_rubber_context,
    _league_score_clears_warning,
    _side_names_sql,
    fetch_pending_dashboard,
)
from tt_stats.review_ui.queries.pending_profiles import (
    PROFILE_FILTERS,
    PendingProfileItem,
    PendingSponsorItem,
    ProfileQueueCounts,
    WttDuplicatePairView,
    fetch_sponsor_brand_suggestions,
)
from tt_stats.review_ui.queries.search import (
    FindDirectoryResult,
    FindEventResult,
    FindMatchResult,
    FindPageData,
    FindPlayerResult,
    search_warehouse,
)

__all__ = [
    "BUILD_ERROR_FIX_KINDS",
    "CORE_REVIEW_RELATIONS",
    "DEFAULT_MANIFEST_PATH",
    "DEFAULT_RUN_RESULTS_PATH",
    "FALLBACK_REVIEW_SOURCES",
    "LOG_ACTION_LABELS",
    "PROFILE_FILTERS",
    "TABLE_LABELS",
    "BadManualWttId",
    "BuildError",
    "BuildErrorFix",
    "BuildFreshness",
    "DiscoveredLeagueScoreConfig",
    "DiscoveredWarningTest",
    "DonePageData",
    "DoneRowView",
    "FailedBuildNode",
    "FindDirectoryResult",
    "FindEventResult",
    "FindMatchResult",
    "FindPageData",
    "FindPlayerResult",
    "LogDiffItem",
    "LogEntryView",
    "LogPageData",
    "PendingDashboard",
    "PendingProfileItem",
    "PendingSponsorItem",
    "ProfileQueueCounts",
    "ReviewMetadata",
    "RunResultsSummary",
    "ScoreWarningGroup",
    "SnapshotStatus",
    "SourceFreshness",
    "WttDuplicatePairView",
    "_cached_dbt_run_results",
    "_cached_identity_warning_queries",
    "_compute_log_diffs",
    "_escape_like",
    "_fetch_active_failures",
    "_fetch_live_matches",
    "_fetch_rubber_context",
    "_league_score_clears_warning",
    "_load_run_results",
    "_node_short_name",
    "_parse_build_fix",
    "_readonly_scope",
    "_regclass_exists",
    "_run_readonly_query",
    "_side_names_sql",
    "describe_identity_fields",
    "discover_review_metadata",
    "fetch_build_freshness",
    "fetch_done_page",
    "fetch_log_page",
    "fetch_pending_dashboard",
    "fetch_sponsor_brand_suggestions",
    "field_label",
    "format_source_label",
    "load_build_errors",
    "load_identity_warning_queries",
    "search_warehouse",
    "table_label",
]
