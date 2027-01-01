"""Shared configuration, flash storage, form helpers, and route dependencies.

What this file owns:
- `ReviewUIConfig` and `RouteDeps`: shared state passed to every route module
  so handlers live as clean module-level functions instead of one giant nested
  closure inside `create_app`.
- `FlashMessage` and `_FlashStore`: thread-safe, bounded, one-time PRG
  (Post/Redirect/Get) banner storage keyed by random nonces (`?f=<nonce>`),
  avoiding cookies or URL query leakage of error text and form values.
- `_form_restore_fields`: captures typed inputs on a failed POST so the browser
  can repopulate the form on redirect, while strictly stripping `_csrf`, `dob`,
  and any date-like string so rejected birth dates are never echoed back.
- `_build_templates` and `_base_context`: Jinja2 environment setup (strict HTML
  autoescaping) and shared template context across all four tabs.
"""

from __future__ import annotations

import re
import secrets
import sys
import threading
from collections import OrderedDict
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jinja2
from psycopg import Connection
from starlette.requests import Request
from starlette.responses import RedirectResponse
from starlette.templating import Jinja2Templates

from tt_stats.core.db import get_connection
from tt_stats.corrections.schema import CORRECTION_TABLES, DEFAULT_SNAPSHOT_PATH
from tt_stats.health_report import DEFAULT_MANIFEST_PATH, DEFAULT_RUN_RESULTS_PATH
from tt_stats.review_ui import data as review_data
from tt_stats.review_ui import (
    identity_actions,
    match_sponsor_actions,
    profile_actions,
)
from tt_stats.review_ui.security import CSRF_FORM_FIELD, SecurityConfig

_PACKAGE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = _PACKAGE_DIR / "templates"
STATIC_DIR = _PACKAGE_DIR / "static"
_FLASH_QUERY_KEY = "f"
_MAX_FLASH_ENTRIES = 64
_MAX_INT64 = (1 << 63) - 1

ConnectionFactory = Callable[[], AbstractContextManager[Connection[Any]]]


def resolve_app_attr[T](name: str, default: T) -> T:
    """Resolve `tt_stats.review_ui.app.<name>` dynamically when present.

    Lets unit tests monkeypatch helpers on `tt_stats.review_ui.app` while
    keeping the implementation cleanly split across `review_ui.routes`.
    """
    app_mod = sys.modules.get("tt_stats.review_ui.app")
    if app_mod is not None and hasattr(app_mod, name):
        return cast(T, getattr(app_mod, name))
    return default


@dataclass(frozen=True, slots=True)
class FlashMessage:
    """One-time server-side flash banner displayed after a PRG POST redirect."""

    kind: str  # "ok" | "warn" | "err"
    message: str
    warnings: tuple[str, ...] = ()
    # After a failed save: the form's action path and what was typed, so the
    # page can put the values back into the same form (see app.js).
    restore_action: str = ""
    restore_fields: tuple[tuple[str, str], ...] = ()
    # The action path that made this message (the Save all bar shows its own).
    origin: str = ""


class _FlashStore:
    """Thread-safe bounded in-memory store for one-time PRG flash messages."""

    def __init__(self, *, max_entries: int = _MAX_FLASH_ENTRIES) -> None:
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._items: OrderedDict[str, FlashMessage] = OrderedDict()

    def put(self, flash: FlashMessage) -> str:
        nonce = secrets.token_urlsafe(12)
        with self._lock:
            self._items[nonce] = flash
            while len(self._items) > self._max_entries:
                self._items.popitem(last=False)
        return nonce

    def pop(self, nonce: str | None) -> FlashMessage | None:
        if not nonce:
            return None
        with self._lock:
            return self._items.pop(nonce, None)


@dataclass(frozen=True, slots=True)
class ReviewUIConfig:
    """Configuration for a local Review UI Starlette application instance."""

    security: SecurityConfig = field(default_factory=SecurityConfig)
    manifest_path: Path = DEFAULT_MANIFEST_PATH
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH
    connection_factory: ConnectionFactory = get_connection


def _fmt_dt(value: datetime | None) -> str:
    if value is None:
        return "not built yet"
    return value.strftime("%Y-%m-%d %H:%M UTC")


def _parse_positive_int(raw: str | None, default: int = 1) -> int:
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    if parsed < 1:
        return default
    return min(parsed, 1_000_000)


def _parse_strict_positive_int(raw: Any) -> int | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or not text.isdigit():
        return None
    val = int(text)
    return val if 1 <= val <= _MAX_INT64 else None


_ALLOWED_REDIRECT_PATHS: frozenset[str] = frozenset({"/", "/done", "/log", "/find"})


def _safe_redirect_path(raw_next: Any, fallback: str = "/") -> str:
    """Validate that a POST redirect target is strictly an allowed local GET route."""
    if not isinstance(raw_next, str):
        return fallback
    candidate = raw_next.strip()
    if (
        not candidate
        or not candidate.startswith("/")
        or candidate.startswith("//")
        or "\\" in candidate
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in candidate)
    ):
        return fallback
    parsed = urlsplit(candidate)
    if parsed.scheme or parsed.netloc:
        return fallback
    if parsed.path not in _ALLOWED_REDIRECT_PATHS:
        return fallback
    clean_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k != _FLASH_QUERY_KEY
    ]
    return urlunsplit(("", "", parsed.path, urlencode(clean_params), ""))


def _attach_flash(target_path: str, nonce: str) -> str:
    parsed = urlsplit(target_path)
    params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k != _FLASH_QUERY_KEY
    ]
    params.append((_FLASH_QUERY_KEY, nonce))
    return urlunsplit(("", "", parsed.path, urlencode(params), ""))


def _current_rel_url(request: Request) -> str:
    path = request.url.path or "/"
    params = [
        (k, v)
        for k, v in parse_qsl(request.url.query, keep_blank_values=True)
        if k != _FLASH_QUERY_KEY
    ]
    return urlunsplit(("", "", path, urlencode(params), ""))


def _form_str(form: Any, key: str) -> str:
    val = form.get(key)
    return val if isinstance(val, str) else ""


_RESTORE_SKIP_FIELDS = frozenset({CSRF_FORM_FIELD, "next", "dob"})
_RESTORE_MAX_FIELDS = 60
_RESTORE_MAX_CHARS = 4000
# Any date-like text, e.g. 1998-05-17 or 17/05/1998 (also inside a note).
_DATE_LIKE_RE = re.compile(r"\d{1,4}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,4}")


def _form_restore_fields(
    form: Any,
    *,
    keep: Callable[[str], bool] | None = None,
    max_fields: int = _RESTORE_MAX_FIELDS,
) -> tuple[tuple[str, str], ...]:
    """Return what was typed into a failed form, to put back on the next page.

    The values live only in the in-memory flash store (one use) and in the
    no-store HTML of the next page. They are never logged, never put in a URL,
    and never written to browser storage. A rejected birth date must never be
    shown back, so `dob` (also a Save all row's `p3-dob`) and any value that
    looks like a date are left out: those few fields have to be typed again.
    `keep` limits the fields to some names (Save all: changed rows).
    """
    fields: list[tuple[str, str]] = []
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        # An empty p3-dob (a cleared birth date) leaks nothing and is sent
        # back, so the saved date does not quietly reappear in that row.
        # Server-generated match/item keys are never birth dates and are kept
        # so failed Scores rows can match their table row even if an ID looks
        # date-like (e.g. 2026-03-14:1).
        is_server_score_key = key in {"match_key", "item_key"} or key.endswith(
            ("-match_key", "-item_key")
        )
        if (
            key in _RESTORE_SKIP_FIELDS
            or (key.endswith("-dob") and val)
            or (not is_server_score_key and _DATE_LIKE_RE.search(val))
        ):
            continue
        if keep is not None and not keep(key):
            continue
        fields.append((key[:100], val[:_RESTORE_MAX_CHARS]))
        if len(fields) >= max_fields:
            break
    return tuple(fields)


def _build_templates() -> Jinja2Templates:
    """Create the autoescaped Jinja2 environment and custom display filters."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=jinja2.select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["fmt_dt"] = _fmt_dt
    env.filters["source_label"] = review_data.format_source_label
    env.filters["field_label"] = review_data.field_label
    env.filters["field_checks"] = review_data.describe_identity_fields
    return Jinja2Templates(env=env)


def _base_context(
    *,
    config: ReviewUIConfig,
    active_tab: str,
    freshness: review_data.BuildFreshness,
    metadata: review_data.ReviewMetadata,
    current_url: str,
    flash: FlashMessage | None = None,
    pending_badge: int | None = None,
    sponsor_brands: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Assemble shared template variables required by `base.html` and tabs."""
    host_fmt = (
        f"[{config.security.host}]"
        if ":" in config.security.host
        else config.security.host
    )
    all_sources = metadata.discovered_sources or review_data.FALLBACK_REVIEW_SOURCES
    available_leagues = tuple(s for s in all_sources if s != "wtt")
    return {
        "active_tab": active_tab,
        "csrf_token": config.security.csrf_token,
        "host_label": f"{host_fmt}:{config.security.port}",
        "freshness": freshness,
        "metadata": metadata,
        "current_url": current_url,
        "flash": flash,
        "pending_badge": pending_badge,
        "table_labels": review_data.TABLE_LABELS,
        "log_action_labels": review_data.LOG_ACTION_LABELS,
        "correction_tables": CORRECTION_TABLES,
        "available_leagues": available_leagues,
        "sponsor_brands": sponsor_brands,
        "result_codes": match_sponsor_actions.VALID_RESULT_CODES,
        "league_result_codes": match_sponsor_actions.LEAGUE_RESULT_CODES,
        "disciplines": match_sponsor_actions.VALID_DISCIPLINES,
        "round_codes": match_sponsor_actions.VALID_ROUND_CODES,
        "match_formats": tuple(match_sponsor_actions.MATCH_FORMAT_SPECS),
        "scoring_rules": match_sponsor_actions.VALID_SCORING_RULES,
        "hands": profile_actions.VALID_HANDS,
        "grips": profile_actions.VALID_GRIPS,
        "styles": profile_actions.VALID_STYLES,
        "today_iso": date.today().isoformat(),
    }


@dataclass(frozen=True, slots=True)
class RouteDeps:
    """Shared per-app dependencies injected into read and write route handlers."""

    cfg: ReviewUIConfig
    templates: Jinja2Templates
    flashes: _FlashStore

    def load_meta_and_freshness(
        self,
        conn: Connection[Any],
    ) -> tuple[review_data.ReviewMetadata, review_data.BuildFreshness]:
        """Discover dbt manifest metadata and compute warehouse freshness."""
        metadata = review_data.discover_review_metadata(self.cfg.manifest_path)
        freshness = review_data.fetch_build_freshness(
            conn,
            metadata=metadata,
            run_results_path=self.cfg.run_results_path,
            snapshot_path=self.cfg.snapshot_path,
        )
        return metadata, freshness

    def redirect_with_result(
        self,
        result: identity_actions.IdentityActionResult,
        target: str,
        request: Request | None = None,
        form: Any = None,
        restore_fields: tuple[tuple[str, str], ...] | None = None,
    ) -> RedirectResponse:
        """Store a one-time PRG flash message and return a 303 See Other redirect."""
        # Only a failed save brings its typed values back; a good save clears them.
        keep_input = not result.ok and request is not None and form is not None
        if keep_input and restore_fields is None:
            restore_fn = resolve_app_attr("_form_restore_fields", _form_restore_fields)
            restore_fields = restore_fn(form)
        nonce = self.flashes.put(
            FlashMessage(
                kind=result.kind,
                message=result.message,
                warnings=result.warnings,
                restore_action=request.url.path if keep_input and request else "",
                restore_fields=(restore_fields or ()) if keep_input else (),
                origin=request.url.path if request is not None else "",
            )
        )
        return RedirectResponse(
            url=_attach_flash(target, nonce),
            status_code=303,
        )
