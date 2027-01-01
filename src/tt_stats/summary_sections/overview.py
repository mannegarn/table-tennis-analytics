"""Database header and WTT + ITTF overview sections for the data summary.

Owns the top of ``docs/data-summary.md``:
- Database header (generation timestamp, database size, applied migrations)
- Executive Data Overview (WTT tournaments, matches, and seen players)
- High-Level Data Coverage (fetched vs. non-empty vs. pending queue counts)
- Tournaments & Calendar summary bullets
- Players & Profile Enrichment (WTT details and ITTF style/grip/hand coverage)
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection

from tt_stats.summary_sections.helpers import (
    _coverage_row,
    _fetch_all,
    _fetch_one,
    _field_completeness_rows,
    _fmt_int,
    _md_table,
)


def build_header_section(conn: Connection[Any], generated_at: str) -> str:
    """Build the top-level report title and database metadata bullets."""
    db_meta = _fetch_one(
        conn,
        """
        SELECT
            current_database() AS db_name,
            pg_size_pretty(pg_database_size(current_database())) AS db_size,
            (SELECT COUNT(*) FROM public.schema_version) AS migrations_applied
        ;
        """,
    )
    return "\n".join(
        [
            "# Database Data Summary",
            "",
            f"- **Generated at**: {generated_at}",
            f"- **Database**: `{db_meta.get('db_name', 'unknown')}` "
            f"({db_meta.get('db_size', 'unknown')})",
            f"- **Applied migrations**: {_fmt_int(db_meta.get('migrations_applied'))}",
        ]
    )


def _fetch_wtt_calendar_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query WTT calendar year coverage and pending year count."""
    return _fetch_one(
        conn,
        """
        SELECT
            COUNT(*) AS fetched_years,
            MIN(year) AS min_year,
            MAX(year) AS max_year,
            COUNT(*) FILTER (WHERE received_count > 0) AS years_with_events,
            COUNT(*) FILTER (WHERE received_count = 0) AS empty_years,
            COALESCE(SUM(received_count), 0) AS raw_event_rows,
            (SELECT COUNT(*) FROM ingest_wtt.events_years_pending) AS pending_years
        FROM ingest_wtt.events_by_year_raw;
        """,
    )


def _fetch_wtt_events_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query distinct WTT tournaments, match entry fetches, and sponsor fetches."""
    return _fetch_one(
        conn,
        """
        WITH distinct_events AS (
            SELECT DISTINCT event_id
            FROM ingest_wtt.events_unpacked
        )
        SELECT
            (SELECT COUNT(*) FROM ingest_wtt.events_unpacked) AS calendar_rows,
            (SELECT COUNT(*) FROM distinct_events) AS distinct_events,
            (SELECT MIN(start_date) FROM ingest_wtt.events_unpacked) AS min_start_date,
            (SELECT MAX(end_date) FROM ingest_wtt.events_unpacked) AS max_end_date,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.match_entries_payloads_raw AS m
                  ON m.event_id = e.event_id
            ) AS events_match_fetched,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.match_entries_payloads_raw AS m
                  ON m.event_id = e.event_id
                WHERE m.received_count > 0
            ) AS events_with_matches,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_entries_pending
            ) AS events_match_pending,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.event_sponsors_raw AS s
                  ON s.event_id = e.event_id
            ) AS events_sponsor_fetched,
            (
                SELECT COUNT(*)
                FROM distinct_events AS e
                JOIN ingest_wtt.event_sponsors_raw AS s
                  ON s.event_id = e.event_id
                WHERE s.received_count > 0
            ) AS events_with_sponsors,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.event_sponsors_pending
            ) AS events_sponsor_pending
        ;
        """,
    )


def _fetch_wtt_matches_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query WTT match list, match details, unpacked players, and commentary counts."""
    return _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_wtt.match_entries_unpacked) AS total_matches,
            (
                SELECT COUNT(DISTINCT event_id)
                FROM ingest_wtt.match_entries_unpacked
            ) AS events_with_matches,
            (SELECT COUNT(*) FROM ingest_wtt.match_details_raw) AS details_fetched,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_details_raw
                WHERE payload <> '{}'::jsonb
                  AND payload <> '[]'::jsonb
                  AND payload <> 'null'::jsonb
            ) AS details_non_empty,
            (
                SELECT COUNT(DISTINCT (event_id, document_code))
                FROM ingest_wtt.match_details_players_unpacked
            ) AS details_with_players,
            (SELECT COUNT(*) FROM ingest_wtt.match_details_pending) AS details_pending,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_commentary_raw
            ) AS commentary_fetched,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_commentary_raw
                WHERE received_count > 0
            ) AS commentary_with_rows,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.match_commentary_pending
            ) AS commentary_pending,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_wtt.match_commentary_raw
            ) AS commentary_total_rows
        ;
        """,
    )


def _fetch_wtt_players_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query players seen in WTT matches and their WTT/ITTF profile enrichment."""
    return _fetch_one(
        conn,
        """
        WITH seen_players AS (
            SELECT DISTINCT player_id
            FROM ingest_wtt.match_details_players_unpacked
        )
        SELECT
            (SELECT COUNT(*) FROM seen_players) AS seen_players,
            (
                SELECT COUNT(*)
                FROM seen_players AS sp
                JOIN ingest_wtt.player_details_raw AS r
                  ON r.player_id = sp.player_id
            ) AS seen_with_raw_details,
            (
                SELECT COUNT(*)
                FROM seen_players AS sp
                JOIN ingest_wtt.player_details_raw AS r
                  ON r.player_id = sp.player_id
                WHERE r.received_count > 0
            ) AS seen_with_unpacked_details,
            (
                SELECT COUNT(*)
                FROM ingest_wtt.player_details_pending
            ) AS details_pending,
            (SELECT COUNT(*) FROM ingest_wtt.player_details_raw) AS total_raw_details,
            (
                SELECT COUNT(*) FILTER (WHERE received_count > 0)
                FROM ingest_wtt.player_details_raw
            ) AS total_unpacked_details,
            (
                SELECT COUNT(*)
                FROM seen_players AS sp
                JOIN ingest_ittf.ittf_player_profiles AS i
                  ON i.player_id = sp.player_id
            ) AS seen_with_ittf_profile,
            (
                SELECT COUNT(*)
                FROM ingest_ittf.ittf_player_profiles_pending
            ) AS ittf_pending,
            (
                SELECT COUNT(*)
                FROM ingest_ittf.ittf_player_profiles
            ) AS total_ittf_profiles
        ;
        """,
    )


def _fetch_ittf_sources(conn: Connection[Any]) -> list[dict[str, Any]]:
    """Aggregate ``ingest_ittf.ittf_player_profiles`` completeness by seed source."""
    return _fetch_all(
        conn,
        """
        SELECT
            source,
            COUNT(*) AS row_count,
            COUNT(*) FILTER (
                WHERE style IS NOT NULL AND btrim(style) <> ''
            ) AS with_style,
            COUNT(*) FILTER (
                WHERE grip IS NOT NULL AND btrim(grip) <> ''
            ) AS with_grip,
            COUNT(*) FILTER (
                WHERE hand IS NOT NULL AND btrim(hand) <> ''
            ) AS with_hand
        FROM ingest_ittf.ittf_player_profiles
        GROUP BY source
        ORDER BY row_count DESC, source;
        """,
    )


def _render_executive_overview(
    events_stats: dict[str, Any],
    matches_stats: dict[str, Any],
    players_stats: dict[str, Any],
) -> str:
    """Render the 3-row Executive Data Overview snapshot table."""
    distinct_events = int(events_stats.get("distinct_events", 0))
    events_with_matches = int(events_stats.get("events_with_matches", 0))
    events_with_sponsors = int(events_stats.get("events_with_sponsors", 0))

    total_matches = int(matches_stats.get("total_matches", 0))
    details_non_empty = int(matches_stats.get("details_non_empty", 0))
    details_with_players = int(matches_stats.get("details_with_players", 0))
    commentary_with_rows = int(matches_stats.get("commentary_with_rows", 0))
    commentary_total_rows = int(matches_stats.get("commentary_total_rows", 0))

    seen_players = int(players_stats.get("seen_players", 0))
    seen_with_unpacked = int(players_stats.get("seen_with_unpacked_details", 0))
    seen_with_ittf = int(players_stats.get("seen_with_ittf_profile", 0))
    total_ittf_profiles = int(players_stats.get("total_ittf_profiles", 0))

    snapshot_rows = [
        [
            "Tournaments",
            _fmt_int(distinct_events),
            f"{_fmt_int(events_with_matches)} with matches; "
            f"{_fmt_int(events_with_sponsors)} with sponsors",
        ],
        [
            "Matches",
            _fmt_int(total_matches),
            f"{_fmt_int(details_non_empty)} with non-empty details "
            f"({_fmt_int(details_with_players)} with players); "
            f"{_fmt_int(commentary_with_rows)} with commentary "
            f"({_fmt_int(commentary_total_rows)} rows)",
        ],
        [
            "Players",
            _fmt_int(seen_players),
            f"{_fmt_int(seen_with_unpacked)} with WTT profile; "
            f"{_fmt_int(seen_with_ittf)} with ITTF profile "
            f"({_fmt_int(total_ittf_profiles)} total ITTF rows)",
        ],
    ]
    return "\n".join(
        [
            "## Executive Data Overview",
            "",
            _md_table(
                ["Entity", "Actual Count", "Usable Data Snapshot"], snapshot_rows
            ),
        ]
    )


def _render_high_level_coverage(
    years_stats: dict[str, Any],
    events_stats: dict[str, Any],
    matches_stats: dict[str, Any],
    players_stats: dict[str, Any],
) -> str:
    """Render the WTT + ITTF Has Data vs. Does Not Have Data coverage table."""
    fetched_years = int(years_stats.get("fetched_years", 0))
    years_with_events = int(years_stats.get("years_with_events", 0))
    distinct_events = int(events_stats.get("distinct_events", 0))
    total_matches = int(matches_stats.get("total_matches", 0))
    details_fetched = int(matches_stats.get("details_fetched", 0))
    details_non_empty = int(matches_stats.get("details_non_empty", 0))
    details_empty = max(details_fetched - details_non_empty, 0)
    seen_players = int(players_stats.get("seen_players", 0))

    overview_rows = [
        _coverage_row(
            "Calendar years fetched -> have events",
            fetched_years,
            years_with_events,
            notes=f"range {years_stats.get('min_year')}-{years_stats.get('max_year')}, "
            f"{_fmt_int(years_stats.get('pending_years'))} pending",
        ),
        _coverage_row(
            "Tournaments -> match list fetched",
            distinct_events,
            int(events_stats.get("events_match_fetched", 0)),
            notes=f"{_fmt_int(events_stats.get('events_match_pending'))} pending",
        ),
        _coverage_row(
            "Tournaments -> have matches (>0)",
            distinct_events,
            int(events_stats.get("events_with_matches", 0)),
            notes="remaining fetched events returned [] or are pending",
        ),
        _coverage_row(
            "Tournaments -> sponsors fetched",
            distinct_events,
            int(events_stats.get("events_sponsor_fetched", 0)),
            notes=f"{_fmt_int(events_stats.get('events_sponsor_pending'))} pending",
        ),
        _coverage_row(
            "Tournaments -> have sponsors (>0)",
            distinct_events,
            int(events_stats.get("events_with_sponsors", 0)),
            notes="remaining fetched events had 0 sponsors or are pending",
        ),
        _coverage_row(
            "Matches -> match details fetched",
            total_matches,
            details_fetched,
            notes=f"{_fmt_int(matches_stats.get('details_pending'))} pending",
        ),
        _coverage_row(
            "Matches -> have non-empty details",
            total_matches,
            details_non_empty,
            notes=f"{_fmt_int(details_empty)} fetched rows returned empty {{}}",
        ),
        _coverage_row(
            "Matches -> have unpacked players",
            total_matches,
            int(matches_stats.get("details_with_players", 0)),
            notes="from match_details_players_unpacked",
        ),
        _coverage_row(
            "Matches -> commentary fetched",
            total_matches,
            int(matches_stats.get("commentary_fetched", 0)),
            notes=f"{_fmt_int(matches_stats.get('commentary_pending'))} pending",
        ),
        _coverage_row(
            "Matches -> have commentary (>0 rows)",
            total_matches,
            int(matches_stats.get("commentary_with_rows", 0)),
            notes=f"{_fmt_int(matches_stats.get('commentary_total_rows'))} total rows",
        ),
        _coverage_row(
            "Seen players -> WTT details fetched",
            seen_players,
            int(players_stats.get("seen_with_raw_details", 0)),
            notes=f"{_fmt_int(players_stats.get('details_pending'))} pending",
        ),
        _coverage_row(
            "Seen players -> WTT profile unpacked",
            seen_players,
            int(players_stats.get("seen_with_unpacked_details", 0)),
            notes="non-empty GetPlayers response",
        ),
        _coverage_row(
            "Seen players -> ITTF profile",
            seen_players,
            int(players_stats.get("seen_with_ittf_profile", 0)),
            notes=f"{_fmt_int(players_stats.get('ittf_pending'))} pending; "
            f"{_fmt_int(players_stats.get('total_ittf_profiles'))} total ITTF rows",
        ),
    ]
    return "\n".join(
        [
            "## High-Level Data Coverage (Has Data vs. Does Not Have Data)",
            "",
            _md_table(
                ["Entity / Check", "Total", "Has Data", "No Data", "Notes"],
                overview_rows,
            ),
        ]
    )


def _render_tournaments_calendar(
    years_stats: dict[str, Any],
    events_stats: dict[str, Any],
) -> str:
    """Render the WTT Tournaments & Calendar bullet summary."""
    fetched_years = int(years_stats.get("fetched_years", 0))
    years_with_events = int(years_stats.get("years_with_events", 0))
    distinct_events = int(events_stats.get("distinct_events", 0))
    return "\n".join(
        [
            "## Tournaments & Calendar",
            "",
            f"- **Calendar years fetched**: {_fmt_int(fetched_years)} "
            f"({years_stats.get('min_year')}-{years_stats.get('max_year')}), "
            f"with **{_fmt_int(years_with_events)}** having events and "
            f"**{_fmt_int(years_stats.get('empty_years'))}** empty.",
            f"- **Calendar event rows**: {_fmt_int(events_stats.get('calendar_rows'))} "
            f"unpacked from {_fmt_int(years_stats.get('raw_event_rows'))} raw items.",
            f"- **Distinct tournaments (`event_id`)**: {_fmt_int(distinct_events)} "
            f"(date span: {events_stats.get('min_start_date')} to "
            f"{events_stats.get('max_end_date')}).",
        ]
    )


def _render_players_enrichment(
    conn: Connection[Any],
    players_stats: dict[str, Any],
) -> str:
    """Render WTT player details counts and ITTF profile field completeness."""
    seen_players = int(players_stats.get("seen_players", 0))
    seen_with_ittf = int(players_stats.get("seen_with_ittf_profile", 0))
    total_ittf = int(players_stats.get("total_ittf_profiles", 0))
    ittf_extra = max(total_ittf - seen_with_ittf, 0)

    ittf_fields = _field_completeness_rows(
        conn,
        "ingest_ittf.ittf_player_profiles",
        [
            ("style", "style"),
            ("grip", "grip"),
            ("hand", "hand"),
        ],
    )
    ittf_source_rows = [
        [
            str(r["source"]),
            _fmt_int(r["row_count"]),
            _fmt_int(r["with_style"]),
            _fmt_int(r["with_grip"]),
            _fmt_int(r["with_hand"]),
        ]
        for r in _fetch_ittf_sources(conn)
    ]

    lines = [
        "## Players & Profile Enrichment",
        "",
        f"- **Distinct players seen in matches**: {_fmt_int(seen_players)}",
        f"- **WTT `player_details_raw` rows**: "
        f"{_fmt_int(players_stats.get('total_raw_details'))} "
        f"(unpacked: {_fmt_int(players_stats.get('total_unpacked_details'))})",
        f"- **ITTF `ittf_player_profiles` rows**: {_fmt_int(total_ittf)} "
        f"({_fmt_int(seen_with_ittf)} matched to seen players, "
        f"{_fmt_int(ittf_extra)} not yet seen in WTT matches)",
        "",
        "### ITTF Player Profiles Completeness (`ingest_ittf.ittf_player_profiles`)",
        "",
        _md_table(["Field", "Total Rows", "Has Data", "Missing / Empty"], ittf_fields),
    ]
    if ittf_source_rows:
        lines.extend(
            [
                "",
                "### ITTF Profiles by Source",
                "",
                _md_table(
                    ["Source", "Rows", "With Style", "With Grip", "With Hand"],
                    ittf_source_rows,
                ),
            ]
        )
    return "\n".join(lines)


def build_wtt_and_ittf_sections(conn: Connection[Any]) -> list[str]:
    """Build the four core WTT and ITTF overview sections in report order."""
    years_stats = _fetch_wtt_calendar_stats(conn)
    events_stats = _fetch_wtt_events_stats(conn)
    matches_stats = _fetch_wtt_matches_stats(conn)
    players_stats = _fetch_wtt_players_stats(conn)
    return [
        _render_executive_overview(events_stats, matches_stats, players_stats),
        _render_high_level_coverage(
            years_stats, events_stats, matches_stats, players_stats
        ),
        _render_tournaments_calendar(years_stats, events_stats),
        _render_players_enrichment(conn, players_stats),
    ]
