"""Collect T.League season schedules into ``ingest_tleague.schedules_raw``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.tleague_api import TleagueClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TLEAGUE_SCHEDULE
from tt_stats.tleague.land import ScheduleKey, land_schedules_chunk
from tt_stats.tleague.parse import parse_schedule_html

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_VALID_GENDERS = frozenset({"M", "W"})
_VALID_STAGES = frozenset({"RegularSeason", "PlayOff"})
_CANONICAL_ID_RE = re.compile(r"^[1-9][0-9]*$", re.ASCII)

#: Current season first, then newest season descending.
_PENDING_SCHEDULES_SQL = """
SELECT
    p.season,
    p.season_start_year,
    p.reason
FROM ingest_tleague.schedules_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    (p.reason = 'current') DESC,
    p.season_start_year DESC;
"""


def pending_schedules(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[ScheduleKey, str]]:
    """Return ``(ScheduleKey, reason)`` pairs pending collection."""
    rows = connection.execute(
        _PENDING_SCHEDULES_SQL,
        {"seasons": list(seasons) if seasons is not None else None},
    ).fetchall()
    queue = [
        (
            ScheduleKey(
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: ScheduleKey, raw: object) -> Checked:
    """Parse (if HTML) and validate one T.League season schedule payload."""
    if isinstance(raw, str):
        try:
            payload: object = parse_schedule_html(
                raw,
                season=key.season,
                season_start_year=key.season_start_year,
            )
        except ApiPayloadError as error:
            raise PayloadShapeError(str(error)) from error
    else:
        payload = raw

    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected schedule HTML or JSON object, got {type(payload).__name__}"
        )
    ties = object_rows(payload.get("ties"), what="tie rows")
    if not ties:
        raise PayloadShapeError(f"schedule for {key.season} has 0 ties")

    problems: list[str] = []
    for idx, tie in enumerate(ties):
        tie_id = tie.get("tie_id")
        if not isinstance(tie_id, str) or _CANONICAL_ID_RE.match(tie_id) is None:
            problems.append(f"ties[{idx}] invalid canonical 'tie_id': {tie_id!r}")
        gender = tie.get("gender")
        if gender not in _VALID_GENDERS:
            problems.append(f"ties[{idx}] invalid 'gender': {gender!r}")
        stage = tie.get("stage")
        if stage not in _VALID_STAGES:
            problems.append(f"ties[{idx}] invalid 'stage': {stage!r}")
        if not isinstance(tie.get("is_finished"), bool):
            problems.append(
                f"ties[{idx}] non-boolean 'is_finished': {tie.get('is_finished')!r}"
            )

    return Checked(len(ties), error=rows_error(problems), payload=payload)


SCHEDULES = Endpoint[ScheduleKey, TleagueClient](
    name="tleague_schedule",
    endpoint=ENDPOINT_TLEAGUE_SCHEDULE,
    unit="season",
    found_label="ties",
    fetch=lambda client, key: client.fetch_schedule(key.season_start_year),
    check=check_payload,
    raw_table="ingest_tleague.schedules_raw",
    entity_key=lambda key: key.season,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[ScheduleKey, str | None]]:
    return pending_schedules(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-tleague-schedule-collect``."""
    return collector_main(
        SCHEDULES,
        argv,
        description=(
            "Fetch pending T.League season schedules into ingest_tleague.schedules_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to these seasons (e.g. 2025-2026 2026-2027).",
        queue=_queue,
        client_factory=TleagueClient,
        land_chunk=land_schedules_chunk,
        ingest_schema="ingest_tleague",
        ids_type=str,
        concurrency=lambda settings: settings.tleague_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
