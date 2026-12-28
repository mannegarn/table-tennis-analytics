"""Starlette web application factory for the local-only Review UI."""

from __future__ import annotations

import re
import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jinja2
from psycopg import Connection
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.schema import CORRECTION_TABLES, DEFAULT_SNAPSHOT_PATH
from tt_stats.health_report import DEFAULT_MANIFEST_PATH, DEFAULT_RUN_RESULTS_PATH
from tt_stats.review_ui.data import (
    LOG_ACTION_LABELS,
    PROFILE_FILTERS,
    TABLE_LABELS,
    BuildFreshness,
    ReviewMetadata,
    describe_identity_fields,
    discover_review_metadata,
    fetch_build_freshness,
    fetch_done_page,
    fetch_log_page,
    fetch_pending_dashboard,
    fetch_sponsor_brand_suggestions,
    field_label,
    format_source_label,
    search_warehouse,
)
from tt_stats.review_ui.identity_actions import (
    MAX_IDENTITY_BATCH_ROWS,
    MAX_IDENTITY_FORM_ROWS,
    IdentityActionResult,
    IdentityBatchRow,
    edit_dismissal_correction,
    edit_identity_correction,
    save_identity_action,
    save_identity_batch,
)
from tt_stats.review_ui.match_sponsor_actions import (
    _MAX_INT64,
    LEAGUE_RESULT_CODES,
    MATCH_FORMAT_SPECS,
    MAX_SCORE_BATCH_ROWS,
    MAX_SCORE_FORM_ROWS,
    MAX_WTT_ALIAS_BATCH_ROWS,
    MAX_WTT_ALIAS_FORM_ROWS,
    VALID_DISCIPLINES,
    VALID_RESULT_CODES,
    VALID_ROUND_CODES,
    VALID_SCORING_RULES,
    ScoreBatchRow,
    WttAliasBatchRow,
    dismiss_wtt_duplicate_action,
    edit_event_sponsor_correction,
    edit_league_score_correction,
    edit_wtt_format_correction,
    edit_wtt_score_correction,
    redo_correction_action,
    save_event_sponsor_action,
    save_league_score_action,
    save_score_dismissal_action,
    save_scores_batch,
    save_wtt_alias_batch,
    save_wtt_format_action,
    save_wtt_player_alias_action,
    save_wtt_score_action,
    undo_correction_action,
)
from tt_stats.review_ui.profile_actions import (
    MAX_PROFILE_BATCH_ROWS,
    VALID_GRIPS,
    VALID_HANDS,
    VALID_STYLES,
    ProfileBatchRow,
    edit_player_profile_correction,
    save_player_profile_action,
    save_player_profiles_batch,
)
from tt_stats.review_ui.security import (
    CSRF_FORM_FIELD,
    SECURITY_HEADERS,
    LocalSecurityMiddleware,
    SecurityConfig,
)

logger = get_logger(__name__)

_PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = _PACKAGE_DIR / "templates"
STATIC_DIR = _PACKAGE_DIR / "static"
_FLASH_QUERY_KEY = "f"
_MAX_FLASH_ENTRIES = 64

ConnectionFactory = Callable[[], AbstractContextManager[Connection[Any]]]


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
    shown back, so ``dob`` (also a Save all row's ``p3-dob``) and any value
    that looks like a date are left out: those few fields have to be typed
    again. ``keep`` limits the fields to some names (Save all: changed rows).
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


# Save all on Player links: row fields are named i<row>-<field>.
_IDENTITY_BATCH_FIELD_RE = re.compile(
    r"i(\d{1,4})-(action_type|source_system|source_player_id|target_ittf_id"
    r"|target_source_system|target_source_player_id|source_name|target_name"
    r"|suggested_action|note)"
)


def _parse_identity_batch(form: Any) -> tuple[list[IdentityBatchRow], list[int]]:
    """Group the Player links batch form's i<row>-<field> values into rows."""
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _IDENTITY_BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[IdentityBatchRow] = []
    for idx in order:
        fields = raw[idx]
        rows.append(
            IdentityBatchRow(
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


# Save all on WTT duplicates: row fields are named w<row>-<field>.
_WTT_ALIAS_BATCH_FIELD_RE = re.compile(
    r"w(\d{1,4})-(action_type|id_a|id_b|name_a|name_b|org|gender|note)"
)


def _parse_wtt_alias_batch(form: Any) -> tuple[list[WttAliasBatchRow], list[int]]:
    """Group the WTT duplicates batch form's w<row>-<field> values into rows."""
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _WTT_ALIAS_BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[WttAliasBatchRow] = []
    for idx in order:
        fields = raw[idx]
        rows.append(
            WttAliasBatchRow(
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


# Save all on Scores: row fields are named s<row>-<field>.
_SCORE_BATCH_FIELD_RE = re.compile(
    r"s(\d{1,4})-(action_type|source_system|check_name|match_key|item_key|note)"
)


def _parse_score_batch(form: Any) -> tuple[list[ScoreBatchRow], list[int]]:
    """Group the Scores batch form's s<row>-<field> values into rows."""
    raw: dict[int, dict[str, str]] = {}
    for key, val in form.multi_items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        m = _SCORE_BATCH_FIELD_RE.fullmatch(key)
        if m is None:
            continue
        raw.setdefault(int(m.group(1)), {})[m.group(2)] = val
    order = sorted(raw)
    rows: list[ScoreBatchRow] = []
    for idx in order:
        fields = raw[idx]
        rows.append(
            ScoreBatchRow(
                action_type=fields.get("action_type", ""),
                source_system=fields.get("source_system", ""),
                check_name=fields.get("check_name", ""),
                match_key=fields.get("match_key", ""),
                item_key=fields.get("item_key", ""),
                note=fields.get("note", ""),
            )
        )
    return rows, order


# Save all on Player details: row fields are named p<row>-<field>.
_BATCH_FIELD_RE = re.compile(
    r"p(\d{1,3})-(correction_id|ittf_id|source_system|source_player_id|name"
    r"|dob|hand|grip|style|note)"
)


def _parse_profile_batch(form: Any) -> tuple[list[ProfileBatchRow], list[int]]:
    """Group the Save all form's p<row>-<field> values into rows.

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
    rows: list[ProfileBatchRow] = []
    for idx in order:
        f = raw[idx]
        cid_text = f.get("correction_id", "")
        cid = _parse_strict_positive_int(cid_text) if cid_text else None
        rows.append(
            ProfileBatchRow(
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
                note=f.get("note", ""),
            )
        )
    return rows, order


def _build_templates() -> Jinja2Templates:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=jinja2.select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["fmt_dt"] = _fmt_dt
    env.filters["source_label"] = format_source_label
    env.filters["field_label"] = field_label
    env.filters["field_checks"] = describe_identity_fields
    return Jinja2Templates(env=env)


def _base_context(
    *,
    config: ReviewUIConfig,
    active_tab: str,
    freshness: BuildFreshness,
    metadata: ReviewMetadata,
    current_url: str,
    flash: FlashMessage | None = None,
    pending_badge: int | None = None,
    sponsor_brands: tuple[str, ...] = (),
) -> dict[str, Any]:
    host_fmt = (
        f"[{config.security.host}]"
        if ":" in config.security.host
        else config.security.host
    )
    all_sources = metadata.discovered_sources or (
        "wtt",
        "ttbl",
        "ttbl_damen",
        "tleague",
        "ettu",
        "pl_superliga",
        "mltt",
        "jtta",
        "uk",
        "china",
        "sweden",
        "results_ittf",
        "utt",
        "ukraine",
        "russia",
        "korea",
        "spain",
        "multisport",
        "germany_dm",
        "usa",
    )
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
        "table_labels": TABLE_LABELS,
        "log_action_labels": LOG_ACTION_LABELS,
        "correction_tables": CORRECTION_TABLES,
        "available_leagues": available_leagues,
        "sponsor_brands": sponsor_brands,
        "result_codes": VALID_RESULT_CODES,
        "league_result_codes": LEAGUE_RESULT_CODES,
        "disciplines": VALID_DISCIPLINES,
        "round_codes": VALID_ROUND_CODES,
        "match_formats": tuple(MATCH_FORMAT_SPECS),
        "scoring_rules": VALID_SCORING_RULES,
        "hands": VALID_HANDS,
        "grips": VALID_GRIPS,
        "styles": VALID_STYLES,
        "today_iso": date.today().isoformat(),
    }


def create_app(config: ReviewUIConfig | None = None) -> Starlette:
    """Build the local-only Starlette Review UI app with strict security."""
    cfg = config or ReviewUIConfig()
    templates = _build_templates()
    flashes = _FlashStore()

    def _load_meta_and_freshness(
        conn: Connection[Any],
    ) -> tuple[ReviewMetadata, BuildFreshness]:
        metadata = discover_review_metadata(cfg.manifest_path)
        freshness = fetch_build_freshness(
            conn,
            metadata=metadata,
            run_results_path=cfg.run_results_path,
            snapshot_path=cfg.snapshot_path,
        )
        return metadata, freshness

    def _redirect_with_result(
        result: IdentityActionResult,
        target: str,
        request: Request | None = None,
        form: Any = None,
        restore_fields: tuple[tuple[str, str], ...] | None = None,
    ) -> RedirectResponse:
        # Only a failed save brings its typed values back; a good save clears them.
        keep_input = not result.ok and request is not None and form is not None
        if keep_input and restore_fields is None:
            restore_fields = _form_restore_fields(form)
        nonce = flashes.put(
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

    def to_fix_page(request: Request) -> Response:
        section = (request.query_params.get("section") or "all").strip().lower()
        if section not in {
            "all",
            "errors",
            "identity",
            "wtt_dups",
            "scores",
            "sponsors",
            "profiles",
            "health",
        }:
            section = "all"
        # Player details filter, kept in the URL so saves return to it.
        profile_filter = (request.query_params.get("profile") or "all").strip().lower()
        if profile_filter not in PROFILE_FILTERS:
            profile_filter = "all"
        include_unrated = request.query_params.get("unrated") == "1"
        flash = flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
        with cfg.connection_factory() as conn:
            metadata, freshness = _load_meta_and_freshness(conn)
            dashboard = fetch_pending_dashboard(
                conn,
                metadata=metadata,
                manifest_path=cfg.manifest_path,
                run_results_path=cfg.run_results_path,
                built_at_utc=freshness.built_at_utc,
                unfetched_wtt_ids=freshness.flagged_manual_wtt_ids,
                include_health=section == "health",
                profile_filter=profile_filter,
                include_unrated_profiles=include_unrated,
            )
            brands = fetch_sponsor_brand_suggestions(conn)
        ctx = {
            **_base_context(
                config=cfg,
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
        return templates.TemplateResponse(request, "to_fix.html", ctx)

    def done_page(request: Request) -> Response:
        table = (request.query_params.get("table") or "all").strip().lower()
        status = (request.query_params.get("status") or "active").strip().lower()
        query = request.query_params.get("q") or ""
        page = _parse_positive_int(request.query_params.get("page"), default=1)
        flash = flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
        with cfg.connection_factory() as conn:
            metadata, freshness = _load_meta_and_freshness(conn)
            uncovered = frozenset(
                s.source_system for s in freshness.sources if not s.covered_in_last_run
            )
            done_data = fetch_done_page(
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
            brands = fetch_sponsor_brand_suggestions(conn)
        ctx = {
            **_base_context(
                config=cfg,
                active_tab="done",
                freshness=freshness,
                metadata=metadata,
                current_url=_current_rel_url(request),
                flash=flash,
                sponsor_brands=brands,
            ),
            "done": done_data,
        }
        return templates.TemplateResponse(request, "done.html", ctx)

    def log_page(request: Request) -> Response:
        table = (request.query_params.get("table") or "all").strip().lower()
        action = (request.query_params.get("action") or "all").strip().lower()
        page = _parse_positive_int(request.query_params.get("page"), default=1)
        flash = flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
        with cfg.connection_factory() as conn:
            metadata, freshness = _load_meta_and_freshness(conn)
            log_data = fetch_log_page(
                conn,
                table=table,
                action=action,
                page=page,
            )
        ctx = {
            **_base_context(
                config=cfg,
                active_tab="log",
                freshness=freshness,
                metadata=metadata,
                current_url=_current_rel_url(request),
                flash=flash,
            ),
            "log_data": log_data,
            "log_tables": (*CORRECTION_TABLES, "snapshot"),
            "log_actions": (
                "insert",
                "update",
                "revert",
                "reactivate",
                "promote",
                "delete",
                "restore",
            ),
        }
        return templates.TemplateResponse(request, "log.html", ctx)

    def find_page(request: Request) -> Response:
        scope = (request.query_params.get("scope") or "players").strip().lower()
        query = request.query_params.get("q") or ""
        source = (request.query_params.get("source") or "all").strip().lower()
        unmatched_raw = (request.query_params.get("unmatched") or "").strip().lower()
        unmatched_only = unmatched_raw in {"1", "true", "on", "yes"}
        flash = flashes.pop(request.query_params.get(_FLASH_QUERY_KEY))
        with cfg.connection_factory() as conn:
            metadata, freshness = _load_meta_and_freshness(conn)
            find_data = search_warehouse(
                conn,
                metadata=metadata,
                scope=scope,
                query=query,
                source=source,
                unmatched_only=unmatched_only,
                unfetched_wtt_ids=freshness.flagged_manual_wtt_ids,
            )
            brands = fetch_sponsor_brand_suggestions(conn) if scope == "events" else ()
        ctx = {
            **_base_context(
                config=cfg,
                active_tab="find",
                freshness=freshness,
                metadata=metadata,
                current_url=_current_rel_url(request),
                flash=flash,
                sponsor_brands=brands,
            ),
            "find": find_data,
        }
        return templates.TemplateResponse(request, "find.html", ctx)

    async def action_identity_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return save_identity_action(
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
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_wtt_alias_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(
            _form_str(form, "next"), fallback="/?section=wtt_dups"
        )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return save_wtt_player_alias_action(
                    conn,
                    alias_ittf_id=_form_str(form, "alias_ittf_id"),
                    canonical_ittf_id=_form_str(form, "canonical_ittf_id"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_wtt_alias_dismiss(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(
            _form_str(form, "next"), fallback="/?section=wtt_dups"
        )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return dismiss_wtt_duplicate_action(
                    conn,
                    id_a=_form_str(form, "id_a"),
                    id_b=_form_str(form, "id_b"),
                    name_a=_form_str(form, "name_a"),
                    name_b=_form_str(form, "name_b"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_wtt_alias_save_all(request: Request) -> Response:
        form = await request.form(max_fields=8 * (MAX_WTT_ALIAS_FORM_ROWS + 50))
        target = _safe_redirect_path(
            _form_str(form, "next"), fallback="/?section=wtt_dups"
        )
        rows, page_numbers = _parse_wtt_alias_batch(form)

        def _work() -> tuple[IdentityActionResult, tuple[int, ...]]:
            with cfg.connection_factory() as conn:
                return save_wtt_alias_batch(conn, rows, snapshot_path=cfg.snapshot_path)

        result, changed = await run_in_threadpool(_work)
        restore: tuple[tuple[str, str], ...] = ()
        if not result.ok and changed:
            changed_prefixes = tuple(f"w{page_numbers[i]}-" for i in changed)
            restore = _form_restore_fields(
                form,
                keep=lambda key: (
                    key.startswith(changed_prefixes)
                    and _WTT_ALIAS_BATCH_FIELD_RE.fullmatch(key) is not None
                ),
                max_fields=8 * MAX_WTT_ALIAS_BATCH_ROWS,
            )
        return _redirect_with_result(result, target, request, form, restore)

    async def action_identity_save_all(request: Request) -> Response:
        # Starlette's default max_fields=1000 rejects ~125+ player-link rows
        # (9-10 fields each); allow the full rendered form cap plus headroom so
        # save_identity_batch enforces MAX_IDENTITY_FORM_ROWS / BATCH_ROWS cleanly.
        form = await request.form(max_fields=10 * (MAX_IDENTITY_FORM_ROWS + 50))
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")
        rows, page_numbers = _parse_identity_batch(form)

        def _work() -> tuple[IdentityActionResult, tuple[int, ...]]:
            with cfg.connection_factory() as conn:
                return save_identity_batch(conn, rows, snapshot_path=cfg.snapshot_path)

        result, changed = await run_in_threadpool(_work)
        restore: tuple[tuple[str, str], ...] = ()
        if not result.ok and changed:
            changed_prefixes = tuple(f"i{page_numbers[i]}-" for i in changed)
            restore = _form_restore_fields(
                form,
                keep=lambda key: (
                    key.startswith(changed_prefixes)
                    and _IDENTITY_BATCH_FIELD_RE.fullmatch(key) is not None
                ),
                max_fields=10 * MAX_IDENTITY_BATCH_ROWS,
            )
        return _redirect_with_result(result, target, request, form, restore)

    async def action_identity_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return edit_identity_correction(
                    conn,
                    correction_id=cid,
                    target_ittf_id=_form_str(form, "target_ittf_id"),
                    target_source_system=_form_str(form, "target_source_system"),
                    target_source_player_id=_form_str(form, "target_source_player_id"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_dismissal_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid dismissal ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return edit_dismissal_correction(
                    conn,
                    correction_id=cid,
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_sponsor_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return save_event_sponsor_action(
                    conn,
                    event_id_raw=_form_str(form, "event_id"),
                    table_sponsor=_form_str(form, "table_sponsor"),
                    ball_sponsor=_form_str(form, "ball_sponsor"),
                    table_sponsor_source=_form_str(form, "table_sponsor_source"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_sponsor_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return edit_event_sponsor_correction(
                    conn,
                    correction_id=cid,
                    table_sponsor=_form_str(form, "table_sponsor"),
                    ball_sponsor=_form_str(form, "ball_sponsor"),
                    table_sponsor_source=_form_str(form, "table_sponsor_source"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_league_score_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            metadata = discover_review_metadata(cfg.manifest_path)
            with cfg.connection_factory() as conn:
                return save_league_score_action(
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
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_league_score_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            metadata = discover_review_metadata(cfg.manifest_path)
            with cfg.connection_factory() as conn:
                return edit_league_score_correction(
                    conn,
                    metadata=metadata,
                    correction_id=cid,
                    overall_scores=_form_str(form, "overall_scores"),
                    results_game_scores=_form_str(form, "results_game_scores"),
                    result_code=_form_str(form, "result_code"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_wtt_score_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return save_wtt_score_action(
                    conn,
                    event_id_raw=_form_str(form, "event_id"),
                    document_code=_form_str(form, "document_code"),
                    overall_scores=_form_str(form, "overall_scores"),
                    results_game_scores=_form_str(form, "results_game_scores"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_wtt_score_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return edit_wtt_score_correction(
                    conn,
                    correction_id=cid,
                    overall_scores=_form_str(form, "overall_scores"),
                    results_game_scores=_form_str(form, "results_game_scores"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_format_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return save_wtt_format_action(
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
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_format_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return edit_wtt_format_correction(
                    conn,
                    correction_id=cid,
                    discipline=_form_str(form, "discipline"),
                    is_team_rubber=_form_str(form, "is_team_rubber"),
                    round_code=_form_str(form, "round_code"),
                    document_code=_form_str(form, "document_code"),
                    match_format=_form_str(form, "match_format"),
                    scoring_rule=_form_str(form, "scoring_rule"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_score_dismiss(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            metadata = discover_review_metadata(cfg.manifest_path)
            with cfg.connection_factory() as conn:
                return save_score_dismissal_action(
                    conn,
                    metadata=metadata,
                    check_name=_form_str(form, "check_name"),
                    source_system=_form_str(form, "source_system"),
                    item_key=_form_str(form, "item_key"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_score_save_all(request: Request) -> Response:
        # Allow the full rendered Scores form cap plus headroom above
        # Starlette's default max_fields=1000.
        form = await request.form(max_fields=8 * (MAX_SCORE_FORM_ROWS + 50))
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")
        rows, page_numbers = _parse_score_batch(form)

        def _work() -> tuple[IdentityActionResult, tuple[int, ...]]:
            metadata = discover_review_metadata(cfg.manifest_path)
            with cfg.connection_factory() as conn:
                return save_scores_batch(
                    conn,
                    rows,
                    metadata=metadata,
                    snapshot_path=cfg.snapshot_path,
                )

        result, changed = await run_in_threadpool(_work)
        restore: tuple[tuple[str, str], ...] = ()
        if not result.ok and changed:
            changed_prefixes = tuple(f"s{page_numbers[i]}-" for i in changed)
            restore = _form_restore_fields(
                form,
                keep=lambda key: (
                    key.startswith(changed_prefixes)
                    and _SCORE_BATCH_FIELD_RE.fullmatch(key) is not None
                ),
                max_fields=8 * MAX_SCORE_BATCH_ROWS,
            )
        return _redirect_with_result(result, target, request, form, restore)

    async def action_profile_save(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return save_player_profile_action(
                    conn,
                    ittf_id=_form_str(form, "ittf_id"),
                    source_system=_form_str(form, "source_system"),
                    source_player_id=_form_str(form, "source_player_id"),
                    dob=_form_str(form, "dob"),
                    hand=_form_str(form, "hand"),
                    grip=_form_str(form, "grip"),
                    style=_form_str(form, "style"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_profile_save_all(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/")
        rows, page_numbers = _parse_profile_batch(form)

        def _work() -> tuple[IdentityActionResult, tuple[int, ...]]:
            with cfg.connection_factory() as conn:
                return save_player_profiles_batch(
                    conn, rows, snapshot_path=cfg.snapshot_path
                )

        result, changed = await run_in_threadpool(_work)
        # A failed save sends back only what was typed in the changed rows.
        changed_prefixes = tuple(f"p{page_numbers[i]}-" for i in changed)
        restore = _form_restore_fields(
            form,
            keep=lambda key: key.startswith(changed_prefixes),
            max_fields=8 * MAX_PROFILE_BATCH_ROWS,
        )
        return _redirect_with_result(result, target, request, form, restore)

    async def action_profile_edit(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return edit_player_profile_correction(
                    conn,
                    correction_id=cid,
                    dob=_form_str(form, "dob"),
                    hand=_form_str(form, "hand"),
                    grip=_form_str(form, "grip"),
                    style=_form_str(form, "style"),
                    note=_form_str(form, "note"),
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_correction_undo(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )
        table_name = _form_str(form, "table_name")

        def _work() -> IdentityActionResult:
            with cfg.connection_factory() as conn:
                return undo_correction_action(
                    conn,
                    table_name=table_name,
                    correction_id=cid,
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def action_correction_redo(request: Request) -> Response:
        form = await request.form()
        target = _safe_redirect_path(_form_str(form, "next"), fallback="/done")
        cid = _parse_strict_positive_int(_form_str(form, "correction_id"))
        if cid is None:
            return _redirect_with_result(
                IdentityActionResult(
                    ok=False, kind="err", message="Invalid correction ID."
                ),
                target,
            )
        table_name = _form_str(form, "table_name")

        def _work() -> IdentityActionResult:
            metadata = discover_review_metadata(cfg.manifest_path)
            with cfg.connection_factory() as conn:
                return redo_correction_action(
                    conn,
                    metadata=metadata,
                    table_name=table_name,
                    correction_id=cid,
                    snapshot_path=cfg.snapshot_path,
                )

        result = await run_in_threadpool(_work)
        return _redirect_with_result(result, target, request, form)

    async def server_error(request: Request, exc: Exception) -> Response:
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

    routes = [
        Route("/", endpoint=to_fix_page, methods=["GET"], name="to_fix"),
        Route("/done", endpoint=done_page, methods=["GET"], name="done"),
        Route("/log", endpoint=log_page, methods=["GET"], name="log"),
        Route("/find", endpoint=find_page, methods=["GET"], name="find"),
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
            "/actions/sponsor/save",
            endpoint=action_sponsor_save,
            methods=["POST"],
            name="action_sponsor_save",
        ),
        Route(
            "/actions/sponsor/edit",
            endpoint=action_sponsor_edit,
            methods=["POST"],
            name="action_sponsor_edit",
        ),
        Route(
            "/actions/league-score/save",
            endpoint=action_league_score_save,
            methods=["POST"],
            name="action_league_score_save",
        ),
        Route(
            "/actions/league-score/edit",
            endpoint=action_league_score_edit,
            methods=["POST"],
            name="action_league_score_edit",
        ),
        Route(
            "/actions/wtt-score/save",
            endpoint=action_wtt_score_save,
            methods=["POST"],
            name="action_wtt_score_save",
        ),
        Route(
            "/actions/wtt-score/edit",
            endpoint=action_wtt_score_edit,
            methods=["POST"],
            name="action_wtt_score_edit",
        ),
        Route(
            "/actions/format/save",
            endpoint=action_format_save,
            methods=["POST"],
            name="action_format_save",
        ),
        Route(
            "/actions/format/edit",
            endpoint=action_format_edit,
            methods=["POST"],
            name="action_format_edit",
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
        Mount(
            "/static",
            app=StaticFiles(directory=str(STATIC_DIR)),
            name="static",
        ),
    ]

    middleware = [
        Middleware(LocalSecurityMiddleware, config=cfg.security),
    ]

    return Starlette(
        debug=False,
        routes=routes,
        middleware=middleware,
        exception_handlers={500: server_error},
    )
