"""Transactional PostgreSQL landers and shared keys for ``ingest_ttbl``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.ttbl_routes import validate_ttbl_competition
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class GamedayTarget:
    """One discovered TTBL season + gameday row for ``ingest_ttbl.gameday_targets``."""

    season: str
    gameday_index: int
    gameday_name: str | None = None
    gameday_type: str | None = None
    is_current_season: bool = False
    competition: str = "bundesliga"


@dataclass(frozen=True, slots=True)
class GamedayKey:
    """Natural key for one TTBL schedule gameday."""

    season: str
    gameday_index: int
    competition: str = "bundesliga"


def gameday_entity_key(key: GamedayKey) -> str:
    """Return the ``ingest_runs.entity_key`` representation for a gameday."""
    competition = validate_ttbl_competition(key.competition)
    if competition == "bundesliga":
        return f"{key.season}:{key.gameday_index}"
    return f"{competition}:{key.season}:{key.gameday_index}"


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and metadata for one finished TTBL tie."""

    match_id: str
    season: str
    gameday_index: int
    match_state: str
    competition: str = "bundesliga"


@dataclass(frozen=True, slots=True)
class PlayerKey:
    """Natural key for one TTBL per-season player profile."""

    league_player_id: str
    season: str


@dataclass(frozen=True, slots=True)
class ClickTtMatchKey:
    """One click-TT meeting paired 1:1 with an empty TTBL tie stub."""

    meeting_id: str
    ttbl_match_id: str
    competition: str
    season: str
    gameday_index: int
    group_id: str
    group_path: str


def _validate_non_blank(value: str, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}")
    return value


def _validate_gameday_index(index: int) -> int:
    if isinstance(index, bool) or not isinstance(index, int) or index < 1:
        raise ValueError(f"gameday_index must be a positive integer, got {index!r}")
    return index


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


def land_gameday_targets(
    connection: Connection[Any],
    targets: Sequence[GamedayTarget],
    *,
    current_seasons: Mapping[str, str] | None = None,
) -> int:
    """Upsert discovered gameday targets and reconcile ``is_current_season``.

    Empty ``targets`` is a safe no-op so a partial/empty call never clears
    existing ``is_current_season`` rows. Reconciliation is scoped per
    ``competition`` so updating Bundesliga never clears Pokal flags or vice
    versa.
    """
    if not targets:
        return 0

    if current_seasons is not None:
        for competition, current_season in current_seasons.items():
            validate_ttbl_competition(competition)
            _validate_non_blank(
                current_season, name=f"current_seasons[{competition!r}]"
            )

    params: list[tuple[Any, ...]] = []
    for target in targets:
        competition = validate_ttbl_competition(target.competition)
        _validate_non_blank(target.season, name="season")
        _validate_gameday_index(target.gameday_index)
        params.append(
            (
                competition,
                target.season,
                target.gameday_index,
                target.gameday_name,
                target.gameday_type,
                target.is_current_season,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ttbl.gameday_targets (
                competition,
                season,
                gameday_index,
                gameday_name,
                gameday_type,
                is_current_season
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (competition, season, gameday_index) DO UPDATE SET
                gameday_name = EXCLUDED.gameday_name,
                gameday_type = EXCLUDED.gameday_type,
                is_current_season = EXCLUDED.is_current_season,
                last_seen_at = now();
            """,
            params,
        )
        if current_seasons is not None:
            for competition, current_season in current_seasons.items():
                if any(
                    target.competition == competition
                    and target.season == current_season
                    for target in targets
                ):
                    cursor.execute(
                        """
                        UPDATE ingest_ttbl.gameday_targets
                        SET is_current_season = FALSE
                        WHERE is_current_season
                          AND competition = %s
                          AND season <> %s;
                        """,
                        (competition, current_season),
                    )

    logger.info(
        "ttbl_gameday_targets_landed",
        extra={
            "targets": len(targets),
            "current_seasons": dict(current_seasons) if current_seasons else None,
        },
    )
    return len(targets)


def land_gameday_raw(
    connection: Connection[Any],
    summary: FetchSummary[GamedayKey],
    payload: Any,
    *,
    build_id: str,
) -> list[GamedayKey]:
    """Upsert one gameday schedule payload into ``ingest_ttbl.gamedays_raw``."""
    return land_gamedays_chunk(connection, [(summary, payload)], build_id=build_id)


def land_gamedays_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[GamedayKey], Any]],
    *,
    build_id: str,
) -> list[GamedayKey]:
    """Upsert a chunk of gameday payloads in one transaction.

    Uses a ``received_count`` empty-overwrite guard so an upstream empty
    response (``matches = []``) cannot clobber a populated gameday row.
    """
    if not items:
        return []

    _validate_non_blank(build_id, name="build_id")

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="gameday")
        competition = validate_ttbl_competition(summary.key.competition)
        _validate_non_blank(summary.key.season, name="season")
        _validate_gameday_index(summary.key.gameday_index)
        raw_params.append(
            (
                competition,
                summary.key.season,
                summary.key.gameday_index,
                Jsonb(payload),
                build_id,
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ttbl.gamedays_raw (
                competition,
                season,
                gameday_index,
                payload,
                build_id,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (competition, season, gameday_index) DO UPDATE SET
                payload = EXCLUDED.payload,
                build_id = EXCLUDED.build_id,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl.gamedays_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_gameday_empty_overwrite_blocked",
            extra={
                "competition": summary.key.competition,
                "season": summary.key.season,
                "gameday_index": summary.key.gameday_index,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_gamedays_chunk_landed",
        extra={"gamedays": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_match_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    payload: Any,
) -> list[MatchKey]:
    """Upsert one TTBL match payload into ``ingest_ttbl.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], Any]],
) -> list[MatchKey]:
    """Upsert a chunk of TTBL match payloads in one transaction."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="match")
        _validate_non_blank(summary.key.match_id, name="match_id")
        competition = validate_ttbl_competition(summary.key.competition)
        _validate_non_blank(summary.key.season, name="season")
        _validate_gameday_index(summary.key.gameday_index)
        _validate_non_blank(summary.key.match_state, name="match_state")
        raw_params.append(
            (
                summary.key.match_id,
                competition,
                summary.key.season,
                summary.key.gameday_index,
                summary.key.match_state,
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
            INSERT INTO ingest_ttbl.matches_raw (
                match_id,
                competition,
                season,
                gameday_index,
                match_state,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (match_id) DO UPDATE SET
                competition = EXCLUDED.competition,
                season = EXCLUDED.season,
                gameday_index = EXCLUDED.gameday_index,
                match_state = EXCLUDED.match_state,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_match_empty_overwrite_blocked",
            extra={
                "match_id": summary.key.match_id,
                "competition": summary.key.competition,
                "season": summary.key.season,
                "gameday_index": summary.key.gameday_index,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_clicktt_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[ClickTtMatchKey], Any]],
) -> list[ClickTtMatchKey]:
    """Upsert a chunk of click-TT fallback match reports in one transaction.

    Uses the same ``received_count`` empty-overwrite guard as the other TTBL
    landers, so an empty report never replaces a populated one.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="click-TT match")
        key = summary.key
        _validate_non_blank(key.meeting_id, name="meeting_id")
        _validate_non_blank(key.ttbl_match_id, name="ttbl_match_id")
        competition = validate_ttbl_competition(key.competition)
        _validate_non_blank(key.season, name="season")
        _validate_gameday_index(key.gameday_index)
        _validate_non_blank(key.group_id, name="group_id")
        _validate_non_blank(key.group_path, name="group_path")
        raw_params.append(
            (
                key.meeting_id,
                key.ttbl_match_id,
                competition,
                key.season,
                key.gameday_index,
                key.group_id,
                key.group_path,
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
            INSERT INTO ingest_ttbl.clicktt_matches_raw (
                meeting_id,
                ttbl_match_id,
                competition,
                season,
                gameday_index,
                group_id,
                group_path,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (meeting_id) DO UPDATE SET
                ttbl_match_id = EXCLUDED.ttbl_match_id,
                competition = EXCLUDED.competition,
                season = EXCLUDED.season,
                gameday_index = EXCLUDED.gameday_index,
                group_id = EXCLUDED.group_id,
                group_path = EXCLUDED.group_path,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl.clicktt_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_clicktt_match_empty_overwrite_blocked",
            extra={
                "meeting_id": summary.key.meeting_id,
                "ttbl_match_id": summary.key.ttbl_match_id,
                "competition": summary.key.competition,
                "season": summary.key.season,
                "gameday_index": summary.key.gameday_index,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_clicktt_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_player_raw(
    connection: Connection[Any],
    summary: FetchSummary[PlayerKey],
    payload: Any,
    *,
    build_id: str,
) -> list[PlayerKey]:
    """Upsert one TTBL player profile payload into ``ingest_ttbl.players_raw``."""
    return land_players_chunk(connection, [(summary, payload)], build_id=build_id)


def land_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[PlayerKey], Any]],
    *,
    build_id: str,
) -> list[PlayerKey]:
    """Upsert a chunk of TTBL player profile payloads in one transaction."""
    if not items:
        return []

    _validate_non_blank(build_id, name="build_id")

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="player")
        _validate_non_blank(summary.key.league_player_id, name="league_player_id")
        _validate_non_blank(summary.key.season, name="season")
        raw_params.append(
            (
                summary.key.league_player_id,
                summary.key.season,
                Jsonb(payload),
                build_id,
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ttbl.players_raw (
                league_player_id,
                season,
                payload,
                build_id,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (league_player_id) DO UPDATE SET
                season = EXCLUDED.season,
                payload = EXCLUDED.payload,
                build_id = EXCLUDED.build_id,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl.players_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_player_empty_overwrite_blocked",
            extra={
                "league_player_id": summary.key.league_player_id,
                "season": summary.key.season,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_players_chunk_landed",
        extra={"players": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
