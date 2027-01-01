"""Domestic league single-rubber score overrides (corrections.league_match_score).

Owns single-rubber validation, save, and edit operations for domestic leagues:
- Mirrors ``dbt/tests/generic/match_score_overrides_valid.sql`` and downstream
  ``senior_singles_result_consistency`` checks using ``ReviewMetadata`` loaded
  from ``dbt/target/manifest.json`` so UI saves never pass web validation only
  to break ``make dbt-build`` later.
- Enforces singles-only, cross-gender exclusion, finished state, unassigned
  player policies, Tier B ``allow_game_scores=False`` guards, ``PLAYED``/``DRAW``
  series length and per-game scoring rules, and mutual exclusion between default
  score overrides (WO/INJ/RET/DSQ/DNS) and verified-PLAYED dismissals.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from psycopg import Connection

from tt_stats.corrections.repository import (
    get_correction,
    list_corrections,
    save_correction,
)
from tt_stats.corrections.schema import DEFAULT_SNAPSHOT_PATH, CorrectionError
from tt_stats.review_ui.data import (
    DiscoveredLeagueScoreConfig,
    ReviewMetadata,
)
from tt_stats.review_ui.identity_actions import IdentityActionResult
from tt_stats.review_ui.sponsor_match_ops.common import (
    _DISALLOWED_LEAGUES,
    _OVERALL_SCORE_RE,
    _SAFE_IDENT_RE,
    DEFAULT_RESULT_CODES,
    VALID_RESULT_CODES,
    _clean,
    _facade_attr,
    _find_league_config,
    _has_active_suspected_default_dismissal,
    _has_control_chars,
    _parse_pos_int,
    _parse_score_pair_int16,
)
from tt_stats.review_ui.sponsor_match_ops.score_rules import (
    _derived_games_warning,
    _fetch_staging_rubber,
    _validate_league_set_score,
    normalize_game_scores,
)


# ---------------------------------------------------------------------------
# League rubber score payload validation helpers
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _RubberScoringRules:
    """Resolved match format and per-game scoring parameters for one rubber."""

    match_fmt: str
    rubber_best_of: int | None
    effective_ewg: int | None
    max_fixed_games: int | None
    rubber_max_pts: int | None
    rubber_adv_pts: int
    rubber_sd_pt: int | None
    rubber_decider_rule: str


def _extract_rubber_scoring_rules(
    cfg: DiscoveredLeagueScoreConfig,
    rubber: Mapping[str, Any] | None,
) -> _RubberScoringRules:
    """Combine manifest-level league config with per-rubber staging format rules."""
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
    return _RubberScoringRules(
        match_fmt=match_fmt,
        rubber_best_of=rubber_best_of,
        effective_ewg=effective_ewg,
        max_fixed_games=max_fixed_games,
        rubber_max_pts=rubber_max_pts,
        rubber_adv_pts=rubber_adv_pts,
        rubber_sd_pt=rubber_sd_pt,
        rubber_decider_rule=rubber_decider_rule,
    )


def _validate_rubber_staging_eligibility(
    *,
    cfg: DiscoveredLeagueScoreConfig,
    src_sys: str,
    mkey: str,
    rc: str,
    rubber: Mapping[str, Any],
    tie_id: str | None,
    rubber_ordinal: int | None,
) -> tuple[str, str | None, int | None, list[str]]:
    """Check staging rubber discipline, gender, state, players, and tie keys."""
    errors: list[str] = []
    effective_rc = rc or "PLAYED"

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
            f"Rubber {src_sys}:{mkey} is missing tie_id or rubber_ordinal in staging."
        )
    else:
        tie_id = stg_tie
        rubber_ordinal = int(raw_ord)

    return effective_rc, tie_id, rubber_ordinal, errors


def _validate_played_league_scores(
    *,
    cfg: DiscoveredLeagueScoreConfig,
    rules: _RubberScoringRules,
    overall: str,
    overall_pair: tuple[int, int] | None,
    game_scores: str | None,
) -> list[str]:
    """Enforce decisive winner, game-count caps, and set rules for ``PLAYED``."""
    errors: list[str] = []
    ewg = rules.effective_ewg
    max_fixed = rules.max_fixed_games

    if overall_pair is not None:
        p1_ov, p2_ov = overall_pair
        if p1_ov == p2_ov:
            errors.append(
                f"PLAYED override cannot have tied overall_scores ({overall})."
            )
        elif ewg is not None and (
            max(p1_ov, p2_ov) != ewg or not (0 <= min(p1_ov, p2_ov) < ewg)
        ):
            errors.append(
                f"PLAYED overall_scores {overall!r} is invalid for {cfg.league} "
                f"(winner must have {ewg} games and loser 0..{ewg - 1})."
            )
        elif max_fixed is not None and not (1 <= (p1_ov + p2_ov) <= max_fixed):
            errors.append(
                f"PLAYED overall_scores {overall!r} is invalid for "
                f"{rules.match_fmt or cfg.league} (total games must be "
                f"1..{max_fixed})."
            )

    if game_scores is None or game_scores == "OMIT":
        return errors

    tokens = game_scores.split(",")
    if ewg is not None and len(tokens) > 2 * ewg - 1:
        max_g = 2 * ewg - 1
        errors.append(
            f"PLAYED results_game_scores has {len(tokens)} sets, exceeding "
            f"maximum {max_g} for {cfg.league}."
        )
    elif max_fixed is not None and len(tokens) > max_fixed:
        errors.append(
            f"PLAYED results_game_scores has {len(tokens)} sets, exceeding "
            f"scheduled_games={max_fixed} for {rules.match_fmt or cfg.league}."
        )

    g1 = 0
    g2 = 0
    for game_idx, tok in enumerate(tokens, start=1):
        a_str, b_str = tok.split("-", 1)
        a, b = int(a_str), int(b_str)
        if a == b:
            errors.append(f"Set score {tok!r} cannot be tied in a PLAYED league match.")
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
            rubber_best_of=rules.rubber_best_of,
            rubber_max_pts=rules.rubber_max_pts,
            rubber_adv_pts=rules.rubber_adv_pts,
            rubber_sd_pt=rules.rubber_sd_pt,
            rubber_decider_rule=rules.rubber_decider_rule,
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
        elif ewg is not None and (max(g1, g2) != ewg or not (0 <= min(g1, g2) < ewg)):
            errors.append(
                f"Derived game score ({g1}-{g2}) from results_game_scores is "
                f"invalid for {cfg.league} (winner must have {ewg} games)."
            )
        elif max_fixed is not None and not (1 <= (g1 + g2) <= max_fixed):
            errors.append(
                f"Derived game score ({g1}-{g2}) from results_game_scores is "
                f"invalid for {rules.match_fmt or cfg.league} "
                f"(total games must be 1..{max_fixed})."
            )
    return errors


def _validate_draw_league_scores(
    *,
    cfg: DiscoveredLeagueScoreConfig,
    rules: _RubberScoringRules,
    src_sys: str,
    mkey: str,
    overall: str,
    overall_pair: tuple[int, int] | None,
    game_scores: str | None,
) -> list[str]:
    """Enforce format eligibility, tied overall scores, and set rules for ``DRAW``."""
    if cfg.require_winner_side or cfg.expected_winning_games is not None:
        return [
            f"DRAW is not allowed for {cfg.league} (dbt requires a decisive winner)."
        ]
    if rules.match_fmt.startswith("best_of_") or rules.rubber_best_of is not None:
        fmt_label = rules.match_fmt or f"best_of_{rules.rubber_best_of}"
        return [f"DRAW is not allowed on {fmt_label} rubber {src_sys}:{mkey}."]

    errors: list[str] = []
    max_fixed = rules.max_fixed_games
    if overall_pair is not None:
        if overall_pair[0] != overall_pair[1] or overall_pair[0] <= 0:
            errors.append(
                f"DRAW requires positive tied overall_scores (got {overall!r})."
            )
        elif max_fixed is not None and (overall_pair[0] + overall_pair[1]) > max_fixed:
            errors.append(
                f"DRAW overall_scores {overall!r} exceeds "
                f"scheduled_games={max_fixed} for {rules.match_fmt or cfg.league}."
            )

    if game_scores is None or game_scores == "OMIT":
        return errors

    tokens = game_scores.split(",")
    if max_fixed is not None and len(tokens) > max_fixed:
        errors.append(
            f"DRAW results_game_scores has {len(tokens)} sets, exceeding "
            f"scheduled_games={max_fixed} for {rules.match_fmt or cfg.league}."
        )
    g1 = 0
    g2 = 0
    for game_idx, tok in enumerate(tokens, start=1):
        a_str, b_str = tok.split("-", 1)
        a, b = int(a_str), int(b_str)
        if a == b:
            errors.append(f"Set score {tok!r} cannot be tied in a DRAW league match.")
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
            rubber_best_of=rules.rubber_best_of,
            rubber_max_pts=rules.rubber_max_pts,
            rubber_adv_pts=rules.rubber_adv_pts,
            rubber_sd_pt=rules.rubber_sd_pt,
            rubber_decider_rule=rules.rubber_decider_rule,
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
    return errors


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
    fetch_rubber_fn = _facade_attr("_fetch_staging_rubber", _fetch_staging_rubber)
    rubber, stg_err = fetch_rubber_fn(conn, cfg, mkey)
    if stg_err or rubber is None:
        errors.append(stg_err or f"Rubber {src_sys}:{mkey} could not be validated.")
    else:
        effective_rc, tie_id, rubber_ordinal, stg_errs = (
            _validate_rubber_staging_eligibility(
                cfg=cfg,
                src_sys=src_sys,
                mkey=mkey,
                rc=rc,
                rubber=rubber,
                tie_id=tie_id,
                rubber_ordinal=rubber_ordinal,
            )
        )
        errors.extend(stg_errs)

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
    rules = _extract_rubber_scoring_rules(cfg, rubber)
    if effective_rc == "PLAYED":
        errors.extend(
            _validate_played_league_scores(
                cfg=cfg,
                rules=rules,
                overall=overall,
                overall_pair=overall_pair,
                game_scores=game_scores,
            )
        )
    elif effective_rc == "DRAW":
        errors.extend(
            _validate_draw_league_scores(
                cfg=cfg,
                rules=rules,
                src_sys=src_sys,
                mkey=mkey,
                overall=overall,
                overall_pair=overall_pair,
                game_scores=game_scores,
            )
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

    has_dismissal_fn = _facade_attr(
        "_has_active_suspected_default_dismissal",
        _has_active_suspected_default_dismissal,
    )
    if effective_rc in DEFAULT_RESULT_CODES and has_dismissal_fn(conn, src_sys, mkey):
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


# ---------------------------------------------------------------------------
# Single-row league score override save and edit actions
# ---------------------------------------------------------------------------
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

    list_fn = _facade_attr("list_corrections", list_corrections)
    if not allow_replace and src_sys and mkey:
        existing = next(
            (
                r
                for r in list_fn(conn, "league_match_score", status="active")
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

    validate_fn = _facade_attr(
        "_validate_league_score_payload", _validate_league_score_payload
    )
    payload, errors, warnings = validate_fn(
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

    save_fn = _facade_attr("save_correction", save_correction)
    try:
        saved = save_fn(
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
    get_fn = _facade_attr("get_correction", get_correction)
    existing = get_fn(conn, "league_match_score", correction_id)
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
    save_action_fn = _facade_attr("save_league_score_action", save_league_score_action)
    return save_action_fn(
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
