"""Transactional PostgreSQL landers and shared keys for ``ingest_mltt``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.mltt_api import MLTT_RUBBER_SLOTS
from tt_stats.core.clients.mltt_routes import validate_mltt_uuid
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

MIN_MLTT_SEASON_YEAR = 2023
MAX_MLTT_SEASON_YEAR = 2100
MAX_PG_INT32 = 2_147_483_647

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_GAME_KEYS: tuple[str, ...] = ("gm_1", "gm_2", "gm_3")
_PLAYER_ID_KEYS: tuple[str, ...] = ("id", "name", "spindexId")


@dataclass(frozen=True, slots=True)
class SeasonTarget:
    """One discovered in-scope season for ``ingest_mltt.season_targets``."""

    season_id: str
    season_number: int
    season: str
    season_start_year: int
    season_name: str
    start_date: date | None
    end_date: date | None
    is_current_season: bool
    raw_season: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ScheduleTarget:
    """One discovered weekend stop for ``ingest_mltt.schedule_targets``."""

    schedule_id: str
    season_id: str
    venue: str | None
    city: str | None
    state: str | None
    start_date: date
    end_date: date
    raw_schedule: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ScheduleKey:
    """Natural key for one MLTT weekend schedule matches fetch."""

    schedule_id: str
    season_id: str


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and schedule metadata for one MLTT team tie result fetch."""

    match_id: str
    schedule_id: str
    season_id: str
    team1_id: str
    team2_id: str
    schedule_team1_points: int | None = None
    schedule_team2_points: int | None = None


def _validate_positive_int(
    value: Any,
    *,
    name: str,
    maximum: int | None = MAX_PG_INT32,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} exceeds maximum {maximum}: {value!r}")
    return value


def _validate_optional_non_negative_int(value: Any, *, name: str) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > MAX_PG_INT32
    ):
        raise ValueError(
            f"{name} must be a non-negative 32-bit integer or None, got {value!r}"
        )
    return value


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_date(value: Any, *, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date, got {value!r}")
    return value


def _validate_optional_date(value: Any, *, name: str) -> date | None:
    if value is None:
        return None
    return _validate_date(value, name=name)


def _validate_optional_text(value: Any, *, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string or None, got {value!r}")
    stripped = value.strip()
    return stripped if stripped else None


def _validate_season_pair(season: Any, season_start_year: Any) -> tuple[str, int]:
    if (
        isinstance(season_start_year, bool)
        or not isinstance(season_start_year, int)
        or not (MIN_MLTT_SEASON_YEAR <= season_start_year <= MAX_MLTT_SEASON_YEAR)
    ):
        raise ValueError(
            f"season_start_year must be an integer between "
            f"{MIN_MLTT_SEASON_YEAR} and {MAX_MLTT_SEASON_YEAR}, "
            f"got {season_start_year!r}"
        )
    expected = f"{season_start_year}-{season_start_year + 1}"
    if not isinstance(season, str) or season != expected:
        raise ValueError(
            f"season {season!r} does not match season_start_year {season_start_year} "
            f"(expected {expected!r})"
        )
    return season, season_start_year


def parse_optional_non_negative_score(value: Any) -> int | None:
    """Parse an optional non-negative MLTT integer/digit-string score, or ``None``.

    Returns ``None`` only when ``value`` is ``None``; raises ``ValueError`` on
    booleans, negative numbers, floats, non-digit strings, or oversized values.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"invalid score: {value!r}")
    if isinstance(value, int):
        if 0 <= value <= MAX_PG_INT32:
            return value
        raise ValueError(f"score out of range: {value!r}")
    if isinstance(value, str):
        stripped = value.strip()
        if (
            stripped
            and len(stripped) <= 9
            and stripped.isascii()
            and stripped.isdigit()
        ):
            return int(stripped)
    raise ValueError(f"invalid score: {value!r}")


def _positive_score(value: Any) -> bool:
    try:
        parsed = parse_optional_non_negative_score(value)
    except ValueError:
        return False
    return parsed is not None and parsed > 0


def _has_real_player(player_obj: Any) -> bool:
    """Return True only when ``player_obj`` holds a non-blank player identifier."""
    if not isinstance(player_obj, dict):
        return False
    return any(
        isinstance(player_obj.get(field), str) and bool(player_obj[field].strip())
        for field in _PLAYER_ID_KEYS
    )


def _slot_is_populated(slot_obj: Any) -> bool:
    """Return True when one side of an MLTT rubber slot has a real player or score."""
    if not isinstance(slot_obj, dict):
        return False
    for player_key in ("player", "playerA", "playerB"):
        if _has_real_player(slot_obj.get(player_key)):
            return True
    if _positive_score(slot_obj.get("round_score")):
        return True
    return any(_positive_score(slot_obj.get(game_key)) for game_key in _GAME_KEYS)


def count_populated_rubbers(payload: Any) -> int:
    """Count populated rubber slots (0..5) in an MLTT ``/api/results`` payload.

    Shared by ``mltt.matches.check_payload`` and ``land_matches_chunk`` so
    ``received_count`` is always derived identically: played ties return 1..5
    and unplayed all-zero or placeholder shells return 0, preventing empty
    overwrites of already-landed ties.
    """
    if not isinstance(payload, dict):
        return 0
    team_a = payload.get("teamA")
    team_b = payload.get("teamB")
    if not isinstance(team_a, dict) or not isinstance(team_b, dict):
        return 0
    count = 0
    for slot in MLTT_RUBBER_SLOTS:
        if _slot_is_populated(team_a.get(slot)) or _slot_is_populated(team_b.get(slot)):
            count += 1
    return count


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
    if (
        not isinstance(summary.fetched_at, datetime)
        or summary.fetched_at.tzinfo is None
        or summary.fetched_at.utcoffset() is None
    ):
        raise ValueError(
            f"summary for {what} requires timezone-aware fetched_at, "
            f"got {summary.fetched_at!r}"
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


def land_discovery_targets(
    connection: Connection[Any],
    seasons: Sequence[SeasonTarget],
    schedules: Sequence[ScheduleTarget],
    *,
    current_season_number: int | None = None,
) -> tuple[int, int]:
    """Upsert discovered MLTT seasons and weekend schedules in one transaction.

    Empty ``seasons`` with empty ``schedules`` is a safe no-op that preserves
    existing ``is_current_season`` flags. Any schedule referencing a season
    missing from ``seasons`` raises ``ValueError`` before touching Postgres.
    If ``current_season_number`` is absent from both this batch and Postgres,
    existing ``is_current_season`` flags are preserved so targeted single-season
    discovery can never leave zero current seasons.
    """
    if not seasons:
        if schedules:
            raise ValueError("cannot land schedule_targets without season_targets")
        return 0, 0

    validated_current: int | None = (
        _validate_positive_int(current_season_number, name="current_season_number")
        if current_season_number is not None
        else None
    )

    season_rows: list[tuple[Any, ...]] = []
    season_ids_seen: set[str] = set()
    season_numbers_seen: set[int] = set()
    incoming_by_number: dict[int, str] = {}
    marked_current_numbers: set[int] = set()

    for season_target in seasons:
        sid = validate_mltt_uuid(season_target.season_id, name="season_id")
        if sid in season_ids_seen:
            raise ValueError(f"duplicate season_id in discovery batch: {sid}")
        season_ids_seen.add(sid)

        snum = _validate_positive_int(season_target.season_number, name="season_number")
        if snum in season_numbers_seen:
            raise ValueError(f"duplicate season_number in discovery batch: {snum}")
        season_numbers_seen.add(snum)
        incoming_by_number[snum] = sid

        season_slug, start_year = _validate_season_pair(
            season_target.season, season_target.season_start_year
        )
        clean_name = (
            season_target.season_name.strip()
            if isinstance(season_target.season_name, str)
            else ""
        )
        if not clean_name:
            raise ValueError(f"season {sid} has blank season_name")

        start_dt = _validate_optional_date(season_target.start_date, name="start_date")
        end_dt = _validate_optional_date(season_target.end_date, name="end_date")
        is_current = _validate_bool(
            season_target.is_current_season, name="is_current_season"
        )
        if is_current:
            marked_current_numbers.add(snum)
            if len(marked_current_numbers) > 1:
                raise ValueError(
                    "multiple seasons marked is_current_season=True in batch: "
                    f"{sorted(marked_current_numbers)}"
                )
        if validated_current is not None and is_current != (snum == validated_current):
            raise ValueError(
                f"season {snum} is_current_season={is_current} disagrees with "
                f"current_season_number={validated_current}"
            )
        if not isinstance(season_target.raw_season, dict):
            raise ValueError(f"season {sid} raw_season must be a JSON object")

        season_rows.append(
            (
                sid,
                snum,
                season_slug,
                start_year,
                clean_name,
                start_dt,
                end_dt,
                is_current,
                Jsonb(season_target.raw_season),
            )
        )

    effective_current = (
        validated_current
        if validated_current is not None
        else (next(iter(marked_current_numbers)) if marked_current_numbers else None)
    )

    schedule_params: list[tuple[Any, ...]] = []
    schedule_ids_seen: set[str] = set()
    for sched in schedules:
        sched_id = validate_mltt_uuid(sched.schedule_id, name="schedule_id")
        if sched_id in schedule_ids_seen:
            raise ValueError(f"duplicate schedule_id in discovery batch: {sched_id}")
        schedule_ids_seen.add(sched_id)

        sid = validate_mltt_uuid(sched.season_id, name="season_id")
        if sid not in season_ids_seen:
            raise ValueError(
                f"schedule {sched_id} references season_id {sid} not present in batch"
            )
        venue = _validate_optional_text(sched.venue, name="venue")
        city = _validate_optional_text(sched.city, name="city")
        state = _validate_optional_text(sched.state, name="state")
        start_dt = _validate_date(sched.start_date, name="start_date")
        end_dt = _validate_date(sched.end_date, name="end_date")
        if not isinstance(sched.raw_schedule, dict):
            raise ValueError(f"schedule {sched_id} raw_schedule must be a JSON object")

        schedule_params.append(
            (
                sched_id,
                sid,
                venue,
                city,
                state,
                start_dt,
                end_dt,
                Jsonb(sched.raw_schedule),
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        existing_rows = cursor.execute(
            """
            SELECT season_id, season_number
            FROM ingest_mltt.season_targets;
            """
        ).fetchall()
        existing_by_number = {
            int(row["season_number"]): str(row["season_id"]) for row in existing_rows
        }
        for snum, sid in incoming_by_number.items():
            existing_sid = existing_by_number.get(snum)
            if existing_sid is not None and existing_sid != sid:
                raise ValueError(
                    f"season_number {snum} already belongs to season_id "
                    f"{existing_sid!r}; refusing conflicting season_id {sid!r}"
                )

        # Only overwrite is_current_season flags when the target current season
        # is either in this batch or already exists in season_targets.
        apply_current_flag = effective_current is not None and (
            effective_current in season_numbers_seen
            or effective_current in existing_by_number
        )
        season_params = [(*row, apply_current_flag) for row in season_rows]

        cursor.executemany(
            """
            INSERT INTO ingest_mltt.season_targets (
                season_id,
                season_number,
                season,
                season_start_year,
                season_name,
                start_date,
                end_date,
                is_current_season,
                raw_season
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season_id) DO UPDATE SET
                season_number = EXCLUDED.season_number,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                season_name = EXCLUDED.season_name,
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                is_current_season = CASE
                    WHEN %s THEN EXCLUDED.is_current_season
                    ELSE ingest_mltt.season_targets.is_current_season
                END,
                raw_season = EXCLUDED.raw_season,
                last_seen_at = now();
            """,
            season_params,
        )
        if apply_current_flag and effective_current is not None:
            cursor.execute(
                """
                UPDATE ingest_mltt.season_targets
                SET is_current_season = (season_number = %s)
                WHERE is_current_season IS DISTINCT FROM (season_number = %s);
                """,
                (effective_current, effective_current),
            )
        if schedule_params:
            cursor.executemany(
                """
                INSERT INTO ingest_mltt.schedule_targets (
                    schedule_id,
                    season_id,
                    venue,
                    city,
                    state,
                    start_date,
                    end_date,
                    raw_schedule
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (schedule_id) DO UPDATE SET
                    season_id = EXCLUDED.season_id,
                    venue = EXCLUDED.venue,
                    city = EXCLUDED.city,
                    state = EXCLUDED.state,
                    start_date = EXCLUDED.start_date,
                    end_date = EXCLUDED.end_date,
                    raw_schedule = EXCLUDED.raw_schedule,
                    last_seen_at = now();
                """,
                schedule_params,
            )

    logger.info(
        "mltt_discovery_targets_landed",
        extra={"seasons": len(season_params), "schedules": len(schedule_params)},
    )
    return len(season_params), len(schedule_params)


def land_schedule_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[ScheduleKey],
    payload: Any,
) -> list[ScheduleKey]:
    """Upsert one weekend schedule matches array into ``schedule_matches_raw``."""
    return land_schedule_matches_chunk(connection, [(summary, payload)])


def land_schedule_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[ScheduleKey], Any]],
) -> list[ScheduleKey]:
    """Upsert a chunk of MLTT weekend tie arrays in one transaction.

    An empty payload (``received_count = 0``) never replaces existing non-empty
    data, and ``summary.received_count`` must match ``len(payload)``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="schedule matches")
        sched_id = validate_mltt_uuid(summary.key.schedule_id, name="schedule_id")
        season_id = validate_mltt_uuid(summary.key.season_id, name="season_id")
        if sched_id in seen_ids:
            raise ValueError(f"duplicate schedule_id in landing chunk: {sched_id}")
        seen_ids.add(sched_id)
        if not isinstance(payload, list) or not all(
            isinstance(row, dict) for row in payload
        ):
            raise ValueError(
                f"schedule matches payload for {sched_id} must be a list of JSON "
                "objects"
            )
        if summary.received_count != len(payload):
            raise ValueError(
                f"schedule matches received_count ({summary.received_count}) does not "
                f"match payload length ({len(payload)}) for schedule {sched_id}"
            )
        raw_params.append(
            (
                sched_id,
                season_id,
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
            INSERT INTO ingest_mltt.schedule_matches_raw (
                schedule_id,
                season_id,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (schedule_id) DO UPDATE SET
                season_id = EXCLUDED.season_id,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_mltt.schedule_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "mltt_schedule_matches_empty_overwrite_blocked",
            extra={
                "schedule_id": summary.key.schedule_id,
                "season_id": summary.key.season_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "mltt_schedule_matches_chunk_landed",
        extra={"schedules": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    payload: Any,
) -> list[MatchKey]:
    """Upsert one MLTT team tie result payload into ``ingest_mltt.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], Any]],
) -> list[MatchKey]:
    """Upsert a chunk of MLTT team tie box-score payloads in one transaction.

    An empty payload (``received_count = 0`` populated rubbers) never replaces
    existing populated data, and ``summary.received_count`` must match
    ``count_populated_rubbers(payload)``. Transient ``NULL`` schedule points do
    not erase stored ``schedule_team*_points`` when the two teams are unchanged.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="match result")
        match_id = validate_mltt_uuid(summary.key.match_id, name="match_id")
        schedule_id = validate_mltt_uuid(summary.key.schedule_id, name="schedule_id")
        season_id = validate_mltt_uuid(summary.key.season_id, name="season_id")
        team1_id = validate_mltt_uuid(summary.key.team1_id, name="team1_id")
        team2_id = validate_mltt_uuid(summary.key.team2_id, name="team2_id")
        if team1_id == team2_id:
            raise ValueError(
                f"match {match_id} team1_id and team2_id must be distinct: {team1_id!r}"
            )
        if match_id in seen_ids:
            raise ValueError(f"duplicate match_id in landing chunk: {match_id}")
        seen_ids.add(match_id)

        pts1 = _validate_optional_non_negative_int(
            summary.key.schedule_team1_points, name="schedule_team1_points"
        )
        pts2 = _validate_optional_non_negative_int(
            summary.key.schedule_team2_points, name="schedule_team2_points"
        )
        if not isinstance(payload, dict):
            raise ValueError(
                f"match result payload for {match_id} must be a JSON object, "
                f"got {type(payload).__name__}"
            )
        actual_count = count_populated_rubbers(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"match result received_count ({summary.received_count}) does not "
                f"match populated rubbers ({actual_count}) for match {match_id}"
            )
        raw_params.append(
            (
                match_id,
                schedule_id,
                season_id,
                team1_id,
                team2_id,
                pts1,
                pts2,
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
            INSERT INTO ingest_mltt.matches_raw (
                match_id,
                schedule_id,
                season_id,
                team1_id,
                team2_id,
                schedule_team1_points,
                schedule_team2_points,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (match_id) DO UPDATE SET
                schedule_id = EXCLUDED.schedule_id,
                season_id = EXCLUDED.season_id,
                team1_id = EXCLUDED.team1_id,
                team2_id = EXCLUDED.team2_id,
                schedule_team1_points = CASE
                    WHEN ingest_mltt.matches_raw.team1_id = EXCLUDED.team1_id
                     AND ingest_mltt.matches_raw.team2_id = EXCLUDED.team2_id
                        THEN COALESCE(
                            EXCLUDED.schedule_team1_points,
                            ingest_mltt.matches_raw.schedule_team1_points
                        )
                    ELSE EXCLUDED.schedule_team1_points
                END,
                schedule_team2_points = CASE
                    WHEN ingest_mltt.matches_raw.team1_id = EXCLUDED.team1_id
                     AND ingest_mltt.matches_raw.team2_id = EXCLUDED.team2_id
                        THEN COALESCE(
                            EXCLUDED.schedule_team2_points,
                            ingest_mltt.matches_raw.schedule_team2_points
                        )
                    ELSE EXCLUDED.schedule_team2_points
                END,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_mltt.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "mltt_match_result_empty_overwrite_blocked",
            extra={
                "match_id": summary.key.match_id,
                "schedule_id": summary.key.schedule_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "mltt_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
