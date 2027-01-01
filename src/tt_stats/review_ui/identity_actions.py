"""Public facade for Review UI identity stewardship actions and live validation.

Handles saving, batch-saving, editing, undoing, and redoing
``corrections.player_identity`` and duplicate-pair ``corrections.dismissal``
(``players_possible_duplicates``) entries with full parity against
``plan_identity_override_updates`` and dbt's identity assertions across 2, 3, or
N leagues. Exact birth dates are never logged or embedded in default UI notes.

Implementation is split by responsibility under ``tt_stats.review_ui.identity_ops``:
- ``common``: shared dataclasses, ID/pair-key rules, DOB-safe notes, and
  supplemental read-only warehouse queries
- ``cluster``: transitive multi-league root anchors, WTT blocks, and ITTF IDs
- ``validation``: pre-save and pre-undo ADR 0019 invariant checks
- ``dismiss_and_history``: duplicate-pair dismissals, Saved fixes edits, undo/redo
- ``single_save``: single-row identity and manual ITTF ID saves
- ``batch_planning`` & ``batch_save``: order-independent batch conflict planning,
  atomic multi-row saves, and JSON snapshot backup
"""

from __future__ import annotations

from tt_stats.corrections.profile_keys import _discover_id_map_tables
from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    reactivate_correction,
    revert_correction,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.players.identity_review import (
    LiveIdentityContext,
    OverrideKey,
    _classify_override_row,
    _clean_text,
    _fetch_live_identity_context,
    _merge_notes,
    _read_overrides_from_db,
    _same_override_effect,
)
from tt_stats.review_ui.data import table_label
from tt_stats.review_ui.identity_ops.batch_save import save_identity_batch
from tt_stats.review_ui.identity_ops.cluster import (
    _check_anchor_secondary_wtt_conflicts,
    _resolve_cluster_state,
)
from tt_stats.review_ui.identity_ops.common import (
    _CONTROL_CHAR_RE,
    _DISALLOWED_SOURCE_SYSTEMS,
    _FLOAT_ID_RE,
    _READONLY_TIMEOUT_MS,
    _SAFE_IDENT_RE,
    IDENTITY_DISMISSAL_CHECK,
    ITTF_ID_RE,
    ITTF_ID_RULE,
    MAX_IDENTITY_BATCH_ROWS,
    MAX_IDENTITY_FORM_ROWS,
    STEP5_EDITABLE_TABLES,
    IdentityActionResult,
    IdentityBatchRow,
    IdentityValidationOutcome,
    _clean_player_id,
    _default_ui_note,
    _fetch_supplemental_state,
    _LiveSupplementalState,
    _ResolvedClusterState,
    _summarize_saved_identity,
    _to_db_payload,
    _to_override_shape,
    format_duplicate_pair_key,
    logger,
)
from tt_stats.review_ui.identity_ops.dismiss_and_history import (
    _save_intra_dismissal,
    edit_dismissal_correction,
    edit_identity_correction,
    redo_step5_correction,
    undo_step5_correction,
)
from tt_stats.review_ui.identity_ops.single_save import save_identity_action
from tt_stats.review_ui.identity_ops.validation import (
    validate_identity_candidate,
    validate_identity_undo,
)

__all__ = [
    "DEFAULT_SNAPSHOT_PATH",
    "IDENTITY_DISMISSAL_CHECK",
    "ITTF_ID_RE",
    "ITTF_ID_RULE",
    "MAX_IDENTITY_BATCH_ROWS",
    "MAX_IDENTITY_FORM_ROWS",
    "STEP5_EDITABLE_TABLES",
    "_CONTROL_CHAR_RE",
    "_DISALLOWED_SOURCE_SYSTEMS",
    "_FLOAT_ID_RE",
    "_READONLY_TIMEOUT_MS",
    "_SAFE_IDENT_RE",
    "CorrectionError",
    "IdentityActionResult",
    "IdentityBatchRow",
    "IdentityValidationOutcome",
    "LiveIdentityContext",
    "OverrideKey",
    "_LiveSupplementalState",
    "_ResolvedClusterState",
    "_check_anchor_secondary_wtt_conflicts",
    "_classify_override_row",
    "_clean_player_id",
    "_clean_text",
    "_default_ui_note",
    "_discover_id_map_tables",
    "_fetch_live_identity_context",
    "_fetch_supplemental_state",
    "_merge_notes",
    "_read_overrides_from_db",
    "_resolve_cluster_state",
    "_same_override_effect",
    "_save_intra_dismissal",
    "_summarize_saved_identity",
    "_to_db_payload",
    "_to_override_shape",
    "edit_dismissal_correction",
    "edit_identity_correction",
    "export_snapshot",
    "format_duplicate_pair_key",
    "get_correction",
    "list_corrections",
    "logger",
    "reactivate_correction",
    "redo_step5_correction",
    "revert_correction",
    "save_correction",
    "save_identity_action",
    "save_identity_batch",
    "table_label",
    "undo_step5_correction",
    "validate_identity_candidate",
    "validate_identity_undo",
]
