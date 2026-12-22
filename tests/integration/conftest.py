"""Integration-suite fixtures: everything here runs against ``tt_stats_test``.

Both fixtures are autouse on purpose. A test cannot forget to point at the test
database, and cannot leave fixture rows behind for the next test to trip over.
"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest

from tests.conftest import skip_or_fail_db
from tt_stats.core.config import Settings
from tt_stats.core.db import get_connection
from tt_stats.core.migrations import apply_migrations

# The only tables tests write to. Truncating them removes fixture data without
# the cost of dropping and recreating a schema.
INGEST_TABLES = (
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
    "ingest_ttbl_damen.matches_raw",
    "ingest_ttbl_damen.groups_raw",
    "ingest_ttbl_damen.group_targets",
    "ingest_ttbl_damen.ingest_runs",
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
    "analytics.glicko_run_metadata",
)

CORRECTIONS_TABLES = (
    "corrections.player_identity",
    "corrections.player_profile",
    "corrections.event_sponsor",
    "corrections.league_match_score",
    "corrections.wtt_match_score",
    "corrections.wtt_match_format",
    "corrections.dismissal",
    "corrections.change_log",
)

TRUNCATE_SQL = (
    "TRUNCATE "
    f"{', '.join((*INGEST_TABLES, *ANALYTICS_TABLES, *CORRECTIONS_TABLES))} "
    "RESTART IDENTITY CASCADE;"
)


@pytest.fixture(scope="session", autouse=True)
def _test_database(test_settings: Settings) -> None:
    """Skip the suite when Postgres is down, else bring the schema up to date.

    Applying migrations here means the test database has the same schema as the
    application database, built from the same tracked files.
    """
    try:
        with psycopg.connect(test_settings.test_dsn):
            pass
    except psycopg.OperationalError as error:
        skip_or_fail_db(f"PostgreSQL not available: {error}")

    apply_migrations()


@pytest.fixture(autouse=True)
def _clean_ingest_tables(
    test_settings: Settings,
    _test_database: None,
) -> Iterator[None]:
    """Fast-truncate the ingest tables around each test.

    ``RESTART IDENTITY`` keeps generated keys stable, and ``CASCADE`` clears
    dependants so adding an ingest table later needs no change here.
    """
    _truncate(test_settings)
    yield
    _truncate(test_settings)


def _truncate(settings: Settings) -> None:
    with get_connection(settings=settings, autocommit=True) as connection:
        connection.execute(TRUNCATE_SQL)
