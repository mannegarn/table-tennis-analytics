"""Saved fixes (`/done`) and DOB-redacted audit log (`/log`) queries.

What this file owns:
- `fetch_done_page`: reads active and reverted rows across all
  `corrections.*` tables, joins lightweight display names from
  `marts_wtt.dim_events`, `int_wtt_player_catalog`, `marts.dim_players`, and
  `intermediate.int_player_identity`, and labels each row as `applied`,
  `pending_rebuild`, `partial_build`, or `reverted`.
- `fetch_log_page`: paginates `corrections.change_log` in reverse chronological
  order and computes field-by-field before/after diffs (`_compute_log_diffs`).

Privacy invariants:
- Text search on `/done` never matches against exact `dob` values on
  `player_profile` overrides (only `hand`, `grip`, `style`, keys, and notes).
- `/log` redacts every sensitive column (`_is_sensitive_column`, including
  `dob`) to `"[redacted]"` before building diff items.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from psycopg import Connection, sql

from tt_stats.corrections.repository import list_corrections
from tt_stats.corrections.schema import CORRECTION_TABLES, TABLE_SPECS
from tt_stats.health_report import _is_sensitive_column
from tt_stats.review_ui.queries.common import (
    TABLE_LABELS,
    _readonly_scope,
    _regclass_exists,
    _run_readonly_query,
)

_LOG_ALLOWED_TABLES = frozenset((*CORRECTION_TABLES, "snapshot"))
_LOG_ALLOWED_ACTIONS = frozenset(
    {"insert", "update", "revert", "reactivate", "promote", "delete", "restore"}
)
_LOG_SKIP_DIFF_COLS = frozenset({"correction_id", "created_at", "updated_at"})
# "#216" on Saved fixes means fix 216 only.
_FIX_ID_QUERY_RE = re.compile(r"#(\d{1,18})")
_LOG_STATUS_WORDS = {"active": "Active", "reverted": "Undone"}
_WTT_ONLY_DONE_TABLES = frozenset(
    {
        "event_sponsor",
        "wtt_match_score",
        "wtt_match_format",
        "wtt_match_player",
        "wtt_deduced_match",
        "wtt_player_alias",
    }
)


@dataclass(frozen=True, slots=True)
class DoneRowView:
    """One formatted row displayed on the Done (history) tab."""

    table_name: str
    table_label: str
    correction_id: int
    status: str
    applied_state: str  # "applied", "pending_rebuild", "reverted", "unknown"
    key_summary: str
    context_label: str
    value_summary: str
    note: str
    updated_at: str
    updated_at_sort: float
    raw_fields: dict[str, str] = field(default_factory=dict)
    unfetched_wtt_id: str = ""


@dataclass(frozen=True, slots=True)
class DonePageData:
    """Filtered, paginated payload for the Saved fixes tab (/done)."""

    selected_table: str
    selected_status: str
    query: str
    page: int
    page_size: int
    total_matching: int
    total_pages: int
    rows: tuple[DoneRowView, ...]
    counts_by_table: dict[str, int]


@dataclass(frozen=True, slots=True)
class LogDiffItem:
    """One field change rendered on the History tab (/log)."""

    field: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class LogEntryView:
    """One DOB-redacted entry from ``corrections.change_log``."""

    log_id: int
    logged_at: str
    table_name: str
    table_label: str
    row_id: int | None
    row_key: str
    action: str
    note: str
    diffs: tuple[LogDiffItem, ...]


@dataclass(frozen=True, slots=True)
class LogPageData:
    """Filtered, paginated audit log payload for the History tab (/log)."""

    selected_table: str
    selected_action: str
    page: int
    page_size: int
    total_matching: int
    total_pages: int
    entries: tuple[LogEntryView, ...]


def _enrich_done_lookups(
    conn: Connection[Any],
) -> tuple[dict[int, str], dict[str, str], dict[tuple[str, str], str]]:
    """Fetch lightweight event/player display labels for the Saved fixes tab."""
    event_names: dict[int, str] = {}
    if _regclass_exists(conn, "marts_wtt.dim_events"):
        for r in _run_readonly_query(
            conn,
            "SELECT source_event_id::bigint AS eid, event_name "
            "FROM marts_wtt.dim_events;",
        ):
            event_names[int(r["eid"])] = str(r["event_name"] or "")

    ittf_names: dict[str, str] = {}
    if _regclass_exists(conn, "intermediate_wtt.int_wtt_player_catalog"):
        for r in _run_readonly_query(
            conn,
            "SELECT ittf_id, player_name "
            "FROM intermediate_wtt.int_wtt_player_catalog "
            "WHERE ittf_id IS NOT NULL;",
        ):
            ittf_names[str(r["ittf_id"])] = str(r["player_name"] or "")
    if _regclass_exists(conn, "marts.dim_players"):
        for r in _run_readonly_query(
            conn,
            "SELECT ittf_id, player_name FROM marts.dim_players "
            "WHERE ittf_id IS NOT NULL;",
        ):
            ittf_names[str(r["ittf_id"])] = str(r["player_name"] or "")

    source_player_names: dict[tuple[str, str], str] = {}
    if _regclass_exists(conn, "intermediate.int_player_identity"):
        for r in _run_readonly_query(
            conn,
            """
            SELECT
                source_system,
                canonical_source_player_id,
                COALESCE(wtt_player_name, anchor_full_name, source_full_name, '')
                    AS display_name
            FROM intermediate.int_player_identity;
            """,
        ):
            source_player_names[
                (str(r["source_system"]), str(r["canonical_source_player_id"]))
            ] = str(r["display_name"] or "")

    return event_names, ittf_names, source_player_names


def _format_player_done_details(
    table: str,
    row: Mapping[str, Any],
    *,
    status: str,
    unfetched_wtt_ids: frozenset[str],
    ittf_names: Mapping[str, str],
    source_player_names: Mapping[tuple[str, str], str],
) -> tuple[str, str, list[str], dict[str, str], str]:
    value_parts: list[str] = []
    unfetched_wtt_id = ""
    if table == "player_identity":
        src = str(row.get("source_system") or "")
        spid = str(row.get("source_player_id") or "")
        key_summary = f"{src}:{spid}"
        context_label = source_player_names.get((src, spid), "")
        ittf = row.get("target_ittf_id")
        tsys = row.get("target_source_system")
        tpid = row.get("target_source_player_id")
        raw_fields = {
            "source_system": src,
            "source_player_id": spid,
            "target_ittf_id": str(ittf) if ittf is not None else "",
            "target_source_system": str(tsys) if tsys is not None else "",
            "target_source_player_id": str(tpid) if tpid is not None else "",
            "note": str(row.get("note") or ""),
        }
        if ittf:
            ittf_s = str(ittf)
            tname = ittf_names.get(ittf_s, "")
            value_parts.append(f"ittf:{ittf_s}" + (f" ({tname})" if tname else ""))
            if status == "active" and ittf_s in unfetched_wtt_ids:
                unfetched_wtt_id = ittf_s
        if tsys and tpid:
            tname = source_player_names.get((str(tsys), str(tpid)), "")
            value_parts.append(f"{tsys}:{tpid}" + (f" ({tname})" if tname else ""))
        return key_summary, context_label, value_parts, raw_fields, unfetched_wtt_id

    if table == "player_profile":
        raw_dob = row.get("dob")
        dob_str = (
            raw_dob.isoformat()
            if isinstance(raw_dob, date)
            else (str(raw_dob) if raw_dob is not None else "")
        )
        if row.get("ittf_id"):
            iid = str(row["ittf_id"])
            key_summary = f"ittf:{iid}"
            context_label = ittf_names.get(iid, "")
        else:
            src = str(row.get("source_system") or "")
            spid = str(row.get("source_player_id") or "")
            key_summary = f"{src}:{spid}"
            context_label = source_player_names.get((src, spid), "")
        raw_fields = {
            "ittf_id": str(row.get("ittf_id") or ""),
            "source_system": str(row.get("source_system") or ""),
            "source_player_id": str(row.get("source_player_id") or ""),
            "dob": dob_str,
            "hand": str(row.get("hand") or ""),
            "grip": str(row.get("grip") or ""),
            "style": str(row.get("style") or ""),
            "country_code": str(row.get("country_code") or ""),
            "note": str(row.get("note") or ""),
        }
        for col in ("dob", "hand", "grip", "style", "country_code"):
            val = row.get(col)
            if val is not None:
                val_str = val.isoformat() if hasattr(val, "isoformat") else str(val)
                value_parts.append(f"{col}={val_str}")
        return key_summary, context_label, value_parts, raw_fields, ""

    alias_id = str(row.get("alias_ittf_id") or "")
    canon_id = str(row.get("canonical_ittf_id") or "")
    alias_lbl = (
        f"{alias_id} ({ittf_names[alias_id]})" if alias_id in ittf_names else alias_id
    )
    canon_lbl = (
        f"{canon_id} ({ittf_names[canon_id]})" if canon_id in ittf_names else canon_id
    )
    value_parts.append(f"{alias_lbl} -> {canon_lbl}")
    raw_fields = {
        "alias_ittf_id": alias_id,
        "canonical_ittf_id": canon_id,
        "note": str(row.get("note") or ""),
    }
    return alias_id, "WTT duplicate merge", value_parts, raw_fields, ""


def _format_match_or_sponsor_done_details(
    table: str,
    row: Mapping[str, Any],
    *,
    event_names: Mapping[int, str],
    ittf_names: Mapping[str, str],
) -> tuple[str, str, list[str], dict[str, str]]:
    value_parts: list[str] = []
    if table == "event_sponsor":
        eid = int(row["event_id"])
        raw_fields = {
            "event_id": str(eid),
            "table_sponsor": str(row.get("table_sponsor") or ""),
            "ball_sponsor": str(row.get("ball_sponsor") or ""),
            "table_sponsor_source": str(row.get("table_sponsor_source") or ""),
            "note": str(row.get("note") or ""),
        }
        if row.get("table_sponsor"):
            src_tag = row.get("table_sponsor_source")
            tag_str = f" [{src_tag}]" if src_tag else ""
            value_parts.append(f"table={row['table_sponsor']}{tag_str}")
        if row.get("ball_sponsor"):
            value_parts.append(f"ball={row['ball_sponsor']}")
        return f"event:{eid}", event_names.get(eid, ""), value_parts, raw_fields

    if table == "league_match_score":
        src = str(row.get("source_system") or "")
        mkey = str(row.get("match_key") or "")
        raw_fields = {
            "source_system": src,
            "match_key": mkey,
            "tie_id": str(row.get("tie_id") or ""),
            "rubber_ordinal": (
                str(row["rubber_ordinal"])
                if row.get("rubber_ordinal") is not None
                else ""
            ),
            "overall_scores": str(row.get("overall_scores") or ""),
            "results_game_scores": str(row.get("results_game_scores") or ""),
            "result_code": str(row.get("result_code") or ""),
            "note": str(row.get("note") or ""),
        }
        context_label = ""
        if row.get("tie_id") is not None:
            ord_str = (
                f" #{row['rubber_ordinal']}"
                if row.get("rubber_ordinal") is not None
                else ""
            )
            context_label = f"tie {row['tie_id']}{ord_str}"
        for col in ("result_code", "overall_scores", "results_game_scores"):
            if row.get(col):
                value_parts.append(f"{col}={row[col]}")
        return f"{src}:{mkey}", context_label, value_parts, raw_fields

    if table == "wtt_match_score":
        eid = int(row["event_id"])
        doc = str(row.get("document_code") or "")
        raw_fields = {
            "event_id": str(eid),
            "document_code": doc,
            "overall_scores": str(row.get("overall_scores") or ""),
            "results_game_scores": str(row.get("results_game_scores") or ""),
            "note": str(row.get("note") or ""),
        }
        for col in ("overall_scores", "results_game_scores"):
            if row.get(col):
                value_parts.append(f"{col}={row[col]}")
        return f"{eid}:{doc}", event_names.get(eid, ""), value_parts, raw_fields

    if table == "wtt_match_format":
        key_summary = str(row.get("override_id") or "")
        eid = int(row["event_id"])
        raw_team = row.get("is_team_rubber")
        raw_fields = {
            "override_id": key_summary,
            "event_id": str(eid),
            "discipline": str(row.get("discipline") or ""),
            "is_team_rubber": (
                "" if raw_team is None else ("true" if raw_team else "false")
            ),
            "round_code": str(row.get("round_code") or ""),
            "document_code": str(row.get("document_code") or ""),
            "match_format": str(row.get("match_format") or ""),
            "scoring_rule": str(row.get("scoring_rule") or "games_won"),
            "note": str(row.get("note") or ""),
        }
        scope_bits = [f"event={eid}"]
        for col in ("discipline", "round_code", "document_code"):
            if row.get(col):
                scope_bits.append(f"{col}={row[col]}")
        if raw_team is not None:
            scope_bits.append(f"team={'true' if raw_team else 'false'}")
        fmt_bits = [str(row.get("match_format") or "")]
        if row.get("best_of") is not None:
            fmt_bits.append(f"bo{row['best_of']}")
        if row.get("scheduled_games") is not None:
            fmt_bits.append(f"sched={row['scheduled_games']}")
        scoring = str(row.get("scoring_rule") or "").strip()
        if scoring:
            fmt_bits.append(scoring)
        value_parts.append(" ".join(fmt_bits) + " (" + ", ".join(scope_bits) + ")")
        return (
            key_summary,
            event_names.get(eid, f"event {eid}"),
            value_parts,
            raw_fields,
        )

    if table == "wtt_match_player":
        eid = int(row["event_id"])
        doc = str(row.get("document_code") or "")
        side = row.get("player_side")
        wrong_id = str(row.get("wrong_player_id") or "")
        correct_id = str(row.get("correct_player_id") or "")
        value_parts.append(
            f"p{side}: {wrong_id} -> {correct_id}"
            + (f" ({ittf_names[correct_id]})" if correct_id in ittf_names else "")
        )
        raw_fields = {
            "event_id": str(eid),
            "document_code": doc,
            "player_side": str(side or ""),
            "wrong_player_id": wrong_id,
            "correct_player_id": correct_id,
            "note": str(row.get("note") or ""),
        }
        return (
            f"{eid}:{doc}:p{side}",
            event_names.get(eid, f"event {eid}"),
            value_parts,
            raw_fields,
        )

    if table == "wtt_deduced_match":
        eid = int(row["event_id"])
        doc = str(row.get("document_code") or "")
        p1_id = str(row.get("p1_player_id") or "")
        p2_id = str(row.get("p2_player_id") or "")
        p1_lbl = ittf_names.get(p1_id, p1_id)
        p2_lbl = ittf_names.get(p2_id, p2_id)
        w_side = int(row.get("winner_side") or 0)
        winner_lbl = p1_lbl if w_side == 1 else p2_lbl
        value_parts.append(
            f"{p1_lbl} vs {p2_lbl} (winner: {winner_lbl}; {row.get('match_date')})"
        )
        raw_fields = {
            "event_id": str(eid),
            "document_code": doc,
            "gender_category": str(row.get("gender_category") or ""),
            "raw_round_token": str(row.get("raw_round_token") or ""),
            "match_date": str(row.get("match_date") or ""),
            "match_format": str(row.get("match_format") or ""),
            "best_of": str(row.get("best_of") or ""),
            "p1_player_id": p1_id,
            "p2_player_id": p2_id,
            "winner_side": str(w_side),
            "note": str(row.get("note") or ""),
        }
        return (
            f"{eid}:{doc}",
            event_names.get(eid, f"event {eid}"),
            value_parts,
            raw_fields,
        )

    if table == "dismissal":
        context_label = str(row.get("check_name") or "")
        raw_fields = {
            "check_name": context_label,
            "source_system": str(row.get("source_system") or ""),
            "item_key": str(row.get("item_key") or ""),
            "note": str(row.get("note") or ""),
        }
        return (
            f"{row.get('source_system')}:{row.get('item_key')}",
            context_label,
            ["dismissed"],
            raw_fields,
        )

    return "", "", [], {}


def _format_done_row(
    table: str,
    row: Mapping[str, Any],
    *,
    built_at_utc: datetime | None,
    partial_build: bool = False,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    event_names: Mapping[int, str],
    ittf_names: Mapping[str, str],
    source_player_names: Mapping[tuple[str, str], str],
) -> DoneRowView:
    status = str(row.get("status") or "active")
    raw_updated = row.get("updated_at")
    updated_utc: datetime | None = None
    if isinstance(raw_updated, datetime):
        updated_utc = (
            raw_updated.astimezone(UTC)
            if raw_updated.tzinfo
            else raw_updated.replace(tzinfo=UTC)
        )

    if status != "active":
        applied_state = "reverted"
    elif built_at_utc is None or updated_utc is None:
        applied_state = "unknown"
    elif updated_utc > built_at_utc:
        applied_state = "pending_rebuild"
    elif partial_build:
        applied_state = "partial_build"
    else:
        applied_state = "applied"

    if table in {"player_identity", "player_profile", "wtt_player_alias"}:
        (
            key_summary,
            context_label,
            value_parts,
            raw_fields,
            unfetched_wtt_id,
        ) = _format_player_done_details(
            table,
            row,
            status=status,
            unfetched_wtt_ids=unfetched_wtt_ids,
            ittf_names=ittf_names,
            source_player_names=source_player_names,
        )
    else:
        unfetched_wtt_id = ""
        (
            key_summary,
            context_label,
            value_parts,
            raw_fields,
        ) = _format_match_or_sponsor_done_details(
            table,
            row,
            event_names=event_names,
            ittf_names=ittf_names,
        )

    return DoneRowView(
        table_name=table,
        table_label=TABLE_LABELS.get(table, table),
        correction_id=int(row["correction_id"]),
        status=status,
        applied_state=applied_state,
        key_summary=key_summary,
        context_label=context_label,
        value_summary="; ".join(value_parts) if value_parts else "-",
        note=str(row.get("note") or ""),
        updated_at=(updated_utc.strftime("%Y-%m-%d %H:%M UTC") if updated_utc else "-"),
        updated_at_sort=updated_utc.timestamp() if updated_utc else 0.0,
        raw_fields=raw_fields,
        unfetched_wtt_id=unfetched_wtt_id,
    )


def _is_row_in_partial_build(
    tbl_name: str,
    rec: Mapping[str, Any],
    *,
    last_run_was_partial: bool,
    uncovered_sources: frozenset[str],
) -> bool:
    if not last_run_was_partial:
        return False
    if tbl_name in _WTT_ONLY_DONE_TABLES:
        return "wtt" in uncovered_sources
    if tbl_name in {"league_match_score", "dismissal", "player_identity"}:
        src_val = str(rec.get("source_system") or "").lower()
        return src_val in uncovered_sources or (
            tbl_name == "player_identity" and "wtt" in uncovered_sources
        )
    if tbl_name == "player_profile":
        src_val = (
            "wtt"
            if rec.get("ittf_id") is not None
            else str(rec.get("source_system") or "").lower()
        )
        return src_val in uncovered_sources
    return False


def fetch_done_page(
    conn: Connection[Any],
    *,
    built_at_utc: datetime | None,
    last_run_was_partial: bool = False,
    uncovered_sources: frozenset[str] = frozenset(),
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    table: str = "all",
    status: str = "active",
    query: str = "",
    page: int = 1,
    page_size: int = 50,
) -> DonePageData:
    """Fetch filtered, searchable, paginated corrections history."""
    selected_table = table if table in TABLE_SPECS else "all"
    selected_status = status if status in {"active", "reverted", "all"} else "active"
    cleaned_query = query.strip()
    query_lower = cleaned_query.lower()
    id_match = _FIX_ID_QUERY_RE.fullmatch(cleaned_query)
    id_query = int(id_match.group(1)) if id_match else None

    event_names, ittf_names, source_player_names = _enrich_done_lookups(conn)
    counts_by_table: dict[str, int] = dict.fromkeys(CORRECTION_TABLES, 0)
    all_views: list[DoneRowView] = []

    target_tables = CORRECTION_TABLES if selected_table == "all" else (selected_table,)
    status_arg: str | None = None if selected_status == "all" else selected_status

    for tbl in CORRECTION_TABLES:
        if not _regclass_exists(conn, f"corrections.{tbl}"):
            continue
        with _readonly_scope(conn):
            rows = list_corrections(conn, tbl, status=status_arg)
        views = [
            _format_done_row(
                tbl,
                r,
                built_at_utc=built_at_utc,
                partial_build=_is_row_in_partial_build(
                    tbl,
                    r,
                    last_run_was_partial=last_run_was_partial,
                    uncovered_sources=uncovered_sources,
                ),
                unfetched_wtt_ids=unfetched_wtt_ids,
                event_names=event_names,
                ittf_names=ittf_names,
                source_player_names=source_player_names,
            )
            for r in rows
        ]
        if query_lower:
            filtered_views: list[DoneRowView] = []
            for v in views:
                # Never match player_profile search against exact DOB values.
                searchable_val = (
                    " ".join(
                        v.raw_fields.get(k, "")
                        for k in ("hand", "grip", "style", "country_code")
                        if v.raw_fields.get(k)
                    ).lower()
                    if v.table_name == "player_profile"
                    else v.value_summary.lower()
                )
                if id_query is not None:
                    if v.correction_id == id_query:
                        filtered_views.append(v)
                    continue
                if (
                    query_lower in v.key_summary.lower()
                    or query_lower in v.context_label.lower()
                    or query_lower in searchable_val
                    or query_lower in v.note.lower()
                    or query_lower in v.table_label.lower()
                ):
                    filtered_views.append(v)
            views = filtered_views
        counts_by_table[tbl] = len(views)
        if tbl in target_tables:
            all_views.extend(views)

    all_views.sort(
        key=lambda v: (v.updated_at_sort, v.correction_id),
        reverse=True,
    )
    total_matching = len(all_views)
    total_pages = max(1, (total_matching + page_size - 1) // page_size)
    safe_page = max(1, min(page, total_pages))
    start = (safe_page - 1) * page_size
    page_rows = all_views[start : start + page_size]

    return DonePageData(
        selected_table=selected_table,
        selected_status=selected_status,
        query=cleaned_query,
        page=safe_page,
        page_size=page_size,
        total_matching=total_matching,
        total_pages=total_pages,
        rows=tuple(page_rows),
        counts_by_table=counts_by_table,
    )


def _safe_log_val(key: str, val: Any) -> str:
    if _is_sensitive_column(key):
        return "[redacted]" if val is not None else ""
    if val is None:
        return ""
    return str(val)


def _compute_log_diffs(
    before_row: Any,
    after_row: Any,
) -> tuple[LogDiffItem, ...]:
    before = before_row if isinstance(before_row, Mapping) else {}
    after = after_row if isinstance(after_row, Mapping) else {}
    all_keys = [
        k
        for k in dict.fromkeys((*before.keys(), *after.keys()))
        if k not in _LOG_SKIP_DIFF_COLS
    ]
    diffs: list[LogDiffItem] = []
    for key in all_keys:
        b_val = _safe_log_val(key, before.get(key))
        a_val = _safe_log_val(key, after.get(key))
        if b_val == a_val:
            continue
        if key == "status":
            if not before:
                continue
            b_val = _LOG_STATUS_WORDS.get(b_val, b_val)
            a_val = _LOG_STATUS_WORDS.get(a_val, a_val)
        diffs.append(LogDiffItem(field=key, before=b_val, after=a_val))
    return tuple(diffs)


def fetch_log_page(
    conn: Connection[Any],
    *,
    table: str = "all",
    action: str = "all",
    page: int = 1,
    page_size: int = 50,
) -> LogPageData:
    """Fetch filtered, paginated DOB-redacted ``corrections.change_log`` rows."""
    selected_table = table if table in _LOG_ALLOWED_TABLES else "all"
    selected_action = action if action in _LOG_ALLOWED_ACTIONS else "all"
    if not _regclass_exists(conn, "corrections.change_log"):
        return LogPageData(
            selected_table=selected_table,
            selected_action=selected_action,
            page=1,
            page_size=page_size,
            total_matching=0,
            total_pages=1,
            entries=(),
        )

    where_clauses: list[sql.Composable] = []
    params: list[Any] = []
    if selected_table != "all":
        where_clauses.append(sql.SQL("table_name = %s"))
        params.append(selected_table)
    if selected_action != "all":
        where_clauses.append(sql.SQL("action = %s"))
        params.append(selected_action)

    where_sql = (
        sql.SQL("WHERE ") + sql.SQL(" AND ").join(where_clauses)
        if where_clauses
        else sql.SQL("")
    )
    cnt_rows = _run_readonly_query(
        conn,
        sql.SQL("SELECT COUNT(*) AS n FROM corrections.change_log {w};").format(
            w=where_sql
        ),
        params,
    )
    total = int(cnt_rows[0]["n"]) if cnt_rows else 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    safe_page = max(1, min(page, total_pages))
    offset = (safe_page - 1) * page_size

    raw_entries = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT
                log_id,
                table_name,
                correction_id,
                action,
                row_key,
                before_row,
                after_row,
                note,
                changed_at
            FROM corrections.change_log
            {w}
            ORDER BY log_id DESC
            LIMIT %s OFFSET %s;
            """
        ).format(w=where_sql),
        [*params, page_size, offset],
    )
    entries: list[LogEntryView] = []
    for r in raw_entries:
        ts = r.get("changed_at")
        ts_str = (
            ts.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            if isinstance(ts, datetime)
            else "-"
        )
        tname = str(r["table_name"])
        raw_cid = r.get("correction_id")
        entries.append(
            LogEntryView(
                log_id=int(r["log_id"]),
                logged_at=ts_str,
                table_name=tname,
                table_label=TABLE_LABELS.get(tname, tname),
                row_id=int(raw_cid) if raw_cid is not None else None,
                row_key=str(r.get("row_key") or ""),
                action=str(r["action"]),
                note=str(r.get("note") or ""),
                diffs=_compute_log_diffs(r.get("before_row"), r.get("after_row")),
            )
        )

    return LogPageData(
        selected_table=selected_table,
        selected_action=selected_action,
        page=safe_page,
        page_size=page_size,
        total_matching=total,
        total_pages=total_pages,
        entries=tuple(entries),
    )
