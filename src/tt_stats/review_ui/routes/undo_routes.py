"""Saved-fix edit (`/done`), undo (`revert`), and redo (`reactivate`) POST routes.

What this file owns:
- In-place edit endpoints on `/done` for active rows across `player_identity`,
  `dismissal`, `event_sponsor`, `league_match_score`, `wtt_match_score`,
  `wtt_match_format`, and `player_profile`.
- Generic `/actions/correction/undo` and `/actions/correction/redo` endpoints
  operating by `(table_name, correction_id)`.

Key design choices:
- Every route validates `correction_id` strictly as a positive 64-bit integer
  before opening a database connection, returning a clean user-facing flash
  error on malformed form inputs.
- Action functions are invoked through the `identity_actions`,
  `match_sponsor_actions`, `profile_actions`, and `review_data` module objects
  so facade monkeypatches in unit and integration tests continue to work.
"""

from __future__ import annotations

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
    _form_str,
    _parse_strict_positive_int,
    _safe_redirect_path,
    resolve_app_attr,
)


def _invalid_id_result(
    label: str = "correction",
) -> identity_actions.IdentityActionResult:
    return identity_actions.IdentityActionResult(
        ok=False,
        kind="err",
        message=f"Invalid {label} ID.",
    )


def _extract_target_and_cid(
    form: Any,
    *,
    fallback: str = "/done",
) -> tuple[str, int | None]:
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback=fallback)
    cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
    return target, cid


async def handle_identity_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit an existing `corrections.player_identity` row by `correction_id`."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return identity_actions.edit_identity_correction(
                conn,
                correction_id=cid,
                target_ittf_id=_form_str(form, "target_ittf_id"),
                target_source_system=_form_str(form, "target_source_system"),
                target_source_player_id=_form_str(form, "target_source_player_id"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_dismissal_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit the note on an existing `corrections.dismissal` row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result("dismissal"), target)

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return identity_actions.edit_dismissal_correction(
                conn,
                correction_id=cid,
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_sponsor_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit an existing `corrections.event_sponsor` row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.edit_event_sponsor_correction(
                conn,
                correction_id=cid,
                table_sponsor=_form_str(form, "table_sponsor"),
                ball_sponsor=_form_str(form, "ball_sponsor"),
                table_sponsor_source=_form_str(form, "table_sponsor_source"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_league_score_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit an existing `corrections.league_match_score` row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)

    def _work() -> identity_actions.IdentityActionResult:
        metadata = review_data.discover_review_metadata(deps.cfg.manifest_path)
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.edit_league_score_correction(
                conn,
                metadata=metadata,
                correction_id=cid,
                overall_scores=_form_str(form, "overall_scores"),
                results_game_scores=_form_str(form, "results_game_scores"),
                result_code=_form_str(form, "result_code"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_wtt_score_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit an existing `corrections.wtt_match_score` row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.edit_wtt_score_correction(
                conn,
                correction_id=cid,
                overall_scores=_form_str(form, "overall_scores"),
                results_game_scores=_form_str(form, "results_game_scores"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_format_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit an existing `corrections.wtt_match_format` row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.edit_wtt_format_correction(
                conn,
                correction_id=cid,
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


async def handle_profile_edit(deps: RouteDeps, request: Request) -> Response:
    """Edit an existing `corrections.player_profile` row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return profile_actions.edit_player_profile_correction(
                conn,
                correction_id=cid,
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


async def handle_correction_undo(deps: RouteDeps, request: Request) -> Response:
    """Revert (`status = 'reverted'`) one active correction row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)
    table_name = _form_str(form, "table_name")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.undo_correction_action(
                conn,
                table_name=table_name,
                correction_id=cid,
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_correction_redo(deps: RouteDeps, request: Request) -> Response:
    """Reactivate (`status = 'active'`) one previously reverted correction row."""
    form = await request.form()
    target, cid = _extract_target_and_cid(form)
    if cid is None:
        return deps.redirect_with_result(_invalid_id_result(), target)
    table_name = _form_str(form, "table_name")

    def _work() -> identity_actions.IdentityActionResult:
        metadata = review_data.discover_review_metadata(deps.cfg.manifest_path)
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.redo_correction_action(
                conn,
                metadata=metadata,
                table_name=table_name,
                correction_id=cid,
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


def build_undo_routes(deps: RouteDeps) -> list[Route]:
    """Bind `deps` onto all `/done` edit, undo, and redo POST routes."""

    async def action_identity_edit(request: Request) -> Response:
        return await handle_identity_edit(deps, request)

    async def action_dismissal_edit(request: Request) -> Response:
        return await handle_dismissal_edit(deps, request)

    async def action_sponsor_edit(request: Request) -> Response:
        return await handle_sponsor_edit(deps, request)

    async def action_league_score_edit(request: Request) -> Response:
        return await handle_league_score_edit(deps, request)

    async def action_wtt_score_edit(request: Request) -> Response:
        return await handle_wtt_score_edit(deps, request)

    async def action_format_edit(request: Request) -> Response:
        return await handle_format_edit(deps, request)

    async def action_profile_edit(request: Request) -> Response:
        return await handle_profile_edit(deps, request)

    async def action_correction_undo(request: Request) -> Response:
        return await handle_correction_undo(deps, request)

    async def action_correction_redo(request: Request) -> Response:
        return await handle_correction_redo(deps, request)

    return [
        Route(
            "/actions/identity/edit",
            endpoint=action_identity_edit,
            methods=["POST"],
            name="action_identity_edit",
        ),
        Route(
            "/actions/dismissal/edit",
            endpoint=action_dismissal_edit,
            methods=["POST"],
            name="action_dismissal_edit",
        ),
        Route(
            "/actions/sponsor/edit",
            endpoint=action_sponsor_edit,
            methods=["POST"],
            name="action_sponsor_edit",
        ),
        Route(
            "/actions/league-score/edit",
            endpoint=action_league_score_edit,
            methods=["POST"],
            name="action_league_score_edit",
        ),
        Route(
            "/actions/wtt-score/edit",
            endpoint=action_wtt_score_edit,
            methods=["POST"],
            name="action_wtt_score_edit",
        ),
        Route(
            "/actions/format/edit",
            endpoint=action_format_edit,
            methods=["POST"],
            name="action_format_edit",
        ),
        Route(
            "/actions/profile/edit",
            endpoint=action_profile_edit,
            methods=["POST"],
            name="action_profile_edit",
        ),
        Route(
            "/actions/correction/undo",
            endpoint=action_correction_undo,
            methods=["POST"],
            name="action_correction_undo",
        ),
        Route(
            "/actions/correction/redo",
            endpoint=action_correction_redo,
            methods=["POST"],
            name="action_correction_redo",
        ),
    ]
