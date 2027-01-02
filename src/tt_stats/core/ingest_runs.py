"""Append-only ingestion run history in ``<schema>.ingest_runs``.

One row per fetch attempt, written once the attempt has settled. This is the
durable counterpart to the console log: it survives a closed terminal and can
be queried next to the data it describes.

It is deliberately not a collect flag. "Already fetched" stays row existence in
the raw table, and eligibility stays derived in the pending view (ADR 0005).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from psycopg import sql

from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

logger = get_logger(__name__)

ENDPOINT_WTT_EVENTCALENDAR = "wtt_eventcalendar"
ENDPOINT_WTT_MATCH_ENTRIES = "wtt_getofficialresult"
ENDPOINT_WTT_MATCH_DETAILS = "wtt_matchcentre"
ENDPOINT_WTT_ARCHIVED_RESULTS = "wtt_archived_results"
ENDPOINT_WTT_MATCH_COMMENTARY = "wtt_match_commentary"
ENDPOINT_WTT_EVENT_SPONSORS = "wtt_geteventequipmentwithlogo"
ENDPOINT_WTT_PLAYER_DETAILS = "wtt_player_details"
ENDPOINT_WTT_PLAYER_DIRECTORY = "wtt_player_directory"
ENDPOINT_TTBL_GAMEDAY = "ttbl_gameday"
ENDPOINT_TTBL_MATCH = "ttbl_match"
ENDPOINT_TTBL_PLAYER = "ttbl_player"
ENDPOINT_TTBL_CLICKTT_MATCH = "ttbl_clicktt_match"
ENDPOINT_TTBL_DAMEN_GROUP = "ttbl_damen_group"
ENDPOINT_TTBL_DAMEN_MATCH = "ttbl_damen_match"
ENDPOINT_TTBL_DAMEN_CLICKTT_GROUP = "ttbl_damen_clicktt_group"
ENDPOINT_TTBL_DAMEN_CLICKTT_MATCH = "ttbl_damen_clicktt_match"
ENDPOINT_TLEAGUE_SCHEDULE = "tleague_schedule"
ENDPOINT_TLEAGUE_MATCH = "tleague_match"
ENDPOINT_TLEAGUE_PLAYER = "tleague_player"
ENDPOINT_ETTU_CATEGORY_MATCHES = "ettu_category_matches"
ENDPOINT_ETTU_EVENT_PARTICIPANTS = "ettu_event_participants"
ENDPOINT_PL_SUPERLIGA_SCHEDULE = "pl_superliga_schedule"
ENDPOINT_PL_SUPERLIGA_MATCH = "pl_superliga_match"
ENDPOINT_PL_SUPERLIGA_TEAM = "pl_superliga_team"
ENDPOINT_PL_SUPERLIGA_PLAYER = "pl_superliga_player"
ENDPOINT_MLTT_SCHEDULE_MATCHES = "mltt_schedule_matches"
ENDPOINT_MLTT_MATCH_RESULT = "mltt_match_result"
ENDPOINT_JTTA_TIMETABLE = "jtta_timetable"
ENDPOINT_JTTA_MATCHES = "jtta_matches"
ENDPOINT_UK_DIVISION_MATCHES = "uk_division_matches"
ENDPOINT_UK_MATCH_CARD = "uk_match_card"
ENDPOINT_UK_NATIONALS_EVENT_NAME = "uk_nationals_event_name"
ENDPOINT_UK_NATIONALS_OFFICIAL_RESULTS = "uk_nationals_official_results"
ENDPOINT_UK_NATIONALS_MATCH_CARD = "uk_nationals_match_card"
ENDPOINT_CHINA_ZHWIKI_PAGE = "china_zhwiki_page"
ENDPOINT_CHINA_TTMEDIA_EVENT = "china_ttmedia_event"
ENDPOINT_CHINA_TTMEDIA_PLAYER = "china_ttmedia_player"
ENDPOINT_CHINA_TAKKYU_TOPIC = "china_takkyu_topic"
ENDPOINT_CHINA_XAVIRU = "china_xaviru"
ENDPOINT_CHINA_ELEVEN = "china_eleven"
ENDPOINT_SWEDEN_TTSTAT_SEASON = "sweden_ttstat_season"
ENDPOINT_SWEDEN_TTSTAT_MATCH = "sweden_ttstat_match"
ENDPOINT_SWEDEN_TTSTAT_PLAYER = "sweden_ttstat_player"
ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES = "sweden_sbtf_category_matches"
ENDPOINT_SWEDEN_SBTF_EVENT_PARTICIPANTS = "sweden_sbtf_event_participants"
ENDPOINT_RESULTS_ITTF_DAY_MATCHES = "results_ittf_day_matches"
ENDPOINT_UTT_FIXTURES = "utt_fixtures"
ENDPOINT_UTT_MATCH_CENTER = "utt_match_center"
ENDPOINT_UKRAINE_TOURNAMENT = "ukraine_tournament"
ENDPOINT_UKRAINE_PLAYER_OVERVIEW = "ukraine_player_overview"
ENDPOINT_RUSSIA_PLNT_RESULTS = "russia_plnt_results"
ENDPOINT_RUSSIA_FNTR_DETAILS = "russia_fntr_details"
ENDPOINT_RUSSIA_FNTR_PARTICIPANTS = "russia_fntr_participants"
ENDPOINT_RUSSIA_FNTR_SCHEDULE = "russia_fntr_schedule"
ENDPOINT_RUSSIA_FNTR_GAME_PAGE = "russia_fntr_game_page"
ENDPOINT_RUSSIA_FNTR_PLAYER_MEETINGS = "russia_fntr_player_meetings"
ENDPOINT_RUSSIA_FNTR_PLAYER = "russia_fntr_player"
ENDPOINT_KOREA_KSOC_TOURNAMENTS = "korea_ksoc_tournaments"
ENDPOINT_KOREA_KSOC_DIVISIONS = "korea_ksoc_divisions"
ENDPOINT_KOREA_KSOC_SCHEDULE = "korea_ksoc_schedule"
ENDPOINT_KOREA_KSOC_MATCH = "korea_ksoc_match"
ENDPOINT_KOREA_KSOC_ROSTER = "korea_ksoc_roster"
ENDPOINT_KOREA_KTTP_COMPETITIONS = "korea_kttp_competitions"
ENDPOINT_KOREA_KTTP_RESULTS = "korea_kttp_results"
ENDPOINT_KOREA_KTTP_TEAMS = "korea_kttp_teams"
ENDPOINT_KOREA_KTTP_PLAYER = "korea_kttp_player"
ENDPOINT_SPAIN_DISCOVER = "spain_discover"
ENDPOINT_SPAIN_JORNADA = "spain_jornada"
ENDPOINT_SPAIN_TEAM = "spain_team"
ENDPOINT_SPAIN_RANKINGS = "spain_rankings"
ENDPOINT_SPAIN_LISTAPAR = "spain_listapar"
ENDPOINT_SPAIN_PLAYER_HISTORY = "spain_player_history"
ENDPOINT_MULTISPORT_WIKI_PAGE = "multisport_wiki_page"
ENDPOINT_GERMANY_DM_STARTERS = "germany_dm_starters"
ENDPOINT_GERMANY_DM_SCHEDULE = "germany_dm_schedule"
ENDPOINT_GERMANY_DM_DRAW = "germany_dm_draw"
ENDPOINT_USA_DISCOVER = "usa_discover"
ENDPOINT_USA_SUMMARY = "usa_summary"
ENDPOINT_USA_ROSTER = "usa_roster"
ENDPOINT_USA_DRAW = "usa_draw"

STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"


def status_for(error: str | None) -> str:
    """Return the run status implied by a failure message."""
    return STATUS_SUCCEEDED if error is None else STATUS_FAILED


_INSERT_RUNS_SQL = sql.SQL(
    """
    INSERT INTO {}.ingest_runs (
        endpoint,
        entity_key,
        status,
        started_at,
        finished_at,
        http_status,
        received_count,
        payload_sha256,
        error
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
    """
)


@dataclass(frozen=True, slots=True)
class RunRecord:
    """One settled ingestion attempt.

    ``finished_at`` is not part of the record: it is stamped by the insert, so
    the recorded time is the write time rather than a caller's guess.
    """

    endpoint: str
    entity_key: str
    status: str
    started_at: datetime
    http_status: int | None = None
    received_count: int | None = None
    payload_sha256: str | None = None
    error: str | None = None


def record_run(
    connection: Connection[Any],
    record: RunRecord,
    *,
    schema: str = "ingest_wtt",
) -> None:
    """Insert one attempt into ``<schema>.ingest_runs`` in its own transaction.

    The caller passes a persistent ``autocommit=True`` connection. A run that
    failed mid-landing has already rolled its transaction back on that
    connection before this is called, so this transaction still commits even
    when the landing transaction failed.
    """
    record_runs(connection, [record], schema=schema)


def record_runs(
    connection: Connection[Any],
    records: Sequence[RunRecord],
    *,
    schema: str = "ingest_wtt",
) -> None:
    """Insert a batch of attempts into ``<schema>.ingest_runs`` in one transaction."""
    if not records:
        return

    # The system clock can jump back (WSL does), and ``ingest_runs_window_check``
    # rejects a run that finishes before it starts. ``max`` keeps the row.
    now = datetime.now(tz=UTC)
    params = [
        (
            record.endpoint,
            record.entity_key,
            record.status,
            record.started_at,
            max(now, record.started_at),
            record.http_status,
            record.received_count,
            record.payload_sha256,
            record.error,
        )
        for record in records
    ]
    statement = _INSERT_RUNS_SQL.format(sql.Identifier(schema))
    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(statement, params)


def safe_record_runs(
    record_many: Callable[[Sequence[RunRecord]], None] | None,
    runs: Sequence[RunRecord],
) -> None:
    """Write a batch of attempts via ``record_many``, swallowing write failures."""
    if record_many is None or not runs:
        return

    try:
        record_many(runs)
    except Exception as error:
        logger.warning(
            "ingest_runs_not_recorded",
            extra={"count": len(runs), "error": str(error)},
        )


def safe_record_run(
    record: Callable[[RunRecord], None] | None,
    run: RunRecord,
) -> None:
    """Write an attempt via ``record``, swallowing diagnostic write failures."""
    if record is None:
        return

    try:
        record(run)
    except Exception as error:
        # Recording is diagnostics: losing a row must not lose the payload.
        logger.warning(
            "ingest_run_not_recorded",
            extra={
                "endpoint": run.endpoint,
                "entity_key": run.entity_key,
                "error": str(error),
            },
        )
