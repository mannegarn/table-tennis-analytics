"""Discover in-scope MLTT seasons and weekend schedules into ``ingest_mltt``."""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.mltt_api import MlttClient, parse_mltt_season_number
from tt_stats.core.clients.mltt_routes import validate_mltt_uuid
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.mltt.land import (
    MAX_MLTT_SEASON_YEAR,
    MAX_PG_INT32,
    MIN_MLTT_SEASON_YEAR,
    ScheduleTarget,
    SeasonTarget,
    land_discovery_targets,
)

logger = get_logger(__name__)

_ISO_DATE_PREFIX_RE = re.compile(
    r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])",
    re.ASCII,
)

_KNOWN_SEASONS_SQL = """
SELECT season_number
FROM ingest_mltt.season_targets
WHERE season_number = ANY(%(seasons)s::integer[]);
"""


def parse_positive_season_arg(raw: str) -> int:
    """Parse one positive 32-bit integer ``--seasons`` CLI value (e.g. ``2``)."""
    cleaned = raw.strip()
    if (
        not cleaned
        or len(cleaned) > 10
        or not cleaned.isascii()
        or not cleaned.isdigit()
    ):
        raise argparse.ArgumentTypeError(
            f"invalid positive integer season number: {raw!r}"
        )
    value = int(cleaned)
    if value <= 0 or value > MAX_PG_INT32:
        raise argparse.ArgumentTypeError(
            f"--seasons values must be positive 32-bit integers, got {value}"
        )
    return value


def validate_season_number_list(seasons: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit MLTT season numbers before lookup."""
    if not seasons:
        raise ValueError("seasons cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in seasons:
        if (
            isinstance(raw, bool)
            or not isinstance(raw, int)
            or raw <= 0
            or raw > MAX_PG_INT32
        ):
            raise ValueError(
                f"seasons values must be positive 32-bit integers, got {raw!r}"
            )
        if raw not in seen:
            seen.add(raw)
            deduped.append(raw)
    return deduped


def check_known_seasons(
    connection: Connection[Any],
    seasons: Sequence[int],
) -> list[int]:
    """Validate season numbers and verify every one exists in ``season_targets``."""
    requested = validate_season_number_list(seasons)
    rows = connection.execute(_KNOWN_SEASONS_SQL, {"seasons": requested}).fetchall()
    known = {int(row["season_number"]) for row in rows}
    unknown = [num for num in requested if num not in known]
    if unknown:
        raise ValueError(
            f"Unknown MLTT season number(s) not in ingest_mltt.season_targets: "
            f"{unknown}; run tt-mltt-discover first"
        )
    return requested


def _parse_iso_date(raw: Any, *, field_name: str, context: str) -> date | None:
    """Parse an ISO ``YYYY-MM-DD`` or ISO-8601 timestamp into a calendar date.

    Explicitly requires a 4-digit year prefix (rejecting ISO week/basic formats
    accepted by Python 3.13 ``fromisoformat``) and converts offset-aware
    timestamps to UTC before taking ``.date()``.
    """
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    cleaned = raw.strip()
    if not cleaned:
        return None
    if _ISO_DATE_PREFIX_RE.match(cleaned) is None:
        raise ApiPayloadError(f"{context} unparseable {field_name}: {raw!r}")
    try:
        if len(cleaned) == 10:
            return date.fromisoformat(cleaned)
        parsed_dt = datetime.fromisoformat(cleaned)
    except ValueError as error:
        raise ApiPayloadError(f"{context} unparseable {field_name}: {raw!r}") from error
    if parsed_dt.tzinfo is not None:
        return parsed_dt.astimezone(UTC).date()
    return parsed_dt.date()


def _parse_optional_str(raw: Any, *, field_name: str, context: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    stripped = raw.strip()
    return stripped if stripped else None


def _parse_uuid_or_payload_error(raw: Any, *, field_name: str, context: str) -> str:
    try:
        return validate_mltt_uuid(raw, name=field_name)
    except ValueError as error:
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}") from error


def _parse_schedule_target(
    raw_schedule: dict[str, Any],
    *,
    season_id: str,
    season_number: int,
) -> ScheduleTarget:
    ctx = f"MLTT Season {season_number} schedule"
    schedule_id = _parse_uuid_or_payload_error(
        raw_schedule.get("id"), field_name="id", context=ctx
    )
    sched_ctx = f"{ctx} {schedule_id}"

    start_dt = _parse_iso_date(
        raw_schedule.get("startDate"), field_name="startDate", context=sched_ctx
    ) or _parse_iso_date(
        raw_schedule.get("startDateTime"),
        field_name="startDateTime",
        context=sched_ctx,
    )
    if start_dt is None:
        raise ApiPayloadError(f"{sched_ctx} missing startDate/startDateTime")

    end_dt = (
        _parse_iso_date(
            raw_schedule.get("endDate"), field_name="endDate", context=sched_ctx
        )
        or _parse_iso_date(
            raw_schedule.get("endDateTime"),
            field_name="endDateTime",
            context=sched_ctx,
        )
        or start_dt
    )

    venue = _parse_optional_str(
        raw_schedule.get("venue"), field_name="venue", context=sched_ctx
    )
    city = _parse_optional_str(
        raw_schedule.get("city"), field_name="city", context=sched_ctx
    )
    state = _parse_optional_str(
        raw_schedule.get("state"), field_name="state", context=sched_ctx
    )
    return ScheduleTarget(
        schedule_id=schedule_id,
        season_id=season_id,
        venue=venue,
        city=city,
        state=state,
        start_date=start_dt,
        end_date=end_dt,
        raw_schedule=raw_schedule,
    )


async def _fetch_season_schedules(
    client: MlttClient,
    *,
    season_id: str,
    season_number: int,
) -> list[ScheduleTarget]:
    raw_schedules = await client.fetch_all_schedules(season_id)
    if not raw_schedules:
        logger.warning(
            "mltt_discover_season_has_no_schedules",
            extra={"season_id": season_id, "season_number": season_number},
        )
        return []

    parsed: list[ScheduleTarget] = []
    seen_ids: set[str] = set()
    for raw_sched in raw_schedules:
        target = _parse_schedule_target(
            raw_sched, season_id=season_id, season_number=season_number
        )
        if target.schedule_id in seen_ids:
            raise ApiPayloadError(
                f"MLTT Season {season_number} returned duplicate schedule_id="
                f"{target.schedule_id}"
            )
        seen_ids.add(target.schedule_id)
        parsed.append(target)
    return parsed


async def discover_targets(
    client: MlttClient,
    *,
    seasons: Sequence[int] | None = None,
    start_season: int | None = None,
) -> tuple[list[SeasonTarget], list[ScheduleTarget], int]:
    """Discover MLTT seasons and weekend schedules from ``web.mltt.com``.

    Returns ``(season_targets, schedule_targets, current_season_number)`` where
    ``current_season_number`` is always the highest discovered in-scope season
    number across ``/api/seasons`` so targeted ``--seasons`` discovery never
    clobbers ``is_current_season`` in PostgreSQL.
    """
    requested = validate_season_number_list(seasons) if seasons is not None else None
    requested_set = set(requested) if requested is not None else None

    resolved_start = (
        get_settings().mltt_start_season if start_season is None else start_season
    )
    if (
        isinstance(resolved_start, bool)
        or not isinstance(resolved_start, int)
        or resolved_start <= 0
        or resolved_start > MAX_PG_INT32
    ):
        raise ValueError(
            f"start_season must be a positive 32-bit integer, got {resolved_start!r}"
        )

    response = await client.fetch_seasons()
    raw_seasons: list[dict[str, Any]] = response.data
    if not raw_seasons:
        raise ApiPayloadError(
            "No seasons returned by MLTT /api/seasons",
            status_code=response.status_code,
        )

    parsed_meta: list[
        tuple[str, int, str, date | None, date | None, dict[str, Any]]
    ] = []
    skipped: list[str] = []
    seen_ids: set[str] = set()
    seen_numbers: set[int] = set()

    for raw_season in raw_seasons:
        raw_name = raw_season.get("seasonName")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        season_number = parse_mltt_season_number(name)
        if season_number is None:
            skipped.append(f"{raw_season.get('id')!r}:{name or '<unnamed>'}")
            continue
        if season_number < resolved_start and (
            requested_set is None or season_number not in requested_set
        ):
            skipped.append(
                f"{raw_season.get('id')!r}:{name} (< start_season={resolved_start})"
            )
            continue

        sid = _parse_uuid_or_payload_error(
            raw_season.get("id"), field_name="id", context=f"MLTT {name}"
        )
        if sid in seen_ids:
            raise ApiPayloadError(
                f"MLTT /api/seasons returned duplicate season_id={sid}"
            )
        if season_number in seen_numbers:
            raise ApiPayloadError(
                f"MLTT /api/seasons returned duplicate season_number={season_number}"
            )
        seen_ids.add(sid)
        seen_numbers.add(season_number)
        s_ctx = f"MLTT Season {season_number} ({sid})"
        start_dt = _parse_iso_date(
            raw_season.get("startDate"), field_name="startDate", context=s_ctx
        )
        end_dt = _parse_iso_date(
            raw_season.get("endDate"), field_name="endDate", context=s_ctx
        )
        parsed_meta.append((sid, season_number, name, start_dt, end_dt, raw_season))

    if skipped:
        logger.info(
            "mltt_discover_skipped_seasons",
            extra={"count": len(skipped), "seasons": skipped},
        )

    if not parsed_meta:
        raise ApiPayloadError(
            f"No in-scope MLTT seasons found among {len(raw_seasons)} seasons"
        )

    parsed_meta.sort(key=lambda item: item[1])
    current_season_number = max(item[1] for item in parsed_meta)

    if requested is not None and requested_set is not None:
        available = {item[1] for item in parsed_meta}
        unknown = [num for num in requested if num not in available]
        if unknown:
            raise ValueError(
                f"Unknown MLTT season number(s): {unknown}; "
                f"available: {sorted(available)}"
            )
        selected_meta = [item for item in parsed_meta if item[1] in requested_set]
    else:
        selected_meta = parsed_meta

    schedule_tasks: list[asyncio.Task[list[ScheduleTarget]]] = []
    try:
        async with asyncio.TaskGroup() as group:
            for sid, snum, *_ in selected_meta:
                schedule_tasks.append(
                    group.create_task(
                        _fetch_season_schedules(
                            client, season_id=sid, season_number=snum
                        )
                    )
                )
    except* (ApiError, ValueError) as eg:
        raise eg.exceptions[0] from eg

    season_targets: list[SeasonTarget] = []
    schedule_targets: list[ScheduleTarget] = []
    global_schedule_ids: set[str] = set()

    for (sid, snum, name, start_dt, end_dt, raw_season), task in zip(
        selected_meta, schedule_tasks, strict=True
    ):
        season_schedules = task.result()
        for sched in season_schedules:
            if sched.schedule_id in global_schedule_ids:
                raise ApiPayloadError(
                    "MLTT discovery returned duplicate schedule_id="
                    f"{sched.schedule_id} across seasons"
                )
            global_schedule_ids.add(sched.schedule_id)
            schedule_targets.append(sched)

        if start_dt is not None:
            start_year = start_dt.year
        elif season_schedules:
            start_year = min(
                min(sched.start_date, sched.end_date).year for sched in season_schedules
            )
        else:
            raise ApiPayloadError(
                f"MLTT Season {snum} ({sid}) has neither startDate nor schedules "
                "to derive season_start_year"
            )
        if not (MIN_MLTT_SEASON_YEAR <= start_year <= MAX_MLTT_SEASON_YEAR):
            raise ApiPayloadError(
                f"MLTT Season {snum} ({sid}) derived out-of-range "
                f"season_start_year={start_year}"
            )
        season_targets.append(
            SeasonTarget(
                season_id=sid,
                season_number=snum,
                season=f"{start_year}-{start_year + 1}",
                season_start_year=start_year,
                season_name=name,
                start_date=start_dt,
                end_date=end_dt,
                is_current_season=(snum == current_season_number),
                raw_season=raw_season,
            )
        )

    if requested is None and not schedule_targets:
        raise ApiPayloadError("No MLTT schedules discovered across any in-scope season")

    schedule_targets.sort(key=lambda s: (s.start_date, s.schedule_id))
    return season_targets, schedule_targets, current_season_number


async def _run_discover(
    *,
    seasons: Sequence[int] | None,
    start_season: int,
) -> tuple[list[SeasonTarget], list[ScheduleTarget], int]:
    async with MlttClient() as client:
        return await discover_targets(
            client,
            seasons=seasons,
            start_season=start_season,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-mltt-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope MLTT seasons and weekend schedules from web.mltt.com "
            "into ingest_mltt.season_targets and ingest_mltt.schedule_targets."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_positive_season_arg,
        default=None,
        help="Optional MLTT season numbers to discover (e.g. 2 3 4).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        season_targets, schedule_targets, current_season_number = asyncio.run(
            _run_discover(
                seasons=args.seasons,
                start_season=settings.mltt_start_season,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed_seasons, landed_schedules = land_discovery_targets(
                connection,
                season_targets,
                schedule_targets,
                current_season_number=current_season_number,
            )
    except (ApiError, ValueError) as error:
        logger.error("mltt_discover_failed", extra={"error": str(error)})
        print(f"MLTT discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed_seasons:,} {plural(landed_seasons, 'season')} and "
        f"{landed_schedules:,} {plural(landed_schedules, 'schedule')} -> "
        "ingest_mltt.season_targets / ingest_mltt.schedule_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
