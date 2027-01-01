"""Table-tennis set-score rules, score normalization, and staging rubber reads.

Owns the sport-specific game score math and staging introspection required to
validate ``results_game_scores`` overrides before writing to ``corrections.*``:
- Standard ITTF 11-point win-by-2 sets (11-0..11-9, or deuce 12-10, 14-12, ...).
- Capped sudden-death sets (for example MLTT and Russia PLNT 11-point sets with
  a golden point at 10-10).
- Decider-game rules used across domestic leagues:
  * ``first_to_7_sd``: race to 7, sudden death at 6-6 (Russia PLNT Game 5).
  * ``first_to_6_sd``: race to 6, sudden death at 5-5 (PL Superliga / ETTU).
  * ``first_to_6_deuce``: race to 6, win by 2 (Korea KTTP Game 5).
  * ``start_6_6``: starts at 6-6, standard 11-point win-by-2 from there.
- Comma-separated ``results_game_scores`` normalization (plus the ``OMIT``
  sentinel used on domestic leagues when raw game points are corrupt or missing
  and should be suppressed while keeping overall set counts).
- Dynamic read-only lookup of a rubber row from ``stg_<league>__rubbers`` using
  manifest-discovered column names so newly integrated leagues work without
  hardcoding per-league SQL in Python.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg import Connection, sql

from tt_stats.review_ui.data import (
    DiscoveredLeagueScoreConfig,
    _regclass_exists,
)
from tt_stats.review_ui.sponsor_match_ops.common import (
    _GAME_TOKEN_RE,
    _OVERALL_SCORE_RE,
    _READONLY_TIMEOUT_MS,
    _SAFE_IDENT_RE,
    _UNSAFE_SQL_EXPR_RE,
    _WTT_DEFAULT_SUFFIX_RE,
    _clean,
    _facade_attr,
    _has_control_chars,
    _parse_score_pair_int16,
)


# ---------------------------------------------------------------------------
# Single-set table-tennis point rules
# ---------------------------------------------------------------------------
def _is_standard_11pt_set(p1: int, p2: int) -> bool:
    """Return True if ``p1-p2`` is a finished standard 11-point win-by-2 game."""
    hi = max(p1, p2)
    diff = abs(p1 - p2)
    return hi >= 11 and diff >= 2 and (hi == 11 or diff == 2)


def _is_valid_first_to_6_deuce_set(p1: int, p2: int) -> bool:
    """Return True if ``p1-p2`` is a finished 6-point win-by-2 decider game."""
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
    """Validate a capped/sudden-death set score (e.g. MLTT 11-pt with 10-10 SD).

    When ``sudden_death_point <= target`` (such as target=11, sudden_death=11),
    any 11-0..11-10 score is legal and deuce beyond 11 is impossible. When
    ``sudden_death_point > target``, deuce requires ``advantage`` until one
    player reaches ``sudden_death_point`` to win by 1.
    """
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
    """Validate one set token against league and decider-game scoring rules.

    Decider rules apply only on the final possible game (``game_idx == best_of``).
    Non-decider games (and standard deciders) fall through to the league or
    rubber-level point target, win-by margin, and sudden-death cap.
    """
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


# ---------------------------------------------------------------------------
# Game-score string normalization and overall-vs-games consistency check
# ---------------------------------------------------------------------------
def normalize_game_scores(
    raw: Any,
    *,
    allow_omit: bool,
) -> tuple[str | None, str | None]:
    """Normalize comma-separated ``p1-p2`` game scores (or ``OMIT`` for leagues).

    Always uses the canonical ``results_game_scores`` format rather than raw
    per-side arrays. ``OMIT`` is accepted only on domestic leagues so corrupt
    upstream point strings can be dropped without inventing fake point scores.
    """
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
    """Warn if non-default ``overall_scores`` disagrees with ``results_game_scores``.

    Trailing ``0-0`` tokens are ignored because some WTT payloads pad unused
    slots in a best-of series with ``0-0``.
    """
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


# ---------------------------------------------------------------------------
# Dynamic staging rubber introspection for domestic leagues
# ---------------------------------------------------------------------------
def _optional_rubber_projections(avail: set[str]) -> dict[str, sql.SQL]:
    """Build safe SQL projections for optional format/scoring columns on rubbers.

    Older or Tier B staging tables may omit some format or point-rule columns;
    falling back to typed ``NULL``/``FALSE`` expressions keeps one query working
    across every league discovered from ``manifest.json``.
    """
    return {
        "cross_gender_expr": (
            sql.SQL("COALESCE(r.is_cross_gender, FALSE)")
            if "is_cross_gender" in avail
            else sql.SQL("FALSE")
        ),
        "match_fmt_expr": (
            sql.SQL("r.match_format::text")
            if "match_format" in avail
            else sql.SQL("NULL::text")
        ),
        "best_of_expr": (
            sql.SQL("r.best_of::integer")
            if "best_of" in avail
            else sql.SQL("NULL::integer")
        ),
        "sched_games_expr": (
            sql.SQL("r.scheduled_games::integer")
            if "scheduled_games" in avail
            else sql.SQL("NULL::integer")
        ),
        "max_pts_expr": (
            sql.SQL("r.max_points_per_game::integer")
            if "max_points_per_game" in avail
            else sql.SQL("NULL::integer")
        ),
        "adv_pts_expr": (
            sql.SQL("r.advantage_per_game::integer")
            if "advantage_per_game" in avail
            else sql.SQL("NULL::integer")
        ),
        "sd_pt_expr": (
            sql.SQL("r.sudden_death_point::integer")
            if "sudden_death_point" in avail
            else sql.SQL("NULL::integer")
        ),
        "decider_rule_expr": (
            sql.SQL("r.decider_game_rule::text")
            if "decider_game_rule" in avail
            else sql.SQL("NULL::text")
        ),
    }


def _fetch_staging_rubber(
    conn: Connection[Any],
    cfg: DiscoveredLeagueScoreConfig,
    match_key: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Read one rubber from a dynamically discovered ``stg_<league>__rubbers`` table.

    Validates all schema/table/column identifiers against ``_SAFE_IDENT_RE`` and
    rejects multi-statement tokens in ``default_result_code_sql`` before running
    inside a ``READ ONLY`` transaction.
    """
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
    regclass_fn = _facade_attr("_regclass_exists", _regclass_exists)
    if not regclass_fn(conn, qualified):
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

            opt = _optional_rubber_projections(avail)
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
                default_rc_expr=sql.SQL(default_rc_sql),
                tbl=sql.Identifier(cfg.staging_schema, cfg.staging_rubbers_model),
                **opt,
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
