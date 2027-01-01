"""Read-only HTML tab GET routes (`/`, `/done`, `/log`, `/find`) and HTTP 500 handler.

What this file owns:
- `handle_to_fix_page` (`GET /`): main triage dashboard for player links, WTT
  duplicates, score warnings, event sponsors, player profile gaps, and optional
  pipeline health checks (`section=health`).
- `handle_done_page` (`GET /done`): searchable, filterable list of saved and
  undone `corrections.*` fixes with applied/pending-rebuild badges.
- `handle_log_page` (`GET /log`): DOB-redacted `corrections.change_log` viewer.
- `handle_find_page` (`GET /find`): warehouse search across players, the 57k
  WTT directory, events, and matches.
- `server_error`: generic HTTP 500 fallback that logs only the exception class
  name (never form bodies or DOBs) and attaches strict security headers.

All warehouse reads delegate through the `tt_stats.review_ui.data` facade module
at call time so tests monkeypatching `review_data` continue to work.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.schema import CORRECTION_TABLES
from tt_stats.review_ui import data as review_data
from tt_stats.review_ui.routes.context import (
    _FLASH_QUERY_KEY,
    RouteDeps,
    _base_context,
    _current_rel_url,
    _parse_positive_int,
)
from tt_stats.review_ui.security import SECURITY_HEADERS

logger = get_logger(__name__)

_TO_FIX_SECTIONS = frozenset(
    {
        "all",
        "errors",
        "identity",
        "wtt_dups",
        "scores",
        "sponsors",
        "profiles",
        "health",
    }
)
_LOG_ACTIONS = (
    "insert",
    "update",
    "revert",
    "reactivate",
    "promote",
    "delete",
    "restore",
)


def handle_to_fix_page(deps: RouteDeps, request: Request) -> Response:
    """Render the `To fix` tab (`GET /`)."""
    section = (request.query_params.get("section") or "all").strip().lower()
    if section not in _TO_FIX_SECTIONS:
        section = "all"
    # Player details filter, kept in the URL so saves return to it.
    profile_filter = (request.query_params.get("profile") or "all").strip().lower()
    if profile_filter not in review_data.PROFILE_FILTERS:
        profile_filter = "all"
    include_unrated = request.query_params.get("unrated") == "1"
    flash = deps.flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
    with deps.cfg.connection_factory() as conn:
        metadata, freshness = deps.load_meta_and_freshness(conn)
        dashboard = review_data.fetch_pending_dashboard(
            conn,
            metadata=metadata,
            manifest_path=deps.cfg.manifest_path,
            run_results_path=deps.cfg.run_results_path,
            built_at_utc=freshness.built_at_utc,
            unfetched_wtt_ids=freshness.flagged_manual_wtt_ids,
            include_health=section == "health",
            profile_filter=profile_filter,
            include_unrated_profiles=include_unrated,
        )
        brands = review_data.fetch_sponsor_brand_suggestions(conn)
    ctx = {
        **_base_context(
            config=deps.cfg,
            active_tab="to_fix",
            freshness=freshness,
            metadata=metadata,
            current_url=_current_rel_url(request),
            flash=flash,
            pending_badge=dashboard.actionable_total,
            sponsor_brands=brands,
        ),
        "section": section,
        "dashboard": dashboard,
    }
    return deps.templates.TemplateResponse(request, "to_fix.html", ctx)


def handle_done_page(deps: RouteDeps, request: Request) -> Response:
    """Render the `Saved fixes` tab (`GET /done`)."""
    table = (request.query_params.get("table") or "all").strip().lower()
    status = (request.query_params.get("status") or "active").strip().lower()
    query = request.query_params.get("q") or ""
    page = _parse_positive_int(request.query_params.get("page"), default=1)
    flash = deps.flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
    with deps.cfg.connection_factory() as conn:
        metadata, freshness = deps.load_meta_and_freshness(conn)
        uncovered = frozenset(
            s.source_system for s in freshness.sources if not s.covered_in_last_run
        )
        done_data = review_data.fetch_done_page(
            conn,
            built_at_utc=freshness.built_at_utc,
            last_run_was_partial=freshness.last_run_was_partial,
            uncovered_sources=uncovered,
            unfetched_wtt_ids=freshness.flagged_manual_wtt_ids,
            table=table,
            status=status,
            query=query,
            page=page,
        )
        brands = review_data.fetch_sponsor_brand_suggestions(conn)
    ctx = {
        **_base_context(
            config=deps.cfg,
            active_tab="done",
            freshness=freshness,
            metadata=metadata,
            current_url=_current_rel_url(request),
            flash=flash,
            sponsor_brands=brands,
        ),
        "done": done_data,
    }
    return deps.templates.TemplateResponse(request, "done.html", ctx)


def handle_log_page(deps: RouteDeps, request: Request) -> Response:
    """Render the DOB-redacted `History` audit log tab (`GET /log`)."""
    table = (request.query_params.get("table") or "all").strip().lower()
    action = (request.query_params.get("action") or "all").strip().lower()
    page = _parse_positive_int(request.query_params.get("page"), default=1)
    flash = deps.flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
    with deps.cfg.connection_factory() as conn:
        metadata, freshness = deps.load_meta_and_freshness(conn)
        log_data = review_data.fetch_log_page(
            conn,
            table=table,
            action=action,
            page=page,
        )
    ctx = {
        **_base_context(
            config=deps.cfg,
            active_tab="log",
            freshness=freshness,
            metadata=metadata,
            current_url=_current_rel_url(request),
            flash=flash,
        ),
        "log_data": log_data,
        "log_tables": (*CORRECTION_TABLES, "snapshot"),
        "log_actions": _LOG_ACTIONS,
    }
    return deps.templates.TemplateResponse(request, "log.html", ctx)


def handle_find_page(deps: RouteDeps, request: Request) -> Response:
    """Render the `Find` warehouse search tab (`GET /find`)."""
    scope = (request.query_params.get("scope") or "players").strip().lower()
    query = request.query_params.get("q") or ""
    source = (request.query_params.get("source") or "all").strip().lower()
    unmatched_raw = (request.query_params.get("unmatched") or "").strip().lower()
    unmatched_only = unmatched_raw in {"1", "true", "on", "yes"}
    flash = deps.flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
    with deps.cfg.connection_factory() as conn:
        metadata, freshness = deps.load_meta_and_freshness(conn)
        find_data = review_data.search_warehouse(
            conn,
            metadata=metadata,
            scope=scope,
            query=query,
            source=source,
            unmatched_only=unmatched_only,
            unfetched_wtt_ids=freshness.flagged_manual_wtt_ids,
        )
        brands = (
            review_data.fetch_sponsor_brand_suggestions(conn)
            if scope == "events"
            else ()
        )
    ctx = {
        **_base_context(
            config=deps.cfg,
            active_tab="find",
            freshness=freshness,
            metadata=metadata,
            current_url=_current_rel_url(request),
            flash=flash,
            sponsor_brands=brands,
        ),
        "find": find_data,
    }
    return deps.templates.TemplateResponse(request, "find.html", ctx)


async def server_error(request: Request, exc: Exception) -> Response:
    """Render a minimal HTTP 500 page with security headers and no secret leak."""
    logger.error(
        "Review UI request failed (%s %s): %s",
        request.method,
        request.url.path,
        type(exc).__name__,
    )
    return HTMLResponse(
        (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<title>PingPongStats Local Review UI - Error</title></head>"
            "<body><main><h1>Something went wrong</h1>"
            "<p>Check PostgreSQL is running (<code>make db-up</code>) "
            "and see <code>logs/tt_stats.log</code> for details.</p>"
            "<p><a href='/'>Back to To fix</a></p></main></body></html>"
        ),
        status_code=500,
        headers=dict(SECURITY_HEADERS),
    )


def build_page_routes(deps: RouteDeps) -> list[Route]:
    """Bind `deps` onto the four read-only GET tab routes."""

    def to_fix_page(request: Request) -> Response:
        return handle_to_fix_page(deps, request)

    def done_page(request: Request) -> Response:
        return handle_done_page(deps, request)

    def log_page(request: Request) -> Response:
        return handle_log_page(deps, request)

    def find_page(request: Request) -> Response:
        return handle_find_page(deps, request)

    return [
        Route("/", endpoint=to_fix_page, methods=["GET"], name="to_fix"),
        Route("/done", endpoint=done_page, methods=["GET"], name="done"),
        Route("/log", endpoint=log_page, methods=["GET"], name="log"),
        Route("/find", endpoint=find_page, methods=["GET"], name="find"),
    ]
