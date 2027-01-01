"""Ingestion coverage sections for Asian and Americas domestic competitions.

Covers the seven domestic league and national championship sources across Asia
and North America:
- ``ingest_tleague``: Japan T.League
- ``ingest_mltt``: USA Major League Table Tennis (MLTT)
- ``ingest_jtta``: All-Japan Table Tennis Championships (JTTA)
- ``ingest_china``: Chinese Domestic (CTTSL, National Games, Championships)
- ``ingest_utt``: India Ultimate Table Tennis (UTT)
- ``ingest_korea``: Korean KSOC national events and KTTP pro league
- ``ingest_usa``: USA Nationals and US Open (Omnipong)
"""

from __future__ import annotations

from typing import Any

from psycopg import Connection

from tt_stats.summary_sections.helpers import (
    _fetch_one,
    _fmt_int,
    _regclass_exists,
    format_span,
    render_source_coverage,
)


def build_tleague_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Japan T.League."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_tleague.season_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_tleague.season_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_tleague.season_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_tleague.schedules_raw) AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_tleague.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_tleague.matches_raw) AS matches_fetched,
            (SELECT COUNT(*) FROM ingest_tleague.matches_pending) AS matches_pending,
            (
                SELECT COUNT(*)
                FROM ingest_tleague.players_raw
                WHERE received_count > 0
            ) AS players_fetched,
            (
                SELECT COUNT(*)
                FROM ingest_tleague.players_raw
                WHERE received_count = 0
            ) AS players_not_found,
            (SELECT COUNT(*) FROM ingest_tleague.players_pending) AS players_pending
        ;
        """,
    )
    seasons_discovered = int(stats.get("seasons_discovered", 0))
    season_span = format_span(
        stats.get("min_season"),
        stats.get("max_season"),
        empty="none",
        require_truthy=True,
    )
    rows = [
        [
            "Seasons discovered",
            _fmt_int(seasons_discovered),
            f"span: {season_span}",
        ],
        [
            "Season targets -> schedules fetched",
            f"{_fmt_int(int(stats.get('schedules_fetched', 0)))} / "
            f"{_fmt_int(seasons_discovered)}",
            f"{_fmt_int(stats.get('schedules_pending'))} pending",
        ],
        [
            "Finished ties -> matches fetched",
            _fmt_int(int(stats.get("matches_fetched", 0))),
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
        [
            "Player profiles fetched",
            _fmt_int(int(stats.get("players_fetched", 0))),
            f"{_fmt_int(int(stats.get('players_not_found', 0)))} not_found sentinels, "
            f"{_fmt_int(stats.get('players_pending'))} pending",
        ],
    ]
    return render_source_coverage("Japan T.League", "ingest_tleague", rows)


def build_mltt_section(conn: Connection[Any]) -> str:
    """Build coverage summary for USA Major League Table Tennis (MLTT)."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_mltt.season_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_mltt.season_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_mltt.season_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_mltt.schedule_targets)
                AS schedules_discovered,
            (SELECT COUNT(*) FROM ingest_mltt.schedule_matches_raw)
                AS schedules_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_mltt.schedule_matches_raw
            ) AS scheduled_ties,
            (SELECT COUNT(*) FROM ingest_mltt.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_mltt.matches_raw)
                AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_mltt.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_mltt.matches_pending)
                AS matches_pending
        ;
        """,
    )
    season_span = format_span(
        stats.get("min_season"),
        stats.get("max_season"),
        empty="none",
        require_truthy=True,
    )
    rows = [
        [
            "In-scope seasons discovered",
            _fmt_int(int(stats.get("seasons_discovered", 0))),
            f"seasons: {season_span}",
        ],
        [
            "Weekend schedules fetched",
            f"{_fmt_int(int(stats.get('schedules_fetched', 0)))} / "
            f"{_fmt_int(int(stats.get('schedules_discovered', 0)))}",
            f"{_fmt_int(int(stats.get('scheduled_ties', 0)))} scheduled ties, "
            f"{_fmt_int(stats.get('schedules_pending'))} pending",
        ],
        [
            "Team tie box scores fetched",
            _fmt_int(int(stats.get("matches_fetched", 0))),
            f"{_fmt_int(int(stats.get('raw_rubber_records', 0)))} raw rubbers, "
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
    ]
    return render_source_coverage("Major League Table Tennis", "ingest_mltt", rows)


def build_jtta_section(conn: Connection[Any]) -> str:
    """Build coverage summary for All-Japan Table Tennis Championships (JTTA)."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_jtta.edition_targets)
                AS editions_discovered,
            (SELECT MIN(event_year) FROM ingest_jtta.edition_targets)
                AS min_event_year,
            (SELECT MAX(event_year) FROM ingest_jtta.edition_targets)
                AS max_event_year,
            (SELECT COUNT(*) FROM ingest_jtta.timetable_targets)
                AS timetables_discovered,
            (SELECT COUNT(*) FROM ingest_jtta.timetables_raw)
                AS timetables_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_jtta.timetables_raw
            ) AS timetable_slots,
            (SELECT COUNT(*) FROM ingest_jtta.timetables_pending)
                AS timetables_pending,
            (SELECT COUNT(*) FROM ingest_jtta.matches_raw)
                AS match_sheets_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_jtta.matches_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_jtta.matches_pending)
                AS matches_pending
        ;
        """,
    )
    year_span = format_span(
        stats.get("min_event_year"),
        stats.get("max_event_year"),
        empty="none",
        require_truthy=True,
    )
    rows = [
        [
            "In-scope editions discovered",
            _fmt_int(int(stats.get("editions_discovered", 0))),
            f"years: {year_span}",
        ],
        [
            "Daily timetables fetched",
            f"{_fmt_int(int(stats.get('timetables_fetched', 0)))} / "
            f"{_fmt_int(int(stats.get('timetables_discovered', 0)))}",
            f"{_fmt_int(int(stats.get('timetable_slots', 0)))} schedule slots, "
            f"{_fmt_int(stats.get('timetables_pending'))} pending",
        ],
        [
            "Senior singles match sheets fetched",
            _fmt_int(int(stats.get("match_sheets_fetched", 0))),
            f"{_fmt_int(int(stats.get('raw_match_records', 0)))} raw matches, "
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
    ]
    return render_source_coverage("All-Japan Championships", "ingest_jtta", rows)


def build_china_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Chinese Domestic competitions."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_china.event_targets WHERE is_active)
                AS events_discovered,
            (SELECT MIN(season) FROM ingest_china.event_targets WHERE is_active)
                AS min_season,
            (SELECT MAX(season) FROM ingest_china.event_targets WHERE is_active)
                AS max_season,
            (SELECT COUNT(*) FROM ingest_china.events_raw)
                AS events_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_china.events_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_china.events_pending)
                AS events_pending,
            (SELECT COUNT(*) FROM ingest_china.players_raw)
                AS player_profiles_fetched,
            (SELECT COUNT(*) FROM ingest_china.players_pending)
                AS players_pending
        ;
        """,
    )
    events_discovered = stats.get("events_discovered") or 0
    season_span = format_span(
        stats.get("min_season"),
        stats.get("max_season"),
        sep="..",
    )
    rows = [
        [
            "Active event targets (`ingest_china.event_targets`)",
            _fmt_int(events_discovered),
            f"Seasons {season_span}",
        ],
        [
            "Events fetched (`ingest_china.events_raw`)",
            _fmt_int(stats.get("events_fetched")),
            f"{_fmt_int(stats.get('raw_match_records'))} raw matches, "
            f"{_fmt_int(stats.get('events_pending'))} pending",
        ],
        [
            "Player profiles fetched (`ingest_china.players_raw`)",
            _fmt_int(stats.get("player_profiles_fetched")),
            f"{_fmt_int(stats.get('players_pending'))} pending",
        ],
    ]
    return render_source_coverage("Chinese Domestic", "ingest_china", rows)


def build_utt_section(conn: Connection[Any]) -> str:
    """Build coverage summary for India Ultimate Table Tennis (UTT)."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_utt.season_targets)
                AS seasons_discovered,
            (SELECT MIN(season_number) FROM ingest_utt.season_targets)
                AS min_season,
            (SELECT MAX(season_number) FROM ingest_utt.season_targets)
                AS max_season,
            (SELECT COUNT(*) FROM ingest_utt.fixtures_raw)
                AS fixtures_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_utt.fixtures_raw
            ) AS scheduled_ties,
            (SELECT COUNT(*) FROM ingest_utt.fixtures_pending)
                AS fixtures_pending,
            (SELECT COUNT(*) FROM ingest_utt.matches_raw)
                AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_utt.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_utt.matches_pending)
                AS matches_pending
        ;
        """,
    )
    min_season = stats.get("min_season")
    max_season = stats.get("max_season")
    season_span = (
        f"Season {min_season} to Season {max_season}"
        if min_season is not None and max_season is not None
        else "-"
    )
    rows = [
        [
            "In-scope seasons (`ingest_utt.season_targets`)",
            _fmt_int(stats.get("seasons_discovered")),
            season_span,
        ],
        [
            "Season fixtures (`ingest_utt.fixtures_raw`)",
            _fmt_int(stats.get("fixtures_fetched")),
            f"{_fmt_int(stats.get('scheduled_ties'))} scheduled ties, "
            f"{_fmt_int(stats.get('fixtures_pending'))} pending",
        ],
        [
            "Team tie match-centers (`ingest_utt.matches_raw`)",
            _fmt_int(stats.get("matches_fetched")),
            f"{_fmt_int(stats.get('raw_rubber_records'))} raw rubbers, "
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
    ]
    return render_source_coverage("Ultimate Table Tennis", "ingest_utt", rows)


def _fetch_korea_ksoc_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query Korean KSOC event, division, schedule, match, and roster counts."""
    return _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_korea.ksoc_event_targets WHERE is_active)
                AS ksoc_events_active,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_event_targets WHERE NOT is_active)
                AS ksoc_events_inactive,
            (
                SELECT MIN(COALESCE(start_date, end_date))
                FROM ingest_korea.ksoc_event_targets
                WHERE is_active
            ) AS ksoc_min_date,
            (
                SELECT MAX(COALESCE(end_date, start_date))
                FROM ingest_korea.ksoc_event_targets
                WHERE is_active
            ) AS ksoc_max_date,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_division_targets AS dt
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON dt.to_cd = et.to_cd
                WHERE dt.is_active AND et.is_active
            ) AS ksoc_divisions_active,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_divisions_pending)
                AS ksoc_divisions_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_schedules_raw AS s
                INNER JOIN ingest_korea.ksoc_division_targets AS dt
                    ON s.to_cd = dt.to_cd
                   AND s.kind_cd = dt.kind_cd
                   AND s.detail_class_cd = dt.detail_class_cd
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON dt.to_cd = et.to_cd
                WHERE dt.is_active AND et.is_active
            ) AS ksoc_schedules_fetched,
            (
                SELECT COALESCE(SUM(s.received_count), 0)
                FROM ingest_korea.ksoc_schedules_raw AS s
                INNER JOIN ingest_korea.ksoc_division_targets AS dt
                    ON s.to_cd = dt.to_cd
                   AND s.kind_cd = dt.kind_cd
                   AND s.detail_class_cd = dt.detail_class_cd
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON dt.to_cd = et.to_cd
                WHERE dt.is_active AND et.is_active
            ) AS ksoc_schedule_matches,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_schedules_pending)
                AS ksoc_schedules_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_matches_raw AS m
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON m.to_cd = et.to_cd
                WHERE et.is_active
            ) AS ksoc_matches_fetched,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_matches_pending)
                AS ksoc_matches_pending,
            (
                SELECT COUNT(*)
                FROM ingest_korea.ksoc_rosters_raw AS r
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON r.to_cd = et.to_cd
                WHERE et.is_active
            ) AS ksoc_rosters_fetched,
            (
                SELECT COALESCE(SUM(r.received_count), 0)
                FROM ingest_korea.ksoc_rosters_raw AS r
                INNER JOIN ingest_korea.ksoc_event_targets AS et
                    ON r.to_cd = et.to_cd
                WHERE et.is_active
            ) AS ksoc_roster_athletes,
            (SELECT COUNT(*) FROM ingest_korea.ksoc_rosters_pending)
                AS ksoc_rosters_pending
        ;
        """,
    )


def _fetch_korea_kttp_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query Korean KTTP pro league competition, result card, and player counts."""
    return _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_korea.kttp_competition_targets WHERE is_active)
                AS kttp_comps_active,
            (
                SELECT COUNT(*)
                FROM ingest_korea.kttp_competition_targets
                WHERE NOT is_active
            ) AS kttp_comps_inactive,
            (
                SELECT MIN(competition_year)
                FROM ingest_korea.kttp_competition_targets
                WHERE is_active
            ) AS kttp_min_year,
            (
                SELECT MAX(competition_year)
                FROM ingest_korea.kttp_competition_targets
                WHERE is_active
            ) AS kttp_max_year,
            (
                SELECT COUNT(*)
                FROM ingest_korea.kttp_results_raw AS rr
                INNER JOIN ingest_korea.kttp_competition_targets AS ct
                    ON rr.competition_key = ct.competition_key
                WHERE ct.is_active
            ) AS kttp_results_fetched,
            (
                SELECT COALESCE(SUM(rr.received_count), 0)
                FROM ingest_korea.kttp_results_raw AS rr
                INNER JOIN ingest_korea.kttp_competition_targets AS ct
                    ON rr.competition_key = ct.competition_key
                WHERE ct.is_active
            ) AS kttp_result_cards,
            (SELECT COUNT(*) FROM ingest_korea.kttp_results_pending)
                AS kttp_results_pending,
            (SELECT COUNT(*) FROM ingest_korea.kttp_team_rosters_raw)
                AS kttp_team_rosters_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_korea.kttp_team_rosters_raw
            ) AS kttp_team_roster_players,
            (SELECT COUNT(*) FROM ingest_korea.kttp_players_raw)
                AS kttp_players_fetched,
            (SELECT COUNT(*) FROM ingest_korea.kttp_players_pending)
                AS kttp_players_pending
        ;
        """,
    )


def build_korea_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Korean KSOC events and KTTP pro league."""
    ksoc = _fetch_korea_ksoc_stats(conn)
    kttp = _fetch_korea_kttp_stats(conn)
    ksoc_span = format_span(ksoc.get("ksoc_min_date"), ksoc.get("ksoc_max_date"))
    kttp_span = format_span(kttp.get("kttp_min_year"), kttp.get("kttp_max_year"))
    rows = [
        [
            "Active KSOC events (`ingest_korea.ksoc_event_targets`)",
            _fmt_int(ksoc.get("ksoc_events_active")),
            f"Dates {ksoc_span}, {_fmt_int(ksoc.get('ksoc_events_inactive'))} excluded",
        ],
        [
            "Active KSOC divisions (`ingest_korea.ksoc_division_targets`)",
            _fmt_int(ksoc.get("ksoc_divisions_active")),
            f"{_fmt_int(ksoc.get('ksoc_divisions_pending'))} events pending",
        ],
        [
            "KSOC schedules fetched (`ingest_korea.ksoc_schedules_raw`)",
            _fmt_int(ksoc.get("ksoc_schedules_fetched")),
            f"{_fmt_int(ksoc.get('ksoc_schedule_matches'))} schedule rows, "
            f"{_fmt_int(ksoc.get('ksoc_schedules_pending'))} pending",
        ],
        [
            "KSOC matches fetched (`ingest_korea.ksoc_matches_raw`)",
            _fmt_int(ksoc.get("ksoc_matches_fetched")),
            f"{_fmt_int(ksoc.get('ksoc_matches_pending'))} pending",
        ],
        [
            "KSOC rosters fetched (`ingest_korea.ksoc_rosters_raw`)",
            _fmt_int(ksoc.get("ksoc_rosters_fetched")),
            f"{_fmt_int(ksoc.get('ksoc_roster_athletes'))} athletes, "
            f"{_fmt_int(ksoc.get('ksoc_rosters_pending'))} pending",
        ],
        [
            "Active KTTP competitions (`ingest_korea.kttp_competition_targets`)",
            _fmt_int(kttp.get("kttp_comps_active")),
            f"Years {kttp_span}, {_fmt_int(kttp.get('kttp_comps_inactive'))} excluded",
        ],
        [
            "KTTP results fetched (`ingest_korea.kttp_results_raw`)",
            _fmt_int(kttp.get("kttp_results_fetched")),
            f"{_fmt_int(kttp.get('kttp_result_cards'))} result cards, "
            f"{_fmt_int(kttp.get('kttp_results_pending'))} pending",
        ],
        [
            "KTTP team rosters (`ingest_korea.kttp_team_rosters_raw`)",
            _fmt_int(kttp.get("kttp_team_rosters_fetched")),
            f"{_fmt_int(kttp.get('kttp_team_roster_players'))} roster entries",
        ],
        [
            "KTTP player profiles (`ingest_korea.kttp_players_raw`)",
            _fmt_int(kttp.get("kttp_players_fetched")),
            f"{_fmt_int(kttp.get('kttp_players_pending'))} pending",
        ],
    ]
    return render_source_coverage("Korean Competitions", "ingest_korea", rows)


def build_usa_section(conn: Connection[Any]) -> str | None:
    """Build coverage summary for USA Nationals and US Open when migrated."""
    if not _regclass_exists(conn, "ingest_usa.tournament_targets"):
        return None
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_usa.tournament_targets)
                AS tournaments_discovered,
            (SELECT MIN(event_year) FROM ingest_usa.tournament_targets)
                AS min_event_year,
            (SELECT MAX(event_year) FROM ingest_usa.tournament_targets)
                AS max_event_year,
            (SELECT COUNT(*) FROM ingest_usa.draw_targets)
                AS draw_targets,
            (SELECT COUNT(*) FROM ingest_usa.summaries_raw)
                AS summaries_fetched,
            (SELECT COUNT(*) FROM ingest_usa.summaries_pending)
                AS summaries_pending,
            (SELECT COUNT(*) FROM ingest_usa.rosters_raw)
                AS rosters_fetched,
            (SELECT COUNT(*) FROM ingest_usa.rosters_pending)
                AS rosters_pending,
            (SELECT COUNT(*) FROM ingest_usa.draws_raw)
                AS draws_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_usa.draws_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_usa.draws_pending)
                AS draws_pending
        ;
        """,
    )
    if not stats:
        return None
    year_span = format_span(
        stats.get("min_event_year"),
        stats.get("max_event_year"),
        require_truthy=True,
    )
    rows = [
        [
            "Tournaments discovered (`ingest_usa.tournament_targets`)",
            _fmt_int(stats.get("tournaments_discovered")),
            f"years: {year_span}",
        ],
        [
            "Summaries fetched (`ingest_usa.summaries_raw`)",
            _fmt_int(stats.get("summaries_fetched")),
            f"{_fmt_int(stats.get('summaries_pending'))} pending",
        ],
        [
            "Rosters fetched (`ingest_usa.rosters_raw`)",
            _fmt_int(stats.get("rosters_fetched")),
            f"{_fmt_int(stats.get('rosters_pending'))} pending",
        ],
        [
            "Draws fetched (`ingest_usa.draws_raw`)",
            f"{_fmt_int(stats.get('draws_fetched'))} / "
            f"{_fmt_int(stats.get('draw_targets'))}",
            f"{_fmt_int(stats.get('raw_match_records'))} raw match rows, "
            f"{_fmt_int(stats.get('draws_pending'))} pending",
        ],
    ]
    return render_source_coverage("USA Nationals & US Open", "ingest_usa", rows)
