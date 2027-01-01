"""Modular Starlette route groups for the local-only Review UI.

Route modules:
- `context`: `ReviewUIConfig`, `RouteDeps`, PRG flash store, Jinja2 templates,
  and shared form/redirect helpers
- `pages`: read-only GET tabs (`/`, `/done`, `/log`, `/find`) and HTTP 500 page
- `identity_routes`: player identity and WTT duplicate-alias save/batch POSTs
- `match_sponsor_routes`: sponsor, score, format, and profile save/batch POSTs
- `undo_routes`: saved-fix edit, undo (`revert`), and redo (`reactivate`) POSTs
"""

from __future__ import annotations

from starlette.routing import BaseRoute, Mount
from starlette.staticfiles import StaticFiles

from tt_stats.review_ui.routes.context import STATIC_DIR, RouteDeps
from tt_stats.review_ui.routes.identity_routes import build_identity_routes
from tt_stats.review_ui.routes.match_sponsor_routes import build_match_sponsor_routes
from tt_stats.review_ui.routes.pages import build_page_routes, server_error
from tt_stats.review_ui.routes.undo_routes import build_undo_routes


def build_routes(deps: RouteDeps) -> list[BaseRoute]:
    """Assemble all GET tabs, POST action endpoints, and `/static` mount."""
    return [
        *build_page_routes(deps),
        *build_identity_routes(deps),
        *build_match_sponsor_routes(deps),
        *build_undo_routes(deps),
        Mount(
            "/static",
            app=StaticFiles(directory=str(STATIC_DIR)),
            name="static",
        ),
    ]


__all__ = [
    "RouteDeps",
    "build_routes",
    "server_error",
]
