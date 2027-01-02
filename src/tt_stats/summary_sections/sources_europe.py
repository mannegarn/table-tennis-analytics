"""Ingestion coverage sections for European domestic leagues and championships.

Covers the nine European national and club sources:
- ``ingest_ttbl``: German Men's TTBL (1. Bundesliga and DTTB-Pokal Herren)
- ``ingest_ttbl_damen``: German Women's 1. Bundesliga and DTTB-Pokal Damen
- ``ingest_pl_superliga``: Polish Superliga and Ekstraklasa
- ``ingest_uk``: British League Premier and English Senior National Championships
- ``ingest_sweden``: Swedish Pingisligan and Bordtennis-SM
- ``ingest_ukraine``: Ukrainian Super League and National Championships
- ``ingest_russia``: Russian PLNT Premier League and FNTR flagship events
- ``ingest_spain``: Spanish Superdivision (jornada and player_reconstruct modes)
- ``ingest_germany_dm``: German National Championships (MKTT archive)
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


def build_ttbl_section(conn: Connection[Any]) -> str:
    """Build coverage summary for German Men's TTBL and DTTB-Pokal."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(DISTINCT season) FROM ingest_ttbl.gameday_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_ttbl.gameday_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_ttbl.gameday_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_ttbl.gameday_targets) AS gameday_targets,
            (SELECT COUNT(*) FROM ingest_ttbl.gameday_targets
             WHERE competition = 'bundesliga') AS bundesliga_gameday_targets,
            (SELECT COUNT(*) FROM ingest_ttbl.gameday_targets
             WHERE competition = 'pokal') AS pokal_gameday_targets,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_raw) AS gamedays_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_raw
             WHERE competition = 'bundesliga') AS bundesliga_gamedays_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_raw
             WHERE competition = 'pokal') AS pokal_gamedays_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.gamedays_pending) AS gamedays_pending,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_raw) AS matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_raw
             WHERE competition = 'bundesliga') AS bundesliga_matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_raw
             WHERE competition = 'pokal') AS pokal_matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.matches_pending) AS matches_pending,
            (SELECT COUNT(*) FROM ingest_ttbl.players_raw) AS players_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl.players_pending) AS players_pending
        ;
        """,
    )
    season_span = format_span(
        stats.get("min_season"),
        stats.get("max_season"),
        empty="none",
        require_truthy=True,
    )
    bl_gd_fetched = int(stats.get("bundesliga_gamedays_fetched", 0))
    bl_gd_targets = int(stats.get("bundesliga_gameday_targets", 0))
    pokal_gd_fetched = int(stats.get("pokal_gamedays_fetched", 0))
    pokal_gd_targets = int(stats.get("pokal_gameday_targets", 0))
    bl_matches = int(stats.get("bundesliga_matches_fetched", 0))
    pokal_matches = int(stats.get("pokal_matches_fetched", 0))
    rows = [
        [
            "Seasons discovered",
            _fmt_int(int(stats.get("seasons_discovered", 0))),
            f"span: {season_span}",
        ],
        [
            "Gameday targets -> schedule fetched",
            f"{_fmt_int(int(stats.get('gamedays_fetched', 0)))} / "
            f"{_fmt_int(int(stats.get('gameday_targets', 0)))}",
            (
                f"{_fmt_int(stats.get('gamedays_pending'))} pending "
                f"(Bundesliga {_fmt_int(bl_gd_fetched)}/{_fmt_int(bl_gd_targets)}, "
                f"Pokal {_fmt_int(pokal_gd_fetched)}/{_fmt_int(pokal_gd_targets)})"
            ),
        ],
        [
            "Finished ties -> matches fetched",
            _fmt_int(int(stats.get("matches_fetched", 0))),
            (
                f"{_fmt_int(stats.get('matches_pending'))} pending "
                f"(Bundesliga {_fmt_int(bl_matches)}, Pokal {_fmt_int(pokal_matches)})"
            ),
        ],
        [
            "Seen league players -> profiles fetched",
            _fmt_int(int(stats.get("players_fetched", 0))),
            f"{_fmt_int(stats.get('players_pending'))} pending",
        ],
    ]
    return render_source_coverage("TTBL", "ingest_ttbl", rows)


def build_ttbl_damen_section(conn: Connection[Any]) -> str:
    """Build coverage summary for German Women's 1. Bundesliga and Pokal."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(DISTINCT season) FROM ingest_ttbl_damen.group_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_ttbl_damen.group_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_ttbl_damen.group_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.group_targets) AS group_targets,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.groups_raw) AS groups_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.groups_pending) AS groups_pending,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.matches_raw) AS matches_fetched,
            (SELECT COUNT(*) FROM ingest_ttbl_damen.matches_pending) AS matches_pending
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
            "Seasons discovered",
            _fmt_int(int(stats.get("seasons_discovered", 0))),
            f"span: {season_span}",
        ],
        [
            "Group targets -> schedule fetched",
            f"{_fmt_int(int(stats.get('groups_fetched', 0)))} / "
            f"{_fmt_int(int(stats.get('group_targets', 0)))}",
            f"{_fmt_int(stats.get('groups_pending'))} pending",
        ],
        [
            "Finished ties -> matches fetched",
            _fmt_int(int(stats.get("matches_fetched", 0))),
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
    ]
    if (
        _regclass_exists(conn, "ingest_ttbl_damen.clicktt_groups_raw")
        and _regclass_exists(conn, "ingest_ttbl_damen.clicktt_matches_raw")
        and _regclass_exists(conn, "ingest_ttbl_damen.clicktt_groups_pending")
        and _regclass_exists(conn, "ingest_ttbl_damen.clicktt_matches_pending")
    ):
        clicktt = _fetch_one(
            conn,
            """
            SELECT
                (SELECT COUNT(*) FROM ingest_ttbl_damen.clicktt_groups_raw)
                    AS clicktt_groups_fetched,
                (SELECT COUNT(*) FROM ingest_ttbl_damen.clicktt_groups_pending)
                    AS clicktt_groups_pending,
                (SELECT COUNT(*) FROM ingest_ttbl_damen.clicktt_matches_raw)
                    AS clicktt_matches_fetched,
                (
                    SELECT COUNT(*)
                    FROM ingest_ttbl_damen.clicktt_matches_pending
                    WHERE reason = 'new'
                ) AS clicktt_matches_pending_new,
                (
                    SELECT COUNT(*)
                    FROM ingest_ttbl_damen.clicktt_matches_pending
                    WHERE reason = 'overlap'
                ) AS clicktt_matches_pending_overlap
            ;
            """,
        )
        overlap_pending = int(clicktt.get("clicktt_matches_pending_overlap", 0))
        new_pending = _fmt_int(clicktt.get("clicktt_matches_pending_new"))
        match_pending_note = f"{new_pending} pending"
        if overlap_pending > 0:
            match_pending_note += f" (+{_fmt_int(overlap_pending)} overlap)"
        rows.extend(
            [
                [
                    "Click-TT schedules fetched "
                    "(`ingest_ttbl_damen.clicktt_groups_raw`)",
                    _fmt_int(int(clicktt.get("clicktt_groups_fetched", 0))),
                    f"{_fmt_int(clicktt.get('clicktt_groups_pending'))} pending",
                ],
                [
                    "Click-TT match reports fetched "
                    "(`ingest_ttbl_damen.clicktt_matches_raw`)",
                    _fmt_int(int(clicktt.get("clicktt_matches_fetched", 0))),
                    match_pending_note,
                ],
            ]
        )
    return render_source_coverage("TTBL Damen", "ingest_ttbl_damen", rows)


def build_pl_superliga_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Polish Superliga and Ekstraklasa."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_pl_superliga.league_targets)
                AS leagues_discovered,
            (SELECT MIN(season) FROM ingest_pl_superliga.league_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_pl_superliga.league_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_pl_superliga.schedules_raw)
                AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_pl_superliga.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_pl_superliga.matches_raw)
                AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_pl_superliga.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_pl_superliga.matches_pending)
                AS matches_pending,
            (SELECT COUNT(*) FROM ingest_pl_superliga.teams_raw) AS teams_fetched,
            (SELECT COUNT(*) FROM ingest_pl_superliga.teams_pending) AS teams_pending,
            (SELECT COUNT(*) FROM ingest_pl_superliga.players_raw) AS players_fetched,
            (SELECT COUNT(*) FROM ingest_pl_superliga.players_pending)
                AS players_pending
        ;
        """,
    )
    leagues_discovered = int(stats.get("leagues_discovered", 0))
    season_span = format_span(
        stats.get("min_season"),
        stats.get("max_season"),
        empty="none",
        require_truthy=True,
    )
    rows = [
        [
            "In-scope leagues discovered (Superliga + Ekstraklasa)",
            _fmt_int(leagues_discovered),
            f"seasons: {season_span}",
        ],
        [
            "League schedules fetched",
            f"{_fmt_int(int(stats.get('schedules_fetched', 0)))} / "
            f"{_fmt_int(leagues_discovered)}",
            f"{_fmt_int(stats.get('schedules_pending'))} pending",
        ],
        [
            "Team tie protocols fetched",
            _fmt_int(int(stats.get("matches_fetched", 0))),
            f"{_fmt_int(int(stats.get('raw_rubber_records', 0)))} raw rubbers, "
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
        [
            "Club pages fetched (equipment & rosters)",
            _fmt_int(int(stats.get("teams_fetched", 0))),
            f"{_fmt_int(stats.get('teams_pending'))} pending",
        ],
        [
            "Per-season player profiles fetched",
            _fmt_int(int(stats.get("players_fetched", 0))),
            f"{_fmt_int(stats.get('players_pending'))} pending",
        ],
    ]
    return render_source_coverage(
        "Polish Superliga/Ekstraklasa", "ingest_pl_superliga", rows
    )


def build_uk_section(conn: Connection[Any]) -> str:
    """Build coverage summary for British League Premier and English Nationals."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(DISTINCT season) FROM ingest_uk.division_targets)
                AS seasons_discovered,
            (SELECT MIN(season) FROM ingest_uk.division_targets) AS min_season,
            (SELECT MAX(season) FROM ingest_uk.division_targets) AS max_season,
            (SELECT COUNT(*) FROM ingest_uk.division_targets)
                AS divisions_discovered,
            (SELECT COUNT(*) FROM ingest_uk.division_matches_raw)
                AS divisions_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_uk.division_matches_raw
            ) AS scheduled_ties,
            (SELECT COUNT(*) FROM ingest_uk.divisions_pending)
                AS divisions_pending,
            (SELECT COUNT(*) FROM ingest_uk.matches_raw) AS matches_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_uk.matches_raw
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_uk.matches_pending) AS matches_pending,
            (SELECT COUNT(*) FROM ingest_uk.nationals_event_targets)
                AS nationals_editions_discovered,
            (SELECT MIN(event_year) FROM ingest_uk.nationals_event_targets)
                AS nationals_min_year,
            (SELECT MAX(event_year) FROM ingest_uk.nationals_event_targets)
                AS nationals_max_year,
            (SELECT COUNT(*) FROM ingest_uk.nationals_events_raw)
                AS nationals_events_fetched,
            (SELECT COUNT(*) FROM ingest_uk.nationals_events_pending)
                AS nationals_events_pending,
            (SELECT COUNT(*) FROM ingest_uk.nationals_official_results_raw)
                AS nationals_results_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_uk.nationals_official_results_raw
            ) AS nationals_raw_doc_rows,
            (
                SELECT COALESCE(SUM(unique_document_count), 0)
                FROM ingest_uk.nationals_official_results_raw
            ) AS nationals_unique_docs,
            (SELECT COUNT(*) FROM ingest_uk.nationals_official_results_pending)
                AS nationals_results_pending,
            (SELECT COUNT(*) FROM ingest_uk.nationals_match_cards_raw)
                AS nationals_match_cards_fetched,
            (SELECT COUNT(*) FROM ingest_uk.nationals_match_cards_pending)
                AS nationals_match_cards_pending
        ;
        """,
    )
    season_span = format_span(
        stats.get("min_season"),
        stats.get("max_season"),
        empty="none",
        require_truthy=True,
    )
    nat_year_span = format_span(
        stats.get("nationals_min_year"),
        stats.get("nationals_max_year"),
        empty="none",
    )
    rows = [
        [
            "British League Premier seasons (`ingest_uk.division_targets`)",
            _fmt_int(int(stats.get("seasons_discovered", 0))),
            f"seasons: {season_span}",
        ],
        [
            "British League Premier divisions (`ingest_uk.division_matches_raw`)",
            f"{_fmt_int(int(stats.get('divisions_fetched', 0)))} / "
            f"{_fmt_int(int(stats.get('divisions_discovered', 0)))}",
            f"{_fmt_int(int(stats.get('scheduled_ties', 0)))} ties, "
            f"{_fmt_int(stats.get('divisions_pending'))} pending",
        ],
        [
            "British League Premier match cards (`ingest_uk.matches_raw`)",
            _fmt_int(int(stats.get("matches_fetched", 0))),
            f"{_fmt_int(int(stats.get('raw_rubber_records', 0)))} raw rubbers, "
            f"{_fmt_int(stats.get('matches_pending'))} pending",
        ],
        [
            "English Nationals editions (`ingest_uk.nationals_event_targets`)",
            _fmt_int(int(stats.get("nationals_editions_discovered", 0))),
            f"years: {nat_year_span}, "
            f"{_fmt_int(int(stats.get('nationals_events_fetched', 0)))} "
            f"event names fetched "
            f"({_fmt_int(stats.get('nationals_events_pending'))} pending)",
        ],
        [
            "English Nationals official results "
            "(`ingest_uk.nationals_official_results_raw`)",
            _fmt_int(int(stats.get("nationals_results_fetched", 0))),
            f"{_fmt_int(int(stats.get('nationals_unique_docs', 0)))} unique docs "
            f"({_fmt_int(int(stats.get('nationals_raw_doc_rows', 0)))} raw rows), "
            f"{_fmt_int(stats.get('nationals_results_pending'))} pending",
        ],
        [
            "English Nationals match cards (`ingest_uk.nationals_match_cards_raw`)",
            _fmt_int(int(stats.get("nationals_match_cards_fetched", 0))),
            f"{_fmt_int(stats.get('nationals_match_cards_pending'))} pending",
        ],
    ]
    return render_source_coverage("UK Competitions", "ingest_uk", rows)


def build_sweden_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Swedish Pingisligan and Bordtennis-SM."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_season_targets)
                AS season_phases_discovered,
            (SELECT MIN(season) FROM ingest_sweden.ttstat_season_targets)
                AS min_season,
            (SELECT MAX(season) FROM ingest_sweden.ttstat_season_targets)
                AS max_season,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_schedules_raw)
                AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_matches_raw)
                AS ties_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_sweden.ttstat_matches_raw
            ) AS ttstat_rubbers_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_matches_pending)
                AS ties_pending,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_players_raw)
                AS ttstat_players_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.ttstat_players_pending)
                AS ttstat_players_pending,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_event_targets)
                AS sm_events_discovered,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_category_targets)
                AS sm_categories_discovered,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_category_matches_raw)
                AS sm_categories_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_sweden.sbtf_category_matches_raw
            ) AS sm_matches_fetched,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_category_matches_pending)
                AS sm_categories_pending,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_event_participants_raw)
                AS sm_participants_events_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_sweden.sbtf_event_participants_raw
            ) AS sm_participants_rows,
            (SELECT COUNT(*) FROM ingest_sweden.sbtf_event_participants_pending)
                AS sm_participants_pending
        ;
        """,
    )
    season_span = format_span(stats.get("min_season"), stats.get("max_season"))
    rows = [
        [
            "Pingisligan season-phases (`ingest_sweden.ttstat_season_targets`)",
            _fmt_int(stats.get("season_phases_discovered")),
            f"Seasons {season_span}",
        ],
        [
            "Pingisligan schedules fetched (`ingest_sweden.ttstat_schedules_raw`)",
            _fmt_int(stats.get("schedules_fetched")),
            f"{_fmt_int(stats.get('schedules_pending'))} pending",
        ],
        [
            "Pingisligan ties fetched (`ingest_sweden.ttstat_matches_raw`)",
            _fmt_int(stats.get("ties_fetched")),
            f"{_fmt_int(stats.get('ttstat_rubbers_fetched'))} raw rubbers, "
            f"{_fmt_int(stats.get('ties_pending'))} pending",
        ],
        [
            "Pingisligan player bios (`ingest_sweden.ttstat_players_raw`)",
            _fmt_int(stats.get("ttstat_players_fetched")),
            f"{_fmt_int(stats.get('ttstat_players_pending'))} pending",
        ],
        [
            "Bordtennis-SM categories (`ingest_sweden.sbtf_category_matches_raw`)",
            _fmt_int(stats.get("sm_categories_fetched")),
            f"{_fmt_int(stats.get('sm_events_discovered'))} events, "
            f"{_fmt_int(stats.get('sm_categories_discovered'))} categories, "
            f"{_fmt_int(stats.get('sm_matches_fetched'))} raw matches, "
            f"{_fmt_int(stats.get('sm_categories_pending'))} pending",
        ],
        [
            "Bordtennis-SM rosters (`ingest_sweden.sbtf_event_participants_raw`)",
            _fmt_int(stats.get("sm_participants_events_fetched")),
            f"{_fmt_int(stats.get('sm_participants_rows'))} participant rows, "
            f"{_fmt_int(stats.get('sm_participants_pending'))} pending",
        ],
    ]
    return render_source_coverage("Swedish Competitions", "ingest_sweden", rows)


def build_ukraine_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Ukrainian Super League and National Championships."""
    stats = _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_ukraine.tournament_targets
                WHERE is_active
            ) AS active_targets,
            (
                SELECT COUNT(*)
                FROM ingest_ukraine.tournament_targets
                WHERE NOT is_active
            ) AS inactive_targets,
            (
                SELECT COUNT(*)
                FROM ingest_ukraine.tournaments_raw AS tr
                INNER JOIN ingest_ukraine.tournament_targets AS tt
                    ON tr.tournament_slug = tt.tournament_slug
                WHERE tt.is_active
            ) AS tournaments_fetched,
            (
                SELECT COALESCE(SUM(tr.received_count), 0)
                FROM ingest_ukraine.tournaments_raw AS tr
                INNER JOIN ingest_ukraine.tournament_targets AS tt
                    ON tr.tournament_slug = tt.tournament_slug
                WHERE tt.is_active
            ) AS raw_rubber_records,
            (SELECT COUNT(*) FROM ingest_ukraine.tournaments_pending)
                AS tournaments_pending,
            (SELECT COUNT(*) FROM ingest_ukraine.players_raw)
                AS players_fetched,
            (SELECT COUNT(*) FROM ingest_ukraine.players_pending)
                AS players_pending
        ;
        """,
    )
    rows = [
        [
            "Active tournament targets (`ingest_ukraine.tournament_targets`)",
            _fmt_int(stats.get("active_targets")),
            f"{_fmt_int(stats.get('inactive_targets'))} deactivated",
        ],
        [
            "Active tournaments fetched (`ingest_ukraine.tournaments_raw`)",
            _fmt_int(stats.get("tournaments_fetched")),
            f"{_fmt_int(stats.get('raw_rubber_records'))} raw rubbers, "
            f"{_fmt_int(stats.get('tournaments_pending'))} pending",
        ],
        [
            "Player overviews (`ingest_ukraine.players_raw`)",
            _fmt_int(stats.get("players_fetched")),
            f"{_fmt_int(stats.get('players_pending'))} pending",
        ],
    ]
    return render_source_coverage("Ukrainian Competitions", "ingest_ukraine", rows)


def _fetch_russia_plnt_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query Russian PLNT Premier League target and result counts."""
    return _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_russia.plnt_targets
                WHERE is_active
            ) AS plnt_targets_active,
            (
                SELECT MIN(season_name)
                FROM ingest_russia.plnt_targets
                WHERE is_active
            ) AS plnt_min_season,
            (
                SELECT MAX(season_name)
                FROM ingest_russia.plnt_targets
                WHERE is_active
            ) AS plnt_max_season,
            (
                SELECT COUNT(*)
                FROM ingest_russia.plnt_results_raw AS pr
                INNER JOIN ingest_russia.plnt_targets AS pt
                    ON pr.season_id = pt.season_id
                   AND pr.league_id = pt.league_id
                   AND pr.sex_id = pt.sex_id
                WHERE pt.is_active
            ) AS plnt_results_fetched,
            (
                SELECT COALESCE(SUM(pr.received_count), 0)
                FROM ingest_russia.plnt_results_raw AS pr
                INNER JOIN ingest_russia.plnt_targets AS pt
                    ON pr.season_id = pt.season_id
                   AND pr.league_id = pt.league_id
                   AND pr.sex_id = pt.sex_id
                WHERE pt.is_active
            ) AS plnt_raw_records,
            (SELECT COUNT(*) FROM ingest_russia.plnt_results_pending)
                AS plnt_results_pending
        ;
        """,
    )


def _fetch_russia_fntr_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query Russian FNTR flagship championship, roster, draw, and profile counts."""
    return _fetch_one(
        conn,
        """
        SELECT
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_event_targets
                WHERE is_active
            ) AS fntr_events_active,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_event_targets
                WHERE NOT is_active
            ) AS fntr_events_inactive,
            (
                SELECT MIN(COALESCE(start_date, arrival_date, finish_date))
                FROM ingest_russia.fntr_event_targets
                WHERE is_active
            ) AS fntr_min_date,
            (
                SELECT MAX(COALESCE(finish_date, start_date, arrival_date))
                FROM ingest_russia.fntr_event_targets
                WHERE is_active
            ) AS fntr_max_date,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_championship_details_raw AS dr
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dr.championship_id = et.championship_id
                WHERE et.is_active
            ) AS fntr_details_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_championship_details_pending)
                AS fntr_details_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_discipline_targets AS dt
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active AND et.is_active
            ) AS fntr_disciplines_active,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_participants_raw AS p
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON p.championship_id = dt.championship_id
                   AND p.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active AND et.is_active
            ) AS fntr_participants_fetched,
            (
                SELECT COALESCE(SUM(p.received_count), 0)
                FROM ingest_russia.fntr_participants_raw AS p
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON p.championship_id = dt.championship_id
                   AND p.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active AND et.is_active
            ) AS fntr_participant_rows,
            (SELECT COUNT(*) FROM ingest_russia.fntr_participants_pending)
                AS fntr_participants_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_schedules_raw AS s
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON s.championship_id = dt.championship_id
                   AND s.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active AND et.is_active
            ) AS fntr_schedules_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_schedules_pending)
                AS fntr_schedules_pending,
            (
                SELECT COUNT(*)
                FROM ingest_russia.fntr_game_pages_raw AS g
                INNER JOIN ingest_russia.fntr_discipline_targets AS dt
                    ON g.championship_id = dt.championship_id
                   AND g.discipline_id = dt.discipline_id
                INNER JOIN ingest_russia.fntr_event_targets AS et
                    ON dt.championship_id = et.championship_id
                WHERE dt.is_active AND et.is_active
            ) AS fntr_game_pages_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_game_pages_pending)
                AS fntr_game_pages_pending,
            (SELECT COUNT(*) FROM ingest_russia.fntr_player_meetings_raw)
                AS fntr_meetings_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_player_meetings_pending)
                AS fntr_meetings_pending,
            (SELECT COUNT(*) FROM ingest_russia.fntr_players_raw)
                AS fntr_players_fetched,
            (SELECT COUNT(*) FROM ingest_russia.fntr_players_pending)
                AS fntr_players_pending
        ;
        """,
    )


def build_russia_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Russian PLNT league and FNTR championships."""
    plnt = _fetch_russia_plnt_stats(conn)
    fntr = _fetch_russia_fntr_stats(conn)
    plnt_span = format_span(plnt.get("plnt_min_season"), plnt.get("plnt_max_season"))
    fntr_span = format_span(fntr.get("fntr_min_date"), fntr.get("fntr_max_date"))
    rows = [
        [
            "Active PLNT targets (`ingest_russia.plnt_targets`)",
            _fmt_int(plnt.get("plnt_targets_active")),
            f"Seasons {plnt_span}",
        ],
        [
            "PLNT results fetched (`ingest_russia.plnt_results_raw`)",
            _fmt_int(plnt.get("plnt_results_fetched")),
            f"{_fmt_int(plnt.get('plnt_raw_records'))} raw records, "
            f"{_fmt_int(plnt.get('plnt_results_pending'))} pending",
        ],
        [
            "Active FNTR flagship events (`ingest_russia.fntr_event_targets`)",
            _fmt_int(fntr.get("fntr_events_active")),
            f"Dates {fntr_span}, "
            f"{_fmt_int(fntr.get('fntr_events_inactive'))} deactivated",
        ],
        [
            "FNTR event details (`ingest_russia.fntr_championship_details_raw`)",
            _fmt_int(fntr.get("fntr_details_fetched")),
            f"{_fmt_int(fntr.get('fntr_disciplines_active'))} active disciplines, "
            f"{_fmt_int(fntr.get('fntr_details_pending'))} pending",
        ],
        [
            "FNTR rosters (`ingest_russia.fntr_participants_raw`)",
            _fmt_int(fntr.get("fntr_participants_fetched")),
            f"{_fmt_int(fntr.get('fntr_participant_rows'))} participant entries, "
            f"{_fmt_int(fntr.get('fntr_participants_pending'))} pending",
        ],
        [
            "FNTR schedules (`ingest_russia.fntr_schedules_raw`)",
            _fmt_int(fntr.get("fntr_schedules_fetched")),
            f"{_fmt_int(fntr.get('fntr_schedules_pending'))} pending",
        ],
        [
            "FNTR knockout game pages (`ingest_russia.fntr_game_pages_raw`)",
            _fmt_int(fntr.get("fntr_game_pages_fetched")),
            f"{_fmt_int(fntr.get('fntr_game_pages_pending'))} pending",
        ],
        [
            "FNTR player meetings (`ingest_russia.fntr_player_meetings_raw`)",
            _fmt_int(fntr.get("fntr_meetings_fetched")),
            f"{_fmt_int(fntr.get('fntr_meetings_pending'))} pending",
        ],
        [
            "FNTR player profiles (`ingest_russia.fntr_players_raw`)",
            _fmt_int(fntr.get("fntr_players_fetched")),
            f"{_fmt_int(fntr.get('fntr_players_pending'))} pending",
        ],
    ]
    return render_source_coverage("Russian Competitions", "ingest_russia", rows)


def _fetch_spain_division_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query Spanish Superdivision targets, standings, jornadas, teams, and rankings."""
    return _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_spain.division_targets WHERE is_active)
                AS divisions_active,
            (SELECT COUNT(*) FROM ingest_spain.division_targets WHERE NOT is_active)
                AS divisions_inactive,
            (
                SELECT COUNT(*)
                FROM ingest_spain.division_targets
                WHERE is_active AND collection_mode = 'jornada'
            ) AS divisions_jornada_mode,
            (
                SELECT COUNT(*)
                FROM ingest_spain.division_targets
                WHERE is_active AND collection_mode = 'player_reconstruct'
            ) AS divisions_reconstruct_mode,
            (SELECT MIN(season) FROM ingest_spain.division_targets WHERE is_active)
                AS min_season,
            (SELECT MAX(season) FROM ingest_spain.division_targets WHERE is_active)
                AS max_season,
            (
                SELECT COUNT(*)
                FROM ingest_spain.standings_raw AS s
                INNER JOIN ingest_spain.division_targets AS dt
                    ON s.season = dt.season
                   AND s.liga_id = dt.liga_id
                   AND s.grupo = dt.grupo
                   AND s.subgrupo = dt.subgrupo
                   AND s.sexo = dt.sexo
                WHERE dt.is_active
            ) AS standings_fetched,
            (
                SELECT COALESCE(SUM(s.received_count), 0)
                FROM ingest_spain.standings_raw AS s
                INNER JOIN ingest_spain.division_targets AS dt
                    ON s.season = dt.season
                   AND s.liga_id = dt.liga_id
                   AND s.grupo = dt.grupo
                   AND s.subgrupo = dt.subgrupo
                   AND s.sexo = dt.sexo
                WHERE dt.is_active
            ) AS standings_teams,
            (
                SELECT COUNT(*)
                FROM ingest_spain.jornadas_raw AS j
                INNER JOIN ingest_spain.division_targets AS dt
                    ON j.season = dt.season
                   AND j.liga_id = dt.liga_id
                   AND j.grupo = dt.grupo
                   AND j.subgrupo = dt.subgrupo
                   AND j.sexo = dt.sexo
                WHERE dt.is_active
            ) AS jornadas_fetched,
            (
                SELECT COALESCE(SUM(j.received_count), 0)
                FROM ingest_spain.jornadas_raw AS j
                INNER JOIN ingest_spain.division_targets AS dt
                    ON j.season = dt.season
                   AND j.liga_id = dt.liga_id
                   AND j.grupo = dt.grupo
                   AND j.subgrupo = dt.subgrupo
                   AND j.sexo = dt.sexo
                WHERE dt.is_active
            ) AS jornada_ties,
            (
                SELECT COALESCE(SUM(j.played_rubbers_count), 0)
                FROM ingest_spain.jornadas_raw AS j
                INNER JOIN ingest_spain.division_targets AS dt
                    ON j.season = dt.season
                   AND j.liga_id = dt.liga_id
                   AND j.grupo = dt.grupo
                   AND j.subgrupo = dt.subgrupo
                   AND j.sexo = dt.sexo
                WHERE dt.is_active
            ) AS jornada_rubbers,
            (SELECT COUNT(*) FROM ingest_spain.jornadas_pending)
                AS jornadas_pending,
            (SELECT COUNT(*) FROM ingest_spain.team_targets WHERE is_active)
                AS teams_active,
            (
                SELECT COUNT(*)
                FROM ingest_spain.teams_raw AS t
                INNER JOIN ingest_spain.team_targets AS tt
                    ON t.season = tt.season AND t.team_id = tt.team_id
                WHERE tt.is_active
            ) AS teams_fetched,
            (
                SELECT COALESCE(SUM(t.received_count), 0)
                FROM ingest_spain.teams_raw AS t
                INNER JOIN ingest_spain.team_targets AS tt
                    ON t.season = tt.season AND t.team_id = tt.team_id
                WHERE tt.is_active
            ) AS team_licenses,
            (SELECT COUNT(*) FROM ingest_spain.teams_pending) AS teams_pending,
            (
                SELECT COUNT(*)
                FROM ingest_spain.rankings_raw AS r
                INNER JOIN ingest_spain.division_targets AS dt
                    ON r.season = dt.season
                   AND r.liga_id = dt.liga_id
                   AND r.grupo = dt.grupo
                   AND r.subgrupo = dt.subgrupo
                   AND r.sexo = dt.sexo
                WHERE dt.is_active
            ) AS rankings_fetched,
            (
                SELECT COALESCE(SUM(r.received_count), 0)
                FROM ingest_spain.rankings_raw AS r
                INNER JOIN ingest_spain.division_targets AS dt
                    ON r.season = dt.season
                   AND r.liga_id = dt.liga_id
                   AND r.grupo = dt.grupo
                   AND r.subgrupo = dt.subgrupo
                   AND r.sexo = dt.sexo
                WHERE dt.is_active
            ) AS ranking_players,
            (SELECT COUNT(*) FROM ingest_spain.rankings_pending) AS rankings_pending
        ;
        """,
    )


def _fetch_spain_reconstruct_stats(conn: Connection[Any]) -> dict[str, Any]:
    """Query Spanish weekly fixture lists and player match-history counts."""
    return _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_spain.listapar_week_targets WHERE is_active)
                AS listapar_weeks_active,
            (
                SELECT COUNT(*)
                FROM ingest_spain.listapar_weeks_raw AS lw
                INNER JOIN ingest_spain.listapar_week_targets AS lwt
                    ON lw.season = lwt.season AND lw.lunes_semana = lwt.lunes_semana
                WHERE lwt.is_active
            ) AS listapar_weeks_fetched,
            (
                SELECT COALESCE(SUM(lw.received_count), 0)
                FROM ingest_spain.listapar_weeks_raw AS lw
                INNER JOIN ingest_spain.listapar_week_targets AS lwt
                    ON lw.season = lwt.season AND lw.lunes_semana = lwt.lunes_semana
                WHERE lwt.is_active
            ) AS listapar_ties,
            (SELECT COUNT(*) FROM ingest_spain.listapar_weeks_pending)
                AS listapar_weeks_pending,
            (SELECT COUNT(*) FROM ingest_spain.player_histories_raw)
                AS player_histories_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_spain.player_histories_raw
            ) AS player_history_rubbers,
            (SELECT COUNT(*) FROM ingest_spain.player_histories_pending)
                AS player_histories_pending
        ;
        """,
    )


def build_spain_section(conn: Connection[Any]) -> str:
    """Build coverage summary for Spanish Superdivision leagues."""
    div = _fetch_spain_division_stats(conn)
    rec = _fetch_spain_reconstruct_stats(conn)
    season_span = format_span(div.get("min_season"), div.get("max_season"))
    rows = [
        [
            "Active Superdivisión divisions (`ingest_spain.division_targets`)",
            _fmt_int(div.get("divisions_active")),
            f"Seasons {season_span}, "
            f"{_fmt_int(div.get('divisions_jornada_mode'))} jornada / "
            f"{_fmt_int(div.get('divisions_reconstruct_mode'))} player_reconstruct, "
            f"{_fmt_int(div.get('divisions_inactive'))} excluded",
        ],
        [
            "Standings fetched (`ingest_spain.standings_raw`)",
            _fmt_int(div.get("standings_fetched")),
            f"{_fmt_int(div.get('standings_teams'))} team rows",
        ],
        [
            "Jornadas fetched (`ingest_spain.jornadas_raw`)",
            _fmt_int(div.get("jornadas_fetched")),
            f"{_fmt_int(div.get('jornada_ties'))} ties, "
            f"{_fmt_int(div.get('jornada_rubbers'))} played rubbers, "
            f"{_fmt_int(div.get('jornadas_pending'))} pending",
        ],
        [
            "Active team targets (`ingest_spain.team_targets`)",
            _fmt_int(div.get("teams_active")),
            f"{_fmt_int(div.get('teams_fetched'))} fetched, "
            f"{_fmt_int(div.get('team_licenses'))} active licenses, "
            f"{_fmt_int(div.get('teams_pending'))} pending",
        ],
        [
            "Rankings fetched (`ingest_spain.rankings_raw`)",
            _fmt_int(div.get("rankings_fetched")),
            f"{_fmt_int(div.get('ranking_players'))} player rows, "
            f"{_fmt_int(div.get('rankings_pending'))} pending",
        ],
        [
            "Weekly fixture lists (`ingest_spain.listapar_weeks_raw`)",
            _fmt_int(rec.get("listapar_weeks_fetched")),
            f"{_fmt_int(rec.get('listapar_weeks_active'))} target weeks, "
            f"{_fmt_int(rec.get('listapar_ties'))} ties, "
            f"{_fmt_int(rec.get('listapar_weeks_pending'))} pending",
        ],
        [
            "Player histories fetched (`ingest_spain.player_histories_raw`)",
            _fmt_int(rec.get("player_histories_fetched")),
            f"{_fmt_int(rec.get('player_history_rubbers'))} rubber rows, "
            f"{_fmt_int(rec.get('player_histories_pending'))} pending",
        ],
    ]
    return render_source_coverage("Spanish Leagues", "ingest_spain", rows)


def build_germany_dm_section(conn: Connection[Any]) -> str | None:
    """Build coverage summary for German National Championships when migrated."""
    if not _regclass_exists(conn, "ingest_germany_dm.edition_targets"):
        return None
    stats = _fetch_one(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM ingest_germany_dm.edition_targets)
                AS editions_discovered,
            (SELECT MIN(event_year) FROM ingest_germany_dm.edition_targets)
                AS min_event_year,
            (SELECT MAX(event_year) FROM ingest_germany_dm.edition_targets)
                AS max_event_year,
            (SELECT COUNT(*) FROM ingest_germany_dm.draw_targets)
                AS draw_targets,
            (SELECT COUNT(*) FROM ingest_germany_dm.starters_raw)
                AS starters_fetched,
            (SELECT COUNT(*) FROM ingest_germany_dm.starters_pending)
                AS starters_pending,
            (SELECT COUNT(*) FROM ingest_germany_dm.schedules_raw)
                AS schedules_fetched,
            (SELECT COUNT(*) FROM ingest_germany_dm.schedules_pending)
                AS schedules_pending,
            (SELECT COUNT(*) FROM ingest_germany_dm.draws_raw)
                AS draws_fetched,
            (
                SELECT COALESCE(SUM(received_count), 0)
                FROM ingest_germany_dm.draws_raw
            ) AS raw_match_records,
            (SELECT COUNT(*) FROM ingest_germany_dm.draws_pending)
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
            "Editions discovered (`ingest_germany_dm.edition_targets`)",
            _fmt_int(stats.get("editions_discovered")),
            f"years: {year_span}",
        ],
        [
            "Starters fetched (`ingest_germany_dm.starters_raw`)",
            _fmt_int(stats.get("starters_fetched")),
            f"{_fmt_int(stats.get('starters_pending'))} pending",
        ],
        [
            "Schedules fetched (`ingest_germany_dm.schedules_raw`)",
            _fmt_int(stats.get("schedules_fetched")),
            f"{_fmt_int(stats.get('schedules_pending'))} pending",
        ],
        [
            "Draws fetched (`ingest_germany_dm.draws_raw`)",
            f"{_fmt_int(stats.get('draws_fetched'))} / "
            f"{_fmt_int(stats.get('draw_targets'))}",
            f"{_fmt_int(stats.get('raw_match_records'))} raw match rows, "
            f"{_fmt_int(stats.get('draws_pending'))} pending",
        ],
    ]
    return render_source_coverage(
        "German National Championships", "ingest_germany_dm", rows
    )
