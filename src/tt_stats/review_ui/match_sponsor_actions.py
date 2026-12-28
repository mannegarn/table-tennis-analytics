"""Step 6 score, format, event sponsor, and warning dismissal actions.

Validates every write against PostgreSQL CHECK constraints and dbt test rules
(``match_score_overrides_valid``, ``wtt_match_score``, ``wtt_match_format``,
``event_sponsor``, and score ``dismissal`` rows) using dynamically discovered
dbt metadata so future leagues plug in without code changes. Exact birth dates
are never touched or logged here.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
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

logger = get_logger(__name__)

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
_DISALLOWED_LEAGUES = frozenset({"wtt", "ittf", "none"})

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


def _clean(raw: Any) -> str:
    if raw is None:
        return ""
    return str(raw).strip()


def _has_control_chars(value: str) -> bool:
    return bool(_CONTROL_CHAR_RE.search(value))


def _parse_pos_int(
    raw: Any,
    field_name: str,
    *,
    max_val: int = _MAX_INT32,
) -> tuple[int | None, str | None]:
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
    left, right = pair.split("-", 1)
    a, b = int(left), int(right)
    if a > _MAX_INT16 or b > _MAX_INT16:
        return None, f"{field_name} values must be <= {_MAX_INT16} (got {pair!r})."
    return (a, b), None


def _is_standard_11pt_set(p1: int, p2: int) -> bool:
    hi = max(p1, p2)
    diff = abs(p1 - p2)
    return hi >= 11 and diff >= 2 and (hi == 11 or diff == 2)


def _is_valid_first_to_6_deuce_set(p1: int, p2: int) -> bool:
    hi = max(p1, p2)
    lo = min(p1, p2)
    return lo >= 0 and hi >= 6 and (hi - lo) >= 2 and (hi == 6 or (hi - lo) == 2)


def _is_valid_sudden_death_set(
    p1: int,
    p2: int,
    *,
    target: int,
    sudden_death_point: int,
    advantage: int = 1,
) -> bool:
    """Validate a capped/sudden-death set score (e.g. MLTT 11-pt with 10-10 SD)."""
    hi = max(p1, p2)
    lo = min(p1, p2)
    if lo < 0 or hi == lo:
        return False
    if sudden_death_point <= target:
        return hi == target and lo < target
    adv = max(advantage, 1)
    if hi == target:
        return lo <= target - adv
    if target < hi < sudden_death_point:
        return (hi - lo) == adv
    return hi == sudden_death_point and (hi - lo) == 1


def _validate_league_set_score(
    tok: str,
    a: int,
    b: int,
    *,
    game_idx: int,
    cfg: DiscoveredLeagueScoreConfig,
    rubber_best_of: int | None,
    rubber_max_pts: int | None,
    rubber_adv_pts: int,
    rubber_sd_pt: int | None,
    rubber_decider_rule: str,
) -> str | None:
    """Validate one set token against league and decider-game scoring rules."""
    is_decider = rubber_best_of is not None and game_idx == rubber_best_of
    if is_decider and rubber_decider_rule == "first_to_7_sd":
        if not _is_valid_sudden_death_set(
            a, b, target=7, sudden_death_point=7, advantage=1
        ):
            return (
                f"Set score {tok!r} violates 7-point sudden-death decider "
                f"rules required by {cfg.league}."
            )
        return None
    if is_decider and rubber_decider_rule == "first_to_6_sd":
        if not _is_valid_sudden_death_set(
            a, b, target=6, sudden_death_point=6, advantage=1
        ):
            return (
                f"Set score {tok!r} violates 6-point sudden-death decider "
                f"rules required by {cfg.league}."
            )
        return None
    if is_decider and rubber_decider_rule == "first_to_6_deuce":
        if not _is_valid_first_to_6_deuce_set(a, b):
            return (
                f"Set score {tok!r} violates 6-point win-by-2 decider "
                f"rules required by {cfg.league}."
            )
        return None
    if is_decider and rubber_decider_rule == "start_6_6":
        if not (_is_standard_11pt_set(a, b) and min(a, b) >= 6):
            return (
                f"Set score {tok!r} violates 6-6 start win-by-2 decider "
                f"rules required by {cfg.league}."
            )
        return None

    if cfg.require_standard_11pt_games:
        if not _is_standard_11pt_set(a, b):
            return (
                f"Set score {tok!r} violates standard 11-point win-by-2 "
                f"rules required by {cfg.league}."
            )
        return None

    if rubber_max_pts is not None and rubber_sd_pt is not None and rubber_sd_pt < 99:
        if not _is_valid_sudden_death_set(
            a,
            b,
            target=rubber_max_pts,
            sudden_death_point=rubber_sd_pt,
            advantage=rubber_adv_pts,
        ):
            return (
                f"Set score {tok!r} violates {rubber_max_pts}-point "
                f"sudden-death ({rubber_sd_pt}) rules required by "
                f"{cfg.league}."
            )
        return None

    if (
        rubber_max_pts == 11
        and rubber_adv_pts == 2
        and (rubber_sd_pt is None or rubber_sd_pt >= 99)
        and not _is_standard_11pt_set(a, b)
    ):
        return (
            f"Set score {tok!r} violates standard 11-point win-by-2 rules "
            f"required by {cfg.league}."
        )
    return None


def _parse_optional_bool(raw: Any) -> tuple[bool | None, str | None]:
    text = _clean(raw).lower()
    if not text or text in {"any", "both", "null"}:
        return None, None
    if text in {"true", "1", "yes", "team"}:
        return True, None
    if text in {"false", "0", "no", "standalone"}:
        return False, None
    return None, f"Invalid boolean value {raw!r} for is_team_rubber."


def normalize_game_scores(
    raw: Any,
    *,
    allow_omit: bool,
) -> tuple[str | None, str | None]:
    """Normalize comma-separated ``p1-p2`` game scores (or ``OMIT`` for leagues)."""
    text = _clean(raw)
    if not text:
        return None, None
    if _has_control_chars(text):
        return None, "results_game_scores cannot contain tabs or line breaks."
    if allow_omit and text.upper() == "OMIT":
        return "OMIT", None
    tokens = [part.strip() for part in text.split(",")]
    if not tokens or any(not _GAME_TOKEN_RE.match(tok) for tok in tokens):
        hint = " (or OMIT)" if allow_omit else ""
        return (
            None,
            f"results_game_scores must be comma-separated scores like "
            f"'11-7,11-8,11-5'{hint}.",
        )
    for tok in tokens:
        _, bound_err = _parse_score_pair_int16(tok, "results_game_scores")
        if bound_err:
            return None, bound_err
    return ",".join(tokens), None


def _derived_games_warning(
    overall_scores: str | None,
    game_scores: str | None,
) -> str | None:
    """Warn if non-default ``overall_scores`` disagrees with ``results_game_scores``."""
    if not overall_scores or not game_scores or game_scores == "OMIT":
        return None
    if _WTT_DEFAULT_SUFFIX_RE.search(overall_scores):
        return None
    base = overall_scores.split(" ", 1)[0]
    if not _OVERALL_SCORE_RE.match(base):
        return None
    p1_ov, p2_ov = (int(x) for x in base.split("-", 1))
    g1 = 0
    g2 = 0
    for tok in game_scores.split(","):
        a, b = (int(x) for x in tok.split("-", 1))
        if a == 0 and b == 0:
            continue
        if a > b:
            g1 += 1
        elif b > a:
            g2 += 1
    if (g1, g2) != (p1_ov, p2_ov):
        return (
            f"Note: overall_scores ({overall_scores}) differs from derived game "
            f"winners ({g1}-{g2}) in results_game_scores."
        )
    return None


def _readonly_one(
    conn: Connection[Any],
    query: str | sql.Composed,
    params: tuple[Any, ...] = (),
) -> dict[str, Any] | None:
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
    for cfg in metadata.league_score_configs:
        if cfg.league == source_system:
            return cfg
    return None


def _fetch_staging_rubber(
    conn: Connection[Any],
    cfg: DiscoveredLeagueScoreConfig,
    match_key: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Read one rubber from a dynamically discovered ``stg_<league>__rubbers`` table."""
    if not (
        _SAFE_IDENT_RE.match(cfg.staging_schema)
        and _SAFE_IDENT_RE.match(cfg.staging_rubbers_model)
        and _SAFE_IDENT_RE.match(cfg.tie_id_column)
        and _SAFE_IDENT_RE.match(cfg.rubber_ordinal_column)
    ):
        return (
            None,
            f"Invalid discovered staging identifiers for league {cfg.league!r}.",
        )
    qualified = f"{cfg.staging_schema}.{cfg.staging_rubbers_model}"
    if not _regclass_exists(conn, qualified):
        return (
            None,
            f"Staging table {qualified} is not built yet. Run 'make dbt-build' first.",
        )

    default_rc_sql = cfg.default_result_code_sql.strip() or "'PLAYED'"
    if _UNSAFE_SQL_EXPR_RE.search(default_rc_sql):
        return (
            None,
            f"Unsafe default_result_code_sql in manifest.json for {cfg.league!r}.",
        )

    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY;")
            conn.execute(
                sql.SQL("SET LOCAL statement_timeout = {};").format(
                    sql.Literal(_READONLY_TIMEOUT_MS)
                )
            )
            conn.execute("SET LOCAL jit = off;")
            cols_rows = conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s;
                """,
                (cfg.staging_schema, cfg.staging_rubbers_model),
            ).fetchall()
            avail = {str(r["column_name"]) for r in cols_rows}
            required = {
                "rubber_id",
                "discipline",
                "game_state",
                "home_player_1_id",
                "away_player_1_id",
                cfg.tie_id_column,
                cfg.rubber_ordinal_column,
            }
            if not required <= avail:
                return (
                    None,
                    f"Staging table {qualified} is missing required columns; "
                    "run 'make dbt-build' first.",
                )

            match_fmt_expr = (
                sql.SQL("r.match_format::text")
                if "match_format" in avail
                else sql.SQL("NULL::text")
            )
            best_of_expr = (
                sql.SQL("r.best_of::integer")
                if "best_of" in avail
                else sql.SQL("NULL::integer")
            )
            sched_games_expr = (
                sql.SQL("r.scheduled_games::integer")
                if "scheduled_games" in avail
                else sql.SQL("NULL::integer")
            )
            cross_gender_expr = (
                sql.SQL("COALESCE(r.is_cross_gender, FALSE)")
                if "is_cross_gender" in avail
                else sql.SQL("FALSE")
            )
            max_pts_expr = (
                sql.SQL("r.max_points_per_game::integer")
                if "max_points_per_game" in avail
                else sql.SQL("NULL::integer")
            )
            adv_pts_expr = (
                sql.SQL("r.advantage_per_game::integer")
                if "advantage_per_game" in avail
                else sql.SQL("NULL::integer")
            )
            sd_pt_expr = (
                sql.SQL("r.sudden_death_point::integer")
                if "sudden_death_point" in avail
                else sql.SQL("NULL::integer")
            )
            decider_rule_expr = (
                sql.SQL("r.decider_game_rule::text")
                if "decider_game_rule" in avail
                else sql.SQL("NULL::text")
            )
            query = sql.SQL(
                """
                SELECT
                    r.rubber_id::text AS rubber_id,
                    r.discipline::text AS discipline,
                    r.game_state::text AS game_state,
                    {cross_gender_expr} AS is_cross_gender,
                    r.home_player_1_id,
                    r.away_player_1_id,
                    r.{tie_col}::text AS stg_tie_id,
                    r.{ord_col} AS stg_rubber_ordinal,
                    {match_fmt_expr} AS match_format,
                    {best_of_expr} AS best_of,
                    {sched_games_expr} AS scheduled_games,
                    {max_pts_expr} AS max_points_per_game,
                    {adv_pts_expr} AS advantage_per_game,
                    {sd_pt_expr} AS sudden_death_point,
                    {decider_rule_expr} AS decider_game_rule,
                    UPPER(({default_rc_expr})::text) AS upstream_default_result_code
                FROM {tbl} AS r
                WHERE r.rubber_id::text = %s
                LIMIT 1;
                """
            ).format(
                tie_col=sql.Identifier(cfg.tie_id_column),
                ord_col=sql.Identifier(cfg.rubber_ordinal_column),
                cross_gender_expr=cross_gender_expr,
                match_fmt_expr=match_fmt_expr,
                best_of_expr=best_of_expr,
                sched_games_expr=sched_games_expr,
                max_pts_expr=max_pts_expr,
                adv_pts_expr=adv_pts_expr,
                sd_pt_expr=sd_pt_expr,
                decider_rule_expr=decider_rule_expr,
                default_rc_expr=sql.SQL(default_rc_sql),
                tbl=sql.Identifier(cfg.staging_schema, cfg.staging_rubbers_model),
            )
            row = conn.execute(query, (match_key,)).fetchone()
    except psycopg.Error as exc:
        return (
            None,
            f"Failed to validate rubber against {qualified}: {type(exc).__name__}.",
        )

    if row is None:
        return None, f"Rubber {cfg.league}:{match_key} was not found in {qualified}."
    return dict(row), None


def _wtt_event_exists(conn: Connection[Any], event_id: int) -> bool | None:
    """Return True/False if ``marts_wtt.dim_events`` exists, else None."""
    if not _regclass_exists(conn, "marts_wtt.dim_events"):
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
    """Check whether ``(event_id, document_code)`` exists in WTT tables."""
    checked_any = False
    if _regclass_exists(conn, "marts.dim_matches"):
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
    if _regclass_exists(conn, "staging_wtt.stg_match_details"):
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
    if _regclass_exists(conn, "staging_wtt.stg_team_match_rubbers"):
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
    if not _regclass_exists(conn, "corrections.dismissal"):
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
    if not _regclass_exists(conn, "corrections.league_match_score"):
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


# ---------------------------------------------------------------------------
# 1. Event Sponsors (corrections.event_sponsor)
# ---------------------------------------------------------------------------
def save_event_sponsor_action(
    conn: Connection[Any],
    *,
    event_id_raw: Any,
    table_sponsor: str = "",
    ball_sponsor: str = "",
    table_sponsor_source: str = "",
    note: str = "",
    allow_replace: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one WTT ``corrections.event_sponsor`` override."""
    event_id, eid_err = _parse_pos_int(event_id_raw, "event_id")
    if eid_err or event_id is None:
        return IdentityActionResult(
            ok=False, kind="err", message=eid_err or "event_id is required."
        )

    tbl_sp = _clean(table_sponsor)
    ball_sp = _clean(ball_sponsor)
    clean_note = _clean(note)
    raw_src = _clean(table_sponsor_source).lower()

    if _has_control_chars(tbl_sp) or _has_control_chars(ball_sp):
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="Sponsor names cannot contain tabs or line breaks.",
        )
    if not tbl_sp and not ball_sp:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="Enter at least one of table_sponsor or ball_sponsor.",
        )
    if raw_src and raw_src not in VALID_SPONSOR_SOURCES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Invalid table_sponsor_source {raw_src!r} "
                "(expected 'manual' or 'gemini_youtube')."
            ),
        )

    exists = _wtt_event_exists(conn, event_id)
    if exists is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                "marts_wtt.dim_events is not built yet. Run 'make dbt-build' first."
            ),
        )
    if exists is False:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(f"WTT event {event_id} was not found in marts_wtt.dim_events."),
        )

    existing = next(
        (
            r
            for r in list_corrections(conn, "event_sponsor", status="active")
            if int(r["event_id"]) == event_id
        ),
        None,
    )
    if existing is not None and not allow_replace:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                f"Event {event_id} already has an active sponsor override "
                f"(#{existing['correction_id']}). Edit it on Saved fixes."
            ),
        )

    resolved_source: str | None
    if not tbl_sp:
        resolved_source = None
    elif raw_src in VALID_SPONSOR_SOURCES:
        resolved_source = raw_src
    elif existing is not None and _clean(existing.get("table_sponsor")) == tbl_sp:
        prev_src = existing.get("table_sponsor_source")
        resolved_source = str(prev_src) if prev_src is not None else None
    else:
        resolved_source = "manual"

    payload: dict[str, Any] = {
        "event_id": event_id,
        "ball_sponsor": ball_sp or None,
        "table_sponsor": tbl_sp or None,
        "table_sponsor_source": resolved_source,
        "note": clean_note or None,
    }
    try:
        saved = save_correction(
            conn,
            "event_sponsor",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes needed for event {event_id} sponsors.",
            table_name="event_sponsor",
            correction_id=saved.correction_id,
            changed=False,
        )
    parts = []
    if tbl_sp:
        parts.append(f"table={tbl_sp}")
    if ball_sp:
        parts.append(f"ball={ball_sp}")
    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"{verb} sponsors for WTT event {event_id} ({', '.join(parts)}).",
        table_name="event_sponsor",
        correction_id=saved.correction_id,
        changed=True,
    )


def edit_event_sponsor_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    table_sponsor: str = "",
    ball_sponsor: str = "",
    table_sponsor_source: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.event_sponsor`` row."""
    existing = get_correction(conn, "event_sponsor", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Event sponsor correction #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    return save_event_sponsor_action(
        conn,
        event_id_raw=existing["event_id"],
        table_sponsor=table_sponsor,
        ball_sponsor=ball_sponsor,
        table_sponsor_source=table_sponsor_source,
        note=note,
        allow_replace=True,
        snapshot_path=snapshot_path,
    )


# ---------------------------------------------------------------------------
# 2. League Match Scores (corrections.league_match_score)
# ---------------------------------------------------------------------------
def _validate_league_score_payload(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    source_system: str,
    match_key: str,
    tie_id_raw: Any = None,
    rubber_ordinal_raw: Any = None,
    overall_scores_raw: Any = None,
    results_game_scores_raw: Any = None,
    result_code_raw: Any = None,
    note_raw: Any = None,
) -> tuple[dict[str, Any] | None, tuple[str, ...], tuple[str, ...]]:
    """Validate one ``corrections.league_match_score`` row against dbt rules."""
    errors: list[str] = []
    warnings: list[str] = []

    src_sys = _clean(source_system).lower()
    mkey = _clean(match_key)
    overall = _clean(overall_scores_raw)
    rc = _clean(result_code_raw).upper()
    note = _clean(note_raw)

    if (
        not src_sys
        or not _SAFE_IDENT_RE.match(src_sys)
        or src_sys in _DISALLOWED_LEAGUES
    ):
        errors.append(f"Invalid league source_system {src_sys!r}.")
    if not mkey or _has_control_chars(mkey):
        errors.append("match_key (rubber_id) is required.")
    if not note:
        errors.append("A non-empty note is required for match score overrides.")

    overall_pair: tuple[int, int] | None = None
    if overall:
        if not _OVERALL_SCORE_RE.match(overall):
            errors.append("overall_scores must match '3-1' (non-negative integers).")
        else:
            overall_pair, ov_bound_err = _parse_score_pair_int16(
                overall, "overall_scores"
            )
            if ov_bound_err:
                errors.append(ov_bound_err)

    game_scores, gs_err = normalize_game_scores(
        results_game_scores_raw, allow_omit=True
    )
    if gs_err:
        errors.append(gs_err)

    if rc and rc not in VALID_RESULT_CODES:
        errors.append(
            f"Invalid result_code {rc!r} "
            f"(expected one of {', '.join(VALID_RESULT_CODES)})."
        )

    if not overall and not game_scores and not rc:
        errors.append(
            "Provide at least one of result_code, overall_scores, or "
            "results_game_scores."
        )

    if errors:
        return None, tuple(errors), tuple(warnings)

    if not metadata.manifest_available:
        return (
            None,
            (
                "dbt manifest.json is required to validate league score overrides. "
                "Run 'make dbt-build' first.",
            ),
            (),
        )

    cfg = _find_league_config(metadata, src_sys)
    if cfg is None:
        return (
            None,
            (
                f"Unknown league {src_sys!r} (not discovered from "
                "match_score_overrides_valid in manifest.json).",
            ),
            (),
        )

    tie_id: str | None = _clean(tie_id_raw) or None
    if tie_id and _has_control_chars(tie_id):
        errors.append("tie_id cannot contain tabs or line breaks.")
    rubber_ordinal, ord_err = _parse_pos_int(rubber_ordinal_raw, "rubber_ordinal")
    if ord_err:
        errors.append(ord_err)

    effective_rc = rc or "PLAYED"
    rubber, stg_err = _fetch_staging_rubber(conn, cfg, mkey)
    if stg_err or rubber is None:
        errors.append(stg_err or f"Rubber {src_sys}:{mkey} could not be validated.")
    else:
        disc = _clean(rubber.get("discipline")).lower()
        if disc != "singles":
            errors.append(
                f"Only singles rubbers can use league_match_score "
                f"overrides ({src_sys}:{mkey} is {disc or 'unknown'}). "
                "Use Dismiss instead if verified."
            )
        if cfg.exclude_cross_gender and bool(rubber.get("is_cross_gender")):
            errors.append(
                f"Cross-gender rubbers cannot use league_match_score "
                f"overrides ({src_sys}:{mkey} is cross-gender). "
                "Use Dismiss instead if verified."
            )
        if cfg.check_finished and _clean(rubber.get("game_state")) != "Finished":
            errors.append(
                f"Rubber {src_sys}:{mkey} is not Finished "
                f"(game_state={rubber.get('game_state')!r})."
            )

        if not rc:
            upstream_rc = _clean(rubber.get("upstream_default_result_code")).upper()
            effective_rc = upstream_rc or "PLAYED"
            if effective_rc not in VALID_RESULT_CODES:
                errors.append(
                    f"Upstream default result_code {effective_rc!r} is not valid."
                )

        has_both_players = (
            rubber.get("home_player_1_id") is not None
            and rubber.get("away_player_1_id") is not None
        )
        if cfg.unassigned_player_policy == "disallow_all" and not has_both_players:
            errors.append(
                f"Rubber {src_sys}:{mkey} has unassigned player(s) "
                "(disallowed by match_score_overrides_valid)."
            )
        elif (
            cfg.unassigned_player_policy == "disallow_non_default"
            and effective_rc not in DEFAULT_RESULT_CODES
            and not has_both_players
        ):
            errors.append(
                f"Non-default override ({effective_rc}) is not allowed on "
                f"unassigned-player rubber {src_sys}:{mkey}."
            )

        stg_tie = _clean(rubber.get("stg_tie_id"))
        raw_ord = rubber.get("stg_rubber_ordinal")
        if not stg_tie or raw_ord is None or int(raw_ord) <= 0:
            errors.append(
                f"Rubber {src_sys}:{mkey} is missing tie_id or "
                "rubber_ordinal in staging."
            )
        else:
            tie_id = stg_tie
            rubber_ordinal = int(raw_ord)

    if (tie_id is None) != (rubber_ordinal is None):
        errors.append(
            "tie_id and rubber_ordinal must either both be set or both blank."
        )

    if not cfg.allow_game_scores and game_scores is not None:
        errors.append(
            f"results_game_scores must be blank for Tier B source {cfg.league!r} "
            "(overall set scores only)."
        )

    if effective_rc in DEFAULT_RESULT_CODES and game_scores is not None:
        errors.append(
            f"results_game_scores must be blank for default result {effective_rc}."
        )

    # Enforce dynamically discovered downstream dbt consistency rules so UI saves
    # never pass match_score_overrides_valid only to hard-fail dbt build later.
    match_fmt = _clean(rubber.get("match_format")) if rubber is not None else ""
    raw_best_of = rubber.get("best_of") if rubber is not None else None
    rubber_best_of = (
        int(raw_best_of) if raw_best_of is not None and int(raw_best_of) > 0 else None
    )
    effective_ewg = (
        cfg.expected_winning_games
        if cfg.expected_winning_games is not None
        else (rubber_best_of // 2 + 1 if rubber_best_of is not None else None)
    )
    raw_sched = rubber.get("scheduled_games") if rubber is not None else None
    max_fixed_games = (
        int(raw_sched)
        if raw_sched is not None and int(raw_sched) > 0
        else (3 if match_fmt == "fixed_3_games" else None)
    )
    raw_max_pts = rubber.get("max_points_per_game") if rubber is not None else None
    rubber_max_pts = (
        int(raw_max_pts) if raw_max_pts is not None and int(raw_max_pts) > 0 else None
    )
    raw_adv_pts = rubber.get("advantage_per_game") if rubber is not None else None
    rubber_adv_pts = (
        int(raw_adv_pts) if raw_adv_pts is not None and int(raw_adv_pts) > 0 else 1
    )
    raw_sd_pt = rubber.get("sudden_death_point") if rubber is not None else None
    rubber_sd_pt = (
        int(raw_sd_pt) if raw_sd_pt is not None and int(raw_sd_pt) > 0 else None
    )
    rubber_decider_rule = (
        _clean(rubber.get("decider_game_rule")).lower() if rubber is not None else ""
    )
    if effective_rc == "PLAYED":
        if overall_pair is not None:
            p1_ov, p2_ov = overall_pair
            if p1_ov == p2_ov:
                errors.append(
                    f"PLAYED override cannot have tied overall_scores ({overall})."
                )
            elif effective_ewg is not None and (
                max(p1_ov, p2_ov) != effective_ewg
                or not (0 <= min(p1_ov, p2_ov) < effective_ewg)
            ):
                errors.append(
                    f"PLAYED overall_scores {overall!r} is invalid for {cfg.league} "
                    f"(winner must have {effective_ewg} games and "
                    f"loser 0..{effective_ewg - 1})."
                )
            elif max_fixed_games is not None and not (
                1 <= (p1_ov + p2_ov) <= max_fixed_games
            ):
                errors.append(
                    f"PLAYED overall_scores {overall!r} is invalid for "
                    f"{match_fmt or cfg.league} (total games must be "
                    f"1..{max_fixed_games})."
                )
        if game_scores is not None and game_scores != "OMIT":
            tokens = game_scores.split(",")
            if effective_ewg is not None and len(tokens) > 2 * effective_ewg - 1:
                max_g = 2 * effective_ewg - 1
                errors.append(
                    f"PLAYED results_game_scores has {len(tokens)} sets, exceeding "
                    f"maximum {max_g} for {cfg.league}."
                )
            elif max_fixed_games is not None and len(tokens) > max_fixed_games:
                errors.append(
                    f"PLAYED results_game_scores has {len(tokens)} sets, exceeding "
                    f"scheduled_games={max_fixed_games} for "
                    f"{match_fmt or cfg.league}."
                )
            g1 = 0
            g2 = 0
            for game_idx, tok in enumerate(tokens, start=1):
                a_str, b_str = tok.split("-", 1)
                a, b = int(a_str), int(b_str)
                if a == b:
                    errors.append(
                        f"Set score {tok!r} cannot be tied in a PLAYED league match."
                    )
                elif a > b:
                    g1 += 1
                else:
                    g2 += 1
                set_err = _validate_league_set_score(
                    tok,
                    a,
                    b,
                    game_idx=game_idx,
                    cfg=cfg,
                    rubber_best_of=rubber_best_of,
                    rubber_max_pts=rubber_max_pts,
                    rubber_adv_pts=rubber_adv_pts,
                    rubber_sd_pt=rubber_sd_pt,
                    rubber_decider_rule=rubber_decider_rule,
                )
                if set_err:
                    errors.append(set_err)
            if overall_pair is not None and (g1, g2) != overall_pair:
                errors.append(
                    f"PLAYED overall_scores ({overall}) does not match derived game "
                    f"winners ({g1}-{g2}) in results_game_scores."
                )
            elif overall_pair is None:
                if g1 == g2:
                    errors.append(
                        f"PLAYED results_game_scores cannot produce a tied game score "
                        f"({g1}-{g2})."
                    )
                elif effective_ewg is not None and (
                    max(g1, g2) != effective_ewg
                    or not (0 <= min(g1, g2) < effective_ewg)
                ):
                    errors.append(
                        f"Derived game score ({g1}-{g2}) from results_game_scores is "
                        f"invalid for {cfg.league} "
                        f"(winner must have {effective_ewg} games)."
                    )
                elif max_fixed_games is not None and not (
                    1 <= (g1 + g2) <= max_fixed_games
                ):
                    errors.append(
                        f"Derived game score ({g1}-{g2}) from results_game_scores is "
                        f"invalid for {match_fmt or cfg.league} "
                        f"(total games must be 1..{max_fixed_games})."
                    )
    elif effective_rc == "DRAW":
        if cfg.require_winner_side or cfg.expected_winning_games is not None:
            errors.append(
                f"DRAW is not allowed for {cfg.league} (dbt requires a decisive "
                "winner)."
            )
        elif match_fmt.startswith("best_of_") or rubber_best_of is not None:
            fmt_label = match_fmt or f"best_of_{rubber_best_of}"
            errors.append(
                f"DRAW is not allowed on {fmt_label} rubber {src_sys}:{mkey}."
            )
        else:
            if overall_pair is not None:
                if overall_pair[0] != overall_pair[1] or overall_pair[0] <= 0:
                    errors.append(
                        f"DRAW requires positive tied overall_scores (got {overall!r})."
                    )
                elif (
                    max_fixed_games is not None
                    and (overall_pair[0] + overall_pair[1]) > max_fixed_games
                ):
                    errors.append(
                        f"DRAW overall_scores {overall!r} exceeds "
                        f"scheduled_games={max_fixed_games} for "
                        f"{match_fmt or cfg.league}."
                    )
            if game_scores is not None and game_scores != "OMIT":
                tokens = game_scores.split(",")
                if max_fixed_games is not None and len(tokens) > max_fixed_games:
                    errors.append(
                        f"DRAW results_game_scores has {len(tokens)} sets, exceeding "
                        f"scheduled_games={max_fixed_games} for "
                        f"{match_fmt or cfg.league}."
                    )
                g1 = 0
                g2 = 0
                for game_idx, tok in enumerate(tokens, start=1):
                    a_str, b_str = tok.split("-", 1)
                    a, b = int(a_str), int(b_str)
                    if a == b:
                        errors.append(
                            f"Set score {tok!r} cannot be tied in a DRAW league match."
                        )
                    elif a > b:
                        g1 += 1
                    else:
                        g2 += 1
                    set_err = _validate_league_set_score(
                        tok,
                        a,
                        b,
                        game_idx=game_idx,
                        cfg=cfg,
                        rubber_best_of=rubber_best_of,
                        rubber_max_pts=rubber_max_pts,
                        rubber_adv_pts=rubber_adv_pts,
                        rubber_sd_pt=rubber_sd_pt,
                        rubber_decider_rule=rubber_decider_rule,
                    )
                    if set_err:
                        errors.append(set_err)
                if overall_pair is not None and (g1, g2) != overall_pair:
                    errors.append(
                        f"DRAW overall_scores ({overall}) does not match derived game "
                        f"winners ({g1}-{g2}) in results_game_scores."
                    )
                elif overall_pair is None and (g1 != g2 or g1 <= 0):
                    errors.append(
                        f"DRAW requires positive tied derived game winners in "
                        f"results_game_scores (got {g1}-{g2})."
                    )
    elif effective_rc == "NO_SCORE":
        if cfg.require_winner_side:
            errors.append(
                f"NO_SCORE leaves winner_side NULL, which fails dbt tests for "
                f"{cfg.league}."
            )
    elif effective_rc in DEFAULT_RESULT_CODES and (
        overall_pair is not None
        and overall_pair[0] == overall_pair[1]
        and (cfg.require_winner_side or cfg.require_defaulting_side_without_winner)
    ):
        errors.append(
            f"{effective_rc} with tied overall_scores ({overall}) leaves "
            f"winner_side/defaulting_side NULL, which fails dbt tests for "
            f"{cfg.league}."
        )

    if effective_rc in DEFAULT_RESULT_CODES and _has_active_suspected_default_dismissal(
        conn, src_sys, mkey
    ):
        errors.append(
            f"{src_sys}:{mkey} is already marked as played (a dismissal). "
            "Undo the dismissal on Saved fixes before marking it as a default."
        )

    if errors:
        return None, tuple(errors), tuple(warnings)

    if effective_rc not in ("PLAYED", "DRAW"):
        mismatch_warn = _derived_games_warning(overall or None, game_scores)
        if mismatch_warn:
            warnings.append(mismatch_warn)

    payload: dict[str, Any] = {
        "source_system": src_sys,
        "match_key": mkey,
        "tie_id": tie_id,
        "rubber_ordinal": rubber_ordinal,
        "overall_scores": overall or None,
        "results_game_scores": game_scores,
        "result_code": rc or None,
        "note": note,
    }
    return payload, (), tuple(warnings)


def save_league_score_action(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    source_system: str,
    match_key: str,
    tie_id: str = "",
    rubber_ordinal: str = "",
    overall_scores: str = "",
    results_game_scores: str = "",
    result_code: str = "",
    note: str = "",
    allow_replace: bool = True,
    auto_default_note: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one ``corrections.league_match_score`` override."""
    src_sys = _clean(source_system).lower()
    mkey = _clean(match_key)
    rc = _clean(result_code).upper()
    user_note = _clean(note)
    if auto_default_note and not user_note and rc in DEFAULT_RESULT_CODES:
        user_note = f"Marked {rc} in Review UI"

    if not allow_replace and src_sys and mkey:
        existing = next(
            (
                r
                for r in list_corrections(conn, "league_match_score", status="active")
                if r["source_system"] == src_sys and r["match_key"] == mkey
            ),
            None,
        )
        if existing is not None:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"{src_sys}:{mkey} already has an active score override "
                    f"(#{existing['correction_id']}). Edit or undo it on Saved fixes."
                ),
            )

    payload, errors, warnings = _validate_league_score_payload(
        conn,
        metadata=metadata,
        source_system=src_sys,
        match_key=mkey,
        tie_id_raw=tie_id,
        rubber_ordinal_raw=rubber_ordinal,
        overall_scores_raw=overall_scores,
        results_game_scores_raw=results_game_scores,
        result_code_raw=rc,
        note_raw=user_note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid league score override.",
            warnings=warnings,
        )

    try:
        saved = save_correction(
            conn,
            "league_match_score",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes needed for {src_sys}:{mkey}.",
            table_name="league_match_score",
            correction_id=saved.correction_id,
            changed=False,
            warnings=warnings,
        )

    summary_bits = [
        f"{k}={payload[k]}"
        for k in ("result_code", "overall_scores", "results_game_scores")
        if payload.get(k)
    ]
    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="warn" if warnings else "ok",
        message=(
            f"{verb} score override for {src_sys}:{mkey} ({', '.join(summary_bits)})."
        ),
        table_name="league_match_score",
        correction_id=saved.correction_id,
        changed=True,
        warnings=warnings,
    )


def edit_league_score_correction(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    correction_id: int,
    overall_scores: str = "",
    results_game_scores: str = "",
    result_code: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.league_match_score`` row."""
    existing = get_correction(conn, "league_match_score", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"League score override #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    return save_league_score_action(
        conn,
        metadata=metadata,
        source_system=str(existing["source_system"]),
        match_key=str(existing["match_key"]),
        tie_id=str(existing.get("tie_id") or ""),
        rubber_ordinal=(
            str(existing["rubber_ordinal"])
            if existing.get("rubber_ordinal") is not None
            else ""
        ),
        overall_scores=overall_scores,
        results_game_scores=results_game_scores,
        result_code=result_code,
        note=note,
        allow_replace=True,
        auto_default_note=False,
        snapshot_path=snapshot_path,
    )


# ---------------------------------------------------------------------------
# 3. WTT Match Scores (corrections.wtt_match_score)
# ---------------------------------------------------------------------------
def _validate_wtt_score_payload(
    conn: Connection[Any],
    *,
    event_id_raw: Any,
    document_code: str,
    overall_scores_raw: Any = None,
    results_game_scores_raw: Any = None,
    note_raw: Any = None,
) -> tuple[dict[str, Any] | None, tuple[str, ...], tuple[str, ...]]:
    errors: list[str] = []
    warnings: list[str] = []

    event_id, eid_err = _parse_pos_int(event_id_raw, "event_id")
    if eid_err or event_id is None:
        errors.append(eid_err or "event_id is required.")

    doc_code = _clean(document_code)
    if not doc_code or _has_control_chars(doc_code):
        errors.append("document_code is required.")

    raw_ov = _clean(overall_scores_raw)
    if raw_ov:
        parts = raw_ov.split()
        overall = (
            f"{parts[0]} {parts[1].upper()}" if len(parts) == 2 else raw_ov.upper()
        )
    else:
        overall = ""
    if overall:
        if not _WTT_OVERALL_SCORE_RE.match(overall):
            errors.append(
                "overall_scores must match '3-1' or '0-3 WO' (suffixes: WO, INJ, RET, "
                "DSQ, DNS)."
            )
        else:
            base_pair = overall.split(" ", 1)[0]
            _, ov_bound_err = _parse_score_pair_int16(base_pair, "overall_scores")
            if ov_bound_err:
                errors.append(ov_bound_err)

    game_scores, gs_err = normalize_game_scores(
        results_game_scores_raw, allow_omit=False
    )
    if gs_err:
        errors.append(gs_err)

    note = _clean(note_raw)
    if not note:
        errors.append("A non-empty note is required for WTT score overrides.")

    if not overall and not game_scores:
        errors.append("Provide at least one of overall_scores or results_game_scores.")
    if overall and _WTT_DEFAULT_SUFFIX_RE.search(overall) and game_scores is not None:
        errors.append(
            "results_game_scores must be blank when overall_scores has a default "
            "suffix (WO, INJ, RET, DSQ, DNS)."
        )

    if errors or event_id is None:
        return None, tuple(errors), tuple(warnings)

    exists = _wtt_match_exists(conn, event_id, doc_code)
    if exists is None:
        return (
            None,
            ("WTT match tables are not built yet. Run 'make dbt-build' first.",),
            (),
        )
    if exists is False:
        return (
            None,
            (f"WTT match ({event_id}, {doc_code}) was not found in WTT tables.",),
            (),
        )

    mismatch_warn = _derived_games_warning(overall or None, game_scores)
    if mismatch_warn:
        warnings.append(mismatch_warn)

    payload: dict[str, Any] = {
        "event_id": event_id,
        "document_code": doc_code,
        "overall_scores": overall or None,
        "results_game_scores": game_scores,
        "note": note,
    }
    return payload, (), tuple(warnings)


def save_wtt_score_action(
    conn: Connection[Any],
    *,
    event_id_raw: Any,
    document_code: str,
    overall_scores: str = "",
    results_game_scores: str = "",
    note: str = "",
    allow_replace: bool = True,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one ``corrections.wtt_match_score`` override."""
    payload, errors, warnings = _validate_wtt_score_payload(
        conn,
        event_id_raw=event_id_raw,
        document_code=document_code,
        overall_scores_raw=overall_scores,
        results_game_scores_raw=results_game_scores,
        note_raw=note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid WTT score override.",
            warnings=warnings,
        )

    if not allow_replace:
        existing = next(
            (
                r
                for r in list_corrections(conn, "wtt_match_score", status="active")
                if int(r["event_id"]) == payload["event_id"]
                and r["document_code"] == payload["document_code"]
            ),
            None,
        )
        if existing is not None:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"WTT match {payload['event_id']}:{payload['document_code']} "
                    f"already has an active override (#{existing['correction_id']})."
                ),
            )

    try:
        saved = save_correction(
            conn,
            "wtt_match_score",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"No changes needed for WTT {payload['event_id']}:"
                f"{payload['document_code']}."
            ),
            table_name="wtt_match_score",
            correction_id=saved.correction_id,
            changed=False,
            warnings=warnings,
        )

    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="warn" if warnings else "ok",
        message=(
            f"{verb} WTT score override for "
            f"{payload['event_id']}:{payload['document_code']}."
        ),
        table_name="wtt_match_score",
        correction_id=saved.correction_id,
        changed=True,
        warnings=warnings,
    )


def edit_wtt_score_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    overall_scores: str = "",
    results_game_scores: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.wtt_match_score`` row."""
    existing = get_correction(conn, "wtt_match_score", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"WTT score override #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    return save_wtt_score_action(
        conn,
        event_id_raw=existing["event_id"],
        document_code=str(existing["document_code"]),
        overall_scores=overall_scores,
        results_game_scores=results_game_scores,
        note=note,
        allow_replace=True,
        snapshot_path=snapshot_path,
    )


# ---------------------------------------------------------------------------
# 4. WTT Match Formats (corrections.wtt_match_format)
# ---------------------------------------------------------------------------
def _auto_format_override_id(
    *,
    event_id: int,
    discipline: str | None,
    is_team_rubber: bool | None,
    round_code: str | None,
    document_code: str | None,
) -> str:
    parts = [f"ev_{event_id}"]
    if document_code:
        slug = re.sub(r"[^a-z0-9]+", "_", document_code.lower()).strip("_")
        if len(slug) > 48:
            digest = hashlib.sha256(document_code.encode("utf-8")).hexdigest()[:6]
            parts.append(f"{slug[:41]}_{digest}")
        else:
            parts.append(slug or "match")
    else:
        if is_team_rubber is True:
            parts.append("team")
        elif is_team_rubber is False:
            parts.append("indiv")
        if discipline:
            parts.append(discipline)
        if round_code:
            parts.append(round_code.lower())
    return "_".join(parts)


def _validate_wtt_format_payload(
    conn: Connection[Any],
    *,
    override_id_raw: str = "",
    event_id_raw: Any,
    discipline_raw: str = "",
    is_team_rubber_raw: Any = "",
    round_code_raw: str = "",
    document_code_raw: str = "",
    match_format_raw: str = "",
    scoring_rule_raw: str = "games_won",
    note_raw: str = "",
    exclude_correction_id: int | None = None,
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    errors: list[str] = []

    event_id, eid_err = _parse_pos_int(event_id_raw, "event_id")
    if eid_err or event_id is None:
        errors.append(eid_err or "event_id is required.")

    disc = _clean(discipline_raw).lower() or None
    if disc is not None and disc not in VALID_DISCIPLINES:
        errors.append(
            f"Invalid discipline {disc!r} (expected {', '.join(VALID_DISCIPLINES)})."
        )

    is_team, team_err = _parse_optional_bool(is_team_rubber_raw)
    if team_err:
        errors.append(team_err)

    rc = _clean(round_code_raw).upper() or None
    if rc is not None and rc not in VALID_ROUND_CODES:
        errors.append(
            f"Invalid round_code {rc!r} (expected {', '.join(VALID_ROUND_CODES)})."
        )

    doc_code = _clean(document_code_raw) or None
    if doc_code is not None and _has_control_chars(doc_code):
        errors.append("document_code cannot contain tabs or line breaks.")

    if disc is None and doc_code is None:
        errors.append("Provide at least one of discipline or document_code.")

    mf = _clean(match_format_raw).lower()
    if mf not in MATCH_FORMAT_SPECS:
        errors.append(
            f"Invalid match_format {mf!r} (expected {', '.join(MATCH_FORMAT_SPECS)})."
        )

    sr = (_clean(scoring_rule_raw) or "games_won").lower()
    if sr not in VALID_SCORING_RULES:
        errors.append(
            f"Invalid scoring_rule {sr!r} (expected {', '.join(VALID_SCORING_RULES)})."
        )

    note = _clean(note_raw)
    if not note:
        errors.append("A non-empty note is required for WTT format overrides.")

    if errors or event_id is None:
        return None, tuple(errors)

    override_id = _clean(override_id_raw).lower() or _auto_format_override_id(
        event_id=event_id,
        discipline=disc,
        is_team_rubber=is_team,
        round_code=rc,
        document_code=doc_code,
    )
    if not _OVERRIDE_ID_RE.match(override_id):
        errors.append(
            f"Invalid override_id {override_id!r} "
            "(use lowercase letters, digits, hyphens, and underscores)."
        )

    ev_exists = _wtt_event_exists(conn, event_id)
    if ev_exists is None:
        errors.append(
            "marts_wtt.dim_events is not built yet. Run 'make dbt-build' first."
        )
    elif ev_exists is False:
        errors.append(f"WTT event {event_id} was not found in marts_wtt.dim_events.")
    elif doc_code is not None:
        match_exists = _wtt_match_exists(conn, event_id, doc_code)
        if match_exists is None:
            errors.append(
                "WTT match tables are not built yet. Run 'make dbt-build' first."
            )
        elif match_exists is False:
            errors.append(
                f"WTT match ({event_id}, {doc_code}) was not found in WTT tables."
            )

    if errors:
        return None, tuple(errors)

    # Check all three partial unique index constraints against other active rows.
    # Never allow a fresh save to silently overwrite an existing active override_id.
    scope_tuple = (
        event_id,
        disc or "",
        "" if is_team is None else ("true" if is_team else "false"),
        rc or "",
        doc_code or "",
    )
    for active in list_corrections(conn, "wtt_match_format", status="active"):
        active_id = int(active["correction_id"])
        if exclude_correction_id is not None and active_id == exclude_correction_id:
            continue
        if (
            doc_code is not None
            and int(active["event_id"]) == event_id
            and active.get("document_code") == doc_code
        ):
            errors.append(
                f"Another active format override (#{active_id}, "
                f"{active['override_id']}) already targets match "
                f"{event_id}:{doc_code}. Edit it on Saved fixes."
            )
            break
        active_team = active.get("is_team_rubber")
        active_scope = (
            int(active["event_id"]),
            str(active.get("discipline") or ""),
            "" if active_team is None else ("true" if active_team else "false"),
            str(active.get("round_code") or ""),
            str(active.get("document_code") or ""),
        )
        if active_scope == scope_tuple:
            errors.append(
                f"Another active format override (#{active_id}, "
                f"{active['override_id']}) already covers that exact scope. "
                "Edit it on Saved fixes."
            )
            break
        if active["override_id"] == override_id:
            errors.append(
                f"Another active format override (#{active_id}, event "
                f"{active['event_id']}) already uses override_id {override_id!r}. "
                "Choose a different override_id or edit it on Saved fixes."
            )
            break

    if errors:
        return None, tuple(errors)

    best_of, scheduled_games = MATCH_FORMAT_SPECS[mf]
    payload: dict[str, Any] = {
        "override_id": override_id,
        "event_id": event_id,
        "discipline": disc,
        "is_team_rubber": is_team,
        "round_code": rc,
        "document_code": doc_code,
        "match_format": mf,
        "best_of": best_of,
        "scheduled_games": scheduled_games,
        "scoring_rule": sr,
        "note": note,
    }
    return payload, ()


def save_wtt_format_action(
    conn: Connection[Any],
    *,
    override_id: str = "",
    event_id_raw: Any,
    discipline: str = "",
    is_team_rubber: Any = "",
    round_code: str = "",
    document_code: str = "",
    match_format: str = "",
    scoring_rule: str = "games_won",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one ``corrections.wtt_match_format`` override."""
    payload, errors = _validate_wtt_format_payload(
        conn,
        override_id_raw=override_id,
        event_id_raw=event_id_raw,
        discipline_raw=discipline,
        is_team_rubber_raw=is_team_rubber,
        round_code_raw=round_code,
        document_code_raw=document_code,
        match_format_raw=match_format,
        scoring_rule_raw=scoring_rule,
        note_raw=note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid WTT format override.",
        )

    try:
        saved = save_correction(
            conn,
            "wtt_match_format",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes needed for format override {payload['override_id']}.",
            table_name="wtt_match_format",
            correction_id=saved.correction_id,
            changed=False,
        )

    verb = "Updated" if saved.action == "replaced" else "Saved"
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=(
            f"{verb} WTT format override {payload['override_id']} "
            f"({payload['match_format']}, {payload['scoring_rule']})."
        ),
        table_name="wtt_match_format",
        correction_id=saved.correction_id,
        changed=True,
    )


def edit_wtt_format_correction(
    conn: Connection[Any],
    *,
    correction_id: int,
    discipline: str = "",
    is_team_rubber: Any = "",
    round_code: str = "",
    document_code: str = "",
    match_format: str = "",
    scoring_rule: str = "games_won",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and update an active ``corrections.wtt_match_format`` row."""
    existing = get_correction(conn, "wtt_match_format", correction_id)
    if existing is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"WTT format override #{correction_id} was not found.",
        )
    if existing.get("status") != "active":
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Correction #{correction_id} is reverted; click Redo first.",
        )
    payload, errors = _validate_wtt_format_payload(
        conn,
        override_id_raw=str(existing["override_id"]),
        event_id_raw=existing["event_id"],
        discipline_raw=discipline,
        is_team_rubber_raw=is_team_rubber,
        round_code_raw=round_code,
        document_code_raw=document_code,
        match_format_raw=match_format,
        scoring_rule_raw=scoring_rule,
        note_raw=note,
        exclude_correction_id=correction_id,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid WTT format edit.",
        )

    try:
        saved = save_correction(
            conn,
            "wtt_match_format",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not saved.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"No changes made to format override #{correction_id}.",
            table_name="wtt_match_format",
            correction_id=saved.correction_id,
            changed=False,
        )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=(
            f"Updated WTT format override {payload['override_id']} "
            f"({payload['match_format']}, {payload['scoring_rule']})."
        ),
        table_name="wtt_match_format",
        correction_id=saved.correction_id,
        changed=True,
    )


# ---------------------------------------------------------------------------
# 5. Score Warning Dismissals (corrections.dismissal) & Batch Score Saves
# ---------------------------------------------------------------------------
def _validate_score_dismissal_payload(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    check_name: str,
    source_system: str,
    item_key: str,
    note: str = "",
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    """Validate one score-warning dismissal row against manifest and DB rules."""
    cname = _clean(check_name).lower()
    src_sys = _clean(source_system).lower()
    ikey = _clean(item_key)
    clean_note = _clean(note)

    if not cname or not _SAFE_IDENT_RE.match(cname):
        return None, (f"Invalid check_name {cname!r}.",)
    if not src_sys or not _SAFE_IDENT_RE.match(src_sys) or src_sys == "none":
        return None, (f"Invalid source_system {src_sys!r}.",)
    if not ikey or _has_control_chars(ikey):
        return None, ("item_key is required for dismissal.",)

    if not metadata.manifest_available:
        return (
            None,
            (
                "dbt manifest.json is required to validate score dismissals. "
                "Run 'make dbt-build' first.",
            ),
        )

    discovered_score_checks = {
        (t.check_name.lower(), t.source_system.lower())
        for t in metadata.warning_tests
        if t.tab == "scores"
    }
    if (cname, src_sys) not in discovered_score_checks:
        return (
            None,
            (f"Unknown score warning check ({cname}, {src_sys}) in manifest.json.",),
        )

    if cname == SUSPECTED_DEFAULTS_CHECK and _has_active_default_league_override(
        conn, src_sys, ikey
    ):
        return (
            None,
            (
                f"Cannot dismiss {src_sys}:{ikey} as verified PLAYED: an active "
                "default-result override exists in league_match_score. Undo that "
                "override on Saved fixes first.",
            ),
        )

    if not clean_note:
        if cname == SUSPECTED_DEFAULTS_CHECK:
            clean_note = "Verified PLAYED in Review UI"
        elif cname == NON_STANDARD_SCORES_CHECK:
            clean_note = "Verified non-standard set score in Review UI"
        else:
            clean_note = f"Verified and dismissed ({cname}) in Review UI"

    return (
        {
            "check_name": cname,
            "source_system": src_sys,
            "item_key": ikey,
            "note": clean_note,
        },
        (),
    )


def save_score_dismissal_action(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    check_name: str,
    source_system: str,
    item_key: str,
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Dismiss a verified score warning (e.g. verified PLAYED or verified set score)."""
    payload, errors = _validate_score_dismissal_payload(
        conn,
        metadata=metadata,
        check_name=check_name,
        source_system=source_system,
        item_key=item_key,
        note=note,
    )
    if errors or payload is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=" ".join(errors) or "Invalid score dismissal.",
        )

    cname = str(payload["check_name"])
    src_sys = str(payload["source_system"])
    ikey = str(payload["item_key"])
    try:
        saved = save_correction(
            conn,
            "dismissal",
            payload,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    msg = (
        f"Dismissed {cname} for {src_sys}:{ikey}."
        if saved.changed
        else f"{src_sys}:{ikey} is already dismissed for {cname}."
    )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=msg,
        table_name="dismissal",
        correction_id=saved.correction_id,
        changed=saved.changed,
    )


def _merge_batch_notes(left: str, right: str) -> str:
    clean_l = _clean(left)
    clean_r = _clean(right)
    if not clean_l:
        return clean_r
    if not clean_r or clean_r == clean_l:
        return clean_l
    return f"{clean_l}; {clean_r}"


def save_scores_batch(
    conn: Connection[Any],
    rows: Sequence[ScoreBatchRow],
    *,
    metadata: ReviewMetadata,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Validate and save queued score-check decisions in one atomic transaction.

    Supports league default result codes (``WO``, ``RET``, ``DSQ``, ``INJ``,
    ``DNS`` -> ``corrections.league_match_score``) and verified warning
    dismissals (``dismiss`` -> ``corrections.dismissal``). Independent valid
    rows save together even if another row fails; conflicting rows targeting
    the same match inside one batch are all rejected regardless of row order.
    Returns ``(result, restore_indices)``.
    """
    if len(rows) > MAX_SCORE_FORM_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many rows in one form ({len(rows)}; limit is "
                    f"{MAX_SCORE_FORM_ROWS})."
                ),
            ),
            (),
        )

    changed: list[int] = []
    failed_indices: list[int] = []
    errors: list[str] = []
    pre_error_matches: set[tuple[str, str]] = set()
    pre_error_dismissals: set[tuple[str, str, str]] = set()
    # (idx, label, src_sys, mkey, rc, note)
    queued_defaults: list[tuple[int, str, str, str, str, str]] = []
    # (idx, label, src_sys, cname, ikey, note)
    queued_dismissals: list[tuple[int, str, str, str, str, str]] = []

    for idx, row in enumerate(rows):
        raw_action = _clean(row.action_type)
        src_sys = _clean(row.source_system).lower()
        cname = _clean(row.check_name).lower()
        mkey = _clean(row.match_key)
        ikey = _clean(row.item_key)
        note = _clean(row.note)
        key_id = mkey or ikey
        base_label = f"{src_sys}:{key_id}" if (src_sys or key_id) else f"Row {idx + 1}"
        label = (
            f"{base_label} ({cname})"
            if cname and cname != SUSPECTED_DEFAULTS_CHECK
            else base_label
        )

        if not raw_action:
            if note:
                changed.append(idx)
                failed_indices.append(idx)
                if src_sys and (not cname or cname == SUSPECTED_DEFAULTS_CHECK):
                    if mkey:
                        pre_error_matches.add((src_sys, mkey))
                    if ikey:
                        pre_error_matches.add((src_sys, ikey))
                if src_sys and cname and ikey:
                    pre_error_dismissals.add((src_sys, cname, ikey))
                errors.append(f"{label}: choose a decision (or clear the note).")
            continue

        changed.append(idx)
        action_lower = raw_action.lower()
        action_upper = raw_action.upper()
        if action_lower == "dismiss":
            queued_dismissals.append((idx, label, src_sys, cname, ikey, note))
        elif action_upper in DEFAULT_RESULT_CODES:
            queued_defaults.append((idx, label, src_sys, mkey, action_upper, note))
        else:
            failed_indices.append(idx)
            if src_sys and (not cname or cname == SUSPECTED_DEFAULTS_CHECK):
                if mkey:
                    pre_error_matches.add((src_sys, mkey))
                if ikey:
                    pre_error_matches.add((src_sys, ikey))
            if src_sys and cname and ikey:
                pre_error_dismissals.add((src_sys, cname, ikey))
            errors.append(f"{label}: unsupported score action {raw_action!r}.")

    if not changed:
        return (
            IdentityActionResult(
                ok=True, kind="ok", message="No score checks queued to save."
            ),
            (),
        )
    if len(changed) > MAX_SCORE_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many queued decisions in one batch ({len(changed)}; "
                    f"limit is {MAX_SCORE_BATCH_ROWS})."
                ),
            ),
            tuple(changed),
        )

    # Order-independent intra-batch conflict detection:
    # 1) Same (source_system, match_key) given two different default codes.
    # 2) Same (source_system, match_key) given BOTH a default code and a
    #    senior_singles_suspected_defaults dismissal ("Match was played").
    # 3) Any row matching a pre-error row for the same match/check.
    defaults_by_match: dict[
        tuple[str, str], list[tuple[int, str, str, str, str, str]]
    ] = {}
    unkeyed_defaults: list[tuple[tuple[int, ...], str, str, str, str, str]] = []
    for def_item in queued_defaults:
        d_src, d_mkey = def_item[2], def_item[3]
        if not d_src or not d_mkey:
            unkeyed_defaults.append(
                (
                    (def_item[0],),
                    def_item[1],
                    d_src,
                    d_mkey,
                    def_item[4],
                    def_item[5],
                )
            )
            continue
        defaults_by_match.setdefault((d_src, d_mkey), []).append(def_item)

    suspected_dismiss_by_match: dict[
        tuple[str, str], list[tuple[int, str, str, str, str, str]]
    ] = {}
    dismissals_by_key: dict[
        tuple[str, str, str], list[tuple[int, str, str, str, str, str]]
    ] = {}
    unkeyed_dismissals: list[tuple[tuple[int, ...], str, str, str, str, str]] = []
    for dis_item in queued_dismissals:
        s_src, s_cname, s_ikey = dis_item[2], dis_item[3], dis_item[4]
        if not s_src or not s_cname or not s_ikey:
            unkeyed_dismissals.append(
                (
                    (dis_item[0],),
                    dis_item[1],
                    s_src,
                    s_cname,
                    s_ikey,
                    dis_item[5],
                )
            )
            continue
        dismissals_by_key.setdefault((s_src, s_cname, s_ikey), []).append(dis_item)
        if s_cname == SUSPECTED_DEFAULTS_CHECK:
            suspected_dismiss_by_match.setdefault((s_src, s_ikey), []).append(dis_item)

    conflicting_matches: set[tuple[str, str]] = set()
    for match_id in sorted(set(defaults_by_match) & set(suspected_dismiss_by_match)):
        conflicting_matches.add(match_id)
        errors.append(
            f"{match_id[0]}:{match_id[1]}: cannot both mark a default and mark "
            "Match was played in the same batch."
        )

    deduped_defaults: list[tuple[tuple[int, ...], str, str, str, str, str]] = list(
        unkeyed_defaults
    )
    for match_id, group in defaults_by_match.items():
        if match_id in conflicting_matches or match_id in pre_error_matches:
            failed_indices.extend(g[0] for g in group)
            continue
        codes = {g[4] for g in group}
        if len(codes) > 1:
            failed_indices.extend(g[0] for g in group)
            errors.append(
                f"{group[0][1]}: picked conflicting default codes "
                f"({', '.join(sorted(codes))}) for the same match."
            )
            continue
        combined_note = ""
        for g in group:
            combined_note = _merge_batch_notes(combined_note, g[5])
        deduped_defaults.append(
            (
                tuple(g[0] for g in group),
                group[0][1],
                group[0][2],
                group[0][3],
                group[0][4],
                combined_note,
            )
        )

    deduped_dismissals: list[tuple[tuple[int, ...], str, str, str, str, str]] = list(
        unkeyed_dismissals
    )
    for dis_key, group in dismissals_by_key.items():
        s_src, s_cname, s_ikey = dis_key
        if (
            dis_key in pre_error_dismissals
            or (
                s_cname == SUSPECTED_DEFAULTS_CHECK
                and (s_src, s_ikey) in conflicting_matches
            )
            or (
                s_cname == SUSPECTED_DEFAULTS_CHECK
                and (s_src, s_ikey) in pre_error_matches
            )
        ):
            failed_indices.extend(g[0] for g in group)
            continue
        combined_note = ""
        for g in group:
            combined_note = _merge_batch_notes(combined_note, g[5])
        deduped_dismissals.append(
            (
                tuple(g[0] for g in group),
                group[0][1],
                s_src,
                s_cname,
                s_ikey,
                combined_note,
            )
        )

    active_league_scores: dict[tuple[str, str], dict[str, Any]] = {}
    if deduped_defaults and _regclass_exists(conn, "corrections.league_match_score"):
        for existing_row in list_corrections(
            conn, "league_match_score", status="active"
        ):
            ex_src = _clean(existing_row.get("source_system")).lower()
            ex_key = _clean(existing_row.get("match_key"))
            if ex_src and ex_key:
                active_league_scores[(ex_src, ex_key)] = dict(existing_row)

    to_write_scores: list[tuple[tuple[int, ...], str, str, dict[str, Any]]] = []
    to_write_dismissals: list[tuple[tuple[int, ...], str, str, dict[str, Any]]] = []
    all_warnings: list[str] = []

    for indices, label, src_sys, mkey, rc, note in deduped_defaults:
        effective_note = note or f"Marked {rc} in Review UI"
        existing_score = active_league_scores.get((src_sys, mkey))
        if existing_score is not None:
            same_effect = (
                _clean(existing_score.get("result_code")).upper() == rc
                and not _clean(existing_score.get("overall_scores"))
                and not _clean(existing_score.get("results_game_scores"))
            )
            if same_effect:
                continue
            failed_indices.extend(indices)
            errors.append(
                f"{label}: already has an active score override "
                f"(#{existing_score['correction_id']}). Use Edit score or result "
                "or Saved fixes to change it."
            )
            continue
        payload, val_errors, val_warnings = _validate_league_score_payload(
            conn,
            metadata=metadata,
            source_system=src_sys,
            match_key=mkey,
            result_code_raw=rc,
            note_raw=effective_note,
        )
        if val_errors or payload is None:
            failed_indices.extend(indices)
            errors.append(
                f"{label}: {' '.join(val_errors) or 'Invalid league score override.'}"
            )
            continue
        to_write_scores.append((indices, label, rc, payload))
        for w in val_warnings:
            if w not in all_warnings:
                all_warnings.append(w)

    for indices, label, src_sys, cname, ikey, note in deduped_dismissals:
        payload, val_errors = _validate_score_dismissal_payload(
            conn,
            metadata=metadata,
            check_name=cname,
            source_system=src_sys,
            item_key=ikey,
            note=note,
        )
        if val_errors or payload is None:
            failed_indices.extend(indices)
            errors.append(
                f"{label}: {' '.join(val_errors) or 'Invalid score dismissal.'}"
            )
            continue
        to_write_dismissals.append((indices, label, cname, payload))

    if not to_write_scores and not to_write_dismissals:
        if errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(errors),
                ),
                tuple(sorted(set(failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued score checks are already saved.",
                table_name="league_match_score",
                changed=False,
            ),
            (),
        )

    code_counts: dict[str, int] = {}
    played_dismiss_count = 0
    other_dismiss_count = 0
    saved_count = 0
    try:
        with conn.transaction():
            for _idxs, _label, rc, payload in to_write_scores:
                res = save_correction(
                    conn, "league_match_score", payload, auto_export=False
                )
                if res.changed:
                    saved_count += 1
                    code_counts[rc] = code_counts.get(rc, 0) + 1
            for _idxs, _label, cname, payload in to_write_dismissals:
                res = save_correction(conn, "dismissal", payload, auto_export=False)
                if res.changed:
                    saved_count += 1
                    if cname == SUSPECTED_DEFAULTS_CHECK:
                        played_dismiss_count += 1
                    else:
                        other_dismiss_count += 1
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(changed),
        )

    if saved_count == 0:
        if errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(errors),
                ),
                tuple(sorted(set(failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued score checks are already saved.",
                changed=False,
            ),
            (),
        )

    export_snapshot(conn, snapshot_path=snapshot_path)
    parts: list[str] = []
    for rc_code in ("WO", "RET", "DSQ", "INJ", "DNS"):
        cnt = code_counts.get(rc_code, 0)
        if cnt:
            parts.append(f"{cnt} marked {rc_code}")
    if played_dismiss_count:
        parts.append(f"{played_dismiss_count} marked played")
    if other_dismiss_count:
        parts.append(f"{other_dismiss_count} dismissed")
    noun = "score check" if saved_count == 1 else "score checks"
    detail = f" ({', '.join(parts)})" if parts else ""
    dismissed_total = played_dismiss_count + other_dismiss_count
    result_table = (
        "dismissal" if dismissed_total == saved_count else "league_match_score"
    )

    if errors:
        unique_failed = tuple(sorted(set(failed_indices)))
        failed_count = len(unique_failed) or len(errors)
        skipped_noun = "row" if failed_count == 1 else "rows"
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Updated database with {saved_count} {noun}{detail}, "
                    f"but {failed_count} {skipped_noun} could not be saved: "
                    + " | ".join(errors)
                ),
                table_name=result_table,
                changed=True,
                warnings=tuple(all_warnings),
            ),
            unique_failed,
        )
    return (
        IdentityActionResult(
            ok=True,
            kind="warn" if all_warnings else "ok",
            message=f"Updated database with {saved_count} {noun}{detail}.",
            table_name=result_table,
            changed=True,
            warnings=tuple(all_warnings),
        ),
        (),
    )


# ---------------------------------------------------------------------------
# 6. Unified Undo / Redo Dispatcher (All 7 correction tables)
# ---------------------------------------------------------------------------
def undo_correction_action(
    conn: Connection[Any],
    *,
    table_name: str,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Revert an active correction across all 7 correction tables."""
    tbl = _clean(table_name).lower()
    if tbl in {"player_identity", "dismissal"}:
        return undo_step5_correction(
            conn,
            table_name=tbl,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )
    if tbl not in EDITABLE_TABLES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Undo for {tbl!r} is not supported.",
        )

    try:
        res = revert_correction(
            conn,
            tbl,
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    if not res.changed:
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"Correction #{correction_id} ({res.row_key}) was already undone."
            ),
            table_name=tbl,
            correction_id=correction_id,
            changed=False,
        )
    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Undone: {table_label(tbl)} #{correction_id} ({res.row_key}).",
        table_name=tbl,
        correction_id=correction_id,
        changed=True,
    )


def redo_correction_action(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    table_name: str,
    correction_id: int,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Re-validate and reactivate a reverted correction across all tables."""
    tbl = _clean(table_name).lower()
    if tbl == "player_identity":
        return redo_step5_correction(
            conn,
            table_name=tbl,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )
    if tbl == "player_profile":
        return redo_player_profile_correction(
            conn,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )
    if tbl == "dismissal":
        row = get_correction(conn, "dismissal", correction_id)
        if (
            row is not None
            and row.get("status") == "reverted"
            and row.get("check_name") == SUSPECTED_DEFAULTS_CHECK
            and _has_active_default_league_override(
                conn,
                str(row.get("source_system") or "").lower(),
                str(row.get("item_key") or ""),
            )
        ):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot reactivate dismissal #{correction_id}: an active "
                    "default-result override exists in league_match_score. "
                    "Undo that override first."
                ),
            )
        return redo_step5_correction(
            conn,
            table_name=tbl,
            correction_id=correction_id,
            snapshot_path=snapshot_path,
        )
    if tbl not in EDITABLE_TABLES:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"Redo for {tbl!r} is not supported.",
        )

    row = get_correction(conn, tbl, correction_id)
    if row is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=f"{tbl} correction #{correction_id} was not found.",
        )
    if row.get("status") == "active":
        return IdentityActionResult(
            ok=True,
            kind="ok",
            message=f"Correction #{correction_id} is already active.",
            table_name=tbl,
            correction_id=correction_id,
            changed=False,
        )

    # Re-validate table-specific invariants before reactivating.
    warnings: tuple[str, ...] = ()
    if tbl == "event_sponsor":
        ev_id, ev_err = _parse_pos_int(row.get("event_id"), "event_id")
        if ev_err or ev_id is None:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: {ev_err or 'bad id'}",
            )
        ev_exists = _wtt_event_exists(conn, ev_id)
        if ev_exists is not True:
            msg = (
                "marts_wtt.dim_events is not built yet."
                if ev_exists is None
                else f"WTT event {ev_id} no longer exists."
            )
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: {msg}",
            )
    elif tbl == "league_match_score":
        validated_payload, errs, warnings = _validate_league_score_payload(
            conn,
            metadata=metadata,
            source_system=str(row["source_system"]),
            match_key=str(row["match_key"]),
            tie_id_raw=row.get("tie_id"),
            rubber_ordinal_raw=row.get("rubber_ordinal"),
            overall_scores_raw=row.get("overall_scores"),
            results_game_scores_raw=row.get("results_game_scores"),
            result_code_raw=row.get("result_code"),
            note_raw=row.get("note"),
        )
        if errs or validated_payload is None:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: " + " ".join(errs),
                warnings=warnings,
            )
        if (
            row.get("tie_id") != validated_payload["tie_id"]
            or row.get("rubber_ordinal") != validated_payload["rubber_ordinal"]
        ):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot reactivate #{correction_id}: stored tie_id/"
                    f"rubber_ordinal ({row.get('tie_id')}/{row.get('rubber_ordinal')}) "
                    f"does not match staging ({validated_payload['tie_id']}/"
                    f"{validated_payload['rubber_ordinal']}). Save a fresh override "
                    "instead."
                ),
                warnings=warnings,
            )
    elif tbl == "wtt_match_score":
        _, errs, warnings = _validate_wtt_score_payload(
            conn,
            event_id_raw=row["event_id"],
            document_code=str(row["document_code"]),
            overall_scores_raw=row.get("overall_scores"),
            results_game_scores_raw=row.get("results_game_scores"),
            note_raw=row.get("note"),
        )
        if errs:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: " + " ".join(errs),
                warnings=warnings,
            )
    elif tbl == "wtt_match_format":
        _, errs = _validate_wtt_format_payload(
            conn,
            override_id_raw=str(row["override_id"]),
            event_id_raw=row["event_id"],
            discipline_raw=str(row.get("discipline") or ""),
            is_team_rubber_raw=(
                ""
                if row.get("is_team_rubber") is None
                else ("true" if row["is_team_rubber"] else "false")
            ),
            round_code_raw=str(row.get("round_code") or ""),
            document_code_raw=str(row.get("document_code") or ""),
            match_format_raw=str(row.get("match_format") or ""),
            scoring_rule_raw=str(row.get("scoring_rule") or "games_won"),
            note_raw=str(row.get("note") or ""),
            exclude_correction_id=correction_id,
        )
        if errs:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: " + " ".join(errs),
            )
    elif tbl == "wtt_match_player":
        if not (
            _regclass_exists(conn, "staging_wtt.stg_match_details")
            and _regclass_exists(conn, "staging_wtt.stg_match_entries")
            and _regclass_exists(conn, "staging_wtt.stg_team_match_rubbers")
            and _regclass_exists(conn, "marts_wtt.dim_players")
        ):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot reactivate #{correction_id}: WTT staging/mart tables "
                    "are not built yet. Run `make dbt-build` first."
                ),
            )
        eid = int(row["event_id"])
        doc = str(row["document_code"])
        side = int(row["player_side"])
        wrong_pid = int(row["wrong_player_id"])
        correct_pid = int(row["correct_player_id"])
        m_row = conn.execute(
            """
            SELECT gender_category, raw_p1_id, raw_p2_id
            FROM (
                SELECT
                    e.gender_category,
                    COALESCE(
                        d.comp_1_player_1_id,
                        CASE
                            WHEN d.comp_1_id ~ '^[0-9]+$' AND d.comp_1_id::bigint > 0
                                THEN d.comp_1_id::bigint
                        END
                    ) AS raw_p1_id,
                    COALESCE(
                        d.comp_2_player_1_id,
                        CASE
                            WHEN d.comp_2_id ~ '^[0-9]+$' AND d.comp_2_id::bigint > 0
                                THEN d.comp_2_id::bigint
                        END
                    ) AS raw_p2_id
                FROM staging_wtt.stg_match_details AS d
                INNER JOIN staging_wtt.stg_match_entries AS e
                    ON d.event_id = e.event_id AND d.document_code = e.document_code
                WHERE d.event_id = %s AND d.document_code = %s
                  AND e.discipline = 'singles' AND NOT e.is_youth AND NOT e.is_para
                  AND d.result_status = 'OFFICIAL'
                  AND d.comp_1_player_2_id IS NULL AND d.comp_2_player_2_id IS NULL
                UNION ALL
                SELECT
                    r.gender_category,
                    r.comp_1_player_1_id AS raw_p1_id,
                    r.comp_2_player_1_id AS raw_p2_id
                FROM staging_wtt.stg_team_match_rubbers AS r
                WHERE r.event_id = %s AND r.document_code = %s
                  AND r.discipline = 'singles' AND NOT r.is_youth AND NOT r.is_para
                  AND r.result_status = 'OFFICIAL'
            ) AS s
            LIMIT 1;
            """,
            (eid, doc, eid, doc),
        ).fetchone()
        p_row = conn.execute(
            "SELECT ittf_id, gender FROM marts_wtt.dim_players WHERE ittf_id = %s;",
            (str(correct_pid),),
        ).fetchone()
        mp_errs: list[str] = []
        if m_row is None:
            mp_errs.append(f"WTT senior singles match {eid}:{doc} not found.")
        else:
            raw_pid = m_row["raw_p1_id"] if side == 1 else m_row["raw_p2_id"]
            if raw_pid != wrong_pid:
                mp_errs.append(
                    f"Side p{side} has raw player_id={raw_pid}, expected {wrong_pid}."
                )
        if p_row is None:
            mp_errs.append(f"Player {correct_pid} not found in marts_wtt.dim_players.")
        elif m_row is not None:
            expected_g = (
                "M"
                if m_row["gender_category"] == "men"
                else ("F" if m_row["gender_category"] == "women" else None)
            )
            if expected_g and p_row["gender"] and p_row["gender"] != expected_g:
                mp_errs.append(
                    f"Player {correct_pid} gender {p_row['gender']!r} does not "
                    f"match {m_row['gender_category']!r}."
                )
        if mp_errs:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: " + " ".join(mp_errs),
            )
    elif tbl == "wtt_deduced_match":
        if not (
            _regclass_exists(conn, "staging_wtt.stg_match_entries")
            and _regclass_exists(conn, "staging_wtt.stg_team_match_rubbers")
            and _regclass_exists(conn, "marts_wtt.dim_events")
            and _regclass_exists(conn, "marts_wtt.dim_players")
        ):
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Cannot reactivate #{correction_id}: WTT staging/mart tables "
                    "are not built yet. Run `make dbt-build` first."
                ),
            )
        eid = int(row["event_id"])
        doc = str(row["document_code"])
        gender_cat = str(row["gender_category"])
        p1_id = str(row["p1_player_id"])
        p2_id = str(row["p2_player_id"])
        ev_row = conn.execute(
            """
            SELECT source_event_id, event_type, event_name
            FROM marts_wtt.dim_events
            WHERE source_event_id = %s;
            """,
            (eid,),
        ).fetchone()
        dup_row = conn.execute(
            """
            SELECT 1 AS hit FROM staging_wtt.stg_match_entries
            WHERE event_id = %s AND document_code = %s
            UNION ALL
            SELECT 1 AS hit FROM staging_wtt.stg_team_match_rubbers
            WHERE event_id = %s AND document_code = %s
            LIMIT 1;
            """,
            (eid, doc, eid, doc),
        ).fetchone()
        p_rows = conn.execute(
            """
            SELECT ittf_id, gender
            FROM marts_wtt.dim_players
            WHERE ittf_id IN (%s, %s);
            """,
            (p1_id, p2_id),
        ).fetchall()
        p_by_id = {str(r["ittf_id"]): r["gender"] for r in p_rows}
        dm_errs: list[str] = []
        if ev_row is None:
            dm_errs.append(f"WTT event {eid} not found in marts_wtt.dim_events.")
        elif ev_row["event_type"] == "Para Open" or re.search(
            r"\b(para|paralympic)\b", str(ev_row["event_name"] or ""), re.IGNORECASE
        ):
            dm_errs.append(f"WTT event {eid} is a Para event.")
        if dup_row is not None:
            dm_errs.append(f"Upstream WTT already contains match {eid}:{doc}.")
        expected_g = "M" if gender_cat == "men" else "F"
        for pid in (p1_id, p2_id):
            if pid not in p_by_id:
                dm_errs.append(f"Player {pid} not found in marts_wtt.dim_players.")
            elif p_by_id[pid] and p_by_id[pid] != expected_g:
                dm_errs.append(
                    f"Player {pid} gender {p_by_id[pid]!r} does not match "
                    f"{gender_cat!r}."
                )
        if dm_errs:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: " + " ".join(dm_errs),
            )

    elif tbl == "wtt_player_alias":
        alias_id = int(row["alias_ittf_id"])
        canon_id = int(row["canonical_ittf_id"])
        alias_errs = _validate_wtt_player_alias(
            conn,
            alias_ittf_id=alias_id,
            canonical_ittf_id=canon_id,
            exclude_correction_id=correction_id,
        )
        if alias_errs:
            return IdentityActionResult(
                ok=False,
                kind="err",
                message=f"Cannot reactivate #{correction_id}: " + " ".join(alias_errs),
            )

    try:
        res = reactivate_correction(
            conn,
            tbl,
            correction_id,
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    return IdentityActionResult(
        ok=True,
        kind="warn" if warnings else "ok",
        message=f"Redone: {table_label(tbl)} #{correction_id} ({res.row_key}).",
        table_name=tbl,
        correction_id=correction_id,
        changed=res.changed,
        warnings=warnings,
    )


_STRICT_ASCII_POS_INT_RE = re.compile(r"^[1-9][0-9]{0,17}$")


def _parse_strict_ittf_id(raw: Any) -> int | None:
    text = _clean(raw)
    if not _STRICT_ASCII_POS_INT_RE.fullmatch(text):
        return None
    val = int(text)
    if val <= 0 or val > _MAX_INT64:
        return None
    return val


def _validate_wtt_player_alias(
    conn: Connection[Any],
    *,
    alias_ittf_id: int,
    canonical_ittf_id: int,
    exclude_correction_id: int | None = None,
    extra_group_ids: frozenset[int] = frozenset(),
) -> list[str]:
    """Mirror assert_wtt_player_alias_overrides_valid.sql before writing."""
    errs: list[str] = []
    if alias_ittf_id <= 0 or canonical_ittf_id <= 0:
        errs.append("Both ITTF IDs must be positive integers.")
    elif alias_ittf_id == canonical_ittf_id:
        errs.append("Alias and canonical ITTF IDs must differ.")
    if errs:
        return errs

    if not _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        return ["WTT player catalog is not built yet. Run `make dbt-build` first."]

    rows = conn.execute(
        """
        SELECT ittf_id, gender
        FROM intermediate_wtt.int_wtt_player_catalog
        WHERE ittf_id = ANY(%s);
        """,
        ([str(alias_ittf_id), str(canonical_ittf_id)],),
    ).fetchall()
    by_id = {str(r["ittf_id"]): str(r["gender"] or "") for r in rows}
    if str(alias_ittf_id) not in by_id:
        errs.append(f"Alias ITTF ID {alias_ittf_id} not found in WTT catalog.")
    if str(canonical_ittf_id) not in by_id:
        errs.append(f"Canonical ITTF ID {canonical_ittf_id} not found in WTT catalog.")
    ga = by_id.get(str(alias_ittf_id), "")
    gc = by_id.get(str(canonical_ittf_id), "")
    if ga in ("M", "F") and gc in ("M", "F") and ga != gc:
        errs.append(f"Gender mismatch ({ga} vs {gc}).")

    # Prevent creating self-matches in int_wtt_senior_singles across the full
    # merged equivalence group (canonical + existing active aliases + batch peers).
    group_ids: set[int] = {alias_ittf_id, canonical_ittf_id, *extra_group_ids}
    if _regclass_exists(conn, "corrections.wtt_player_alias"):
        peer_rows = conn.execute(
            """
            SELECT alias_ittf_id
            FROM corrections.wtt_player_alias
            WHERE status = 'active'
              AND canonical_ittf_id = %s
              AND (%s::bigint IS NULL OR correction_id <> %s::bigint);
            """,
            (canonical_ittf_id, exclude_correction_id, exclude_correction_id),
        ).fetchall()
        for pr in peer_rows:
            group_ids.add(int(pr["alias_ittf_id"]))

    if _regclass_exists(conn, "intermediate_wtt.int_wtt_senior_singles"):
        id_list = sorted(group_ids)
        self_match = conn.execute(
            """
            SELECT event_id, document_code, p1_player_id, p2_player_id
            FROM intermediate_wtt.int_wtt_senior_singles
            WHERE p1_player_id = ANY(%s)
              AND p2_player_id = ANY(%s)
            LIMIT 1;
            """,
            (id_list, id_list),
        ).fetchone()
        if self_match is not None:
            errs.append(
                f"Merging {alias_ittf_id} into {canonical_ittf_id} creates a "
                f"self-match ({self_match['p1_player_id']} vs "
                f"{self_match['p2_player_id']}) in "
                f"{self_match['event_id']}:{self_match['document_code']}."
            )

    if not _regclass_exists(conn, "corrections.wtt_player_alias"):
        return errs

    # Prevent chains: canonical cannot itself be an active alias, and alias cannot
    # already be the canonical target of another active alias.
    chain_as_alias = conn.execute(
        """
        SELECT canonical_ittf_id
        FROM corrections.wtt_player_alias
        WHERE status = 'active'
          AND alias_ittf_id = %s
          AND (%s::bigint IS NULL OR correction_id <> %s::bigint);
        """,
        (canonical_ittf_id, exclude_correction_id, exclude_correction_id),
    ).fetchone()
    if chain_as_alias is not None:
        errs.append(
            f"Target {canonical_ittf_id} is already aliased to "
            f"{chain_as_alias['canonical_ittf_id']}."
        )
    incoming = conn.execute(
        """
        SELECT alias_ittf_id
        FROM corrections.wtt_player_alias
        WHERE status = 'active'
          AND canonical_ittf_id = %s
          AND (%s::bigint IS NULL OR correction_id <> %s::bigint)
        LIMIT 1;
        """,
        (alias_ittf_id, exclude_correction_id, exclude_correction_id),
    ).fetchone()
    if incoming is not None:
        errs.append(
            f"ID {alias_ittf_id} is already the canonical target for "
            f"{incoming['alias_ittf_id']}."
        )
    return errs


def save_wtt_player_alias_action(
    conn: Connection[Any],
    *,
    alias_ittf_id: str,
    canonical_ittf_id: str,
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Validate and save one duplicate WTT ITTF-ID merge into wtt_player_alias."""
    alias_id = _parse_strict_ittf_id(alias_ittf_id)
    canon_id = _parse_strict_ittf_id(canonical_ittf_id)
    if alias_id is None or canon_id is None:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message=(
                "Both alias and canonical ITTF IDs must be positive ASCII integers."
            ),
        )
    errs = _validate_wtt_player_alias(
        conn,
        alias_ittf_id=alias_id,
        canonical_ittf_id=canon_id,
    )
    if errs:
        return IdentityActionResult(ok=False, kind="err", message=" ".join(errs))

    clean_note = _clean(note) or (
        f"Confirmed duplicate WTT player: merge ITTF {alias_id} into {canon_id}."
    )
    try:
        res = save_correction(
            conn,
            "wtt_player_alias",
            {
                "alias_ittf_id": alias_id,
                "canonical_ittf_id": canon_id,
                "note": clean_note,
            },
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Saved WTT player merge: {alias_id} -> {canon_id}.",
        table_name="wtt_player_alias",
        correction_id=res.correction_id,
        changed=res.changed,
    )


def dismiss_wtt_duplicate_action(
    conn: Connection[Any],
    *,
    id_a: str,
    id_b: str,
    name_a: str = "",
    name_b: str = "",
    note: str = "",
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> IdentityActionResult:
    """Dismiss a candidate WTT duplicate pair (e.g. twins) so it stays hidden."""
    parsed_a = _parse_strict_ittf_id(id_a)
    parsed_b = _parse_strict_ittf_id(id_b)
    if parsed_a is None or parsed_b is None or parsed_a == parsed_b:
        return IdentityActionResult(
            ok=False,
            kind="err",
            message="Provide two distinct positive ASCII ITTF IDs to dismiss.",
        )
    raw_a = str(parsed_a)
    raw_b = str(parsed_b)
    item_key = "|".join(sorted((raw_a, raw_b)))
    label_a = _clean(name_a) or raw_a
    label_b = _clean(name_b) or raw_b
    clean_note = _clean(note) or (
        f"Confirmed different WTT players (e.g. twins): {label_a} ({raw_a}) vs "
        f"{label_b} ({raw_b})."
    )
    try:
        res = save_correction(
            conn,
            "dismissal",
            {
                "check_name": "wtt_possible_duplicates",
                "source_system": "wtt",
                "item_key": item_key,
                "note": clean_note,
            },
            snapshot_path=snapshot_path,
        )
    except CorrectionError as exc:
        return IdentityActionResult(ok=False, kind="err", message=str(exc))

    return IdentityActionResult(
        ok=True,
        kind="ok",
        message=f"Dismissed WTT duplicate pair {item_key}.",
        table_name="dismissal",
        correction_id=res.correction_id,
        changed=res.changed,
    )


def save_wtt_alias_batch(
    conn: Connection[Any],
    rows: Sequence[WttAliasBatchRow],
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> tuple[IdentityActionResult, tuple[int, ...]]:
    """Validate and save queued WTT duplicate-pair decisions in one transaction.

    Supports ``keep_a`` (alias ``id_b`` -> canonical ``id_a``), ``keep_b``
    (alias ``id_a`` -> canonical ``id_b``), and ``dismiss`` (mark pair as
    different people in ``corrections.dismissal``). Independent valid rows save
    together while conflicting or invalid rows are reported and returned for
    form restoration. Exports ``snapshot.json`` once at the end.
    """
    if len(rows) > MAX_WTT_ALIAS_FORM_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many rows in one form ({len(rows)}; limit is "
                    f"{MAX_WTT_ALIAS_FORM_ROWS})."
                ),
            ),
            (),
        )

    changed: list[int] = []
    failed_indices: list[int] = []
    errors: list[str] = []
    # (idx, label, alias_id, canonical_id, pair_key, note)
    queued_merges: list[tuple[int, str, int, int, str, str]] = []
    # (idx, label, pair_key, note)
    queued_dismissals: list[tuple[int, str, str, str]] = []

    for idx, row in enumerate(rows):
        raw_action = _clean(row.action_type).lower()
        note = _clean(row.note)
        raw_a = _clean(row.id_a)
        raw_b = _clean(row.id_b)
        name_a = _clean(row.name_a)
        name_b = _clean(row.name_b)
        org = _clean(row.org)
        gender = _clean(row.gender)
        label = (
            f"{raw_a}/{raw_b}"
            if (raw_a and raw_b)
            else (raw_a or raw_b or f"Row {idx + 1}")
        )

        if not raw_action:
            if note:
                changed.append(idx)
                failed_indices.append(idx)
                errors.append(f"{label}: choose a decision (or clear the note).")
            continue

        changed.append(idx)
        if raw_action not in {"keep_a", "keep_b", "dismiss"}:
            failed_indices.append(idx)
            errors.append(f"{label}: unsupported action {raw_action!r}.")
            continue

        parsed_a = _parse_strict_ittf_id(raw_a)
        parsed_b = _parse_strict_ittf_id(raw_b)
        if parsed_a is None or parsed_b is None or parsed_a == parsed_b:
            failed_indices.append(idx)
            errors.append(
                f"{label}: both ITTF IDs must be distinct positive ASCII integers."
            )
            continue

        pair_key = "|".join(sorted((str(parsed_a), str(parsed_b))))
        if raw_action == "dismiss":
            label_a = name_a or str(parsed_a)
            label_b = name_b or str(parsed_b)
            default_note = (
                f"Confirmed different WTT players (e.g. twins): {label_a} "
                f"({parsed_a}) vs {label_b} ({parsed_b})."
            )
            queued_dismissals.append((idx, label, pair_key, note or default_note))
        else:
            if raw_action == "keep_a":
                alias_id, canon_id = parsed_b, parsed_a
                alias_name = name_b or str(parsed_b)
                canon_name = name_a or str(parsed_a)
            else:
                alias_id, canon_id = parsed_a, parsed_b
                alias_name = name_a or str(parsed_a)
                canon_name = name_b or str(parsed_b)
            ctx_bits = [b for b in (org, gender) if b]
            ctx_suffix = f"; same DOB, {', '.join(ctx_bits)}" if ctx_bits else ""
            default_note = (
                f"Merged duplicate WTT ID {alias_id} ({alias_name}) into "
                f"{canon_id} ({canon_name}){ctx_suffix}."
            )
            queued_merges.append(
                (idx, label, alias_id, canon_id, pair_key, note or default_note)
            )

    if not changed:
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No WTT duplicate pairs queued to save.",
            ),
            (),
        )
    if len(changed) > MAX_WTT_ALIAS_BATCH_ROWS:
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Too many queued decisions in one batch ({len(changed)}; "
                    f"limit is {MAX_WTT_ALIAS_BATCH_ROWS})."
                ),
            ),
            tuple(changed),
        )

    # Order-independent intra-batch conflict detection:
    # 1) Same pair queued for both merge and dismiss.
    # 2) Same alias_id mapped to two different canonical_ids.
    # 3) Chain where an ID is both an alias in one row and canonical in another.
    merge_pairs = {item[4] for item in queued_merges}
    dismiss_pairs = {item[2] for item in queued_dismissals}
    conflicting_pairs = merge_pairs & dismiss_pairs
    for pkey in sorted(conflicting_pairs):
        errors.append(
            f"{pkey}: cannot both merge and mark Not same person in the same batch."
        )

    targets_by_alias: dict[int, set[int]] = {}
    canonical_ids: set[int] = set()
    for _idx, _label, alias_id, canon_id, pkey, _note in queued_merges:
        if pkey in conflicting_pairs:
            continue
        targets_by_alias.setdefault(alias_id, set()).add(canon_id)
        canonical_ids.add(canon_id)

    multi_target_aliases = {
        aid for aid, targets in targets_by_alias.items() if len(targets) > 1
    }
    chained_ids = set(targets_by_alias) & canonical_ids
    for aid in sorted(multi_target_aliases):
        tlist = ", ".join(str(t) for t in sorted(targets_by_alias[aid]))
        errors.append(
            f"ITTF {aid}: cannot merge into multiple canonical IDs ({tlist}) "
            "in the same batch."
        )
    for cid in sorted(chained_ids):
        errors.append(
            f"ITTF {cid}: cannot both be merged away and kept as canonical in "
            "the same batch. Pick one canonical ID for all pairs."
        )

    merges_by_alias: dict[int, tuple[list[int], str, int, int, str]] = {}
    for idx, label, alias_id, canon_id, pkey, note in queued_merges:
        if (
            pkey in conflicting_pairs
            or alias_id in multi_target_aliases
            or alias_id in chained_ids
            or canon_id in chained_ids
        ):
            failed_indices.append(idx)
            continue
        existing = merges_by_alias.get(alias_id)
        if existing is None:
            merges_by_alias[alias_id] = ([idx], label, alias_id, canon_id, note)
        else:
            existing[0].append(idx)

    dismissals_by_pair: dict[str, tuple[list[int], str, str]] = {}
    for idx, label, pkey, note in queued_dismissals:
        if pkey in conflicting_pairs:
            failed_indices.append(idx)
            continue
        existing_d = dismissals_by_pair.get(pkey)
        if existing_d is None:
            dismissals_by_pair[pkey] = ([idx], label, note)
        else:
            existing_d[0].append(idx)

    batch_aliases_by_canon: dict[int, set[int]] = {}
    for _indices, _label, alias_id, canon_id, _note in merges_by_alias.values():
        batch_aliases_by_canon.setdefault(canon_id, set()).add(alias_id)

    to_write_merges: list[tuple[list[int], dict[str, Any]]] = []
    for indices, label, alias_id, canon_id, note in merges_by_alias.values():
        val_errs = _validate_wtt_player_alias(
            conn,
            alias_ittf_id=alias_id,
            canonical_ittf_id=canon_id,
            extra_group_ids=frozenset(batch_aliases_by_canon.get(canon_id, ())),
        )
        if val_errs:
            failed_indices.extend(indices)
            errors.append(f"{label}: {' '.join(val_errs)}")
            continue
        to_write_merges.append(
            (
                indices,
                {
                    "alias_ittf_id": alias_id,
                    "canonical_ittf_id": canon_id,
                    "note": note,
                },
            )
        )

    to_write_dismissals: list[tuple[list[int], dict[str, Any]]] = [
        (
            indices,
            {
                "check_name": "wtt_possible_duplicates",
                "source_system": "wtt",
                "item_key": pkey,
                "note": note,
            },
        )
        for pkey, (indices, _label, note) in dismissals_by_pair.items()
    ]

    if not to_write_merges and not to_write_dismissals:
        if errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(errors),
                ),
                tuple(sorted(set(failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued pairs are already saved.",
                changed=False,
            ),
            (),
        )

    merged_count = 0
    dismissed_count = 0
    try:
        with conn.transaction():
            for _idxs, payload in to_write_merges:
                res = save_correction(
                    conn, "wtt_player_alias", payload, auto_export=False
                )
                if res.changed:
                    merged_count += 1
            for _idxs, payload in to_write_dismissals:
                res = save_correction(conn, "dismissal", payload, auto_export=False)
                if res.changed:
                    dismissed_count += 1
    except CorrectionError as exc:
        return (
            IdentityActionResult(
                ok=False, kind="err", message=f"Nothing was saved. {exc}"
            ),
            tuple(changed),
        )

    saved_count = merged_count + dismissed_count
    if saved_count == 0:
        if errors:
            return (
                IdentityActionResult(
                    ok=False,
                    kind="err",
                    message="Nothing was saved. Fix these, then update again: "
                    + " | ".join(errors),
                ),
                tuple(sorted(set(failed_indices))),
            )
        return (
            IdentityActionResult(
                ok=True,
                kind="ok",
                message="No changes needed: queued pairs are already saved.",
                changed=False,
            ),
            (),
        )

    export_snapshot(conn, snapshot_path=snapshot_path)
    parts: list[str] = []
    if merged_count:
        parts.append(f"{merged_count} merged")
    if dismissed_count:
        parts.append(f"{dismissed_count} dismissed")
    noun = "pair" if saved_count == 1 else "pairs"
    detail = f" ({', '.join(parts)})" if parts else ""
    result_table = "dismissal" if merged_count == 0 else "wtt_player_alias"

    if errors:
        unique_failed = tuple(sorted(set(failed_indices)))
        failed_count = len(unique_failed) or len(errors)
        skipped_noun = "pair" if failed_count == 1 else "pairs"
        return (
            IdentityActionResult(
                ok=False,
                kind="err",
                message=(
                    f"Updated database with {saved_count} {noun}{detail}, "
                    f"but {failed_count} {skipped_noun} could not be saved: "
                    + " | ".join(errors)
                ),
                table_name=result_table,
                changed=True,
            ),
            unique_failed,
        )

    return (
        IdentityActionResult(
            ok=True,
            kind="ok",
            message=(
                f"Updated database with {saved_count} WTT duplicate {noun}{detail}."
            ),
            table_name=result_table,
            changed=True,
        ),
        (),
    )
