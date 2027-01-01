"""Ingestion coverage sections for continental and multi-sport international sources.

Covers the three international sources that complement WTT tournaments:
- ``ingest_ettu``: European Table Tennis Union (ETTU) Championships and Top 16
- ``ingest_results_ittf``: ITTF Results archive for continental and world events
- ``ingest_multisport``: Multi-Sport Games and Euro Majors (Wikipedia parses)
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection

from tt_stats.summary_sections.helpers import (
    _fetch_one,
    _fmt_int,
    format_span,
    render_source_coverage,
)


def build_ettu_section(conn: Connection[Any]) -> str:
    """Build coverage summary for ETTU continental events and rosters."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_ettu.event_targets)
                AS events_discovered,
            (SELECT MIN(start_date) FROM ingest_ettu.event_targets) AS min_start_date,
            (SELECT MAX(end_date) FROM ingest_ettu.event_targets) AS max_end_date,
            (SELECT COUNT(*) FROM ingest_ettu.category_targets)
                AS category_targets,
            (SELECT COUNT(*) FROM ingest_ettu.category_matches_raw)
                AS categories_matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_ettu.category_matches_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_ettu.category_matches_pending)
                AS categories_matches_pending,
            (SELECT COUNT(*) FROM ingest_ettu.event_participants_raw)
                AS events_participants_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_ettu.event_participants_raw
            ) AS raw_participant_records,
            (SELECT COUNT(*) FROM ingest_ettu.event_participants_pending)
                AS events_participants_pending
        ;
        """,
    )
    events_discovered = int(stats.get("events_discovered", 0))
    date_span = format_span(
        stats.get("min_start_date"),
        stats.get("max_end_date"),
        empty="none",
        require_truthy=True,
    )
    rows = [
        [
            "In-scope senior events discovered",
            _fmt_int(events_discovered),
            f"dates: {date_span}",
        ],
        [
            "Category targets -> match payloads fetched",
            f"{_fmt_int(int(stats.get('categories_matches_fetched', 0)))} / "
            f"{_fmt_int(int(stats.get('category_targets', 0)))}",
            f"{_fmt_int(int(stats.get('raw_match_records', 0)))} raw fixtures, "
            f"{_fmt_int(stats.get('categories_matches_pending'))} pending",
        ],
        [
            "Event targets -> participant rosters fetched",
            f"{_fmt_int(int(stats.get('events_participants_fetched', 0)))} / "
            f"{_fmt_int(events_discovered)}",
            f"{_fmt_int(int(stats.get('raw_participant_records', 0)))} "
            f"participant entries, "
            f"{_fmt_int(stats.get('events_participants_pending'))} pending",
        ],
    ]
    return render_source_coverage("ETTU", "ingest_ettu", rows)


def build_results_ittf_section(conn: Connection[Any]) -> str:
    """Build coverage summary for ITTF Results daily match archives."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_results_ittf.event_targets
                WHERE is_active
            ) AS events_discovered,
            (
                SELECT MIN(event_year)
                FROM ingest_results_ittf.event_targets
                WHERE is_active
            ) AS min_year,
            (
                SELECT MAX(event_year)
                FROM ingest_results_ittf.event_targets
                WHERE is_active
            ) AS max_year,
            (SELECT COUNT(*) FROM ingest_results_ittf.champs_raw)
                AS champs_fetched,
            (SELECT COUNT(*) FROM ingest_results_ittf.champs_pending)
                AS champs_pending,
            (SELECT COUNT(*) FROM ingest_results_ittf.day_matches_raw)
                AS day_files_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_results_ittf.day_matches_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_results_ittf.day_matches_pending)
                AS day_files_pending
        ;
        """,
    )
    year_span = format_span(stats.get("min_year"), stats.get("max_year"))
    rows = [
        [
            "Active senior events (`ingest_results_ittf.event_targets`)",
            _fmt_int(stats.get("events_discovered")),
            f"Years {year_span}",
        ],
        [
            "Event metadata (`ingest_results_ittf.champs_raw`)",
            _fmt_int(stats.get("champs_fetched")),
            f"{_fmt_int(stats.get('champs_pending'))} pending",
        ],
        [
            "Daily match files (`ingest_results_ittf.day_matches_raw`)",
            _fmt_int(stats.get("day_files_fetched")),
            f"{_fmt_int(stats.get('raw_match_records'))} "
            "top-level match/tie payloads, "
            f"{_fmt_int(stats.get('day_files_pending'))} pending",
        ],
    ]
    return render_source_coverage("ITTF Results", "ingest_results_ittf", rows)


def build_multisport_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Multi-Sport Games and Euro Majors Wikipedia pages."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(DISTINCT event_key)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS events_active,
            (
                SELECT COUNT(*)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS pages_active,
            (
                SELECT COUNT(*)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL AND lang = 'en'
            ) AS pages_en,
            (
                SELECT COUNT(*)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL AND lang = 'de'
            ) AS pages_de,
            (
                SELECT MIN(event_start_date)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS min_start_date,
            (
                SELECT MAX(event_end_date)
                FROM ingest_multisport.event_targets
                WHERE is_active AND superseded_by IS NULL
            ) AS max_end_date,
            (SELECT COUNT(*) FROM ingest_multisport.pages_raw) AS pages_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_multisport.pages_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_multisport.pages_pending) AS pages_pending
        ;
        """,
    )
    date_span = format_span(stats.get("min_start_date"), stats.get("max_end_date"))
    rows = [
        [
            "Active target pages (`ingest_multisport.event_targets`)",
            _fmt_int(stats.get("pages_active")),
            f"{_fmt_int(stats.get('events_active'))} events ({date_span}), "
            f"{_fmt_int(stats.get('pages_en'))} en / "
            f"{_fmt_int(stats.get('pages_de'))} de",
        ],
        [
            "Wikipedia pages fetched (`ingest_multisport.pages_raw`)",
            _fmt_int(stats.get("pages_fetched")),
            f"{_fmt_int(stats.get('raw_match_records'))} raw match rows, "
            f"{_fmt_int(stats.get('pages_pending'))} pending",
        ],
    ]
    return render_source_coverage(
        "Multi-Sport & Euro Majors", "ingest_multisport", rows
    )
