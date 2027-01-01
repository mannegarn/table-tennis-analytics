"""Read-only PostgreSQL queries for ingest failures, LIVE matches, and sponsors.

Each helper checks ``to_regclass(...)`` before querying so the health report
still works on a fresh database where some collector schemas or dbt marts have
not been built yet.
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection, sql

from tt_stats.health_sections.models import (
    BlankManualSponsorRow,
    FailedFetch,
    LiveMatch,
    MissingSponsorEvent,
    SeedPendingSummary,
)

# --- Pending sponsor SQL templates ---

_HEALTH_PENDING_SPONSORS_DETAIL_QUERY = """
WITH senior_events AS (
    SELECT DISTINCT d.event_id
    FROM staging_wtt.stg_match_details AS d
    WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
      AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
),
missing_senior AS (
    SELECT
        e.source_event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM marts_wtt.dim_events AS e
    INNER JOIN senior_events AS s
        ON e.source_event_id = s.event_id
    LEFT JOIN corrections.event_sponsor AS c
        ON c.event_id = e.source_event_id
       AND c.status = 'active'
    WHERE c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
),
partial_overrides AS (
    SELECT
        c.event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM corrections.event_sponsor AS c
    LEFT JOIN marts_wtt.dim_events AS e
        ON e.source_event_id = c.event_id
    WHERE c.status = 'active'
      AND c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
)
SELECT DISTINCT event_id, start_date, event_name
FROM (
    SELECT * FROM missing_senior
    UNION
    SELECT * FROM partial_overrides
) AS pending
ORDER BY start_date DESC NULLS LAST, event_id DESC;
"""

_HEALTH_PENDING_SPONSORS_WITH_MART_QUERY = """
WITH senior_events AS (
    SELECT DISTINCT d.event_id
    FROM staging_wtt.stg_match_details AS d
    WHERE d.document_code ~ '^TTE(?:[MW](?:SINGLES|DOUBLES|TEAM)|XTEAM)'
      AND d.document_code !~ '^TTE[MWX](?:SINGLES|DOUBLES|TEAM)-+U[0-9]{2}'
    UNION
    SELECT DISTINCT e_m.source_event_id AS event_id
    FROM marts_wtt.fct_senior_singles_matches AS f
    INNER JOIN marts_wtt.dim_events AS e_m
        ON e_m.event_sk = f.event_sk
),
missing_senior AS (
    SELECT
        e.source_event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM marts_wtt.dim_events AS e
    INNER JOIN senior_events AS s
        ON e.source_event_id = s.event_id
    LEFT JOIN corrections.event_sponsor AS c
        ON c.event_id = e.source_event_id
       AND c.status = 'active'
    WHERE c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
),
partial_overrides AS (
    SELECT
        c.event_id::bigint AS event_id,
        e.start_date,
        e.event_name
    FROM corrections.event_sponsor AS c
    LEFT JOIN marts_wtt.dim_events AS e
        ON e.source_event_id = c.event_id
    WHERE c.status = 'active'
      AND c.table_sponsor IS NULL
      AND (e.table_sponsor IS NULL OR btrim(e.table_sponsor) = '')
)
SELECT DISTINCT event_id, start_date, event_name
FROM (
    SELECT * FROM missing_senior
    UNION
    SELECT * FROM partial_overrides
) AS pending
ORDER BY start_date DESC NULLS LAST, event_id DESC;
"""


def _regclass_exists(conn: Connection[Any], qualified_name: str) -> bool:
    """Return True when the named relation exists in PostgreSQL."""
    row = conn.execute(
        "SELECT to_regclass(%s) IS NOT NULL AS exists;",
        (qualified_name,),
    ).fetchone()
    if row is None:
        return False
    return bool(row["exists"])


# --- Ingest failure and LIVE match queries ---


def _build_recovered_failure_clause(conn: Connection[Any], schema: str) -> sql.SQL:
    """Return an extra WHERE clause suppressing known recovered or skipped failures."""
    if schema == "ingest_wtt" and _regclass_exists(
        conn, "ingest_wtt.match_details_raw"
    ):
        # WTT archived-results landing can populate match_details_raw after an
        # earlier wtt_matchcentre 404; treat those entities as recovered.
        return sql.SQL(
            """
            AND NOT (
                l.endpoint = 'wtt_matchcentre'
                AND l.entity_key ~ '^[0-9]{1,18}:.+'
                AND EXISTS (
                    SELECT 1
                    FROM ingest_wtt.match_details_raw AS d
                    WHERE d.event_id = CASE
                            WHEN l.entity_key ~ '^[0-9]{1,18}:.+'
                            THEN split_part(l.entity_key, ':', 1)::bigint
                          END
                      AND d.document_code = substring(
                          l.entity_key FROM position(':' IN l.entity_key) + 1
                      )
                      AND d.http_status = 200
                      AND d.payload <> '{}'::jsonb
                      AND GREATEST(d.fetched_at, d.ingested_at) >= l.finished_at
                )
            )
            """
        )

    if schema == "ingest_russia" and _regclass_exists(
        conn, "ingest_russia.fntr_schedules_raw"
    ):
        # Suppress permanently skipped FNTR whole-team walkover rubbers
        # excluded by migration 048 from ingest_russia.fntr_game_pages_pending.
        return sql.SQL(
            """
            AND NOT (
                l.endpoint = 'russia_fntr_game_page'
                AND l.entity_key ~ '^[1-9][0-9]{0,8}$'
                AND EXISTS (
                    SELECT 1
                    FROM ingest_russia.fntr_schedules_raw AS sr
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(sr.payload) = 'array' THEN sr.payload
                            ELSE '[]'::jsonb
                        END
                    ) AS elem (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(elem.value) = 'object'
                             AND jsonb_typeof(elem.value -> 'table') = 'object'
                             AND jsonb_typeof(
                                     elem.value -> 'table' -> 'sections'
                                 ) = 'array'
                                THEN elem.value -> 'table' -> 'sections'
                            ELSE '[]'::jsonb
                        END
                    ) AS sec (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(sec.value) = 'object'
                             AND jsonb_typeof(sec.value -> 'rounds') = 'array'
                                THEN sec.value -> 'rounds'
                            ELSE '[]'::jsonb
                        END
                    ) AS rnd (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(rnd.value) = 'object'
                             AND jsonb_typeof(rnd.value -> 'series') = 'array'
                                THEN rnd.value -> 'series'
                            ELSE '[]'::jsonb
                        END
                    ) AS ser (value)
                    CROSS JOIN LATERAL jsonb_array_elements(
                        CASE
                            WHEN jsonb_typeof(ser.value) = 'object'
                             AND (
                                 translate(
                                     lower(btrim(COALESCE(
                                         ser.value ->> 'score_a', ''
                                     ))),
                                     'ВПНЯТ',
                                     'впнят'
                                 ) IN ('в', 'п', 'wo', 'н/я', 'т.п.')
                                 OR translate(
                                     lower(btrim(COALESCE(
                                         ser.value ->> 'score_b', ''
                                     ))),
                                     'ВПНЯТ',
                                     'впнят'
                                 ) IN ('в', 'п', 'wo', 'н/я', 'т.п.')
                             )
                             AND jsonb_typeof(ser.value -> 'games') = 'array'
                                THEN ser.value -> 'games'
                            ELSE '[]'::jsonb
                        END
                    ) AS g (value)
                    WHERE sr.stage_type = 'final'
                      AND jsonb_typeof(g.value) = 'object'
                      AND btrim(COALESCE(g.value ->> 'id', '')) = l.entity_key
                )
            )
            """
        )

    return sql.SQL("")


def _fetch_active_failures(
    conn: Connection[Any],
    source_label: str,
    schema: str,
) -> tuple[list[FailedFetch], int]:
    """Fetch entities whose latest run failed, plus total historical failures."""
    runs_qualified = f"{schema}.ingest_runs"
    if not _regclass_exists(conn, runs_qualified):
        return [], 0

    runs_table = sql.Identifier(schema, "ingest_runs")
    hist_row = conn.execute(
        sql.SQL("SELECT COUNT(*) AS cnt FROM {} WHERE status = 'failed';").format(
            runs_table
        )
    ).fetchone()
    historical_count = int(hist_row["cnt"]) if hist_row is not None else 0

    has_cooldowns = _regclass_exists(conn, f"{schema}.ingest_run_cooldowns")
    recovered_clause = _build_recovered_failure_clause(conn, schema)
    if has_cooldowns:
        cooldowns_table = sql.Identifier(schema, "ingest_run_cooldowns")
        query = sql.SQL(
            """
            WITH latest AS (
                SELECT DISTINCT ON (endpoint, entity_key)
                    endpoint,
                    entity_key,
                    status,
                    http_status,
                    error,
                    finished_at
                FROM {runs_table}
                ORDER BY endpoint, entity_key, finished_at DESC, run_id DESC
            )
            SELECT
                l.endpoint,
                l.entity_key,
                l.http_status,
                c.failure_count,
                l.finished_at AS last_failed_at,
                c.retry_after,
                l.error
            FROM latest AS l
            LEFT JOIN {cooldowns_table} AS c
                ON c.endpoint = l.endpoint
               AND c.entity_key = l.entity_key
            WHERE l.status = 'failed'
            {recovered_clause}
            ORDER BY l.finished_at DESC NULLS LAST, l.endpoint, l.entity_key;
            """
        ).format(
            runs_table=runs_table,
            cooldowns_table=cooldowns_table,
            recovered_clause=recovered_clause,
        )
    else:
        query = sql.SQL(
            """
            WITH latest AS (
                SELECT DISTINCT ON (endpoint, entity_key)
                    endpoint,
                    entity_key,
                    status,
                    http_status,
                    error,
                    finished_at
                FROM {runs_table}
                ORDER BY endpoint, entity_key, finished_at DESC, run_id DESC
            )
            SELECT
                l.endpoint,
                l.entity_key,
                l.http_status,
                NULL::integer AS failure_count,
                l.finished_at AS last_failed_at,
                NULL::timestamptz AS retry_after,
                l.error
            FROM latest AS l
            WHERE l.status = 'failed'
            {recovered_clause}
            ORDER BY l.finished_at DESC NULLS LAST, l.endpoint, l.entity_key;
            """
        ).format(runs_table=runs_table, recovered_clause=recovered_clause)

    rows = conn.execute(query).fetchall()
    failures = [
        FailedFetch(
            source=source_label,
            endpoint=str(r["endpoint"]),
            entity_key=str(r["entity_key"]),
            http_status=int(r["http_status"]) if r["http_status"] is not None else None,
            failure_count_7d=(
                int(r["failure_count"]) if r["failure_count"] is not None else None
            ),
            last_failed_at=r["last_failed_at"],
            retry_after=r["retry_after"],
            error=str(r["error"]) if r["error"] is not None else None,
        )
        for r in rows
    ]
    return failures, historical_count


def _fetch_live_matches(conn: Connection[Any]) -> list[LiveMatch]:
    """Return WTT match details still saved with ``resultStatus = 'LIVE'``."""
    if not _regclass_exists(conn, "ingest_wtt.match_details_raw"):
        return []

    has_events = _regclass_exists(conn, "ingest_wtt.events_latest")
    has_pending = _regclass_exists(conn, "ingest_wtt.match_details_pending")

    event_cols = (
        sql.SQL("e.event_name, e.end_date")
        if has_events
        else sql.SQL("NULL::text AS event_name, NULL::date AS end_date")
    )
    event_join = (
        sql.SQL("LEFT JOIN ingest_wtt.events_latest AS e ON e.event_id = m.event_id")
        if has_events
        else sql.SQL("")
    )
    pending_col = (
        sql.SQL("(p.event_id IS NOT NULL) AS in_pending_queue")
        if has_pending
        else sql.SQL("NULL::boolean AS in_pending_queue")
    )
    pending_join = (
        sql.SQL(
            """
            LEFT JOIN ingest_wtt.match_details_pending AS p
                ON p.event_id = m.event_id
               AND p.document_code = m.document_code
            """
        )
        if has_pending
        else sql.SQL("")
    )

    query = sql.SQL(
        """
        SELECT
            m.event_id,
            {event_cols},
            m.document_code,
            m.fetched_at,
            {pending_col}
        FROM ingest_wtt.match_details_raw AS m
        {event_join}
        {pending_join}
        WHERE m.payload ->> 'resultStatus' = 'LIVE'
          -- Matches partial index match_details_raw_non_official_idx.
          AND COALESCE(m.payload ->> 'resultStatus', '') <> 'OFFICIAL'
        ORDER BY m.fetched_at DESC NULLS LAST, m.event_id DESC, m.document_code;
        """
    ).format(
        event_cols=event_cols,
        pending_col=pending_col,
        event_join=event_join,
        pending_join=pending_join,
    )
    rows = conn.execute(query).fetchall()
    return [
        LiveMatch(
            event_id=int(r["event_id"]),
            event_name=str(r["event_name"]) if r["event_name"] is not None else None,
            end_date=r["end_date"],
            document_code=str(r["document_code"]),
            fetched_at=r["fetched_at"],
            in_pending_queue=(
                bool(r["in_pending_queue"])
                if r["in_pending_queue"] is not None
                else None
            ),
        )
        for r in rows
    ]


# --- Corrections and missing sponsor queries ---


def _fetch_corrections_pending_summary(
    conn: Connection[Any],
) -> SeedPendingSummary | None:
    """Summarize pending sponsor and profile work from Postgres ``corrections.*``."""
    if not (
        _regclass_exists(conn, "corrections.event_sponsor")
        and _regclass_exists(conn, "corrections.player_profile")
    ):
        return None

    active_sponsor_rows = conn.execute(
        """
        SELECT event_id
        FROM corrections.event_sponsor
        WHERE status = 'active'
        ORDER BY event_id ASC;
        """
    ).fetchall()
    sponsor_ids = frozenset(int(r["event_id"]) for r in active_sponsor_rows)
    sponsors_total = len(sponsor_ids)

    blank_rows: list[BlankManualSponsorRow] = []
    has_dim_events = _regclass_exists(conn, "marts_wtt.dim_events")
    has_details = _regclass_exists(conn, "staging_wtt.stg_match_details")
    if has_dim_events and has_details:
        has_senior_mart = _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches")
        pending_query = (
            _HEALTH_PENDING_SPONSORS_WITH_MART_QUERY
            if has_senior_mart
            else _HEALTH_PENDING_SPONSORS_DETAIL_QUERY
        )
        pending_sponsor_rows = conn.execute(pending_query).fetchall()
        for r in pending_sponsor_rows:
            start_d = r["start_date"]
            blank_rows.append(
                BlankManualSponsorRow(
                    event_id=str(int(r["event_id"])),
                    start_date=start_d.isoformat() if start_d is not None else "",
                    event_name=str(r["event_name"] or ""),
                )
            )
    else:
        partial_rows = conn.execute(
            """
            SELECT event_id
            FROM corrections.event_sponsor
            WHERE status = 'active'
              AND table_sponsor IS NULL
            ORDER BY event_id ASC;
            """
        ).fetchall()
        for r in partial_rows:
            blank_rows.append(
                BlankManualSponsorRow(
                    event_id=str(int(r["event_id"])),
                    start_date="",
                    event_name="",
                )
            )

    if _regclass_exists(conn, "marts.dim_players"):
        prof_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (
                    WHERE hand IS NULL OR btrim(hand) = ''
                       OR grip IS NULL OR btrim(grip) = ''
                       OR style IS NULL OR btrim(style) = ''
                ) AS missing_any
            FROM marts.dim_players;
            """
        ).fetchone()
        profiles_total = int(prof_row["total"]) if prof_row is not None else 0
        profiles_missing_any = (
            int(prof_row["missing_any"]) if prof_row is not None else 0
        )
        profiles_available = True
    else:
        profiles_total = 0
        profiles_missing_any = 0
        profiles_available = False

    return SeedPendingSummary(
        sponsors_csv_exists=True,
        sponsors_total=sponsors_total,
        sponsors_event_ids=sponsor_ids,
        sponsors_blank_rows=tuple(blank_rows),
        sponsors_lock_present=False,
        profiles_csv_exists=profiles_available,
        profiles_total=profiles_total,
        profiles_missing_any=profiles_missing_any,
        source="postgres",
    )


def _fetch_missing_sponsor_events(
    conn: Connection[Any],
    manual_ids: frozenset[int] | None,
) -> tuple[bool, list[MissingSponsorEvent]]:
    """Return WTT senior singles events whose ``table_sponsor`` is missing."""
    has_events = _regclass_exists(conn, "marts_wtt.dim_events")
    has_matches = _regclass_exists(conn, "marts_wtt.fct_senior_singles_matches")
    if not (has_events and has_matches):
        return False, []

    rows = conn.execute(
        """
        SELECT
            e.source_event_id::bigint AS event_id,
            e.start_date,
            e.event_name,
            COUNT(f.match_sk) AS senior_singles_matches
        FROM marts_wtt.dim_events AS e
        INNER JOIN marts_wtt.fct_senior_singles_matches AS f
            ON e.event_sk = f.event_sk
        WHERE e.table_sponsor IS NULL
           OR btrim(e.table_sponsor) = ''
        GROUP BY e.source_event_id, e.start_date, e.event_name
        ORDER BY e.start_date DESC NULLS LAST, e.source_event_id DESC;
        """
    ).fetchall()
    events = [
        MissingSponsorEvent(
            event_id=int(r["event_id"]),
            start_date=r["start_date"],
            event_name=str(r["event_name"] or ""),
            senior_singles_matches=int(r["senior_singles_matches"]),
            in_manual_csv=(
                int(r["event_id"]) in manual_ids if manual_ids is not None else None
            ),
        )
        for r in rows
    ]
    return True, events
