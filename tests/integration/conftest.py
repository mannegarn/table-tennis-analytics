"""Integration-suite fixtures: everything here runs against ``tt_stats_test``.

Both fixtures are autouse on purpose. A test cannot forget to point at the test
database, and cannot leave fixture rows behind for the next test to trip over.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from psycopg import Connection

from tests.conftest import skip_or_fail_db
from tt_stats.core.config import Settings
from tt_stats.core.migrations import apply_migrations

# The only tables tests write to. Truncating them removes fixture data without
# the cost of dropping and recreating a schema.
INGEST_TABLES = (
    "ingest_usa.draws_raw",
    "ingest_usa.rosters_raw",
    "ingest_usa.summaries_raw",
    "ingest_usa.draw_targets",
    "ingest_usa.tournament_targets",
    "ingest_usa.ingest_runs",
    "ingest_germany_dm.draws_raw",
    "ingest_germany_dm.schedules_raw",
    "ingest_germany_dm.starters_raw",
    "ingest_germany_dm.draw_targets",
    "ingest_germany_dm.edition_targets",
    "ingest_germany_dm.ingest_runs",
    "ingest_multisport.pages_raw",
    "ingest_multisport.event_targets",
    "ingest_multisport.ingest_runs",
    "ingest_spain.player_histories_raw",
    "ingest_spain.listapar_weeks_raw",
    "ingest_spain.listapar_week_targets",
    "ingest_spain.rankings_raw",
    "ingest_spain.teams_raw",
    "ingest_spain.team_targets",
    "ingest_spain.jornadas_raw",
    "ingest_spain.standings_raw",
    "ingest_spain.division_targets",
    "ingest_spain.ingest_runs",
    "ingest_korea.kttp_players_raw",
    "ingest_korea.kttp_team_rosters_raw",
    "ingest_korea.kttp_results_raw",
    "ingest_korea.kttp_competition_targets",
    "ingest_korea.ksoc_rosters_raw",
    "ingest_korea.ksoc_matches_raw",
    "ingest_korea.ksoc_schedules_raw",
    "ingest_korea.ksoc_division_targets",
    "ingest_korea.ksoc_event_targets",
    "ingest_korea.ingest_runs",
    "ingest_russia.fntr_players_raw",
    "ingest_russia.fntr_player_meetings_raw",
    "ingest_russia.fntr_game_pages_raw",
    "ingest_russia.fntr_schedules_raw",
    "ingest_russia.fntr_participants_raw",
    "ingest_russia.fntr_discipline_targets",
    "ingest_russia.fntr_championship_details_raw",
    "ingest_russia.fntr_event_targets",
    "ingest_russia.fntr_championships_raw",
    "ingest_russia.plnt_results_raw",
    "ingest_russia.plnt_targets",
    "ingest_russia.ingest_runs",
    "ingest_ukraine.players_raw",
    "ingest_ukraine.tournaments_raw",
    "ingest_ukraine.tournament_targets",
    "ingest_ukraine.ingest_runs",
    "ingest_utt.matches_raw",
    "ingest_utt.fixtures_raw",
    "ingest_utt.season_targets",
    "ingest_utt.ingest_runs",
    "ingest_results_ittf.day_matches_raw",
    "ingest_results_ittf.champs_raw",
    "ingest_results_ittf.event_targets",
    "ingest_results_ittf.ingest_runs",
    "ingest_sweden.sbtf_event_participants_raw",
    "ingest_sweden.sbtf_category_matches_raw",
    "ingest_sweden.sbtf_category_targets",
    "ingest_sweden.sbtf_event_targets",
    "ingest_sweden.ttstat_players_raw",
    "ingest_sweden.ttstat_matches_raw",
    "ingest_sweden.ttstat_schedules_raw",
    "ingest_sweden.ttstat_season_targets",
    "ingest_sweden.ingest_runs",
    "ingest_china.players_raw",
    "ingest_china.events_raw",
    "ingest_china.event_targets",
    "ingest_china.ingest_runs",
    "ingest_uk.nationals_match_cards_raw",
    "ingest_uk.nationals_official_results_raw",
    "ingest_uk.nationals_events_raw",
    "ingest_uk.nationals_event_targets",
    "ingest_uk.matches_raw",
    "ingest_uk.division_matches_raw",
    "ingest_uk.division_targets",
    "ingest_uk.ingest_runs",
    "ingest_jtta.matches_raw",
    "ingest_jtta.timetables_raw",
    "ingest_jtta.timetable_targets",
    "ingest_jtta.edition_targets",
    "ingest_jtta.ingest_runs",
    "ingest_mltt.matches_raw",
    "ingest_mltt.schedule_matches_raw",
    "ingest_mltt.schedule_targets",
    "ingest_mltt.season_targets",
    "ingest_mltt.ingest_runs",
    "ingest_pl_superliga.players_raw",
    "ingest_pl_superliga.teams_raw",
    "ingest_pl_superliga.matches_raw",
    "ingest_pl_superliga.schedules_raw",
    "ingest_pl_superliga.league_targets",
    "ingest_pl_superliga.ingest_runs",
    "ingest_ettu.event_participants_raw",
    "ingest_ettu.category_matches_raw",
    "ingest_ettu.category_targets",
    "ingest_ettu.event_targets",
    "ingest_ettu.ingest_runs",
    "ingest_tleague.players_raw",
    "ingest_tleague.matches_raw",
    "ingest_tleague.schedules_raw",
    "ingest_tleague.season_targets",
    "ingest_tleague.ingest_runs",
    "ingest_ttbl_damen.clicktt_matches_raw",
    "ingest_ttbl_damen.clicktt_groups_raw",
    "ingest_ttbl_damen.matches_raw",
    "ingest_ttbl_damen.groups_raw",
    "ingest_ttbl_damen.group_targets",
    "ingest_ttbl_damen.ingest_runs",
    "ingest_ttbl.clicktt_matches_raw",
    "ingest_ttbl.players_raw",
    "ingest_ttbl.matches_raw",
    "ingest_ttbl.gamedays_raw",
    "ingest_ttbl.gameday_targets",
    "ingest_ttbl.ingest_runs",
    "ingest_ittf.ittf_player_profiles",
    "ingest_wtt.player_directory_raw",
    "ingest_wtt.player_details_raw",
    "ingest_wtt.archived_results_fetches",
    "ingest_wtt.match_commentary_raw",
    "ingest_wtt.match_details_players_unpacked",
    "ingest_wtt.match_details_raw",
    "ingest_wtt.event_sponsors_raw",
    "ingest_wtt.match_entries_unpacked",
    "ingest_wtt.match_entries_payloads_raw",
    "ingest_wtt.events_unpacked",
    "ingest_wtt.events_by_year_raw",
    "ingest_wtt.ingest_runs",
)

# Writable analytics tables only; analytics.dim_table_brands is migration-seeded.
ANALYTICS_TABLES = (
    "analytics.fct_glicko_match_ratings",
    "analytics.fct_table_type_glicko_match_ratings",
    "analytics.fct_glicko_set_ratings",
    "analytics.fct_glicko_point_ratings",
    "analytics.fct_category_glicko_ratings",
    "analytics.glicko_run_metadata",
)

CORRECTIONS_TABLES = (
    "corrections.player_identity",
    "corrections.player_profile",
    "corrections.event_sponsor",
    "corrections.league_match_score",
    "corrections.wtt_match_score",
    "corrections.wtt_match_format",
    "corrections.wtt_match_player",
    "corrections.wtt_deduced_match",
    "corrections.wtt_player_alias",
    "corrections.dismissal",
    "corrections.change_log",
)

# Lists the tables that hold rows, so cleanup can leave the empty ones alone.
# Built only from the fixed table names above, never from outside input.
NON_EMPTY_TABLES_SQL = " UNION ALL ".join(
    f"SELECT '{table}' AS name WHERE EXISTS (SELECT 1 FROM {table})"  # noqa: S608
    for table in (*INGEST_TABLES, *ANALYTICS_TABLES, *CORRECTIONS_TABLES)
)

# Any fixed number works, as long as every test run uses the same one.
TEST_RUN_LOCK_ID = 20261223


@pytest.fixture(scope="session", autouse=True)
def _test_database(test_settings: Settings) -> Iterator[Connection[Any]]:
    """Skip the suite when Postgres is down, else lock and migrate the database.

    Two runs on one test database empty each other's tables, so the second run
    stops here. PostgreSQL drops the lock when this connection closes, even if
    the run crashes.

    Applying migrations here means the test database has the same schema as the
    application database, built from the same tracked files.
    """
    try:
        connection = psycopg.connect(test_settings.test_dsn, autocommit=True)
    except psycopg.OperationalError as error:
        skip_or_fail_db(f"PostgreSQL not available: {error}")

    with connection:
        lock = connection.execute(
            "SELECT pg_try_advisory_lock(%s);", (TEST_RUN_LOCK_ID,)
        ).fetchone()
        if lock != (True,):
            pytest.exit(
                "Another test run is using the test database. "
                "Wait for it to finish, then try again.",
                returncode=1,
            )
        apply_migrations()
        yield connection


@pytest.fixture(autouse=True)
def _clean_ingest_tables(_test_database: Connection[Any]) -> Iterator[None]:
    """Empty the tables that hold rows, before and after each test.

    ``TRUNCATE`` is slow even on an empty table, so empty ones are skipped.
    ``RESTART IDENTITY`` restarts generated keys, and ``CASCADE`` clears
    dependants. A skipped table keeps its key counter, so a test must not rely
    on exact generated keys after rows were deleted or rolled back.

    The session connection is reused, because opening one takes longer than the
    check itself.
    """
    _truncate(_test_database)
    yield
    _truncate(_test_database)


def _truncate(connection: Connection[Any]) -> None:
    rows = connection.execute(NON_EMPTY_TABLES_SQL).fetchall()
    if rows:
        tables = ", ".join(name for (name,) in rows)
        connection.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE;")
