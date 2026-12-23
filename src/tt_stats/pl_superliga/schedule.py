"""Collect Polish league schedules into ``ingest_pl_superliga.schedules_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypeGuard

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.pl_superliga_api import PlSuperligaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_PL_SUPERLIGA_SCHEDULE
from tt_stats.pl_superliga.discover import check_known_seasons, parse_season_arg
from tt_stats.pl_superliga.land import ScheduleKey, land_schedules_chunk
from tt_stats.pl_superliga.parse import canonical_json_bytes, parse_league_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Current season first, then post-season/stale catch-ups, then new seasons.
_PENDING_SCHEDULES_SQL = """
SELECT
    p.league_id,
    p.season,
    p.season_start_year,
    p.division,
    p.reason
FROM ingest_pl_superliga.schedules_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    CASE p.reason
        WHEN 'current' THEN 0
        WHEN 'post_season_window' THEN 1
        WHEN 'stale_after_season_end' THEN 2
        ELSE 3
    END,
    p.season_start_year DESC,
    p.league_id ASC;
"""


def _is_positive_int(value: Any) -> TypeGuard[int]:
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def pending_schedules(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[ScheduleKey, str]]:
    """Return ``(ScheduleKey, reason)`` pairs pending collection."""
    validated_seasons = (
        check_known_seasons(connection, seasons) if seasons is not None else None
    )
    rows = connection.execute(
        _PENDING_SCHEDULES_SQL,
        {"seasons": validated_seasons},
    ).fetchall()
    queue = [
        (
            ScheduleKey(
                league_id=int(row["league_id"]),
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
                division=str(row["division"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


async def _fetch_league_schedule(
    client: PlSuperligaClient,
    key: ScheduleKey,
) -> ApiResponse:
    """Fetch HTML, parse to canonical JSONB, and return canonical bytes for hashing."""
    response = await client.fetch_league(key.league_id)
    try:
        parsed = parse_league_page(response.data, expected_league_id=key.league_id)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: ScheduleKey, raw: object) -> Checked:
    """Validate one parsed Polish league schedule payload against ``key``."""
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected parsed schedule JSON object, got {type(raw).__name__}"
        )

    matches = object_rows(raw.get("matches"), what="schedule match rows")
    standings = object_rows(raw.get("standings"), what="standings rows")
    if not matches and not standings:
        raise PayloadShapeError(
            f"league_id={key.league_id} ({key.season}) returned 0 matches/standings"
        )

    problems: list[str] = []
    league_id = raw.get("league_id")
    if (
        isinstance(league_id, bool)
        or not isinstance(league_id, int)
        or league_id != key.league_id
    ):
        problems.append(
            f"league_id mismatch: expected {key.league_id}, got {league_id!r}"
        )
    if raw.get("season") != key.season:
        problems.append(
            f"season mismatch: expected {key.season!r}, got {raw.get('season')!r}"
        )
    if raw.get("division") != key.division:
        problems.append(
            f"division mismatch: expected {key.division!r}, got {raw.get('division')!r}"
        )

    seen_match_ids: set[int] = set()
    for idx, row in enumerate(matches):
        mid = row.get("match_id")
        if not _is_positive_int(mid):
            problems.append(f"matches[{idx}] invalid 'match_id': {mid!r}")
        elif mid in seen_match_ids:
            problems.append(f"matches[{idx}] duplicate 'match_id': {mid}")
        else:
            seen_match_ids.add(mid)
        if not isinstance(row.get("is_completed"), bool):
            problems.append(
                f"matches[{idx}] non-boolean 'is_completed': "
                f"{row.get('is_completed')!r}"
            )
        if not isinstance(row.get("is_verified_badge"), bool):
            problems.append(
                f"matches[{idx}] non-boolean 'is_verified_badge': "
                f"{row.get('is_verified_badge')!r}"
            )

    return Checked(
        len(matches),
        error=rows_error(problems),
        payload=raw,
        facts={"standings": len(standings)},
    )


SCHEDULES = Endpoint[ScheduleKey, PlSuperligaClient](
    name="pl_superliga_schedule",
    endpoint=ENDPOINT_PL_SUPERLIGA_SCHEDULE,
    unit="league",
    found_label="ties",
    fetch=_fetch_league_schedule,
    check=check_payload,
    raw_table="ingest_pl_superliga.schedules_raw",
    entity_key=lambda key: str(key.league_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[ScheduleKey, str | None]]:
    return pending_schedules(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-pl-superliga-schedule-collect``."""
    return collector_main(
        SCHEDULES,
        argv,
        description=(
            "Fetch pending Polish LOTTO Superliga / Ekstraklasa schedules into "
            "ingest_pl_superliga.schedules_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to these seasons (e.g. 2025-2026 2026-2027).",
        queue=_queue,
        client_factory=PlSuperligaClient,
        land_chunk=land_schedules_chunk,
        ingest_schema="ingest_pl_superliga",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.pl_superliga_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
