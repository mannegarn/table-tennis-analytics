"""Starlette web application factory for the local-only Review UI (`make review-ui`).

What this file owns:
- `create_app`: builds the loopback-only Starlette application, wiring
  `LocalSecurityMiddleware` (startup token bootstrap, DNS-rebinding `Host`
  checks, `Origin`/`Referer`/CSRF verification, 1 MiB POST cap, and `no-store`
  CSP headers) around the modular route groups in `tt_stats.review_ui.routes`.
- `main`: thin CLI convenience wrapper delegating to `tt_stats.review_ui.cli`.
- Public and test-imported helpers re-exported from `tt_stats.review_ui.routes`
  (`ReviewUIConfig`, `FlashMessage`, `_build_templates`, `_safe_redirect_path`,
  `_form_restore_fields`, and the four batch form parsers).

Route layout (`tt_stats.review_ui.routes`):
- `pages.py`: GET `/`, `/done`, `/log`, `/find`, plus HTTP 500 error fallback
- `identity_routes.py`: player identity and WTT duplicate-alias save/batch POSTs
- `match_sponsor_routes.py`: sponsor, score, format, and profile save/batch POSTs
- `undo_routes.py`: `/done` in-place edit, undo, and redo POSTs
"""

from __future__ import annotations

from collections.abc import Sequence

from starlette.applications import Starlette
from starlette.middleware import Middleware

from tt_stats.review_ui.routes import RouteDeps, build_routes, server_error
from tt_stats.review_ui.routes.context import (
    _ALLOWED_REDIRECT_PATHS,
    _DATE_LIKE_RE,
    _FLASH_QUERY_KEY,
    _MAX_FLASH_ENTRIES,
    _RESTORE_MAX_CHARS,
    _RESTORE_MAX_FIELDS,
    _RESTORE_SKIP_FIELDS,
    STATIC_DIR,
    TEMPLATES_DIR,
    ConnectionFactory,
    FlashMessage,
    ReviewUIConfig,
    _attach_flash,
    _base_context,
    _build_templates,
    _current_rel_url,
    _FlashStore,
    _fmt_dt,
    _form_restore_fields,
    _form_str,
    _parse_positive_int,
    _parse_strict_positive_int,
    _safe_redirect_path,
)
from tt_stats.review_ui.routes.identity_routes import (
    _IDENTITY_BATCH_FIELD_RE,
    _WTT_ALIAS_BATCH_FIELD_RE,
    _parse_identity_batch,
    _parse_wtt_alias_batch,
)
from tt_stats.review_ui.routes.match_sponsor_routes import (
    _BATCH_FIELD_RE,
    _SCORE_BATCH_FIELD_RE,
    _parse_profile_batch,
    _parse_score_batch,
)
from tt_stats.review_ui.security import LocalSecurityMiddleware


def create_app(config: ReviewUIConfig | None = None) -> Starlette:
    """Build the local-only Starlette Review UI app with strict security."""
    cfg = config or ReviewUIConfig()
    deps = RouteDeps(
        cfg=cfg,
        templates=_build_templates(),
        flashes=_FlashStore(),
    )
    middleware = [
        Middleware(LocalSecurityMiddleware, config=cfg.security),
    ]
    return Starlette(
        debug=False,
        routes=build_routes(deps),
        middleware=middleware,
        exception_handlers={500: server_error},
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the local-only Review UI CLI (`tt_stats.review_ui.cli:main`)."""
    from tt_stats.review_ui.cli import main as cli_main

    return cli_main(argv)


__all__ = [
    "STATIC_DIR",
    "TEMPLATES_DIR",
    "_ALLOWED_REDIRECT_PATHS",
    "_BATCH_FIELD_RE",
    "_DATE_LIKE_RE",
    "_FLASH_QUERY_KEY",
    "_IDENTITY_BATCH_FIELD_RE",
    "_MAX_FLASH_ENTRIES",
    "_RESTORE_MAX_CHARS",
    "_RESTORE_MAX_FIELDS",
    "_RESTORE_SKIP_FIELDS",
    "_SCORE_BATCH_FIELD_RE",
    "_WTT_ALIAS_BATCH_FIELD_RE",
    "ConnectionFactory",
    "FlashMessage",
    "ReviewUIConfig",
    "_FlashStore",
    "_attach_flash",
    "_base_context",
    "_build_templates",
    "_current_rel_url",
    "_fmt_dt",
    "_form_restore_fields",
    "_form_str",
    "_parse_identity_batch",
    "_parse_positive_int",
    "_parse_profile_batch",
    "_parse_score_batch",
    "_parse_strict_positive_int",
    "_parse_wtt_alias_batch",
    "_safe_redirect_path",
    "create_app",
    "main",
]
