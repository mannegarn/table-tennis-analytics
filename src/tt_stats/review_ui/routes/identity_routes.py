"""Player identity and WTT duplicate-alias POST routes and batch form parsers.

What this file owns:
- Single-row and `Save all` batch POST routes for `corrections.player_identity`
  (`/actions/identity/save`, `/actions/identity/save-all`) and
  `corrections.wtt_player_alias` / duplicate dismissals
  (`/actions/wtt-alias/save`, `/actions/wtt-alias/dismiss`,
  `/actions/wtt-alias/save-all`).
- Batch form parsers `_parse_identity_batch` (`i<row>-<field>`) and
  `_parse_wtt_alias_batch` (`w<row>-<field>`).

Key design choices:
- Blocking PostgreSQL transactions run off the asyncio loop via Starlette's
  `run_in_threadpool`.
- `Save all` endpoints raise Starlette's `request.form(max_fields=...)` above
  the default 1,000-field cap so large queues reach our own batch validators
  cleanly, and failed batch saves restore only the rows the user changed.
- Action calls go through the `identity_actions` and `match_sponsor_actions`
  module objects so tests monkeypatching those facades work untouched.
"""

from __future__ import annotations

import re
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tt_stats.review_ui import identity_actions, match_sponsor_actions
from tt_stats.review_ui.routes.context import (
    RouteDeps,
    _form_restore_fields,
    _form_str,
    _safe_redirect_path,
    resolve_app_attr,
)

# Save all on Player links: row fields are named i<row>-<field>.
_IDENTITY_BATCH_FIELD_RE = re.compile(
    r"i(\d{1,4})-(action_type|source_system|source_player_id|target_ittf_id"
    r"|target_source_system|target_source_player_id|source_name|target_name"
    r"|suggested_action|note)"
)

# Save all on WTT duplicates: row fields are named w<row>-<field>.
_WTT_ALIAS_BATCH_FIELD_RE = re.compile(
    r"w(\d{1,4})-(action_type|id_a|id_b|name_a|name_b|org|gender|note)"
)


def _parse_identity_batch(
    form: Any,
) -> tuple[list[identity_actions.IdentityBatchRow], list[int]]:
    """Group the Player links batch form's `i<row>-<field>` values into rows."""
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _IDENTITY_BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[identity_actions.IdentityBatchRow] = []
    for idx in order:
        fields = raw[idx]
        rows.append(
            identity_actions.IdentityBatchRow(
                action_type=fields.get("action_type", ""),
                source_system=fields.get("source_system", ""),
                source_player_id=fields.get("source_player_id", ""),
                target_ittf_id=fields.get("target_ittf_id", ""),
                target_source_system=fields.get("target_source_system", ""),
                target_source_player_id=fields.get("target_source_player_id", ""),
                source_name=fields.get("source_name", ""),
                target_name=fields.get("target_name", ""),
                suggested_action=fields.get("suggested_action", ""),
                note=fields.get("note", ""),
            )
        )
    return rows, order


def _parse_wtt_alias_batch(
    form: Any,
) -> tuple[list[match_sponsor_actions.WttAliasBatchRow], list[int]]:
    """Group the WTT duplicates batch form's `w<row>-<field>` values into rows."""
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _WTT_ALIAS_BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[match_sponsor_actions.WttAliasBatchRow] = []
    for idx in order:
        fields = raw[idx]
        rows.append(
            match_sponsor_actions.WttAliasBatchRow(
                action_type=fields.get("action_type", ""),
                id_a=fields.get("id_a", ""),
                id_b=fields.get("id_b", ""),
                name_a=fields.get("name_a", ""),
                name_b=fields.get("name_b", ""),
                org=fields.get("org", ""),
                gender=fields.get("gender", ""),
                note=fields.get("note", ""),
            )
        )
    return rows, order


async def handle_identity_save(deps: RouteDeps, request: Request) -> Response:
    """Save one player link, block, split, or duplicate dismissal."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return identity_actions.save_identity_action(
                conn,
                action_type=_form_str(form, "action_type"),
                source_system=_form_str(form, "source_system"),
                source_player_id=_form_str(form, "source_player_id"),
                target_ittf_id=_form_str(form, "target_ittf_id"),
                target_source_system=_form_str(form, "target_source_system"),
                target_source_player_id=_form_str(form, "target_source_player_id"),
                source_name=_form_str(form, "source_name"),
                target_name=_form_str(form, "target_name"),
                suggested_action=_form_str(form, "suggested_action"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_identity_save_all(deps: RouteDeps, request: Request) -> Response:
    """Save all changed rows from the Player links batch form atomically."""
    # Starlette's default max_fields=1000 rejects ~125+ player-link rows
    # (9-10 fields each); allow the full rendered form cap plus headroom so
    # save_identity_batch enforces MAX_IDENTITY_FORM_ROWS / BATCH_ROWS cleanly.
    max_fields = 10 * (identity_actions.MAX_IDENTITY_FORM_ROWS + 50)
    form = await request.form(max_fields=max_fields)
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/")
    parse_fn = resolve_app_attr("_parse_identity_batch", _parse_identity_batch)
    rows, page_numbers = parse_fn(form)

    def _work() -> tuple[identity_actions.IdentityActionResult, tuple[int, ...]]:
        with deps.cfg.connection_factory() as conn:
            return identity_actions.save_identity_batch(
                conn, rows, snapshot_path=deps.cfg.snapshot_path
            )

    result, changed = await run_in_threadpool(_work)
    restore: tuple[tuple[str, str], ...] = ()
    if not result.ok and changed:
        changed_prefixes = tuple(f"i{page_numbers[i]}-" for i in changed)
        restore_fn = resolve_app_attr("_form_restore_fields", _form_restore_fields)
        restore = restore_fn(
            form,
            keep=lambda key: (
                key.startswith(changed_prefixes)
                and _IDENTITY_BATCH_FIELD_RE.fullmatch(key) is not None
            ),
            max_fields=10 * identity_actions.MAX_IDENTITY_BATCH_ROWS,
        )
    return deps.redirect_with_result(result, target, request, form, restore)


async def handle_wtt_alias_save(deps: RouteDeps, request: Request) -> Response:
    """Merge one duplicate WTT ITTF ID into a canonical WTT ITTF ID."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/?section=wtt_dups")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_wtt_player_alias_action(
                conn,
                alias_ittf_id=_form_str(form, "alias_ittf_id"),
                canonical_ittf_id=_form_str(form, "canonical_ittf_id"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_wtt_alias_dismiss(deps: RouteDeps, request: Request) -> Response:
    """Dismiss one WTT duplicate candidate pair as two distinct players."""
    form = await request.form()
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/?section=wtt_dups")

    def _work() -> identity_actions.IdentityActionResult:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.dismiss_wtt_duplicate_action(
                conn,
                id_a=_form_str(form, "id_a"),
                id_b=_form_str(form, "id_b"),
                name_a=_form_str(form, "name_a"),
                name_b=_form_str(form, "name_b"),
                note=_form_str(form, "note"),
                snapshot_path=deps.cfg.snapshot_path,
            )

    result = await run_in_threadpool(_work)
    return deps.redirect_with_result(result, target, request, form)


async def handle_wtt_alias_save_all(deps: RouteDeps, request: Request) -> Response:
    """Save all changed rows from the WTT duplicates batch form atomically."""
    max_fields = 8 * (match_sponsor_actions.MAX_WTT_ALIAS_FORM_ROWS + 50)
    form = await request.form(max_fields=max_fields)
    safe_redirect = resolve_app_attr("_safe_redirect_path", _safe_redirect_path)
    target = safe_redirect(_form_str(form, "next"), fallback="/?section=wtt_dups")
    parse_fn = resolve_app_attr("_parse_wtt_alias_batch", _parse_wtt_alias_batch)
    rows, page_numbers = parse_fn(form)

    def _work() -> tuple[identity_actions.IdentityActionResult, tuple[int, ...]]:
        with deps.cfg.connection_factory() as conn:
            return match_sponsor_actions.save_wtt_alias_batch(
                conn, rows, snapshot_path=deps.cfg.snapshot_path
            )

    result, changed = await run_in_threadpool(_work)
    restore: tuple[tuple[str, str], ...] = ()
    if not result.ok and changed:
        changed_prefixes = tuple(f"w{page_numbers[i]}-" for i in changed)
        restore_fn = resolve_app_attr("_form_restore_fields", _form_restore_fields)
        restore = restore_fn(
            form,
            keep=lambda key: (
                key.startswith(changed_prefixes)
                and _WTT_ALIAS_BATCH_FIELD_RE.fullmatch(key) is not None
            ),
            max_fields=8 * match_sponsor_actions.MAX_WTT_ALIAS_BATCH_ROWS,
        )
    return deps.redirect_with_result(result, target, request, form, restore)


def build_identity_routes(deps: RouteDeps) -> list[Route]:
    """Bind `deps` onto player identity and WTT duplicate-alias POST routes."""

    async def action_identity_save(request: Request) -> Response:
        return await handle_identity_save(deps, request)

    async def action_identity_save_all(request: Request) -> Response:
        return await handle_identity_save_all(deps, request)

    async def action_wtt_alias_save(request: Request) -> Response:
        return await handle_wtt_alias_save(deps, request)

    async def action_wtt_alias_dismiss(request: Request) -> Response:
        return await handle_wtt_alias_dismiss(deps, request)

    async def action_wtt_alias_save_all(request: Request) -> Response:
        return await handle_wtt_alias_save_all(deps, request)

    return [
        Route(
            "/actions/identity/save",
            endpoint=action_identity_save,
            methods=["POST"],
            name="action_identity_save",
        ),
        Route(
            "/actions/identity/save-all",
            endpoint=action_identity_save_all,
            methods=["POST"],
            name="action_identity_save_all",
        ),
        Route(
            "/actions/wtt-alias/save",
            endpoint=action_wtt_alias_save,
            methods=["POST"],
            name="action_wtt_alias_save",
        ),
        Route(
            "/actions/wtt-alias/dismiss",
            endpoint=action_wtt_alias_dismiss,
            methods=["POST"],
            name="action_wtt_alias_dismiss",
        ),
        Route(
            "/actions/wtt-alias/save-all",
            endpoint=action_wtt_alias_save_all,
            methods=["POST"],
            name="action_wtt_alias_save_all",
        ),
    ]
