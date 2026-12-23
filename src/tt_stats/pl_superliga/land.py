"""Transactional PostgreSQL landers and shared keys for ``ingest_pl_superliga``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.pl_superliga_api import PL_SUPERLIGA_DIVISIONS
from tt_stats.core.clients.pl_superliga_routes import (
    MAX_PL_SUPERLIGA_SEASON_YEAR,
    MIN_PL_SUPERLIGA_SEASON_YEAR,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_VALID_DIVISIONS = frozenset(PL_SUPERLIGA_DIVISIONS)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_SEASON_RE = re.compile(r"^([1-9][0-9]{3})-([1-9][0-9]{3})$", re.ASCII)


@dataclass(frozen=True, slots=True)
class LeagueTarget:
    """One discovered top-flight Polish league for ``league_targets``."""

    league_id: int
    season_id: int | None
    season: str
    season_start_year: int
    division: str
    league_name: str
    is_current_season: bool = False


@dataclass(frozen=True, slots=True)
class ScheduleKey:
    """Natural key for one Polish league schedule fetch."""

    league_id: int
    season: str
    season_start_year: int
    division: str


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and schedule metadata for one Polish team-tie protocol fetch."""

    match_id: int
    league_id: int
    season: str
    season_start_year: int
    division: str
    schedule_is_verified_badge: bool = False


@dataclass(frozen=True, slots=True)
class TeamKey:
    """Natural key for one Polish club venue/equipment/roster page fetch."""

    team_id: int
    league_id: int
    season: str
    season_start_year: int
    division: str


@dataclass(frozen=True, slots=True)
class PlayerKey:
    """Natural key for one per-season Polish player profile fetch."""

    player_id: int
    league_id: int
    season: str
    season_start_year: int
    division: str


def _validate_positive_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_season_pair(season: Any, season_start_year: Any) -> tuple[str, int]:
    if (
        isinstance(season_start_year, bool)
        or not isinstance(season_start_year, int)
        or not (
            MIN_PL_SUPERLIGA_SEASON_YEAR
            <= season_start_year
            <= MAX_PL_SUPERLIGA_SEASON_YEAR
        )
    ):
        raise ValueError(
            f"season_start_year must be an integer between "
            f"{MIN_PL_SUPERLIGA_SEASON_YEAR} and {MAX_PL_SUPERLIGA_SEASON_YEAR}, "
            f"got {season_start_year!r}"
        )
    expected = f"{season_start_year}-{season_start_year + 1}"
    if not isinstance(season, str) or season != expected:
        raise ValueError(
            f"season {season!r} does not match season_start_year {season_start_year} "
            f"(expected {expected!r})"
        )
    return season, season_start_year


def _validate_division(division: Any) -> str:
    if not isinstance(division, str) or division not in _VALID_DIVISIONS:
        raise ValueError(
            f"invalid division {division!r}; expected one of {sorted(_VALID_DIVISIONS)}"
        )
    return division


def _validate_summary[KeyT](summary: FetchSummary[KeyT], *, what: str) -> None:
    if summary.error is not None:
        raise ValueError(f"cannot land a failed {what}: {summary.error}")
    if (
        isinstance(summary.status_code, bool)
        or not isinstance(summary.status_code, int)
        or not (100 <= summary.status_code <= 599)
    ):
        raise ValueError(
            f"summary for {what} has invalid status_code: {summary.status_code!r}"
        )
    if (
        not isinstance(summary.payload_sha256, str)
        or _SHA256_RE.fullmatch(summary.payload_sha256) is None
    ):
        raise ValueError(
            f"summary for {what} has invalid payload_sha256: {summary.payload_sha256!r}"
        )
    if (
        isinstance(summary.received_count, bool)
        or not isinstance(summary.received_count, int)
        or summary.received_count < 0
    ):
        raise ValueError(
            f"summary for {what} has invalid received_count: {summary.received_count!r}"
        )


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


def land_league_targets(
    connection: Connection[Any],
    targets: Sequence[LeagueTarget],
    *,
    current_season: str | None = None,
) -> int:
    """Upsert discovered Polish top-flight leagues and reconcile ``is_current_season``.

    Empty ``targets`` is a safe no-op so an empty discovery never clears
    existing ``is_current_season`` flags.
    """
    if not targets:
        return 0

    if current_season is not None:
        if not isinstance(current_season, str):
            raise ValueError(
                f"current_season must be a string or None, got {current_season!r}"
            )
        season_match = _SEASON_RE.fullmatch(current_season)
        if season_match is None:
            raise ValueError(f"invalid current_season slug: {current_season!r}")
        cs_start = int(season_match.group(1))
        cs_end = int(season_match.group(2))
        if cs_end != cs_start + 1 or not (
            MIN_PL_SUPERLIGA_SEASON_YEAR <= cs_start <= MAX_PL_SUPERLIGA_SEASON_YEAR
        ):
            raise ValueError(f"invalid current_season range: {current_season!r}")

    params: list[tuple[Any, ...]] = []
    seen_league_ids: set[int] = set()
    marked_current_seasons: set[str] = set()
    for target in targets:
        league_id = _validate_positive_int(target.league_id, name="league_id")
        if league_id in seen_league_ids:
            raise ValueError(f"duplicate league_id in discovery batch: {league_id}")
        seen_league_ids.add(league_id)

        season_id = (
            _validate_positive_int(target.season_id, name="season_id")
            if target.season_id is not None
            else None
        )
        season, start_year = _validate_season_pair(
            target.season, target.season_start_year
        )
        division = _validate_division(target.division)
        clean_name = (
            target.league_name.strip() if isinstance(target.league_name, str) else ""
        )
        if not clean_name:
            raise ValueError(f"league {league_id} has blank league_name")
        is_current = _validate_bool(target.is_current_season, name="is_current_season")
        if is_current:
            marked_current_seasons.add(season)
            if len(marked_current_seasons) > 1:
                raise ValueError(
                    "multiple seasons marked is_current_season=True in batch: "
                    f"{sorted(marked_current_seasons)}"
                )
        if current_season is not None and is_current != (season == current_season):
            raise ValueError(
                f"league {league_id} ({season}) is_current_season={is_current} "
                f"disagrees with current_season={current_season!r}"
            )
        params.append(
            (
                league_id,
                season_id,
                season,
                start_year,
                division,
                clean_name,
                is_current,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_pl_superliga.league_targets (
                league_id,
                season_id,
                season,
                season_start_year,
                division,
                league_name,
                is_current_season
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (league_id) DO UPDATE SET
                season_id = COALESCE(
                    EXCLUDED.season_id,
                    ingest_pl_superliga.league_targets.season_id
                ),
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                division = EXCLUDED.division,
                league_name = EXCLUDED.league_name,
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
                UPDATE ingest_pl_superliga.league_targets
                SET is_current_season = FALSE
                WHERE is_current_season
                  AND season <> %s;
                """,
                (current_season,),
            )

    logger.info(
        "pl_superliga_league_targets_landed",
        extra={"leagues": len(params), "current_season": current_season},
    )
    return len(params)


def land_schedule_raw(
    connection: Connection[Any],
    summary: FetchSummary[ScheduleKey],
    payload: Any,
) -> list[ScheduleKey]:
    """Upsert one schedule payload into ``ingest_pl_superliga.schedules_raw``."""
    return land_schedules_chunk(connection, [(summary, payload)])


def land_schedules_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[ScheduleKey], Any]],
) -> list[ScheduleKey]:
    """Upsert a chunk of league schedule payloads with empty-overwrite protection."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="schedule")
        league_id = _validate_positive_int(summary.key.league_id, name="league_id")
        if league_id in seen_ids:
            raise ValueError(f"duplicate league_id in schedule chunk: {league_id}")
        seen_ids.add(league_id)
        season, start_year = _validate_season_pair(
            summary.key.season, summary.key.season_start_year
        )
        division = _validate_division(summary.key.division)
        if not isinstance(payload, dict):
            raise ValueError(
                f"schedule payload for league {league_id} must be a JSON object"
            )
        matches = payload.get("matches")
        if not isinstance(matches, list) or not all(
            isinstance(row, dict) for row in matches
        ):
            raise ValueError(
                f"schedule payload for league {league_id} must contain a list of "
                "JSON objects at 'matches'"
            )
        if summary.received_count != len(matches):
            raise ValueError(
                f"schedule received_count ({summary.received_count}) does not match "
                f"matches length ({len(matches)}) for league {league_id}"
            )
        raw_params.append(
            (
                league_id,
                season,
                start_year,
                division,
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
            INSERT INTO ingest_pl_superliga.schedules_raw (
                league_id,
                season,
                season_start_year,
                division,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (league_id) DO UPDATE SET
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                division = EXCLUDED.division,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_pl_superliga.schedules_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "pl_superliga_schedule_empty_overwrite_blocked",
            extra={
                "league_id": summary.key.league_id,
                "season": summary.key.season,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "pl_superliga_schedules_chunk_landed",
        extra={"schedules": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_match_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    payload: Any,
) -> list[MatchKey]:
    """Upsert one tie payload into ``ingest_pl_superliga.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], Any]],
) -> list[MatchKey]:
    """Upsert a chunk of team-tie payloads with empty-overwrite protection."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="match")
        match_id = _validate_positive_int(summary.key.match_id, name="match_id")
        if match_id in seen_ids:
            raise ValueError(f"duplicate match_id in match chunk: {match_id}")
        seen_ids.add(match_id)
        league_id = _validate_positive_int(summary.key.league_id, name="league_id")
        season, start_year = _validate_season_pair(
            summary.key.season, summary.key.season_start_year
        )
        division = _validate_division(summary.key.division)
        schedule_badge = _validate_bool(
            summary.key.schedule_is_verified_badge,
            name="schedule_is_verified_badge",
        )
        if not isinstance(payload, dict):
            raise ValueError(f"match payload for {match_id} must be a JSON object")
        is_verified = payload.get("is_verified")
        if is_verified is not None and not isinstance(is_verified, bool):
            raise ValueError(
                f"match payload for {match_id} has invalid is_verified: {is_verified!r}"
            )
        rubbers = payload.get("rubbers")
        if not isinstance(rubbers, list) or not all(
            isinstance(row, dict) for row in rubbers
        ):
            raise ValueError(
                f"match payload for {match_id} must contain a list of JSON objects "
                "at 'rubbers'"
            )
        if summary.received_count != len(rubbers):
            raise ValueError(
                f"match received_count ({summary.received_count}) does not match "
                f"rubbers length ({len(rubbers)}) for match {match_id}"
            )
        raw_params.append(
            (
                match_id,
                league_id,
                season,
                start_year,
                division,
                is_verified,
                schedule_badge,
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
            INSERT INTO ingest_pl_superliga.matches_raw (
                match_id,
                league_id,
                season,
                season_start_year,
                division,
                is_verified,
                schedule_is_verified_badge,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (match_id) DO UPDATE SET
                league_id = EXCLUDED.league_id,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                division = EXCLUDED.division,
                is_verified = EXCLUDED.is_verified,
                schedule_is_verified_badge = (
                    ingest_pl_superliga.matches_raw.schedule_is_verified_badge
                    OR EXCLUDED.schedule_is_verified_badge
                ),
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_pl_superliga.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "pl_superliga_match_empty_overwrite_blocked",
            extra={
                "match_id": summary.key.match_id,
                "league_id": summary.key.league_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "pl_superliga_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_team_raw(
    connection: Connection[Any],
    summary: FetchSummary[TeamKey],
    payload: Any,
) -> list[TeamKey]:
    """Upsert one team payload into ``ingest_pl_superliga.teams_raw``."""
    return land_teams_chunk(connection, [(summary, payload)])


def land_teams_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[TeamKey], Any]],
) -> list[TeamKey]:
    """Upsert a chunk of team payloads with empty-overwrite protection."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="team")
        team_id = _validate_positive_int(summary.key.team_id, name="team_id")
        if team_id in seen_ids:
            raise ValueError(f"duplicate team_id in team chunk: {team_id}")
        seen_ids.add(team_id)
        league_id = _validate_positive_int(summary.key.league_id, name="league_id")
        season, start_year = _validate_season_pair(
            summary.key.season, summary.key.season_start_year
        )
        division = _validate_division(summary.key.division)
        if not isinstance(payload, dict):
            raise ValueError(f"team payload for {team_id} must be a JSON object")
        roster = payload.get("roster")
        if not isinstance(roster, list) or not all(
            isinstance(row, dict) for row in roster
        ):
            raise ValueError(
                f"team payload for {team_id} must contain a list of JSON objects "
                "at 'roster'"
            )
        if summary.received_count != len(roster):
            raise ValueError(
                f"team received_count ({summary.received_count}) does not match "
                f"roster length ({len(roster)}) for team {team_id}"
            )
        raw_params.append(
            (
                team_id,
                league_id,
                season,
                start_year,
                division,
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
            INSERT INTO ingest_pl_superliga.teams_raw (
                team_id,
                league_id,
                season,
                season_start_year,
                division,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (team_id) DO UPDATE SET
                league_id = EXCLUDED.league_id,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                division = EXCLUDED.division,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_pl_superliga.teams_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "pl_superliga_team_empty_overwrite_blocked",
            extra={
                "team_id": summary.key.team_id,
                "league_id": summary.key.league_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "pl_superliga_teams_chunk_landed",
        extra={"teams": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_player_raw(
    connection: Connection[Any],
    summary: FetchSummary[PlayerKey],
    payload: Any,
) -> list[PlayerKey]:
    """Upsert one player profile into ``ingest_pl_superliga.players_raw``."""
    return land_players_chunk(connection, [(summary, payload)])


def land_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[PlayerKey], Any]],
) -> list[PlayerKey]:
    """Upsert a chunk of player profiles with empty-overwrite protection."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="player")
        player_id = _validate_positive_int(summary.key.player_id, name="player_id")
        if player_id in seen_ids:
            raise ValueError(f"duplicate player_id in player chunk: {player_id}")
        seen_ids.add(player_id)
        league_id = _validate_positive_int(summary.key.league_id, name="league_id")
        season, start_year = _validate_season_pair(
            summary.key.season, summary.key.season_start_year
        )
        division = _validate_division(summary.key.division)
        if not isinstance(payload, dict):
            raise ValueError(f"player payload for {player_id} must be a JSON object")
        full_name = payload.get("full_name")
        expected_count = 1 if isinstance(full_name, str) and full_name.strip() else 0
        if summary.received_count != expected_count:
            raise ValueError(
                f"player received_count ({summary.received_count}) does not match "
                f"profile presence ({expected_count}) for player {player_id}"
            )
        raw_params.append(
            (
                player_id,
                league_id,
                season,
                start_year,
                division,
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
            INSERT INTO ingest_pl_superliga.players_raw (
                player_id,
                league_id,
                season,
                season_start_year,
                division,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id) DO UPDATE SET
                league_id = EXCLUDED.league_id,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                division = EXCLUDED.division,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_pl_superliga.players_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "pl_superliga_player_empty_overwrite_blocked",
            extra={
                "player_id": summary.key.player_id,
                "league_id": summary.key.league_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "pl_superliga_players_chunk_landed",
        extra={"players": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
