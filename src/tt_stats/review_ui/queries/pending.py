"""Identity, score-warning, and pipeline-health orchestration for To Fix.

What this file owns:
- Builds `PendingDashboard` (`fetch_pending_dashboard`), the read-only payload
  powering the main `To fix` tab (`GET /`).
- Runs compiled dbt identity candidate tests (WTT, cross-league, intra-league)
  and score/format warning tests (`meta.review_ui.tab == "scores"`), enriching
  every row with any already-saved `corrections.*` override or dismissal.
- Optionally queries `ingest_*.ingest_runs` failures and stuck live matches
  when `section=health` is open (`include_health=True`), keeping default page
  loads fast.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

from tt_stats.core.logging_config import get_logger
from tt_stats.corrections.repository import list_corrections
from tt_stats.health_report import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_RUN_RESULTS_PATH,
    DbtResultItem,
    DbtRunSummary,
    FailedFetch,
    LiveMatch,
    _clean_readonly_select,
    _fetch_active_failures,
    _fetch_live_matches,
)
from tt_stats.players.identity_review import (
    _build_cross_league_review_row,
    _build_intra_league_review_row,
    _build_override_ref_sets,
    _build_wtt_review_row,
    _classify_override_row,
    _fetch_league_player_enrichment,
    _read_overrides_from_db,
)
from tt_stats.review_ui.queries.build_status import BuildError, load_build_errors
from tt_stats.review_ui.queries.common import (
    _SAFE_IDENT_RE,
    _SCORE_WARNING_ROW_CAP,
    _annotate_wtt_target_profile,
    _format_identity_saved_badge,
    _format_league_score_summary,
    _format_wtt_score_summary,
    _identity_has_mart_excluded,
    _readonly_scope,
    _regclass_exists,
    _run_readonly_query,
    format_source_label,
)
from tt_stats.review_ui.queries.metadata import (
    DiscoveredLeagueScoreConfig,
    ReviewMetadata,
    _cached_dbt_run_results,
    _cached_identity_warning_queries,
)
from tt_stats.review_ui.queries.pending_profiles import (
    PROFILE_FILTERS,
    PendingProfileItem,
    PendingSponsorItem,
    ProfileQueueCounts,
    WttDuplicatePairView,
    _fetch_pending_profiles,
    _fetch_pending_sponsors,
    _fetch_wtt_duplicate_candidates,
    _missing_sponsor_relations,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ScoreWarningGroup:
    """One live score/format warning test group on the To Fix page."""

    node_name: str
    check_name: str
    source_system: str
    source_label: str
    description: str
    key_columns: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    row_meta: tuple[dict[str, Any], ...] = ()
    truncated: bool = False
    error: str | None = None

    @property
    def pending_count(self) -> int:
        if not self.row_meta:
            return len(self.rows)
        return sum(1 for m in self.row_meta if not m.get("saved_correction_id"))

    @property
    def saved_count(self) -> int:
        return sum(1 for m in self.row_meta if m.get("saved_correction_id"))


@dataclass(frozen=True, slots=True)
class PendingDashboard:
    """Complete read-only payload for the To Fix tab."""

    identity_wtt: tuple[dict[str, str], ...]
    identity_cross_league: tuple[dict[str, str], ...]
    identity_intra_league: tuple[dict[str, str], ...]
    unmatched_anchors_count: int
    identity_error: str | None
    score_groups: tuple[ScoreWarningGroup, ...]
    pending_sponsors: tuple[PendingSponsorItem, ...]
    pending_profiles: tuple[PendingProfileItem, ...]
    pending_profiles_total: int
    active_failures: tuple[FailedFetch, ...]
    live_matches: tuple[LiveMatch, ...]
    other_dbt_warnings: tuple[DbtResultItem, ...]
    dbt_summary: DbtRunSummary
    sponsors_error: str | None = None
    health_checked: bool = True
    profile_counts: ProfileQueueCounts = field(default_factory=ProfileQueueCounts)
    profile_filter: str = "all"
    profile_include_unrated: bool = False
    build_errors: tuple[BuildError, ...] = ()
    wtt_duplicates: tuple[WttDuplicatePairView, ...] = ()
    wtt_duplicates_error: str | None = None

    @property
    def wtt_duplicates_count(self) -> int:
        return len(self.wtt_duplicates)

    @property
    def score_error_count(self) -> int:
        """Score checks that could not run (their 0 rows are not real)."""
        return sum(1 for g in self.score_groups if g.error)

    @property
    def identity_count(self) -> int:
        return sum(
            1
            for r in (
                *self.identity_wtt,
                *self.identity_cross_league,
                *self.identity_intra_league,
            )
            if not r.get("saved_correction_id")
        )

    @property
    def identity_saved_count(self) -> int:
        return sum(
            1
            for r in (
                *self.identity_wtt,
                *self.identity_cross_league,
                *self.identity_intra_league,
            )
            if r.get("saved_correction_id")
        )

    @property
    def scores_count(self) -> int:
        return sum(g.pending_count for g in self.score_groups)

    @property
    def scores_saved_count(self) -> int:
        return sum(g.saved_count for g in self.score_groups)

    @property
    def sponsors_count(self) -> int:
        return len(self.pending_sponsors)

    @property
    def profiles_saved_count(self) -> int:
        return sum(1 for p in self.pending_profiles if p.active_profile_needs_rebuild)

    @property
    def health_count(self) -> int:
        return (
            len(self.active_failures)
            + len(self.live_matches)
            + len(self.other_dbt_warnings)
        )

    @property
    def actionable_total(self) -> int:
        return self.identity_count + self.scores_count + self.sponsors_count


def _discover_ingest_schemas(conn: Connection[Any]) -> list[tuple[str, str]]:
    """Discover all ``ingest_*`` schemas containing an ``ingest_runs`` table."""
    rows = _run_readonly_query(
        conn,
        """
        SELECT table_schema
        FROM information_schema.tables
        WHERE table_schema LIKE 'ingest\\_%' ESCAPE '\\'
          AND table_name = 'ingest_runs'
        ORDER BY table_schema ASC;
        """,
    )
    discovered: list[tuple[str, str]] = []
    for r in rows:
        schema = str(r["table_schema"])
        src = schema.removeprefix("ingest_")
        discovered.append((format_source_label(src), schema))
    return discovered


def _side_names_sql(side: str, columns: set[str]) -> sql.Composable:
    """Return SQL for one side's player names ('A' or 'A / B'), or NULL."""
    parts: list[sql.Composable] = []
    for n in (1, 2):
        for col in (f"{side}_player_{n}_name", f"{side}_player_{n}_name_ja"):
            if col in columns:
                parts.append(
                    sql.SQL("NULLIF(TRIM({c}::text), '')").format(c=sql.Identifier(col))
                )
                break
    if not parts:
        return sql.SQL("NULL::text")
    return sql.SQL("NULLIF(CONCAT_WS(' / ', {p}), '')").format(
        p=sql.SQL(", ").join(parts)
    )


def _fetch_rubber_context(
    conn: Connection[Any],
    cfg: DiscoveredLeagueScoreConfig | None,
    rubber_ids: Sequence[str],
) -> dict[str, tuple[str, str, bool]]:
    """Batch-fetch ``rubber_id -> (discipline, 'home v away', is_cross_gender)``."""
    if not rubber_ids or cfg is None:
        return {}
    if not (
        _SAFE_IDENT_RE.match(cfg.staging_schema)
        and _SAFE_IDENT_RE.match(cfg.staging_rubbers_model)
    ):
        return {}
    qualified = f"{cfg.staging_schema}.{cfg.staging_rubbers_model}"
    if not _regclass_exists(conn, qualified):
        return {}
    columns = {
        str(r["column_name"])
        for r in _run_readonly_query(
            conn,
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s;",
            (cfg.staging_schema, cfg.staging_rubbers_model),
        )
    }
    rows = _run_readonly_query(
        conn,
        sql.SQL(
            "SELECT rubber_id::text AS rid, {disc} AS disc, "
            "{home} AS home, {away} AS away, {xg} AS is_xg "
            "FROM {tbl} WHERE rubber_id::text = ANY(%s);"
        ).format(
            disc=(
                sql.SQL("COALESCE(discipline::text, '')")
                if "discipline" in columns
                else sql.SQL("''")
            ),
            home=_side_names_sql("home", columns),
            away=_side_names_sql("away", columns),
            xg=(
                sql.SQL("COALESCE(is_cross_gender, FALSE)")
                if cfg.exclude_cross_gender and "is_cross_gender" in columns
                else sql.SQL("FALSE")
            ),
            tbl=sql.Identifier(cfg.staging_schema, cfg.staging_rubbers_model),
        ),
        (list(rubber_ids),),
    )
    out: dict[str, tuple[str, str, bool]] = {}
    for r in rows:
        home = str(r.get("home") or "")
        away = str(r.get("away") or "")
        players = f"{home or '?'} v {away or '?'}" if (home or away) else ""
        out[str(r["rid"])] = (
            str(r["disc"]).strip().lower(),
            players,
            bool(r.get("is_xg")),
        )
    return out


def _league_score_clears_warning(
    check_name: str,
    lg_rec: Mapping[str, Any],
) -> bool:
    """Return True only when an active league override clears the dbt check."""
    cname = check_name.strip().lower()
    rc = str(lg_rec.get("result_code") or "").strip().upper()
    if cname == "non_standard_set_scores":
        return lg_rec.get("results_game_scores") is not None or rc in {
            "WO",
            "RET",
            "INJ",
            "DSQ",
            "DNS",
            "NO_SCORE",
        }
    if cname == "senior_singles_suspected_defaults":
        return rc in {"WO", "RET", "INJ", "DSQ", "DNS", "NO_SCORE", "DRAW"}
    return True


def _active_override_kind(rec: Mapping[str, Any]) -> str:
    return _classify_override_row(
        {
            "source_system": str(rec.get("source_system") or ""),
            "source_player_id": str(rec.get("source_player_id") or ""),
            "target_ittf_id": str(rec.get("target_ittf_id") or ""),
            "target_source_system": str(rec.get("target_source_system") or ""),
            "target_source_player_id": str(rec.get("target_source_player_id") or ""),
        }
    )


def _load_active_identity_state(
    conn: Connection[Any],
) -> tuple[
    dict[tuple[str, str], dict[str, Any]],
    dict[tuple[str, str, str], dict[str, Any]],
    dict[tuple[str, str], dict[str, Any]],
]:
    active_pi_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    active_merges_by_pair: dict[tuple[str, str, str], dict[str, Any]] = {}
    active_dup_dismissals: dict[tuple[str, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.player_identity"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "player_identity", status="active"):
                src_s = str(rec.get("source_system") or "").lower()
                src_p = str(rec.get("source_player_id") or "")
                if src_s and src_p:
                    active_pi_by_key[(src_s, src_p)] = rec
                tgt_s = str(rec.get("target_source_system") or "").lower()
                tgt_p = str(rec.get("target_source_player_id") or "")
                if src_s and tgt_s == src_s and src_p and tgt_p:
                    a, b = sorted((src_p, tgt_p))
                    active_merges_by_pair[(src_s, a, b)] = rec
    if _regclass_exists(conn, "corrections.dismissal"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "dismissal", status="active"):
                if rec.get("check_name") == "players_possible_duplicates":
                    src_s = str(rec.get("source_system") or "").lower()
                    ikey = str(rec.get("item_key") or "")
                    if src_s and ikey:
                        active_dup_dismissals[(src_s, ikey)] = rec
    return active_pi_by_key, active_merges_by_pair, active_dup_dismissals


def _run_identity_warning_queries(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    manifest_path: Path,
    handled_warning_nodes: set[str],
) -> tuple[
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
    str | None,
]:
    wtt_rows: list[dict[str, str]] = []
    cross_rows: list[dict[str, str]] = []
    intra_rows: list[dict[str, str]] = []
    if not metadata.manifest_available:
        return wtt_rows, cross_rows, intra_rows, metadata.error

    try:
        specs = _cached_identity_warning_queries(manifest_path)
        if _regclass_exists(conn, "corrections.player_identity"):
            with _readonly_scope(conn):
                existing_ov = _read_overrides_from_db(conn)
        else:
            existing_ov = []
        ov_sources, ov_targets = _build_override_ref_sets(existing_ov)
        for spec in specs:
            handled_warning_nodes.add(spec.node_name)
            cleaned = _clean_readonly_select(spec.sql_text)
            if cleaned is None:
                continue
            raw_rows = _run_readonly_query(
                conn,
                sql.SQL(
                    "SELECT * FROM (\n{subquery}\n) AS _review_id LIMIT {lim};"
                ).format(
                    subquery=sql.SQL(cleaned),
                    lim=sql.Literal(_SCORE_WARNING_ROW_CAP + 1),
                ),
            )[:_SCORE_WARNING_ROW_CAP]
            if spec.review_type == "wtt_match":
                wtt_rows.extend(_build_wtt_review_row(r) for r in raw_rows)
            elif spec.review_type == "cross_league_match":
                cross_rows.extend(_build_cross_league_review_row(r) for r in raw_rows)
            elif spec.review_type == "intra_league_dup" and spec.league:
                pids = sorted(
                    {
                        str(r.get("player_1_id") or "").strip()
                        for r in raw_rows
                        if str(r.get("player_1_id") or "").strip()
                    }
                    | {
                        str(r.get("player_2_id") or "").strip()
                        for r in raw_rows
                        if str(r.get("player_2_id") or "").strip()
                    }
                )
                with _readonly_scope(conn):
                    profiles = _fetch_league_player_enrichment(conn, spec.league, pids)
                intra_rows.extend(
                    _build_intra_league_review_row(
                        spec.league, r, profiles, ov_sources, ov_targets
                    )
                    for r in raw_rows
                )
    except Exception as exc:
        logger.warning("Failed to run identity warning queries: %s", type(exc).__name__)
        return (
            wtt_rows,
            cross_rows,
            intra_rows,
            (
                "Identity checks could not run, so pairs to review may be "
                "missing here. Rebuild dbt, then reload this page."
            ),
        )
    return wtt_rows, cross_rows, intra_rows, None


def _annotate_identity_candidates(
    conn: Connection[Any],
    *,
    wtt_rows: list[dict[str, str]],
    cross_rows: list[dict[str, str]],
    intra_rows: list[dict[str, str]],
    active_pi_by_key: Mapping[tuple[str, str], Mapping[str, Any]],
    active_merges_by_pair: Mapping[tuple[str, str, str], Mapping[str, Any]],
    active_dup_dismissals: Mapping[tuple[str, str], Mapping[str, Any]],
    unfetched_wtt_ids: frozenset[str],
) -> None:
    _annotate_wtt_target_profile(conn, wtt_rows)
    for r in (*cross_rows, *intra_rows):
        r.setdefault("target_gender", r.get("gender", ""))

    wtt_counts: dict[tuple[str, str], int] = {}
    for r in wtt_rows:
        k = (r["source_system"].lower(), r["source_id"])
        wtt_counts[k] = wtt_counts.get(k, 0) + 1
    for r in wtt_rows:
        k = (r["source_system"].lower(), r["source_id"])
        r["sibling_count"] = str(wtt_counts.get(k, 1))
        active = active_pi_by_key.get(k)
        saved_id = ""
        saved_summary = ""
        saved_unfetched = ""
        if active is not None:
            active_kind = _active_override_kind(active)
            if active_kind in (
                "wtt_link",
                "wtt_block",
                "dual_block",
                "cross_link",
                "intra_merge",
            ):
                saved_id = str(active["correction_id"])
                saved_summary = _format_identity_saved_badge(active)
                if (
                    active_kind == "wtt_link"
                    and str(active.get("target_ittf_id") or "") in unfetched_wtt_ids
                ):
                    saved_unfetched = str(active.get("target_ittf_id") or "")
        r["saved_correction_id"] = saved_id
        r["saved_table"] = "player_identity" if saved_id else ""
        r["saved_summary"] = saved_summary
        r["saved_unfetched"] = saved_unfetched

    cross_counts: dict[tuple[str, str], int] = {}
    for r in cross_rows:
        if r.get("suggested_action") == "link_lower_to_higher":
            k = (r["source_system"].lower(), r["source_id"])
            cross_counts[k] = cross_counts.get(k, 0) + 1
    for r in cross_rows:
        k = (r["source_system"].lower(), r["source_id"])
        r["sibling_count"] = str(cross_counts.get(k, 1))
        active = active_pi_by_key.get(k)
        saved_id = ""
        saved_summary = ""
        saved_unfetched = ""
        sugg = r.get("suggested_action") or ""
        if active is not None:
            active_kind = _active_override_kind(active)
            if sugg in ("set_target_ittf_id_on_lower", "set_target_ittf_id_on_higher"):
                resolved = active_kind in (
                    "wtt_link",
                    "wtt_block",
                    "dual_block",
                    "intra_merge",
                )
            else:
                resolved = active_kind in (
                    "cross_link",
                    "cross_block",
                    "dual_block",
                    "wtt_link",
                    "intra_merge",
                )
            if resolved:
                saved_id = str(active["correction_id"])
                saved_summary = _format_identity_saved_badge(active)
                if (
                    active_kind == "wtt_link"
                    and str(active.get("target_ittf_id") or "") in unfetched_wtt_ids
                ):
                    saved_unfetched = str(active.get("target_ittf_id") or "")
        if not saved_id and sugg == "link_lower_to_higher":
            tgt_k = (r["target_system"].lower(), r["target_id"])
            tgt_active = active_pi_by_key.get(tgt_k)
            if tgt_active is not None and _active_override_kind(tgt_active) in (
                "cross_block",
                "dual_block",
                "intra_merge",
            ):
                saved_id = str(tgt_active["correction_id"])
                saved_summary = _format_identity_saved_badge(tgt_active)
        r["saved_correction_id"] = saved_id
        r["saved_table"] = "player_identity" if saved_id else ""
        r["saved_summary"] = saved_summary
        r["saved_unfetched"] = saved_unfetched

    for r in intra_rows:
        lg = r["source_system"].lower()
        p1, p2 = sorted((r["source_id"], r["target_id"]))
        pair_key = f"{p1}|{p2}"
        merged = active_merges_by_pair.get((lg, p1, p2))
        dismissed = active_dup_dismissals.get((lg, pair_key))
        if merged is not None:
            r["saved_correction_id"] = str(merged["correction_id"])
            r["saved_table"] = "player_identity"
            r["saved_summary"] = (
                f"merged {merged['source_player_id']} -> "
                f"{merged['target_source_player_id']}"
            )
        elif dismissed is not None:
            r["saved_correction_id"] = str(dismissed["correction_id"])
            r["saved_table"] = "dismissal"
            r["saved_summary"] = "dismissed as distinct"
        else:
            r["saved_correction_id"] = ""
            r["saved_table"] = ""
            r["saved_summary"] = ""
        r["saved_unfetched"] = ""
        r["sibling_count"] = "1"


def _count_unmatched_anchors(conn: Connection[Any]) -> int:
    if not _regclass_exists(conn, "intermediate.int_player_identity"):
        return 0
    excl_filter = (
        sql.SQL("AND NOT COALESCE(is_mart_excluded, FALSE)")
        if _identity_has_mart_excluded(conn)
        else sql.SQL("")
    )
    cnt = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT COUNT(DISTINCT (anchor_source_system, anchor_source_player_id))
                AS n
            FROM intermediate.int_player_identity
            WHERE ittf_id IS NULL
              AND NOT is_wtt_blocked
              {excl_filter};
            """
        ).format(excl_filter=excl_filter),
    )
    return int(cnt[0]["n"]) if cnt else 0


def _fetch_score_warning_groups(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    handled_warning_nodes: set[str],
) -> list[ScoreWarningGroup]:
    active_league_scores: dict[tuple[str, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.league_match_score"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "league_match_score", status="active"):
                active_league_scores[
                    (
                        str(rec.get("source_system") or "").lower(),
                        str(rec.get("match_key") or ""),
                    )
                ] = rec
    active_wtt_scores: dict[tuple[int, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.wtt_match_score"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "wtt_match_score", status="active"):
                active_wtt_scores[
                    (int(rec["event_id"]), str(rec.get("document_code") or ""))
                ] = rec
    active_score_dismissals: dict[tuple[str, str, str], dict[str, Any]] = {}
    if _regclass_exists(conn, "corrections.dismissal"):
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "dismissal", status="active"):
                active_score_dismissals[
                    (
                        str(rec.get("check_name") or "").lower(),
                        str(rec.get("source_system") or "").lower(),
                        str(rec.get("item_key") or ""),
                    )
                ] = rec

    league_cfg_by_name = {c.league: c for c in metadata.league_score_configs}
    score_groups: list[ScoreWarningGroup] = []
    for test in metadata.warning_tests:
        if test.tab != "scores":
            continue
        handled_warning_nodes.add(test.node_name)
        cleaned = _clean_readonly_select(test.sql_text)
        if cleaned is None:
            continue
        try:
            capped_sql = sql.SQL(
                "SELECT * FROM (\n{subquery}\n) AS _review_warn LIMIT {lim};"
            ).format(
                subquery=sql.SQL(cleaned),
                lim=sql.Literal(_SCORE_WARNING_ROW_CAP + 1),
            )
            res_rows = _run_readonly_query(conn, capped_sql)
            truncated = len(res_rows) > _SCORE_WARNING_ROW_CAP
            if truncated:
                res_rows = res_rows[:_SCORE_WARNING_ROW_CAP]
            cols = tuple(str(k) for k in res_rows[0]) if res_rows else ()

            lcfg = league_cfg_by_name.get(test.source_system)
            rids = sorted(
                {
                    str(r.get("rubber_id") or "").strip()
                    for r in res_rows
                    if str(r.get("rubber_id") or "").strip()
                }
            )
            rubber_ctx = _fetch_rubber_context(conn, lcfg, rids)

            meta_list: list[dict[str, Any]] = []
            for row in res_rows:
                key_parts = [
                    str(row.get(k)).strip()
                    for k in test.key_columns
                    if row.get(k) is not None and str(row.get(k)).strip() != ""
                ]
                item_key = "|".join(key_parts)
                mkey = str(
                    row.get("rubber_id") or row.get("document_code") or ""
                ).strip()
                raw_ev_id = (
                    row.get("event_id")
                    if row.get("event_id") is not None
                    else row.get("source_event_id")
                )
                ev_id_str = str(raw_ev_id).strip() if raw_ev_id is not None else ""
                disc, players, is_xg = rubber_ctx.get(mkey, ("", "", False))

                if test.source_system == "wtt":
                    can_override = bool(ev_id_str and mkey)
                elif lcfg is not None:
                    can_override = (
                        bool(mkey)
                        and (not disc or disc == "singles")
                        and not (lcfg.exclude_cross_gender and is_xg)
                    )
                else:
                    can_override = bool(mkey) and (not disc or disc == "singles")

                saved_cid = ""
                saved_tbl = ""
                saved_sum = ""
                existing_override_summary = ""
                existing_result_code = ""
                existing_overall_scores = ""
                existing_results_game_scores = ""
                existing_note = ""

                dis_rec = active_score_dismissals.get(
                    (test.check_name.lower(), test.source_system.lower(), item_key)
                )
                lg_rec = (
                    active_league_scores.get((test.source_system.lower(), mkey))
                    if (test.source_system != "wtt" and mkey)
                    else None
                )
                wtt_rec = (
                    active_wtt_scores.get((int(ev_id_str), mkey))
                    if (test.source_system == "wtt" and ev_id_str.isdigit() and mkey)
                    else None
                )

                if lg_rec is not None:
                    existing_override_summary = _format_league_score_summary(lg_rec)
                    existing_result_code = str(lg_rec.get("result_code") or "")
                    existing_overall_scores = str(lg_rec.get("overall_scores") or "")
                    existing_results_game_scores = str(
                        lg_rec.get("results_game_scores") or ""
                    )
                    existing_note = str(lg_rec.get("note") or "")
                elif wtt_rec is not None:
                    existing_override_summary = _format_wtt_score_summary(wtt_rec)
                    existing_overall_scores = str(wtt_rec.get("overall_scores") or "")
                    existing_results_game_scores = str(
                        wtt_rec.get("results_game_scores") or ""
                    )
                    existing_note = str(wtt_rec.get("note") or "")

                if dis_rec is not None:
                    saved_cid = str(dis_rec["correction_id"])
                    saved_tbl = "dismissal"
                    saved_sum = "dismissed"
                elif lg_rec is not None and _league_score_clears_warning(
                    test.check_name, lg_rec
                ):
                    saved_cid = str(lg_rec["correction_id"])
                    saved_tbl = "league_match_score"
                    saved_sum = existing_override_summary
                elif wtt_rec is not None:
                    saved_cid = str(wtt_rec["correction_id"])
                    saved_tbl = "wtt_match_score"
                    saved_sum = existing_override_summary

                meta_list.append(
                    {
                        "item_key": item_key,
                        "match_key": mkey,
                        "event_id": ev_id_str,
                        "discipline": disc,
                        "players": players,
                        "can_override_score": can_override,
                        "saved_correction_id": saved_cid,
                        "saved_table": saved_tbl,
                        "saved_summary": saved_sum,
                        "existing_override_summary": existing_override_summary,
                        "existing_result_code": existing_result_code,
                        "existing_overall_scores": existing_overall_scores,
                        "existing_results_game_scores": existing_results_game_scores,
                        "existing_note": existing_note,
                    }
                )

            score_groups.append(
                ScoreWarningGroup(
                    node_name=test.node_name,
                    check_name=test.check_name,
                    source_system=test.source_system,
                    source_label=format_source_label(test.source_system),
                    description=test.description,
                    key_columns=test.key_columns,
                    columns=cols,
                    rows=tuple(res_rows),
                    row_meta=tuple(meta_list),
                    truncated=truncated,
                )
            )
        except Exception as exc:
            logger.warning(
                "Score warning query %s failed: %s",
                test.node_name,
                type(exc).__name__,
            )
            score_groups.append(
                ScoreWarningGroup(
                    node_name=test.node_name,
                    check_name=test.check_name,
                    source_system=test.source_system,
                    source_label=format_source_label(test.source_system),
                    description=test.description,
                    key_columns=test.key_columns,
                    columns=(),
                    rows=(),
                    error="Query unavailable until dbt models are built.",
                )
            )
    return score_groups


def _fetch_pipeline_health(
    conn: Connection[Any],
) -> tuple[list[FailedFetch], list[LiveMatch]]:
    """Query active scrape failures and live matches across all ingest schemas.

    Resolves `_fetch_active_failures` and `_fetch_live_matches` dynamically via
    `tt_stats.review_ui.data` in `sys.modules` so tests monkeypatching the
    `review_data` facade continue to intercept both calls.
    """
    data_mod = sys.modules.get("tt_stats.review_ui.data")
    active_failures_fn = getattr(
        data_mod, "_fetch_active_failures", _fetch_active_failures
    )
    live_matches_fn = getattr(data_mod, "_fetch_live_matches", _fetch_live_matches)
    active_failures: list[FailedFetch] = []
    ingest_schemas = _discover_ingest_schemas(conn)
    with _readonly_scope(conn):
        for label, schema in ingest_schemas:
            src_failures, _ = active_failures_fn(conn, label, schema)
            active_failures.extend(src_failures)
        live_matches = list(live_matches_fn(conn))
    return active_failures, live_matches


def fetch_pending_dashboard(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    run_results_path: Path = DEFAULT_RUN_RESULTS_PATH,
    built_at_utc: datetime | None = None,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    include_health: bool = True,
    profile_filter: str = "all",
    include_unrated_profiles: bool = False,
) -> PendingDashboard:
    """Query all live pending items and read-only health warnings."""
    handled_warning_nodes: set[str] = set()
    (
        active_pi_by_key,
        active_merges_by_pair,
        active_dup_dismissals,
    ) = _load_active_identity_state(conn)

    wtt_rows, cross_rows, intra_rows, identity_error = _run_identity_warning_queries(
        conn,
        metadata=metadata,
        manifest_path=manifest_path,
        handled_warning_nodes=handled_warning_nodes,
    )
    _annotate_identity_candidates(
        conn,
        wtt_rows=wtt_rows,
        cross_rows=cross_rows,
        intra_rows=intra_rows,
        active_pi_by_key=active_pi_by_key,
        active_merges_by_pair=active_merges_by_pair,
        active_dup_dismissals=active_dup_dismissals,
        unfetched_wtt_ids=unfetched_wtt_ids,
    )
    unmatched_anchors_count = _count_unmatched_anchors(conn)

    score_groups = _fetch_score_warning_groups(
        conn,
        metadata=metadata,
        handled_warning_nodes=handled_warning_nodes,
    )

    pending_sponsors = _fetch_pending_sponsors(conn)
    missing_sponsor_rels = _missing_sponsor_relations(conn)
    sponsors_error = (
        "Sponsors could not be checked because "
        + ", ".join(missing_sponsor_rels)
        + " is missing."
        if missing_sponsor_rels
        else None
    )

    if profile_filter not in PROFILE_FILTERS:
        profile_filter = "all"
    pending_profiles, pending_profiles_total, profile_counts = _fetch_pending_profiles(
        conn,
        built_at_utc=built_at_utc,
        active_pi_by_key=active_pi_by_key,
        unfetched_wtt_ids=unfetched_wtt_ids,
        profile_filter=profile_filter,
        include_unrated=include_unrated_profiles,
        limit=50,
    )

    if include_health:
        active_failures, live_matches = _fetch_pipeline_health(conn)
    else:
        active_failures, live_matches = [], []

    dbt_summary = _cached_dbt_run_results(run_results_path, manifest_path)
    build_errors = load_build_errors(conn, dbt_summary, manifest_path)

    wtt_dups: tuple[WttDuplicatePairView, ...] = ()
    wtt_dups_error: str | None = None
    try:
        wtt_dups = _fetch_wtt_duplicate_candidates(conn)
    except Exception as exc:
        logger.warning(
            "Failed to load WTT duplicate candidates: %s", type(exc).__name__
        )
        wtt_dups_error = (
            f"Could not load WTT duplicate candidates ({type(exc).__name__})."
        )

    other_warnings = [
        item
        for item in dbt_summary.items
        if item.node not in handled_warning_nodes
        and item.node != "assert_wtt_dim_matches_live_count"
        and item.status not in ("fail", "error")
    ]

    return PendingDashboard(
        identity_wtt=tuple(wtt_rows),
        identity_cross_league=tuple(cross_rows),
        identity_intra_league=tuple(intra_rows),
        unmatched_anchors_count=unmatched_anchors_count,
        identity_error=identity_error,
        score_groups=tuple(score_groups),
        pending_sponsors=tuple(pending_sponsors),
        sponsors_error=sponsors_error,
        pending_profiles=tuple(pending_profiles),
        pending_profiles_total=pending_profiles_total,
        active_failures=tuple(active_failures),
        live_matches=tuple(live_matches),
        other_dbt_warnings=tuple(other_warnings),
        build_errors=build_errors,
        wtt_duplicates=wtt_dups,
        wtt_duplicates_error=wtt_dups_error,
        dbt_summary=dbt_summary,
        health_checked=include_health,
        profile_counts=profile_counts,
        profile_filter=profile_filter,
        profile_include_unrated=(
            include_unrated_profiles or not profile_counts.match_counts_available
        ),
    )
