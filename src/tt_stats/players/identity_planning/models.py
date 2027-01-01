"""Data structures, constants, and row helpers for player identity planning.

Player identity resolution in PingPongStats links raw player records from WTT
and domestic or continental leagues onto one unified player key without ever
auto-merging by name alone. Manual decisions stored in
``corrections.player_identity`` fall into six row shapes classified by
:func:`_classify_override_row`:

- ``wtt_link``: links a league player (``source_system``, ``source_player_id``)
  directly to a WTT/ITTF player (``target_ittf_id``).
- ``intra_merge``: merges a duplicate player ID into a canonical kept ID inside
  the same league (``target_source_system == source_system``).
- ``cross_link``: links a lower-priority league player onto a higher-priority
  league anchor (``target_source_system != source_system``) when neither player
  has a WTT profile yet.
- ``wtt_block``: sets ``target_ittf_id = 'NONE'`` to record a manual split
  confirming the player is not any suggested WTT namesake.
- ``cross_block``: sets ``target_source_system = 'NONE'`` and
  ``target_source_player_id = 'NONE'`` to suppress false cross-league matches.
- ``dual_block``: sets all three target fields to ``'NONE'`` when both WTT and
  cross-league candidates were reviewed and rejected.

Privacy rule:
    Exact birth dates may appear in the local gitignored review CSV
    (``logs/player_identity_review.csv``) so a human reviewer can verify pairs
    side by side, but they must never be written to logs, error messages, or
    auto-generated ``notes``.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tt_stats.core.config import project_root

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

# Detects numeric IDs mangled by spreadsheet auto-formatting (123.0 or 1.23E+05).
_FLOAT_ID_RE = re.compile(r"^(?:\d+\.0+|\d+\.\d+[eE][+-]?\d+|\d+[eE]\+\d+)$")
_ITTF_ID_RE = re.compile(r"^[1-9][0-9]*$")
_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_INT_MODEL_RE = re.compile(r"^int_([a-z0-9_]+)_players$")
_VALID_DECISIONS = frozenset({"yes", "no"})
_VALID_REVIEW_TYPES = frozenset(
    {"wtt_match", "cross_league_match", "intra_league_dup", "manual_lookup"}
)
_READONLY_TIMEOUT_MS = "15000ms"

# Optional profile columns inspected on int_<league>_players when ranking which
# duplicate ID inside a single league has richer metadata and should be kept.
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

# ReviewKey: (review_type, source_system, source_id, target_system, target_id).
ReviewKey = tuple[str, str, str, str, str]
# OverrideKey: (source_system, source_player_id) uniquely keying one override row.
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
    """Read-only warehouse snapshot used for canonical ranking and conflict checks."""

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
    """Planned deterministic mutations to ``corrections.player_identity`` or CSV."""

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


def _facade_attr(name: str, default: Any) -> Any:
    """Look up ``name`` on ``tt_stats.players.identity_review`` when loaded.

    Tests and callers that patch ``tt_stats.players.identity_review.<symbol>``
    expect runtime calls inside ``identity_planning`` to see the patched object.
    """
    facade = sys.modules.get("tt_stats.players.identity_review")
    if facade is not None:
        return getattr(facade, name, default)
    return default


def _clean_text(value: Any) -> str:
    """Convert ``value`` to a trimmed string, mapping ``None`` to ``''``."""
    if value is None:
        return ""
    return str(value).strip()


def _format_dob(value: Any) -> str:
    """Format a date-like value as ISO ``YYYY-MM-DD`` for local review CSV cells."""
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
    """Return ``'true'`` or ``'false'`` when both country codes are non-empty."""
    if not left or not right:
        return ""
    return "true" if left.upper() == right.upper() else "false"


def _build_override_ref_sets(
    existing_overrides: Sequence[Mapping[str, str]],
) -> tuple[set[OverrideKey], set[OverrideKey]]:
    """Collect active override source keys and non-sentinel target keys."""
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


def _default_note(
    row: Mapping[str, str],
    decision: str,
    *,
    manual_ittf_id: str = "",
) -> str:
    """Build a concise audit note for an override row without any birth dates."""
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
    """Classify an override mapping into its semantic link, merge, or block kind."""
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
    """Return True when two override rows specify the exact same link or block."""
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
    """Combine semicolon-delimited override notes without repeating whole items."""
    if not existing_note:
        return new_note
    if not new_note:
        return existing_note
    existing_parts = [p.strip() for p in existing_note.split(";")]
    if new_note.strip() in existing_parts:
        return existing_note
    return f"{existing_note}; {new_note}"
