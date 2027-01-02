"""Read-only warehouse search (`/find`) across players, directory, events, and matches.

What this file owns:
- `search_warehouse` and its four scope handlers:
  1. `_search_players`: searches `marts.dim_players` joined with
     `intermediate.int_player_identity` source keys, match counts, and active
     `player_identity` / `player_profile` overrides (with an unmatched-only
     filter for manual WTT triage).
  2. `_search_directory`: searches the 57k-row WTT player directory
     (`staging_wtt.stg_wtt_player_directory`, falling back to raw JSONB in
     `ingest_wtt.player_directory_raw` if dbt has not built staging yet).
  3. `_search_events`: searches `marts.dim_events` by name, ID, or year and
     attaches active `event_sponsor` and `wtt_match_format` overrides.
  4. `_search_matches`: unions `match_sk` hits across `marts.dim_matches`,
     `marts.dim_events`, `marts.fct_senior_singles_matches`, and WTT staging
     match/rubber tables so youth, doubles, and team rubbers are searchable
     alongside rated senior singles, then attaches active score and format
     overrides (preferring match-specific format rules over event-wide rules).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from psycopg import Connection, sql

from tt_stats.corrections.repository import list_corrections
from tt_stats.review_ui.queries.common import (
    _EMPTY_PLAYER_MATCH_COUNTS_SQL,
    _PLAYER_MATCH_COUNTS_SQL,
    _SEARCH_TIMEOUT_MS,
    FALLBACK_REVIEW_SOURCES,
    _escape_like,
    _fetch_player_identity_keys,
    _format_identity_saved_badge,
    _format_league_score_summary,
    _format_profile_override_summary,
    _format_wtt_score_summary,
    _identity_has_mart_excluded,
    _load_active_profile_maps,
    _match_active_profile,
    _profile_key_query,
    _readonly_scope,
    _regclass_exists,
    _run_readonly_query,
)
from tt_stats.review_ui.queries.metadata import ReviewMetadata


@dataclass(frozen=True, slots=True)
class FindPlayerResult:
    """One player hit on the Search tab."""

    player_sk: int
    ittf_id: str
    source_keys: str
    player_name: str
    country_code: str
    gender: str
    dob: str
    hand: str
    grip: str
    style: str
    has_profile_override: bool
    matches_played: int = 0
    anchor_source_system: str = ""
    anchor_source_player_id: str = ""
    is_wtt_blocked: bool = False
    active_identity_id: int | None = None
    active_identity_summary: str = ""
    active_identity_unfetched: str = ""
    active_profile_id: int | None = None
    active_profile_summary: str = ""
    active_profile_key_query: str = ""
    active_profile_key_label: str = ""
    override_dob: str = ""
    override_hand: str = ""
    override_grip: str = ""
    override_style: str = ""
    override_country_code: str = ""
    override_note: str = ""


@dataclass(frozen=True, slots=True)
class FindEventResult:
    """One event hit on the Search tab."""

    source_system: str
    source_event_id: str
    event_name: str
    start_date: str
    event_type: str
    ball_sponsor: str
    table_sponsor: str
    senior_singles_matches: int
    has_sponsor_override: bool
    active_sponsor_id: int | None = None
    active_sponsor_summary: str = ""
    active_table_sponsor: str = ""
    active_ball_sponsor: str = ""
    active_formats: tuple[tuple[int, str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class FindMatchResult:
    """One match or rubber hit on the Search tab (includes youth and doubles)."""

    source_system: str
    source_event_id: str
    match_key: str
    event_or_season: str
    start_date: str
    discipline: str
    is_youth: bool
    players: str
    score: str
    result_status: str
    has_score_override: bool
    has_format_override: bool
    is_team_rubber: bool = False
    round_code: str = ""
    active_score_id: int | None = None
    active_score_table: str = ""
    active_score_summary: str = ""
    active_overall_scores: str = ""
    active_results_game_scores: str = ""
    active_result_code: str = ""
    active_score_note: str = ""
    active_format_id: int | None = None
    active_format_override_id: str = ""
    active_format_summary: str = ""
    active_format_is_event_wide: bool = False


@dataclass(frozen=True, slots=True)
class FindDirectoryResult:
    """One WTT/ITTF player directory hit on the Search tab."""

    ittf_id: str
    player_name: str
    country_code: str
    country_name: str
    gender: str
    dob: str
    hand: str
    grip: str
    in_warehouse: bool = False


@dataclass(frozen=True, slots=True)
class FindPageData:
    """Search results payload for the Search tab (/find)."""

    scope: str
    query: str
    source: str
    available_sources: tuple[str, ...]
    unmatched_only: bool = False
    truncated: bool = False
    players: tuple[FindPlayerResult, ...] = ()
    directory: tuple[FindDirectoryResult, ...] = ()
    events: tuple[FindEventResult, ...] = ()
    matches: tuple[FindMatchResult, ...] = ()
    notice: str | None = None


def _search_directory(
    conn: Connection[Any],
    *,
    cleaned_q: str,
    pattern: str,
    selected_source: str,
    available_sources: tuple[str, ...],
    limit: int,
) -> FindPageData:
    has_stg_dir = _regclass_exists(conn, "staging_wtt.stg_wtt_player_directory")
    has_raw_dir = _regclass_exists(conn, "ingest_wtt.player_directory_raw")
    stg_has_rows = bool(
        has_stg_dir
        and _run_readonly_query(
            conn,
            "SELECT 1 FROM staging_wtt.stg_wtt_player_directory LIMIT 1;",
            timeout_ms=_SEARCH_TIMEOUT_MS,
        )
    )
    raw_has_rows = bool(
        not stg_has_rows
        and has_raw_dir
        and _run_readonly_query(
            conn,
            "SELECT 1 FROM ingest_wtt.player_directory_raw LIMIT 1;",
            timeout_ms=_SEARCH_TIMEOUT_MS,
        )
    )
    if not stg_has_rows and not raw_has_rows:
        return FindPageData(
            scope="directory",
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            notice=(
                "WTT player directory is not loaded yet. Run "
                "`make player-directory-collect` and `make dbt-build`."
            ),
        )

    has_dim_players = _regclass_exists(conn, "marts.dim_players")
    in_wh_sql = (
        sql.SQL(
            "EXISTS (SELECT 1 FROM marts.dim_players AS dp "
            "WHERE dp.ittf_id = d.ittf_id)"
        )
        if has_dim_players
        else sql.SQL("FALSE")
    )
    params = (pattern, pattern, pattern, pattern, cleaned_q, limit + 1)
    if stg_has_rows:
        dir_rows = _run_readonly_query(
            conn,
            sql.SQL(
                """
                SELECT
                    d.ittf_id,
                    COALESCE(d.player_name, '') AS player_name,
                    COALESCE(d.country_code, '') AS country_code,
                    COALESCE(d.country_name, '') AS country_name,
                    COALESCE(d.gender, '') AS gender,
                    d.dob,
                    COALESCE(d.normalized_hand, d.handedness, '') AS hand,
                    COALESCE(d.normalized_grip, d.grip, '') AS grip,
                    {in_wh_sql} AS in_warehouse
                FROM staging_wtt.stg_wtt_player_directory AS d
                WHERE
                    COALESCE(d.player_name, '') ILIKE %s ESCAPE '\\'
                    OR d.ittf_id ILIKE %s ESCAPE '\\'
                    OR COALESCE(d.country_code, '') ILIKE %s ESCAPE '\\'
                    OR COALESCE(d.country_name, '') ILIKE %s ESCAPE '\\'
                ORDER BY
                    (d.ittf_id = %s) DESC,
                    ({in_wh_sql}) DESC,
                    COALESCE(d.player_name, '') ASC,
                    d.player_id ASC
                LIMIT %s;
                """
            ).format(in_wh_sql=in_wh_sql),
            params,
            timeout_ms=_SEARCH_TIMEOUT_MS,
        )
    else:
        dir_rows = _run_readonly_query(
            conn,
            sql.SQL(
                """
                WITH d AS (
                    SELECT
                        r.player_id,
                        r.player_id::text AS ittf_id,
                        NULLIF(btrim(r.payload ->> 'PlayerName'), '') AS player_name,
                        NULLIF(btrim(r.payload ->> 'CountryCode'), '') AS country_code,
                        NULLIF(btrim(r.payload ->> 'CountryName'), '') AS country_name,
                        NULLIF(btrim(r.payload ->> 'Gender'), '') AS gender,
                        CASE
                            WHEN NULLIF(btrim(r.payload ->> 'DOB'), '')
                                ~ '^[0-9]{{2}}/[0-9]{{2}}/[0-9]{{4}} 00:00:00$'
                            THEN to_date(
                                btrim(r.payload ->> 'DOB'),
                                'MM/DD/YYYY 00:00:00'
                            )
                        END AS dob,
                        NULLIF(btrim(r.payload ->> 'Handedness'), '') AS hand,
                        NULLIF(btrim(r.payload ->> 'Grip'), '') AS grip
                    FROM ingest_wtt.player_directory_raw AS r
                )
                SELECT
                    d.ittf_id,
                    COALESCE(d.player_name, '') AS player_name,
                    COALESCE(d.country_code, '') AS country_code,
                    COALESCE(d.country_name, '') AS country_name,
                    COALESCE(d.gender, '') AS gender,
                    d.dob,
                    COALESCE(d.hand, '') AS hand,
                    COALESCE(d.grip, '') AS grip,
                    {in_wh_sql} AS in_warehouse
                FROM d
                WHERE
                    COALESCE(d.player_name, '') ILIKE %s ESCAPE '\\'
                    OR d.ittf_id ILIKE %s ESCAPE '\\'
                    OR COALESCE(d.country_code, '') ILIKE %s ESCAPE '\\'
                    OR COALESCE(d.country_name, '') ILIKE %s ESCAPE '\\'
                ORDER BY
                    (d.ittf_id = %s) DESC,
                    ({in_wh_sql}) DESC,
                    COALESCE(d.player_name, '') ASC,
                    d.player_id ASC
                LIMIT %s;
                """
            ).format(in_wh_sql=in_wh_sql),
            params,
            timeout_ms=_SEARCH_TIMEOUT_MS,
        )

    dir_truncated = len(dir_rows) > limit
    if dir_truncated:
        dir_rows = dir_rows[:limit]

    dir_hits: list[FindDirectoryResult] = []
    for r in dir_rows:
        raw_dob = r.get("dob")
        dob_s = (
            raw_dob.isoformat()
            if isinstance(raw_dob, date)
            else (str(raw_dob) if raw_dob is not None else "")
        )
        dir_hits.append(
            FindDirectoryResult(
                ittf_id=str(r["ittf_id"]),
                player_name=str(r.get("player_name") or ""),
                country_code=str(r.get("country_code") or ""),
                country_name=str(r.get("country_name") or ""),
                gender=str(r.get("gender") or ""),
                dob=dob_s,
                hand=str(r.get("hand") or ""),
                grip=str(r.get("grip") or ""),
                in_warehouse=bool(r.get("in_warehouse")),
            )
        )
    return FindPageData(
        scope="directory",
        query=cleaned_q,
        source=selected_source,
        available_sources=available_sources,
        truncated=dir_truncated,
        directory=tuple(dir_hits),
    )


def _query_player_rows(
    conn: Connection[Any],
    *,
    cleaned_q: str,
    pattern: str,
    selected_source: str,
    only_unmatched: bool,
    has_identity: bool,
    has_prof_corr: bool,
    has_matches: bool,
    limit: int,
) -> list[dict[str, Any]]:
    mc_body = (
        _PLAYER_MATCH_COUNTS_SQL if has_matches else _EMPTY_PLAYER_MATCH_COUNTS_SQL
    )
    if not has_identity:
        fb_where: list[sql.Composable] = []
        fb_params: list[Any] = []
        if cleaned_q:
            fb_where.append(
                sql.SQL(
                    "("
                    "player_name ILIKE %s ESCAPE '\\' "
                    "OR COALESCE(ittf_id, '') ILIKE %s ESCAPE '\\' "
                    "OR COALESCE(country_code, '') ILIKE %s ESCAPE '\\'"
                    ")"
                )
            )
            fb_params.extend([pattern, pattern, pattern])
        if only_unmatched:
            fb_where.append(sql.SQL("ittf_id IS NULL"))
        fb_where_sql = (
            sql.SQL("WHERE ") + sql.SQL(" AND ").join(fb_where)
            if fb_where
            else sql.SQL("")
        )
        fb_params.append(limit + 1)
        return _run_readonly_query(
            conn,
            sql.SQL(
                """
                WITH match_counts AS ({mc_body})
                SELECT
                    p.player_sk,
                    COALESCE(p.ittf_id, '') AS ittf_id,
                    '' AS source_keys,
                    '' AS anchor_source_system,
                    '' AS anchor_source_player_id,
                    FALSE AS is_wtt_blocked,
                    COALESCE(p.player_name, '') AS player_name,
                    COALESCE(p.country_code, '') AS country_code,
                    COALESCE(p.gender, '') AS gender,
                    p.dob,
                    COALESCE(p.hand, '') AS hand,
                    COALESCE(p.grip, '') AS grip,
                    COALESCE(p.style, '') AS style,
                    COALESCE(mc.matches_played, 0) AS matches_played,
                    FALSE AS has_profile_override
                FROM marts.dim_players AS p
                LEFT JOIN match_counts AS mc
                    ON mc.player_sk = p.player_sk
                {fb_where_sql}
                ORDER BY COALESCE(mc.matches_played, 0) DESC, p.player_name ASC
                LIMIT %s;
                """
            ).format(mc_body=sql.SQL(mc_body), fb_where_sql=fb_where_sql),
            fb_params,
            timeout_ms=_SEARCH_TIMEOUT_MS,
        )

    has_excl_col = _identity_has_mart_excluded(conn)
    id_excl_where = (
        sql.SQL("WHERE NOT COALESCE(is_mart_excluded, FALSE)")
        if has_excl_col
        else sql.SQL("")
    )
    i2_excl_and = (
        sql.SQL("AND NOT COALESCE(i2.is_mart_excluded, FALSE)")
        if has_excl_col
        else sql.SQL("")
    )

    where_clauses: list[sql.Composable] = []
    params: list[Any] = []
    if cleaned_q:
        where_clauses.append(
            sql.SQL(
                """
                (
                    p.player_name ILIKE %s ESCAPE '\\'
                    OR COALESCE(p.ittf_id, '') ILIKE %s ESCAPE '\\'
                    OR COALESCE(p.country_code, '') ILIKE %s ESCAPE '\\'
                    OR COALESCE(ia.source_keys, '') ILIKE %s ESCAPE '\\'
                )
                """
            )
        )
        params.extend([pattern, pattern, pattern, pattern])
    if only_unmatched:
        where_clauses.append(
            sql.SQL(
                "p.ittf_id IS NULL "
                "AND an.anchor_source_system IS NOT NULL "
                "AND NOT COALESCE(ia.is_wtt_blocked, FALSE)"
            )
        )
    if selected_source == "wtt":
        where_clauses.append(sql.SQL("p.ittf_id IS NOT NULL"))
    elif selected_source != "all":
        where_clauses.append(
            sql.SQL(
                "EXISTS (SELECT 1 FROM intermediate.int_player_identity AS i2 "
                "WHERE i2.player_sk = p.player_sk AND i2.source_system = %s "
                "{i2_excl_and})"
            ).format(i2_excl_and=i2_excl_and)
        )
        params.append(selected_source)

    where_sql = (
        sql.SQL("WHERE ") + sql.SQL(" AND ").join(where_clauses)
        if where_clauses
        else sql.SQL("")
    )
    params.append(limit + 1)
    ov_cte = (
        sql.SQL(
            """
            , active_profile_sks AS (
                SELECT DISTINCT p0.player_sk
                FROM marts.dim_players AS p0
                INNER JOIN corrections.player_profile AS cp
                    ON cp.status = 'active'
                   AND cp.ittf_id IS NOT NULL
                   AND cp.ittf_id = p0.ittf_id
                UNION
                SELECT DISTINCT i3.player_sk
                FROM intermediate.int_player_identity AS i3
                INNER JOIN corrections.player_profile AS cp
                    ON cp.status = 'active'
                   AND cp.ittf_id IS NULL
                   AND cp.source_system = i3.source_system
                   AND cp.source_player_id = i3.canonical_source_player_id
            )
            """
        )
        if has_prof_corr
        else sql.SQL(
            ", active_profile_sks AS (SELECT NULL::bigint AS player_sk WHERE FALSE)"
        )
    )
    return _run_readonly_query(
        conn,
        sql.SQL(
            """
            WITH id_agg AS (
                SELECT
                    player_sk,
                    string_agg(
                        source_system || ':' || canonical_source_player_id,
                        ', '
                        ORDER BY
                            source_priority ASC,
                            canonical_source_player_id ASC
                    ) AS source_keys,
                    bool_or(is_wtt_blocked) AS is_wtt_blocked
                FROM intermediate.int_player_identity
                {id_excl_where}
                GROUP BY player_sk
            ),
            anchors AS (
                SELECT DISTINCT ON (player_sk)
                    player_sk,
                    anchor_source_system,
                    anchor_source_player_id
                FROM intermediate.int_player_identity
                {id_excl_where}
                ORDER BY
                    player_sk,
                    source_priority ASC,
                    canonical_source_player_id ASC
            )
            {ov_cte}
            , match_counts AS ({mc_body})
            SELECT
                p.player_sk,
                COALESCE(p.ittf_id, '') AS ittf_id,
                COALESCE(ia.source_keys, '') AS source_keys,
                COALESCE(an.anchor_source_system, '') AS anchor_source_system,
                COALESCE(an.anchor_source_player_id, '') AS anchor_source_player_id,
                COALESCE(ia.is_wtt_blocked, FALSE) AS is_wtt_blocked,
                COALESCE(p.player_name, '') AS player_name,
                COALESCE(p.country_code, '') AS country_code,
                COALESCE(p.gender, '') AS gender,
                p.dob,
                COALESCE(p.hand, '') AS hand,
                COALESCE(p.grip, '') AS grip,
                COALESCE(p.style, '') AS style,
                COALESCE(mc.matches_played, 0) AS matches_played,
                (ap.player_sk IS NOT NULL) AS has_profile_override
            FROM marts.dim_players AS p
            LEFT JOIN id_agg AS ia
                ON ia.player_sk = p.player_sk
            LEFT JOIN anchors AS an
                ON an.player_sk = p.player_sk
            LEFT JOIN active_profile_sks AS ap
                ON ap.player_sk = p.player_sk
            LEFT JOIN match_counts AS mc
                ON mc.player_sk = p.player_sk
            {where_sql}
            ORDER BY
                COALESCE(mc.matches_played, 0) DESC,
                (p.ittf_id IS NULL) ASC,
                p.player_name ASC
            LIMIT %s;
            """
        ).format(
            id_excl_where=id_excl_where,
            ov_cte=ov_cte,
            mc_body=sql.SQL(mc_body),
            where_sql=where_sql,
        ),
        params,
        timeout_ms=_SEARCH_TIMEOUT_MS,
    )


def _search_players(
    conn: Connection[Any],
    *,
    cleaned_q: str,
    pattern: str,
    selected_source: str,
    available_sources: tuple[str, ...],
    only_unmatched: bool,
    unfetched_wtt_ids: frozenset[str],
    limit: int,
) -> FindPageData:
    if not _regclass_exists(conn, "marts.dim_players"):
        return FindPageData(
            scope="players",
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            unmatched_only=only_unmatched,
            notice=(
                "marts.dim_players is not built yet, or a failed dbt build "
                "dropped it. See the bar above for the command."
            ),
        )

    has_identity = _regclass_exists(conn, "intermediate.int_player_identity")
    has_prof_corr = _regclass_exists(conn, "corrections.player_profile")
    has_id_corr = _regclass_exists(conn, "corrections.player_identity")
    has_matches = _regclass_exists(conn, "marts.fct_senior_singles_matches")

    active_pi_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    if has_id_corr:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "player_identity", status="active"):
                src_s = str(rec.get("source_system") or "").lower()
                src_p = str(rec.get("source_player_id") or "")
                if src_s and src_p:
                    active_pi_by_key[(src_s, src_p)] = rec

    rows = _query_player_rows(
        conn,
        cleaned_q=cleaned_q,
        pattern=pattern,
        selected_source=selected_source,
        only_unmatched=only_unmatched,
        has_identity=has_identity,
        has_prof_corr=has_prof_corr,
        has_matches=has_matches,
        limit=limit,
    )
    truncated = len(rows) > limit
    if truncated:
        rows = rows[:limit]

    found_sks = [int(r["player_sk"]) for r in rows]
    _, find_members_by_sk = _fetch_player_identity_keys(conn, found_sks)
    by_ittf_prof, by_source_prof = _load_active_profile_maps(conn)
    player_hits: list[FindPlayerResult] = []
    for r in rows:
        psk = int(r["player_sk"])
        anc_sys = str(r.get("anchor_source_system") or "").lower()
        anc_pid = str(r.get("anchor_source_player_id") or "")
        iid = str(r["ittf_id"] or "")
        member_keys = find_members_by_sk.get(psk, ())

        active_id_row = (
            active_pi_by_key.get((anc_sys, anc_pid)) if anc_sys and anc_pid else None
        )
        active_cid: int | None = None
        active_sum = ""
        active_unfetched = ""
        if active_id_row is not None:
            active_cid = int(active_id_row["correction_id"])
            active_sum = _format_identity_saved_badge(active_id_row)
            tgt_ittf = str(active_id_row.get("target_ittf_id") or "")
            if tgt_ittf and tgt_ittf in unfetched_wtt_ids:
                active_unfetched = tgt_ittf

        prof_row = _match_active_profile(
            ittf_id=iid,
            anchor_source_system=anc_sys,
            anchor_source_player_id=anc_pid,
            member_keys=member_keys,
            by_ittf=by_ittf_prof,
            by_source=by_source_prof,
        )
        prof_cid: int | None = None
        prof_sum = ""
        prof_key_q = ""
        prof_dob = ""
        prof_hand = ""
        prof_grip = ""
        prof_style = ""
        prof_country_code = ""
        prof_note = ""
        if prof_row is not None:
            prof_cid = int(prof_row["correction_id"])
            prof_sum = _format_profile_override_summary(prof_row)
            prof_key_q = _profile_key_query(prof_row)
            raw_pdob = prof_row.get("dob")
            prof_dob = (
                raw_pdob.isoformat()
                if isinstance(raw_pdob, date)
                else (str(raw_pdob) if raw_pdob is not None else "")
            )
            prof_hand = str(prof_row.get("hand") or "")
            prof_grip = str(prof_row.get("grip") or "")
            prof_style = str(prof_row.get("style") or "")
            prof_country_code = str(prof_row.get("country_code") or "")
            prof_note = str(prof_row.get("note") or "")

        player_hits.append(
            FindPlayerResult(
                player_sk=psk,
                ittf_id=iid,
                source_keys=str(r["source_keys"] or ""),
                player_name=str(r["player_name"] or ""),
                country_code=str(r["country_code"] or ""),
                gender=str(r["gender"] or ""),
                dob=r["dob"].isoformat() if r.get("dob") is not None else "",
                hand=str(r["hand"] or ""),
                grip=str(r["grip"] or ""),
                style=str(r["style"] or ""),
                has_profile_override=(
                    bool(r["has_profile_override"]) or prof_cid is not None
                ),
                matches_played=int(r.get("matches_played") or 0),
                anchor_source_system=anc_sys,
                anchor_source_player_id=anc_pid,
                is_wtt_blocked=bool(r.get("is_wtt_blocked")),
                active_identity_id=active_cid,
                active_identity_summary=active_sum,
                active_identity_unfetched=active_unfetched,
                active_profile_id=prof_cid,
                active_profile_summary=prof_sum,
                active_profile_key_query=prof_key_q,
                active_profile_key_label=prof_key_q,
                override_dob=prof_dob,
                override_hand=prof_hand,
                override_grip=prof_grip,
                override_style=prof_style,
                override_country_code=prof_country_code,
                override_note=prof_note,
            )
        )

    return FindPageData(
        scope="players",
        query=cleaned_q,
        source=selected_source,
        available_sources=available_sources,
        unmatched_only=only_unmatched,
        truncated=truncated,
        players=tuple(player_hits),
    )


def _search_events(
    conn: Connection[Any],
    *,
    cleaned_q: str,
    pattern: str,
    selected_source: str,
    available_sources: tuple[str, ...],
    limit: int,
) -> FindPageData:
    if not _regclass_exists(conn, "marts.dim_events"):
        return FindPageData(
            scope="events",
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            notice=(
                "marts.dim_events is not built yet, or a failed dbt build "
                "dropped it. See the bar above for the command."
            ),
        )
    has_sp_corr = _regclass_exists(conn, "corrections.event_sponsor")
    has_fmt_corr = _regclass_exists(conn, "corrections.wtt_match_format")
    src_clause = (
        sql.SQL("AND e.source_system = %s") if selected_source != "all" else sql.SQL("")
    )
    ev_params: list[Any] = [pattern, pattern, pattern]
    if selected_source != "all":
        ev_params.append(selected_source)
    ev_params.append(limit + 1)
    sp_expr = (
        sql.SQL(
            "EXISTS (SELECT 1 FROM corrections.event_sponsor AS cs "
            "WHERE cs.status = 'active' AND e.source_system = 'wtt' "
            "AND cs.event_id::text = e.source_event_id::text)"
        )
        if has_sp_corr
        else sql.SQL("FALSE")
    )
    rows = _run_readonly_query(
        conn,
        sql.SQL(
            """
            SELECT
                e.source_system,
                e.source_event_id::text AS source_event_id,
                COALESCE(e.event_name, '') AS event_name,
                e.start_date,
                COALESCE(e.event_type, '') AS event_type,
                COALESCE(e.ball_sponsor, '') AS ball_sponsor,
                COALESCE(e.table_sponsor, '') AS table_sponsor,
                COALESCE(e.senior_singles_matches, 0) AS senior_singles_matches,
                ({sp_expr}) AS has_sponsor_override
            FROM marts.dim_events AS e
            WHERE (
                e.event_name ILIKE %s ESCAPE '\\'
                OR e.source_event_id::text ILIKE %s ESCAPE '\\'
                OR COALESCE(e.event_year::text, '') ILIKE %s ESCAPE '\\'
            )
            {src_clause}
            ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC
            LIMIT %s;
            """
        ).format(sp_expr=sp_expr, src_clause=src_clause),
        ev_params,
        timeout_ms=_SEARCH_TIMEOUT_MS,
    )
    ev_truncated = len(rows) > limit
    if ev_truncated:
        rows = rows[:limit]

    active_sponsors_by_eid: dict[str, dict[str, Any]] = {}
    if has_sp_corr:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "event_sponsor", status="active"):
                active_sponsors_by_eid[str(rec["event_id"])] = rec
    active_formats_by_eid: dict[str, list[tuple[int, str, str]]] = {}
    if has_fmt_corr:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "wtt_match_format", status="active"):
                f_eid = str(rec["event_id"])
                f_cid = int(rec["correction_id"])
                f_oid = str(rec.get("override_id") or "")
                scope_parts = []
                if rec.get("discipline"):
                    scope_parts.append(str(rec["discipline"]))
                if rec.get("is_team_rubber") is True:
                    scope_parts.append("team")
                elif rec.get("is_team_rubber") is False:
                    scope_parts.append("indiv")
                if rec.get("round_code"):
                    scope_parts.append(str(rec["round_code"]))
                if rec.get("document_code"):
                    scope_parts.append(str(rec["document_code"]))
                scope_str = ", ".join(scope_parts) or "all"
                f_sum = f"{rec['match_format']} ({scope_str})"
                active_formats_by_eid.setdefault(f_eid, []).append(
                    (f_cid, f_oid, f_sum)
                )

    event_hits: list[FindEventResult] = []
    for r in rows:
        src_sys = str(r["source_system"])
        ev_id_str = str(r["source_event_id"])
        sp_rec = active_sponsors_by_eid.get(ev_id_str) if src_sys == "wtt" else None
        sp_cid: int | None = None
        sp_sum = ""
        sp_tbl = str(r["table_sponsor"] or "")
        sp_ball = str(r["ball_sponsor"] or "")
        if sp_rec is not None:
            sp_cid = int(sp_rec["correction_id"])
            bits = []
            if sp_rec.get("table_sponsor"):
                sp_tbl = str(sp_rec["table_sponsor"])
                bits.append(f"table={sp_tbl}")
            if sp_rec.get("ball_sponsor"):
                sp_ball = str(sp_rec["ball_sponsor"])
                bits.append(f"ball={sp_ball}")
            sp_sum = ", ".join(bits)
        ev_fmts = (
            tuple(active_formats_by_eid.get(ev_id_str, ())) if src_sys == "wtt" else ()
        )
        event_hits.append(
            FindEventResult(
                source_system=src_sys,
                source_event_id=ev_id_str,
                event_name=str(r["event_name"] or ""),
                start_date=(
                    r["start_date"].isoformat()
                    if r.get("start_date") is not None
                    else ""
                ),
                event_type=str(r["event_type"] or ""),
                ball_sponsor=str(r["ball_sponsor"] or ""),
                table_sponsor=str(r["table_sponsor"] or ""),
                senior_singles_matches=int(r["senior_singles_matches"] or 0),
                has_sponsor_override=bool(r["has_sponsor_override"]),
                active_sponsor_id=sp_cid,
                active_sponsor_summary=sp_sum,
                active_table_sponsor=sp_tbl,
                active_ball_sponsor=sp_ball,
                active_formats=ev_fmts,
            )
        )
    return FindPageData(
        scope="events",
        query=cleaned_q,
        source=selected_source,
        available_sources=available_sources,
        truncated=ev_truncated,
        events=tuple(event_hits),
    )


def _build_match_candidate_branches(
    *,
    pattern: str,
    selected_source: str,
    has_events: bool,
    has_fct: bool,
    has_wtt_det: bool,
    has_wtt_team_rub: bool,
) -> tuple[sql.Composable, list[Any]]:
    src_clause = (
        sql.SQL("AND m.source_system = %s") if selected_source != "all" else sql.SQL("")
    )
    branches: list[sql.Composable] = [
        sql.SQL(
            """
            SELECT m.match_sk
            FROM marts.dim_matches AS m
            WHERE (
                COALESCE(m.source_match_id::text, '') ILIKE %s ESCAPE '\\'
                OR COALESCE(m.document_code, '') ILIKE %s ESCAPE '\\'
                OR m.source_event_id::text ILIKE %s ESCAPE '\\'
            )
            {src_clause}
            """
        ).format(src_clause=src_clause)
    ]
    params: list[Any] = [pattern, pattern, pattern]
    if selected_source != "all":
        params.append(selected_source)

    if has_events:
        branches.append(
            sql.SQL(
                """
                SELECT m.match_sk
                FROM marts.dim_matches AS m
                INNER JOIN marts.dim_events AS e
                    ON e.event_sk = m.event_sk
                WHERE e.event_name ILIKE %s ESCAPE '\\'
                {src_clause}
                """
            ).format(src_clause=src_clause)
        )
        params.append(pattern)
        if selected_source != "all":
            params.append(selected_source)

    if has_fct:
        fct_src_clause = (
            sql.SQL("AND f.source_system = %s")
            if selected_source != "all"
            else sql.SQL("")
        )
        branches.append(
            sql.SQL(
                """
                SELECT f.match_sk
                FROM marts.fct_senior_singles_matches AS f
                WHERE (
                    COALESCE(f.p1_player_name, '') ILIKE %s ESCAPE '\\'
                    OR COALESCE(f.p2_player_name, '') ILIKE %s ESCAPE '\\'
                )
                {fct_src_clause}
                """
            ).format(fct_src_clause=fct_src_clause)
        )
        params.extend([pattern, pattern])
        if selected_source != "all":
            params.append(selected_source)

    if has_wtt_det and selected_source in {"all", "wtt"}:
        branches.append(
            sql.SQL(
                """
                SELECT m.match_sk
                FROM marts.dim_matches AS m
                WHERE m.source_system = 'wtt'
                  AND EXISTS (
                    SELECT 1
                    FROM staging_wtt.stg_match_details AS d
                    WHERE d.event_id::text = m.source_event_id
                      AND d.document_code = m.document_code
                      AND (
                        COALESCE(d.comp_1_name, '') ILIKE %s ESCAPE '\\'
                        OR COALESCE(d.comp_2_name, '') ILIKE %s ESCAPE '\\'
                      )
                  )
                """
            )
        )
        params.extend([pattern, pattern])

    if has_wtt_team_rub and selected_source in {"all", "wtt"}:
        branches.append(
            sql.SQL(
                """
                SELECT m.match_sk
                FROM marts.dim_matches AS m
                WHERE m.source_system = 'wtt'
                  AND EXISTS (
                    SELECT 1
                    FROM staging_wtt.stg_team_match_rubbers AS tr
                    WHERE tr.event_id::text = m.source_event_id
                      AND tr.document_code = m.document_code
                      AND (
                        COALESCE(tr.comp_1_name, '') ILIKE %s ESCAPE '\\'
                        OR COALESCE(tr.comp_2_name, '') ILIKE %s ESCAPE '\\'
                      )
                  )
                """
            )
        )
        params.extend([pattern, pattern])

    return sql.SQL("\nUNION\n").join(branches), params


def _hydrate_match_results(
    conn: Connection[Any],
    rows: Sequence[dict[str, Any]],
    *,
    has_wtt_sc: bool,
    has_lg_sc: bool,
    has_wtt_fmt: bool,
) -> tuple[FindMatchResult, ...]:
    active_wtt_sc_map: dict[tuple[str, str], dict[str, Any]] = {}
    if has_wtt_sc:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "wtt_match_score", status="active"):
                active_wtt_sc_map[(str(rec["event_id"]), str(rec["document_code"]))] = (
                    rec
                )
    active_lg_sc_map: dict[tuple[str, str], dict[str, Any]] = {}
    if has_lg_sc:
        with _readonly_scope(conn):
            for rec in list_corrections(conn, "league_match_score", status="active"):
                active_lg_sc_map[
                    (str(rec["source_system"]).lower(), str(rec["match_key"]))
                ] = rec
    active_wtt_fmt_rows: list[dict[str, Any]] = []
    if has_wtt_fmt:
        with _readonly_scope(conn):
            active_wtt_fmt_rows = list_corrections(
                conn, "wtt_match_format", status="active"
            )

    match_results: list[FindMatchResult] = []
    for r in rows:
        src_sys = str(r["source_system"])
        ev_id_str = str(r["source_event_id"])
        mkey = str(r["match_key"] or "")
        disc = str(r["discipline"] or "")
        is_team = bool(r.get("is_team_rubber"))
        rc = str(r.get("round_code") or "")

        sc_cid: int | None = None
        sc_tbl = ""
        sc_sum = ""
        sc_ov = ""
        sc_gs = ""
        sc_rc = ""
        sc_note = ""
        if src_sys == "wtt":
            wrec = active_wtt_sc_map.get((ev_id_str, mkey))
            if wrec is not None:
                sc_cid = int(wrec["correction_id"])
                sc_tbl = "wtt_match_score"
                sc_sum = _format_wtt_score_summary(wrec)
                sc_ov = str(wrec.get("overall_scores") or "")
                sc_gs = str(wrec.get("results_game_scores") or "")
                sc_note = str(wrec.get("note") or "")
        else:
            lrec = active_lg_sc_map.get((src_sys.lower(), mkey))
            if lrec is not None:
                sc_cid = int(lrec["correction_id"])
                sc_tbl = "league_match_score"
                sc_sum = _format_league_score_summary(lrec)
                sc_ov = str(lrec.get("overall_scores") or "")
                sc_gs = str(lrec.get("results_game_scores") or "")
                sc_rc = str(lrec.get("result_code") or "")
                sc_note = str(lrec.get("note") or "")

        fmt_cid: int | None = None
        fmt_oid = ""
        fmt_sum = ""
        fmt_is_event_wide = False
        if src_sys == "wtt":
            matching_fmts = [
                f
                for f in active_wtt_fmt_rows
                if str(f["event_id"]) == ev_id_str
                and (f.get("document_code") is None or f["document_code"] == mkey)
                and (f.get("discipline") is None or f["discipline"] == disc)
                and (
                    f.get("is_team_rubber") is None
                    or bool(f["is_team_rubber"]) == is_team
                )
                and (f.get("round_code") is None or f["round_code"] == rc)
            ]
            if matching_fmts:
                matching_fmts.sort(
                    key=lambda f: (
                        0 if f.get("document_code") is not None else 1,
                        0 if f.get("round_code") is not None else 1,
                        0 if f.get("is_team_rubber") is not None else 1,
                        0 if f.get("discipline") is not None else 1,
                        str(f.get("override_id") or ""),
                    )
                )
                best_fmt = matching_fmts[0]
                fmt_cid = int(best_fmt["correction_id"])
                fmt_oid = str(best_fmt.get("override_id") or "")
                fmt_is_event_wide = best_fmt.get("document_code") is None
                scope_tag = "event rule" if fmt_is_event_wide else "match rule"
                fmt_sum = f"{best_fmt['match_format']} ({fmt_oid}, {scope_tag})"

        match_results.append(
            FindMatchResult(
                source_system=src_sys,
                source_event_id=ev_id_str,
                match_key=mkey,
                event_or_season=str(r["event_or_season"] or ""),
                start_date=(
                    r["start_date_local"].strftime("%Y-%m-%d")
                    if isinstance(r.get("start_date_local"), datetime)
                    else str(r["start_date_local"])
                    if r.get("start_date_local") is not None
                    else ""
                ),
                discipline=disc,
                is_youth=bool(r["is_youth"]),
                players=(
                    f"{r['p1_name']} vs {r['p2_name']}"
                    if (r["p1_name"] or r["p2_name"])
                    else "-"
                ),
                score=str(r["score"] or ""),
                result_status=str(r["result_status"] or ""),
                has_score_override=bool(r["has_score_override"]),
                has_format_override=bool(r["has_format_override"]),
                is_team_rubber=is_team,
                round_code=rc,
                active_score_id=sc_cid,
                active_score_table=sc_tbl,
                active_score_summary=sc_sum,
                active_overall_scores=sc_ov,
                active_results_game_scores=sc_gs,
                active_result_code=sc_rc,
                active_score_note=sc_note,
                active_format_id=fmt_cid,
                active_format_override_id=fmt_oid,
                active_format_summary=fmt_sum,
                active_format_is_event_wide=fmt_is_event_wide,
            )
        )
    return tuple(match_results)


def _search_matches(
    conn: Connection[Any],
    *,
    cleaned_q: str,
    pattern: str,
    selected_source: str,
    available_sources: tuple[str, ...],
    limit: int,
) -> FindPageData:
    if not _regclass_exists(conn, "marts.dim_matches"):
        return FindPageData(
            scope="matches",
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            notice=(
                "marts.dim_matches is not built yet, or a failed dbt build "
                "dropped it. See the bar above for the command."
            ),
        )

    has_fct = _regclass_exists(conn, "marts.fct_senior_singles_matches")
    has_events = _regclass_exists(conn, "marts.dim_events")
    has_wtt_det = _regclass_exists(conn, "staging_wtt.stg_match_details")
    has_wtt_team_rub = _regclass_exists(conn, "staging_wtt.stg_team_match_rubbers")
    has_wtt_sc = _regclass_exists(conn, "corrections.wtt_match_score")
    has_wtt_fmt = _regclass_exists(conn, "corrections.wtt_match_format")
    has_lg_sc = _regclass_exists(conn, "corrections.league_match_score")

    candidates_union, m_params = _build_match_candidate_branches(
        pattern=pattern,
        selected_source=selected_source,
        has_events=has_events,
        has_fct=has_fct,
        has_wtt_det=has_wtt_det,
        has_wtt_team_rub=has_wtt_team_rub,
    )
    m_params.append(limit + 1)

    ev_join = (
        sql.SQL("LEFT JOIN marts.dim_events AS e ON e.event_sk = m.event_sk")
        if has_events
        else sql.SQL("")
    )
    ev_name_expr = (
        sql.SQL("COALESCE(e.event_name, m.source_event_id::text)")
        if has_events
        else sql.SQL("m.source_event_id::text")
    )
    fct_join = (
        sql.SQL(
            "LEFT JOIN marts.fct_senior_singles_matches AS f ON f.match_sk = m.match_sk"
        )
        if has_fct
        else sql.SQL("")
    )
    det_join = (
        sql.SQL(
            """
            LEFT JOIN staging_wtt.stg_match_details AS d
                ON m.source_system = 'wtt'
               AND d.event_id::text = m.source_event_id::text
               AND d.document_code = m.document_code
            """
        )
        if has_wtt_det
        else sql.SQL("")
    )
    tr_join = (
        sql.SQL(
            """
            LEFT JOIN staging_wtt.stg_team_match_rubbers AS tr
                ON m.source_system = 'wtt'
               AND tr.event_id::text = m.source_event_id::text
               AND tr.document_code = m.document_code
            """
        )
        if has_wtt_team_rub
        else sql.SQL("")
    )

    p1_sources: list[sql.Composable] = []
    p2_sources: list[sql.Composable] = []
    score_sources: list[sql.Composable] = []
    if has_fct:
        p1_sources.append(sql.SQL("f.p1_player_name"))
        p2_sources.append(sql.SQL("f.p2_player_name"))
        score_sources.append(sql.SQL("f.overall_score_raw"))
    if has_wtt_det:
        p1_sources.append(sql.SQL("d.comp_1_name"))
        p2_sources.append(sql.SQL("d.comp_2_name"))
        score_sources.append(sql.SQL("d.overall_scores"))
    if has_wtt_team_rub:
        p1_sources.append(sql.SQL("tr.comp_1_name"))
        p2_sources.append(sql.SQL("tr.comp_2_name"))
        score_sources.append(sql.SQL("tr.overall_scores"))
    p1_sources.append(sql.SQL("''"))
    p2_sources.append(sql.SQL("''"))
    score_sources.append(sql.SQL("''"))
    p1_expr = sql.SQL("COALESCE({})").format(sql.SQL(", ").join(p1_sources))
    p2_expr = sql.SQL("COALESCE({})").format(sql.SQL(", ").join(p2_sources))
    score_expr = sql.SQL("COALESCE({})").format(sql.SQL(", ").join(score_sources))

    sc_ov_expr = (
        sql.SQL(
            """
            (
                (m.source_system = 'wtt' AND EXISTS (
                    SELECT 1 FROM corrections.wtt_match_score AS ws
                    WHERE ws.status = 'active'
                      AND ws.event_id::text = m.source_event_id::text
                      AND ws.document_code = m.document_code
                ))
                OR (m.source_system <> 'wtt' AND EXISTS (
                    SELECT 1 FROM corrections.league_match_score AS ls
                    WHERE ls.status = 'active'
                      AND ls.source_system = m.source_system
                      AND ls.match_key = m.document_code
                ))
            )
            """
        )
        if (has_wtt_sc and has_lg_sc)
        else sql.SQL("FALSE")
    )
    fmt_ov_expr = (
        sql.SQL(
            """
            (m.source_system = 'wtt' AND EXISTS (
                SELECT 1 FROM corrections.wtt_match_format AS wf
                WHERE wf.status = 'active'
                  AND wf.event_id::text = m.source_event_id::text
                  AND (wf.discipline IS NULL OR wf.discipline = m.discipline)
                  AND (
                      wf.is_team_rubber IS NULL
                      OR wf.is_team_rubber = m.is_team_rubber
                  )
                  AND (wf.round_code IS NULL OR wf.round_code = m.round_code)
                  AND (wf.document_code IS NULL OR wf.document_code = m.document_code)
            ))
            """
        )
        if has_wtt_fmt
        else sql.SQL("FALSE")
    )

    rows = _run_readonly_query(
        conn,
        sql.SQL(
            """
            WITH matched_sks AS (
                {candidates_union}
            ),
            top_matches AS (
                SELECT
                    m.match_sk,
                    m.event_sk,
                    m.source_system,
                    m.source_event_id,
                    m.document_code,
                    m.discipline,
                    m.is_team_rubber,
                    m.round_code,
                    m.is_youth,
                    m.start_date_local,
                    m.result_status
                FROM matched_sks AS ms
                INNER JOIN marts.dim_matches AS m
                    ON m.match_sk = ms.match_sk
                ORDER BY m.start_date_local DESC NULLS LAST, m.match_sk DESC
                LIMIT %s
            )
            SELECT
                m.source_system,
                m.source_event_id::text AS source_event_id,
                m.document_code AS match_key,
                {ev_name_expr} AS event_or_season,
                m.start_date_local,
                COALESCE(m.discipline, '') AS discipline,
                COALESCE(m.is_team_rubber, FALSE) AS is_team_rubber,
                COALESCE(m.round_code, '') AS round_code,
                COALESCE(m.is_youth, FALSE) AS is_youth,
                {p1_expr} AS p1_name,
                {p2_expr} AS p2_name,
                {score_expr} AS score,
                COALESCE(m.result_status, '') AS result_status,
                ({sc_ov_expr}) AS has_score_override,
                ({fmt_ov_expr}) AS has_format_override
            FROM top_matches AS m
            {ev_join}
            {fct_join}
            {det_join}
            {tr_join}
            ORDER BY m.start_date_local DESC NULLS LAST, m.match_sk DESC;
            """
        ).format(
            candidates_union=candidates_union,
            ev_name_expr=ev_name_expr,
            p1_expr=p1_expr,
            p2_expr=p2_expr,
            score_expr=score_expr,
            sc_ov_expr=sc_ov_expr,
            fmt_ov_expr=fmt_ov_expr,
            ev_join=ev_join,
            fct_join=fct_join,
            det_join=det_join,
            tr_join=tr_join,
        ),
        m_params,
        timeout_ms=_SEARCH_TIMEOUT_MS,
    )
    m_truncated = len(rows) > limit
    if m_truncated:
        rows = rows[:limit]

    matches = _hydrate_match_results(
        conn,
        rows,
        has_wtt_sc=has_wtt_sc,
        has_lg_sc=has_lg_sc,
        has_wtt_fmt=has_wtt_fmt,
    )
    return FindPageData(
        scope="matches",
        query=cleaned_q,
        source=selected_source,
        available_sources=available_sources,
        truncated=m_truncated,
        matches=matches,
    )


def search_warehouse(
    conn: Connection[Any],
    *,
    metadata: ReviewMetadata,
    scope: str = "players",
    query: str = "",
    source: str = "all",
    unmatched_only: bool = False,
    unfetched_wtt_ids: frozenset[str] = frozenset(),
    limit: int = 50,
) -> FindPageData:
    """Search players, WTT directory, events, or matches read-only."""
    selected_scope = (
        scope if scope in {"players", "directory", "events", "matches"} else "players"
    )
    cleaned_q = query.strip()
    available_sources = metadata.discovered_sources or FALLBACK_REVIEW_SOURCES
    selected_source = source if source in available_sources else "all"
    only_unmatched = bool(unmatched_only) and selected_scope == "players"

    if not cleaned_q and not only_unmatched:
        return FindPageData(
            scope=selected_scope,
            query="",
            source=selected_source,
            available_sources=available_sources,
            unmatched_only=only_unmatched,
        )
    if cleaned_q and len(cleaned_q) < 2:
        return FindPageData(
            scope=selected_scope,
            query=cleaned_q,
            source=selected_source,
            available_sources=available_sources,
            unmatched_only=only_unmatched,
            notice="Enter at least 2 characters to search.",
        )

    pattern = f"%{_escape_like(cleaned_q)}%" if cleaned_q else ""
    if selected_scope == "directory":
        return _search_directory(
            conn,
            cleaned_q=cleaned_q,
            pattern=pattern,
            selected_source=selected_source,
            available_sources=available_sources,
            limit=limit,
        )
    if selected_scope == "players":
        return _search_players(
            conn,
            cleaned_q=cleaned_q,
            pattern=pattern,
            selected_source=selected_source,
            available_sources=available_sources,
            only_unmatched=only_unmatched,
            unfetched_wtt_ids=unfetched_wtt_ids,
            limit=limit,
        )
    if selected_scope == "events":
        return _search_events(
            conn,
            cleaned_q=cleaned_q,
            pattern=pattern,
            selected_source=selected_source,
            available_sources=available_sources,
            limit=limit,
        )
    return _search_matches(
        conn,
        cleaned_q=cleaned_q,
        pattern=pattern,
        selected_source=selected_source,
        available_sources=available_sources,
        limit=limit,
    )
