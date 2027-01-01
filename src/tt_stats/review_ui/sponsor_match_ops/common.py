"""Shared constants, batch row payloads, parsers, and read-only DB checks.

Owns the cross-cutting primitives used by every Step 6 Review UI module:
- Validation constants that mirror ``db/migrations/032_corrections_schema.sql``
  CHECK constraints and ``dbt/models/staging/corrections/_corrections__models.yml``
  accepted values (checked for drift by ``test_review_ui_dbt_parity.py``).
- Facade lookup helper (``_facade_attr``) so ``monkeypatch.setattr`` calls targeting
  ``tt_stats.review_ui.match_sponsor_actions`` intercept internal helper and
  repository calls at runtime without circular imports.
- Bounded integer and string parsers that reject control characters, non-ASCII
  digits, and PostgreSQL int16/int32/int64 overflows before touching SQL.
- Short read-only transaction helpers for checking whether WTT events, WTT
  matches, or conflicting ``corrections.*`` rows exist in PostgreSQL.

Exact birth dates are never read, stored, or logged in this subpackage.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.review_ui.data import (
    DiscoveredLeagueScoreConfig,
    ReviewMetadata,
    _regclass_exists,
)

logger = get_logger("tt_stats.review_ui.match_sponsor_actions")

_FACADE_MODULE = "tt_stats.review_ui.match_sponsor_actions"


def _facade_attr[T](name: str, default: T) -> T:
    """Resolve ``name`` through the ``match_sponsor_actions`` facade when loaded.

    Unit and integration tests patch helpers and repository functions directly
    on ``tt_stats.review_ui.match_sponsor_actions``. Looking up attributes on
    that module via ``sys.modules`` at call time lets test monkeypatches take
    effect across all ``sponsor_match_ops`` submodules while keeping imports
    strictly one-way from the facade into this subpackage.
    """
    mod = sys.modules.get(_FACADE_MODULE)
    if mod is None:
        return default
    resolved: T = getattr(mod, name, default)
    return resolved


# ---------------------------------------------------------------------------
# PostgreSQL bounds, safe SQL identifier patterns, and score token regexes
# ---------------------------------------------------------------------------
_READONLY_TIMEOUT_MS = "15000ms"
_MAX_INT16 = 32_767
_MAX_INT32 = 2_147_483_647
_MAX_INT64 = 9_223_372_036_854_775_807

_SAFE_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_OVERRIDE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_CONTROL_CHAR_RE = re.compile(r"[\r\n\t]")
_UNSAFE_SQL_EXPR_RE = re.compile(r"(;|--|/\*|\*/|\$\$)")
_OVERALL_SCORE_RE = re.compile(r"^[0-9]+-[0-9]+$")
_WTT_OVERALL_SCORE_RE = re.compile(r"^[0-9]+-[0-9]+(?: (?:WO|INJ|RET|DSQ|DNS))?$")
_WTT_DEFAULT_SUFFIX_RE = re.compile(r" (?:WO|INJ|RET|DSQ|DNS)$")
_GAME_TOKEN_RE = re.compile(r"^[0-9]+-[0-9]+$")
# Strict ASCII positive integer up to 18 digits (further bounded by _MAX_INT64)
# so Python never accepts Unicode superscripts or fullwidth digits as ITTF IDs.
_STRICT_ASCII_POS_INT_RE = re.compile(r"^[1-9][0-9]{0,17}$")
_DISALLOWED_LEAGUES = frozenset({"wtt", "ittf", "none"})


# ---------------------------------------------------------------------------
# Domain enums & batch limits (must stay in sync with migration 032 and dbt)
# ---------------------------------------------------------------------------
VALID_RESULT_CODES: tuple[str, ...] = (
    "PLAYED",
    "DRAW",
    "WO",
    "INJ",
    "RET",
    "DSQ",
    "DNS",
    "NO_SCORE",
)
LEAGUE_RESULT_CODES: tuple[str, ...] = (
    "PLAYED",
    "DRAW",
    "WO",
    "RET",
    "INJ",
    "DSQ",
    "DNS",
)
DEFAULT_RESULT_CODES: frozenset[str] = frozenset({"WO", "INJ", "RET", "DSQ", "DNS"})
VALID_DISCIPLINES: tuple[str, ...] = ("singles", "doubles", "mixed_doubles")
VALID_ROUND_CODES: tuple[str, ...] = (
    "GROUP",
    "QUAL",
    "R128",
    "R64",
    "R32",
    "R16",
    "QF",
    "SF",
    "BRONZE",
    "F",
    "CONSOLATION",
    "PLACEMENT",
)
# Maps each valid match_format code to (best_of, scheduled_games).
MATCH_FORMAT_SPECS: Mapping[str, tuple[int | None, int | None]] = {
    "best_of_3": (3, None),
    "best_of_5": (5, None),
    "best_of_7": (7, None),
    "fixed_3_games": (None, 3),
    "fixed_4_games": (None, 4),
}
VALID_SCORING_RULES: tuple[str, ...] = ("games_won", "points_won")
VALID_SPONSOR_SOURCES: frozenset[str] = frozenset({"manual", "gemini_youtube"})
SUSPECTED_DEFAULTS_CHECK = "senior_singles_suspected_defaults"
NON_STANDARD_SCORES_CHECK = "non_standard_set_scores"

MAX_SCORE_BATCH_ROWS = 1000
MAX_SCORE_FORM_ROWS = 5000
MAX_WTT_ALIAS_BATCH_ROWS = 500
MAX_WTT_ALIAS_FORM_ROWS = 2000

EDITABLE_TABLES: frozenset[str] = frozenset(
    {
        "player_identity",
        "player_profile",
        "dismissal",
        "event_sponsor",
        "league_match_score",
        "wtt_match_score",
        "wtt_match_format",
        "wtt_match_player",
        "wtt_deduced_match",
        "wtt_player_alias",
    }
)


# ---------------------------------------------------------------------------
# Batch form row payloads submitted by the To Fix "Update database" bars
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class WttAliasBatchRow:
    """One queued WTT duplicate-pair decision submitted by Update database."""

    action_type: str = ""
    id_a: str = ""
    id_b: str = ""
    name_a: str = ""
    name_b: str = ""
    org: str = ""
    gender: str = ""
    note: str = ""


@dataclass(frozen=True, slots=True)
class ScoreBatchRow:
    """One queued score-triage row submitted by the Scores Update database bar."""

    action_type: str = ""
    source_system: str = ""
    check_name: str = ""
    match_key: str = ""
    item_key: str = ""
    note: str = ""


# ---------------------------------------------------------------------------
# Input cleaning and bounded scalar parsers
# ---------------------------------------------------------------------------
def _clean(raw: Any) -> str:
    """Convert optional form or DB values into trimmed strings."""
    if raw is None:
        return ""
    return str(raw).strip()


def _has_control_chars(value: str) -> bool:
    """Reject CR, LF, and TAB so saved strings stay safe in tables and logs."""
    return bool(_CONTROL_CHAR_RE.search(value))


def _parse_pos_int(
    raw: Any,
    field_name: str,
    *,
    max_val: int = _MAX_INT32,
) -> tuple[int | None, str | None]:
    """Parse an optional positive integer bounded by ``max_val`` (int32 default)."""
    text = _clean(raw)
    if not text:
        return None, None
    if not text.isdigit():
        return None, f"{field_name} must be a positive integer."
    val = int(text)
    if val <= 0 or val > max_val:
        return None, f"{field_name} must be between 1 and {max_val}."
    return val, None


def _parse_score_pair_int16(
    pair: str,
    field_name: str,
) -> tuple[tuple[int, int] | None, str | None]:
    """Parse a ``left-right`` score token and enforce PostgreSQL smallint bounds."""
    left, right = pair.split("-", 1)
    a, b = int(left), int(right)
    if a > _MAX_INT16 or b > _MAX_INT16:
        return None, f"{field_name} values must be <= {_MAX_INT16} (got {pair!r})."
    return (a, b), None


def _parse_optional_bool(raw: Any) -> tuple[bool | None, str | None]:
    """Parse three-state team-rubber scope values (True, False, or None=any)."""
    text = _clean(raw).lower()
    if not text or text in {"any", "both", "null"}:
        return None, None
    if text in {"true", "1", "yes", "team"}:
        return True, None
    if text in {"false", "0", "no", "standalone"}:
        return False, None
    return None, f"Invalid boolean value {raw!r} for is_team_rubber."


def _parse_strict_ittf_id(raw: Any) -> int | None:
    """Parse a positive ASCII ITTF player ID bounded by PostgreSQL bigint."""
    text = _clean(raw)
    if not _STRICT_ASCII_POS_INT_RE.fullmatch(text):
        return None
    val = int(text)
    if val <= 0 or val > _MAX_INT64:
        return None
    return val


def _merge_batch_notes(left: str, right: str) -> str:
    """Combine notes when duplicate batch rows collapse to one database key."""
    clean_l = _clean(left)
    clean_r = _clean(right)
    if not clean_l:
        return clean_r
    if not clean_r or clean_r == clean_l:
        return clean_l
    return f"{clean_l}; {clean_r}"


# ---------------------------------------------------------------------------
# Shared read-only PostgreSQL existence and conflict lookups
# ---------------------------------------------------------------------------
def _readonly_one(
    conn: Connection[Any],
    query: str | sql.Composed,
    params: tuple[Any, ...] = (),
) -> dict[str, Any] | None:
    """Run a single-row lookup inside a bounded ``READ ONLY`` subtransaction."""
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY;")
        conn.execute(
            sql.SQL("SET LOCAL statement_timeout = {};").format(
                sql.Literal(_READONLY_TIMEOUT_MS)
            )
        )
        conn.execute("SET LOCAL jit = off;")
        row = conn.execute(query, params).fetchone()
    return dict(row) if row is not None else None


def _find_league_config(
    metadata: ReviewMetadata,
    source_system: str,
) -> DiscoveredLeagueScoreConfig | None:
    """Look up dynamically discovered score-override rules for ``source_system``."""
    for cfg in metadata.league_score_configs:
        if cfg.league == source_system:
            return cfg
    return None


def _wtt_event_exists(conn: Connection[Any], event_id: int) -> bool | None:
    """Return True/False when ``marts_wtt.dim_events`` is built, else None."""
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not regclass_fn(conn, "marts_wtt.dim_events"):
        return None
    row = _readonly_one(
        conn,
        "SELECT 1 AS ok FROM marts_wtt.dim_events WHERE source_event_id = %s LIMIT 1;",
        (event_id,),
    )
    return row is not None


def _wtt_match_exists(
    conn: Connection[Any],
    event_id: int,
    document_code: str,
) -> bool | None:
    """Check whether ``(event_id, document_code)`` exists in built WTT tables.

    Checks ``marts.dim_matches`` first, then falls back to WTT individual and
    team-rubber staging tables so matches excluded from marts can still receive
    targeted format or score fixes when present in staging. Returns ``None``
    only when none of the WTT tables are built yet.
    """
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    checked_any = False
    if regclass_fn(conn, "marts.dim_matches"):
        checked_any = True
        row = _readonly_one(
            conn,
            """
            SELECT 1 AS ok
            FROM marts.dim_matches
            WHERE source_system = 'wtt'
              AND source_event_id = %s
              AND document_code = %s
            LIMIT 1;
            """,
            (str(event_id), document_code),
        )
        if row is not None:
            return True
    if regclass_fn(conn, "staging_wtt.stg_match_details"):
        checked_any = True
        row = _readonly_one(
            conn,
            """
            SELECT 1 AS ok
            FROM staging_wtt.stg_match_details
            WHERE event_id = %s AND document_code = %s
            LIMIT 1;
            """,
            (event_id, document_code),
        )
        if row is not None:
            return True
    if regclass_fn(conn, "staging_wtt.stg_team_match_rubbers"):
        checked_any = True
        row = _readonly_one(
            conn,
            """
            SELECT 1 AS ok
            FROM staging_wtt.stg_team_match_rubbers
            WHERE event_id = %s AND document_code = %s
            LIMIT 1;
            """,
            (event_id, document_code),
        )
        if row is not None:
            return True
    return False if checked_any else None


def _has_active_suspected_default_dismissal(
    conn: Connection[Any],
    source_system: str,
    match_key: str,
) -> bool:
    """Return True if a match is actively dismissed as verified PLAYED.

    Prevents contradictory state where the same rubber is marked both PLAYED
    (via ``corrections.dismissal``) and WO/RET/INJ/DSQ/DNS (via
    ``corrections.league_match_score``).
    """
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not regclass_fn(conn, "corrections.dismissal"):
        return False
    row = _readonly_one(
        conn,
        """
        SELECT 1 AS ok
        FROM corrections.dismissal
        WHERE status = 'active'
          AND check_name = %s
          AND source_system = %s
          AND item_key = %s
        LIMIT 1;
        """,
        (SUSPECTED_DEFAULTS_CHECK, source_system, match_key),
    )
    return row is not None


def _has_active_default_league_override(
    conn: Connection[Any],
    source_system: str,
    match_key: str,
) -> bool:
    """Return True if a rubber has an active WO/INJ/RET/DSQ/DNS score override."""
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not regclass_fn(conn, "corrections.league_match_score"):
        return False
    row = _readonly_one(
        conn,
        """
        SELECT 1 AS ok
        FROM corrections.league_match_score
        WHERE status = 'active'
          AND source_system = %s
          AND match_key = %s
          AND result_code = ANY(%s)
        LIMIT 1;
        """,
        (source_system, match_key, sorted(DEFAULT_RESULT_CODES)),
    )
    return row is not None
