"""Public facade for Step 6 score, format, sponsor, WTT alias, and undo/redo ops.

Implementation is split by responsibility under
``tt_stats.review_ui.sponsor_match_ops``:
- ``common``: validation constants, batch row types, input parsers, facade
  attribute lookup, and shared read-only PostgreSQL existence checks.
- ``score_rules``: table-tennis set-score validators (standard 11-pt win-by-2,
  sudden death, and decider rules), ``results_game_scores`` normalization, and
  dynamic ``stg_<league>__rubbers`` lookup.
- ``sponsors``: WTT ``corrections.event_sponsor`` save and edit actions.
- ``league_scores``: single-rubber ``corrections.league_match_score`` overrides.
- ``score_batch``: score-warning ``corrections.dismissal`` saves and atomic
  ``Scores`` tab batch triage across defaults and dismissals.
- ``wtt_matches``: WTT match score and format overrides plus player-slot and
  deduced-match revalidation helpers.
- ``wtt_aliases``: WTT ``corrections.wtt_player_alias`` merges, duplicate-pair
  dismissals, and atomic batch saves.
- ``undo_redo``: unified undo and revalidated redo dispatcher across all 10
  editable ``corrections.*`` tables.

Submodules resolve mockable helpers and repository calls dynamically through
this module via ``sys.modules.get("tt_stats.review_ui.match_sponsor_actions")``
so existing ``monkeypatch.setattr`` tests work without circular imports.
Exact birth dates are never read, stored, or logged here.
"""

from __future__ import annotations

from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    reactivate_correction,
    revert_correction,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.corrections.snapshot import export_snapshot
from tt_stats.review_ui.data import (
    DiscoveredLeagueScoreConfig,
    ReviewMetadata,
    _regclass_exists,
    table_label,
)
from tt_stats.review_ui.identity_actions import (
    IdentityActionResult,
    redo_step5_correction,
    undo_step5_correction,
)
from tt_stats.review_ui.profile_actions import redo_player_profile_correction
from tt_stats.review_ui.sponsor_match_ops.common import (
    _CONTROL_CHAR_RE,
    _DISALLOWED_LEAGUES,
    _GAME_TOKEN_RE,
    _MAX_INT16,
    _MAX_INT32,
    _MAX_INT64,
    _OVERALL_SCORE_RE,
    _OVERRIDE_ID_RE,
    _READONLY_TIMEOUT_MS,
    _SAFE_IDENT_RE,
    _STRICT_ASCII_POS_INT_RE,
    _UNSAFE_SQL_EXPR_RE,
    _WTT_DEFAULT_SUFFIX_RE,
    _WTT_OVERALL_SCORE_RE,
    DEFAULT_RESULT_CODES,
    EDITABLE_TABLES,
    LEAGUE_RESULT_CODES,
    MATCH_FORMAT_SPECS,
    MAX_SCORE_BATCH_ROWS,
    MAX_SCORE_FORM_ROWS,
    MAX_WTT_ALIAS_BATCH_ROWS,
    MAX_WTT_ALIAS_FORM_ROWS,
    NON_STANDARD_SCORES_CHECK,
    SUSPECTED_DEFAULTS_CHECK,
    VALID_DISCIPLINES,
    VALID_RESULT_CODES,
    VALID_ROUND_CODES,
    VALID_SCORING_RULES,
    VALID_SPONSOR_SOURCES,
    ScoreBatchRow,
    WttAliasBatchRow,
    _clean,
    _find_league_config,
    _has_active_default_league_override,
    _has_active_suspected_default_dismissal,
    _has_control_chars,
    _merge_batch_notes,
    _parse_optional_bool,
    _parse_pos_int,
    _parse_score_pair_int16,
    _parse_strict_ittf_id,
    _readonly_one,
    _wtt_event_exists,
    _wtt_match_exists,
    logger,
)
from tt_stats.review_ui.sponsor_match_ops.league_scores import (
    _validate_league_score_payload,
    edit_league_score_correction,
    save_league_score_action,
)
from tt_stats.review_ui.sponsor_match_ops.score_batch import (
    _validate_score_dismissal_payload,
    save_score_dismissal_action,
    save_scores_batch,
)
from tt_stats.review_ui.sponsor_match_ops.score_rules import (
    _derived_games_warning,
    _fetch_staging_rubber,
    _is_standard_11pt_set,
    _is_valid_first_to_6_deuce_set,
    _is_valid_sudden_death_set,
    _validate_league_set_score,
    normalize_game_scores,
)
from tt_stats.review_ui.sponsor_match_ops.sponsors import (
    edit_event_sponsor_correction,
    save_event_sponsor_action,
)
from tt_stats.review_ui.sponsor_match_ops.undo_redo import (
    redo_correction_action,
    undo_correction_action,
)
from tt_stats.review_ui.sponsor_match_ops.wtt_aliases import (
    _validate_wtt_player_alias,
    dismiss_wtt_duplicate_action,
    save_wtt_alias_batch,
    save_wtt_player_alias_action,
)
from tt_stats.review_ui.sponsor_match_ops.wtt_matches import (
    _auto_format_override_id,
    _validate_wtt_deduced_match_row,
    _validate_wtt_format_payload,
    _validate_wtt_match_player_row,
    _validate_wtt_score_payload,
    edit_wtt_format_correction,
    edit_wtt_score_correction,
    save_wtt_format_action,
    save_wtt_score_action,
)

__all__ = [
    "DEFAULT_RESULT_CODES",
    "DEFAULT_SNAPSHOT_PATH",
    "EDITABLE_TABLES",
    "LEAGUE_RESULT_CODES",
    "MATCH_FORMAT_SPECS",
    "MAX_SCORE_BATCH_ROWS",
    "MAX_SCORE_FORM_ROWS",
    "MAX_WTT_ALIAS_BATCH_ROWS",
    "MAX_WTT_ALIAS_FORM_ROWS",
    "NON_STANDARD_SCORES_CHECK",
    "SUSPECTED_DEFAULTS_CHECK",
    "VALID_DISCIPLINES",
    "VALID_RESULT_CODES",
    "VALID_ROUND_CODES",
    "VALID_SCORING_RULES",
    "VALID_SPONSOR_SOURCES",
    "_CONTROL_CHAR_RE",
    "_DISALLOWED_LEAGUES",
    "_GAME_TOKEN_RE",
    "_MAX_INT16",
    "_MAX_INT32",
    "_MAX_INT64",
    "_OVERALL_SCORE_RE",
    "_OVERRIDE_ID_RE",
    "_READONLY_TIMEOUT_MS",
    "_SAFE_IDENT_RE",
    "_STRICT_ASCII_POS_INT_RE",
    "_UNSAFE_SQL_EXPR_RE",
    "_WTT_DEFAULT_SUFFIX_RE",
    "_WTT_OVERALL_SCORE_RE",
    "CorrectionError",
    "DiscoveredLeagueScoreConfig",
    "IdentityActionResult",
    "ReviewMetadata",
    "ScoreBatchRow",
    "WttAliasBatchRow",
    "_auto_format_override_id",
    "_clean",
    "_derived_games_warning",
    "_fetch_staging_rubber",
    "_find_league_config",
    "_has_active_default_league_override",
    "_has_active_suspected_default_dismissal",
    "_has_control_chars",
    "_is_standard_11pt_set",
    "_is_valid_first_to_6_deuce_set",
    "_is_valid_sudden_death_set",
    "_merge_batch_notes",
    "_parse_optional_bool",
    "_parse_pos_int",
    "_parse_score_pair_int16",
    "_parse_strict_ittf_id",
    "_readonly_one",
    "_regclass_exists",
    "_validate_league_score_payload",
    "_validate_league_set_score",
    "_validate_score_dismissal_payload",
    "_validate_wtt_deduced_match_row",
    "_validate_wtt_format_payload",
    "_validate_wtt_match_player_row",
    "_validate_wtt_player_alias",
    "_validate_wtt_score_payload",
    "_wtt_event_exists",
    "_wtt_match_exists",
    "dismiss_wtt_duplicate_action",
    "edit_event_sponsor_correction",
    "edit_league_score_correction",
    "edit_wtt_format_correction",
    "edit_wtt_score_correction",
    "export_snapshot",
    "get_correction",
    "list_corrections",
    "logger",
    "normalize_game_scores",
    "reactivate_correction",
    "redo_correction_action",
    "redo_player_profile_correction",
    "redo_step5_correction",
    "revert_correction",
    "save_correction",
    "save_event_sponsor_action",
    "save_league_score_action",
    "save_score_dismissal_action",
    "save_scores_batch",
    "save_wtt_alias_batch",
    "save_wtt_format_action",
    "save_wtt_player_alias_action",
    "save_wtt_score_action",
    "table_label",
    "undo_correction_action",
    "undo_step5_correction",
]
