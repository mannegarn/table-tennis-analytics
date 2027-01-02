"""Sponsor, match score, match format, and player profile save POST routes.

What this file owns:
- Event sponsor save (`/actions/sponsor/save`).
- Domestic league rubber score override save (`/actions/league-score/save`),
  WTT match score override save (`/actions/wtt-score/save`), WTT match format
  rule save (`/actions/format/save`), and score-warning dismissal / batch save
  (`/actions/score/dismiss`, `/actions/score/save-all`).
- Player profile (`dob`, `hand`, `grip`, `style`) single and batch saves
  (`/actions/profile/save`, `/actions/profile/save-all`).
- Batch form parsers `_parse_score_batch` (`s<row>-<field>`) and
  `_parse_profile_batch` (`p<row>-<field>`).

All writes delegate through `match_sponsor_actions`, `profile_actions`, and
`review_data` module objects at call time for monkeypatch safety.
"""

from __future__ import annotations

import re
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tt_stats.review_ui import data as review_data
from tt_stats.review_ui import (
    identity_actions,
    match_sponsor_actions,
    profile_actions,
)
from tt_stats.review_ui.routes.context import (
    RouteDeps,
    _form_restore_fields,
    _form_str,
    _parse_strict_positive_int,
    _safe_redirect_path,
    resolve_app_attr,
)

# Save all on Scores: row fields are named s<row>-<field>.
_SCORE_BATCH_FIELD_RE = re.compile(
    r"s(\d{1,4})-(action_type|source_system|check_name|match_key|item_key|note)"
)

# Save all on Player details: row fields are named p<row>-<field>.
_BATCH_FIELD_RE = re.compile(
    r"p(\d{1,3})-(correction_id|ittf_id|source_system|source_player_id|name"
    r"|dob|hand|grip|style|country_code|note)"
)


def _parse_score_batch(
    form: Any,
) -> tuple[list[match_sponsor_actions.ScoreBatchRow], list[int]]:
    """Group the Scores batch form's `s<row>-<field>` values into rows."""
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _SCORE_BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[match_sponsor_actions.ScoreBatchRow] = []
    for idx in order:
        fields = raw[idx]
        rows.append(
            match_sponsor_actions.ScoreBatchRow(
                action_type=fields.get("action_type", ""),
                source_system=fields.get("source_system", ""),
                check_name=fields.get("check_name", ""),
                match_key=fields.get("match_key", ""),
                item_key=fields.get("item_key", ""),
                note=fields.get("note", ""),
            )
        )
    return rows, order


def _parse_profile_batch(
    form: Any,
) -> tuple[list[profile_actions.ProfileBatchRow], list[int]]:
    """Group the Player details `Save all` form's `p<row>-<field>` values into rows.

    Returns the rows in page order and each row's page number, so a failed
    save can send back only the rows that changed.
    """
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        # At most 1000 rows (3 digits); the batch refuses more than its limit.
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[profile_actions.ProfileBatchRow] = []
    for idx in order:
        f = raw[idx]
        cid_text = f.get("correction_id", "")
        cid = _parse_strict_positive_int(cid_text) if cid_text else None
        rows.append(
            profile_actions.ProfileBatchRow(
                label=f.get("name", ""),
                correction_id=cid,
                bad_correction_id=bool(cid_text) and cid is None,
                ittf_id=f.get("ittf_id", ""),
                source_system=f.get("source_system", ""),
                source_player_id=f.get("source_player_id", ""),
                dob=f.get("dob", ""),
                hand=f.get("hand", ""),
                grip=f.get("grip", ""),
                style=f.get("style", ""),
                country_code=f.get("country_code", ""),
                note=f.get("note", ""),
            )
        )
    return rows, order


async def handle_sponsor_save(deps: RouteDeps, request: Request) -> Response:
    """Save a WTT event table/ball sponsor override."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_event_sponsor_action(
                conn,
                event_id_raw=_form_str(form, "event_id"),
                table_sponsor=_form_str(form, "table_sponsor"),
                ball_sponsor=_form_str(form, "ball_sponsor"),
                table_sponsor_source=_form_str(form, "table_sponsor_source"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_league_score_save(deps: RouteDeps, request: Request) -> Response:
    """Save a domestic or continental league rubber score override."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        metadata = review_data.discover_review_metadata(deps.cfg.manifest_path)
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_league_score_action(
                conn,
                metadata=metadata,
                source_system=_form_str(form, "source_system"),
                match_key=_form_str(form, "match_key"),
                tie_id=_form_str(form, "tie_id"),
                rubber_ordinal=_form_str(form, "rubber_ordinal"),
                overall_scores=_form_str(form, "overall_scores"),
                results_game_scores=_form_str(form, "results_game_scores"),
                result_code=_form_str(form, "result_code"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_wtt_score_save(deps: RouteDeps, request: Request) -> Response:
    """Save a WTT match overall/game score override."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_wtt_score_action(
                conn,
                event_id_raw=_form_str(form, "event_id"),
                document_code=_form_str(form, "document_code"),
                overall_scores=_form_str(form, "overall_scores"),
                results_game_scores=_form_str(form, "results_game_scores"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_format_save(deps: RouteDeps, request: Request) -> Response:
    """Save a WTT event-wide or match-specific format/scoring override."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_wtt_format_action(
                conn,
                override_id=_form_str(form, "override_id"),
                event_id_raw=_form_str(form, "event_id"),
                discipline=_form_str(form, "discipline"),
                is_team_rubber=_form_str(form, "is_team_rubber"),
                round_code=_form_str(form, "round_code"),
                document_code=_form_str(form, "document_code"),
                match_format=_form_str(form, "match_format"),
                scoring_rule=_form_str(form, "scoring_rule"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_score_dismiss(deps: RouteDeps, request: Request) -> Response:
    """Dismiss one score warning row as verified upstream behavior."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        metadata = review_data.discover_review_metadata(deps.cfg.manifest_path)
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_score_dismissal_action(
                conn,
                metadata=metadata,
                check_name=_form_str(form, "check_name"),
                source_system=_form_str(form, "source_system"),
                item_key=_form_str(form, "item_key"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_score_save_all(deps: RouteDeps, request: Request) -> Response:
    """Save all changed rows from the Scores batch form atomically."""
    # Allow the full rendered Scores form cap plus headroom above
    # Starlette's default max_fields=1000.
    max_fields = 8 * (match_sponsor_actions.MAX_SCORE_FORM_ROWS + 50)
    form = await request.form(max_fields=max_fields)
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")
    parse_fn = resolve_app_attr("_parse_score_batch", _parse_score_batch)
    rows, page_numbers = parse_fn(form)

    def _work() -> tuple[identity_actions.IdentityActionResult, tuple[int, ...]]:
        metadata = review_data.discover_review_metadata(deps.cfg.manifest_path)
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_scores_batch(
                conn,
                rows,
                metadata=metadata,
                snapshot_path=deps.cfg.snapshot_path,
            )

    result, changed = await run_in_threadpool(_work)
    restore: tuple[tuple[str, str], ...] = ()
    if not result.ok and changed:
        changed_prefixes = tuple(f"s{page_numbers[i]}-" for i in changed)
        restore_fn = resolve_app_attr("_form_restore_fields", _form_restore_fields)
        restore = restore_fn(
            form,
            keep=lambda key: (
                key.startswith(changed_prefixes)
                and _SCORE_BATCH_FIELD_RE.fullmatch(key) is not None
            ),
            max_fields=8 * match_sponsor_actions.MAX_SCORE_BATCH_ROWS,
        )
    return deps.redirect_with_result(result, target, request, form, restore)


async def handle_profile_save(deps: RouteDeps, request: Request) -> Response:
    """Save one `corrections.player_profile` bio override."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return profile_actions.save_player_profile_action(
                conn,
                ittf_id=_form_str(form, "ittf_id"),
                source_system=_form_str(form, "source_system"),
                source_player_id=_form_str(form, "source_player_id"),
                dob=_form_str(form, "dob"),
                hand=_form_str(form, "hand"),
                grip=_form_str(form, "grip"),
                style=_form_str(form, "style"),
                country_code=_form_str(form, "country_code"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_profile_save_all(deps: RouteDeps, request: Request) -> Response:
    """Save all changed rows from the Player details batch form atomically."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")
    parse_fn = resolve_app_attr("_parse_profile_batch", _parse_profile_batch)
    rows, page_numbers = parse_fn(form)

    def _work() -> tuple[identity_actions.IdentityActionResult, tuple[int, ...]]:
        with deps.cfg.connection_factory() as conn:
            return profile_actions.save_player_profiles_batch(
                conn, rows, snapshot_path=deps.cfg.snapshot_path
            )

    result, changed = await run_in_threadpool(_work)
    # A failed save sends back only what was typed in the changed rows.
    changed_prefixes = tuple(f"p{page_numbers[i]}-" for i in changed)
    restore_fn = resolve_app_attr("_form_restore_fields", _form_restore_fields)
    restore = restore_fn(
        form,
        keep=lambda key: key.startswith(changed_prefixes),
        max_fields=10 * profile_actions.MAX_PROFILE_BATCH_ROWS,
    )
    return deps.redirect_with_result(result, target, request, form, restore)


def build_match_sponsor_routes(deps: RouteDeps) -> list[Route]:
    """Bind `deps` onto sponsor, score, format, and player-profile save routes."""

    async def action_sponsor_save(request: Request) -> Response:
        return await handle_sponsor_save(deps, request)

    async def action_league_score_save(request: Request) -> Response:
        return await handle_league_score_save(deps, request)

    async def action_wtt_score_save(request: Request) -> Response:
        return await handle_wtt_score_save(deps, request)

    async def action_format_save(request: Request) -> Response:
        return await handle_format_save(deps, request)

    async def action_score_dismiss(request: Request) -> Response:
        return await handle_score_dismiss(deps, request)

    async def action_score_save_all(request: Request) -> Response:
        return await handle_score_save_all(deps, request)

    async def action_profile_save(request: Request) -> Response:
        return await handle_profile_save(deps, request)

    async def action_profile_save_all(request: Request) -> Response:
        return await handle_profile_save_all(deps, request)

    return [
        Route(
            "/actions/sponsor/save",
            endpoint=action_sponsor_save,
            methods=["POST"],
            name="action_sponsor_save",
        ),
        Route(
            "/actions/league-score/save",
            endpoint=action_league_score_save,
            methods=["POST"],
            name="action_league_score_save",
        ),
        Route(
            "/actions/wtt-score/save",
            endpoint=action_wtt_score_save,
            methods=["POST"],
            name="action_wtt_score_save",
        ),
        Route(
            "/actions/format/save",
            endpoint=action_format_save,
            methods=["POST"],
            name="action_format_save",
        ),
        Route(
            "/actions/score/dismiss",
            endpoint=action_score_dismiss,
            methods=["POST"],
            name="action_score_dismiss",
        ),
        Route(
            "/actions/score/save-all",
            endpoint=action_score_save_all,
            methods=["POST"],
            name="action_score_save_all",
        ),
        Route(
            "/actions/profile/save",
            endpoint=action_profile_save,
            methods=["POST"],
            name="action_profile_save",
        ),
        Route(
            "/actions/profile/save-all",
            endpoint=action_profile_save_all,
            methods=["POST"],
            name="action_profile_save_all",
        ),
    ]
