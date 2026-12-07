"""Transactional PostgreSQL landers and shared keys for ``ingest_tleague``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.tleague_routes import (
    _validate_positive_int_id,
    _validate_season_year,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_VALID_GENDERS = frozenset({"M", "W"})
_VALID_STAGES = frozenset({"RegularSeason", "PlayOff"})


@dataclass(frozen=True, slots=True)
class SeasonTarget:
    """One discovered season row for ``ingest_tleague.season_targets``."""

    season: str
    season_start_year: int
    is_current_season: bool = False


@dataclass(frozen=True, slots=True)
class ScheduleKey:
    """Natural key for one T.League season schedule."""

    season: str
    season_start_year: int


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and schedule metadata for one finished T.League tie."""

    tie_id: str
    season: str
    season_start_year: int
    gender: str
    stage: str


@dataclass(frozen=True, slots=True)
class PlayerKey:
    """Natural key for one T.League player profile fetch."""

    player_id: str
    season: str
    season_start_year: int
    fallback_season_years: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class MatchLandingData:
    """Parsed JSONB payload paired with raw tie HTML for ``matches_raw``."""

    payload: dict[str, Any]
    raw_html: str


def player_entity_key(key: PlayerKey) -> str:
    """Return the ``ingest_runs.entity_key`` matching ``players_pending``."""
    return f"{key.player_id}:{key.season_start_year}"


def _validate_season_pair(season: str, season_start_year: int) -> None:
    _validate_season_year(season_start_year)
    expected = f"{season_start_year}-{season_start_year + 1}"
    if season != expected:
        raise ValueError(
            f"season {season!r} does not match season_start_year {season_start_year} "
            f"(expected {expected!r})"
        )


def _validate_gender(gender: str) -> str:
    if gender not in _VALID_GENDERS:
        raise ValueError(
            f"Invalid gender {gender!r}; expected one of {sorted(_VALID_GENDERS)}"
        )
    return gender


def _validate_stage(stage: str) -> str:
    if stage not in _VALID_STAGES:
        raise ValueError(
            f"Invalid stage {stage!r}; expected one of {sorted(_VALID_STAGES)}"
        )
    return stage


def _validate_summary[KeyT](summary: FetchSummary[KeyT], *, what: str) -> None:
    if summary.error is not None:
        raise ValueError(f"cannot land a failed {what}: {summary.error}")
    if summary.status_code is None or summary.payload_sha256 is None:
        raise ValueError(f"summary for {what} is missing status or payload hash")


def _collect_blocked[KeyT](
    cursor: Any,
    items: Sequence[tuple[FetchSummary[KeyT], Any]],
) -> list[FetchSummary[KeyT]]:
    blocked: list[FetchSummary[KeyT]] = []
    for index, (summary, _payload) in enumerate(items):
        if index > 0 and not cursor.nextset():
            break
        if cursor.fetchone() is None:
            blocked.append(summary)
    return blocked


def land_season_targets(
    connection: Connection[Any],
    targets: Sequence[SeasonTarget],
    *,
    current_season: str | None = None,
) -> int:
    """Upsert discovered seasons and reconcile ``is_current_season``.

    Empty ``targets`` is a safe no-op so a failed or empty discovery never
    clears existing ``is_current_season`` flags.
    """
    if not targets:
        return 0

    params: list[tuple[Any, ...]] = []
    for target in targets:
        _validate_season_pair(target.season, target.season_start_year)
        params.append(
            (
                target.season,
                target.season_start_year,
                target.is_current_season,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_tleague.season_targets (
                season,
                season_start_year,
                is_current_season
            )
            VALUES (%s, %s, %s)
            ON CONFLICT (season) DO UPDATE SET
                season_start_year = EXCLUDED.season_start_year,
                is_current_season = EXCLUDED.is_current_season,
                last_seen_at = now();
            """,
            params,
        )
        if current_season is not None and any(
            t.season == current_season for t in targets
        ):
            cursor.execute(
                """
                UPDATE ingest_tleague.season_targets
                SET is_current_season = FALSE
                WHERE is_current_season
                  AND season <> %s;
                """,
                (current_season,),
            )

    logger.info(
        "tleague_season_targets_landed",
        extra={"targets": len(targets), "current_season": current_season},
    )
    return len(targets)


def land_schedule_raw(
    connection: Connection[Any],
    summary: FetchSummary[ScheduleKey],
    payload: Any,
) -> list[ScheduleKey]:
    """Upsert one schedule payload into ``ingest_tleague.schedules_raw``."""
    return land_schedules_chunk(connection, [(summary, payload)])


def land_schedules_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[ScheduleKey], Any]],
) -> list[ScheduleKey]:
    """Upsert a chunk of season schedule payloads in one transaction."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="schedule")
        _validate_season_pair(summary.key.season, summary.key.season_start_year)
        raw_params.append(
            (
                summary.key.season,
                summary.key.season_start_year,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_tleague.schedules_raw (
                season,
                season_start_year,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season) DO UPDATE SET
                season_start_year = EXCLUDED.season_start_year,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_tleague.schedules_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "tleague_schedule_empty_overwrite_blocked",
            extra={
                "season": summary.key.season,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "tleague_schedules_chunk_landed",
        extra={"schedules": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_match_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    data: MatchLandingData | dict[str, Any],
) -> list[MatchKey]:
    """Upsert one tie payload into ``ingest_tleague.matches_raw``."""
    return land_matches_chunk(connection, [(summary, data)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], MatchLandingData | dict[str, Any]]],
) -> list[MatchKey]:
    """Upsert a chunk of finished tie payloads and raw HTML in one transaction."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, data in items:
        _validate_summary(summary, what="match")
        tie_id = _validate_positive_int_id(summary.key.tie_id, name="tie_id")
        _validate_season_pair(summary.key.season, summary.key.season_start_year)
        gender = _validate_gender(summary.key.gender)
        stage = _validate_stage(summary.key.stage)

        if isinstance(data, MatchLandingData):
            payload = data.payload
            raw_html: str | None = data.raw_html.strip() or None
        else:
            payload = data
            raw_html = None

        raw_params.append(
            (
                tie_id,
                summary.key.season,
                summary.key.season_start_year,
                gender,
                stage,
                Jsonb(payload),
                raw_html,
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_tleague.matches_raw (
                tie_id,
                season,
                season_start_year,
                gender,
                stage,
                payload,
                raw_html,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tie_id) DO UPDATE SET
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                gender = EXCLUDED.gender,
                stage = EXCLUDED.stage,
                payload = EXCLUDED.payload,
                raw_html = COALESCE(
                    EXCLUDED.raw_html, ingest_tleague.matches_raw.raw_html
                ),
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_tleague.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "tleague_match_empty_overwrite_blocked",
            extra={
                "tie_id": summary.key.tie_id,
                "season": summary.key.season,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "tleague_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_player_raw(
    connection: Connection[Any],
    summary: FetchSummary[PlayerKey],
    payload: Any,
) -> list[PlayerKey]:
    """Upsert one player profile into ``ingest_tleague.players_raw``."""
    return land_players_chunk(connection, [(summary, payload)])


def land_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[PlayerKey], Any]],
) -> list[PlayerKey]:
    """Upsert a chunk of player profile payloads in one transaction.

    Protects against both empty overwrites and older-season downgrades.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="player")
        player_id = _validate_positive_int_id(summary.key.player_id, name="player_id")
        _validate_season_pair(summary.key.season, summary.key.season_start_year)
        raw_params.append(
            (
                player_id,
                summary.key.season,
                summary.key.season_start_year,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_tleague.players_raw (
                player_id,
                season,
                season_start_year,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id) DO UPDATE SET
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE (
                ingest_tleague.players_raw.received_count = 0
                OR EXCLUDED.received_count > 0
            )
              AND (
                ingest_tleague.players_raw.received_count = 0
                OR EXCLUDED.season_start_year
                    >= ingest_tleague.players_raw.season_start_year
            )
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "tleague_player_overwrite_blocked",
            extra={
                "player_id": summary.key.player_id,
                "season": summary.key.season,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "tleague_players_chunk_landed",
        extra={"players": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
