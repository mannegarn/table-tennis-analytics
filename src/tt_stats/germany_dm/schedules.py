"""Collect German National Championships schedules into ``schedules_raw``."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.germany_dm_api import GermanyDmClient
from tt_stats.core.clients.germany_dm_routes import (
    DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.germany_dm.discover import (
    check_known_event_years,
    parse_event_year_arg,
)
from tt_stats.germany_dm.land import (
    ENDPOINT_GERMANY_DM_SCHEDULE,
    EditionKey,
    land_schedules_chunk,
)
from tt_stats.germany_dm.parse import parse_schedule_page
from tt_stats.germany_dm.starters import _validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_SCHEDULES_SQL = """
SELECT
    p.event_year,
    p.subdir,
    p.start_date,
    p.effective_end_date,
    p.reason
FROM ingest_germany_dm.schedules_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.event_year DESC;
"""

_EXPLICIT_YEAR_SCHEDULES_SQL = """
SELECT
    et.event_year,
    et.subdir,
    et.start_date,
    GREATEST(et.start_date, et.end_date) AS effective_end_date
FROM ingest_germany_dm.edition_targets AS et
WHERE et.event_year = ANY(%(years)s::integer[])
ORDER BY et.event_year DESC;
"""


def pending_schedules(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[EditionKey, str]]:
    """Return ``(EditionKey, reason)`` pairs pending ``zeitplan.html`` collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_SCHEDULES_SQL).fetchall()
    queue = [
        (
            EditionKey(
                event_year=int(row["event_year"]),
                subdir=str(row["subdir"]),
                start_date=row["start_date"],
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_schedule(
    client: GermanyDmClient,
    key: EditionKey,
) -> ApiResponse:
    response = await client.fetch_schedule(key.subdir)
    reference_date = key.start_date or date(key.event_year, 6, 1)
    try:
        parsed = parse_schedule_page(
            response.data,
            event_year=key.event_year,
            reference_date=reference_date,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: EditionKey, payload: object) -> Checked:
    """Validate one parsed ``zeitplan.html`` JSON payload against ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed schedule JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_year = payload.get("event_year")
    if (
        isinstance(raw_year, bool)
        or not isinstance(raw_year, int)
        or raw_year != key.event_year
    ):
        problems.append(
            f"event_year {raw_year!r} does not match expected {key.event_year}"
        )

    slots = object_rows(payload.get("slots"), what="schedule slots")
    if (
        len(slots) == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed edition {key.event_year} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 schedule slots"
        )

    for idx, slot in enumerate(slots):
        cat = slot.get("category")
        stage = slot.get("stage")
        rc = slot.get("round_code")
        mdate = slot.get("match_date")
        p1 = slot.get("p1_name_raw")
        p2 = slot.get("p2_name_raw")
        if cat not in ("MS", "WS"):
            problems.append(f"slot[{idx}] invalid category {cat!r}")
        if stage not in ("group", "ko"):
            problems.append(f"slot[{idx}] invalid stage {stage!r}")
        if not isinstance(rc, str) or not rc.strip():
            problems.append(f"slot[{idx}] missing round_code")
        if not isinstance(mdate, str) or not mdate.strip():
            problems.append(f"slot[{idx}] missing match_date")
        if not isinstance(p1, str) or not p1.strip():
            problems.append(f"slot[{idx}] missing p1_name_raw")
        if not isinstance(p2, str) or not p2.strip():
            problems.append(f"slot[{idx}] missing p2_name_raw")

    return Checked(len(slots), error=rows_error(problems))


SCHEDULES = Endpoint[EditionKey, GermanyDmClient](
    name="germany_dm_schedule",
    endpoint=ENDPOINT_GERMANY_DM_SCHEDULE,
    unit="edition",
    found_label="slots",
    fetch=_fetch_schedule,
    check=check_payload,
    raw_table="ingest_germany_dm.schedules_raw",
    entity_key=lambda key: str(key.event_year),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    years: list[int] | None,
) -> Sequence[tuple[EditionKey, str | None]]:
    if years is None:
        return pending_schedules(connection)
    requested = check_known_event_years(connection, years)
    rows = connection.execute(
        _EXPLICIT_YEAR_SCHEDULES_SQL,
        {"years": requested},
    ).fetchall()
    return [
        (
            EditionKey(
                event_year=int(row["event_year"]),
                subdir=str(row["subdir"]),
                start_date=row["start_date"],
                effective_end_date=row["effective_end_date"],
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-germany-dm-schedules-collect``."""
    return collector_main(
        SCHEDULES,
        argv,
        description=(
            "Fetch pending German National Championships zeitplan.html pages "
            "into ingest_germany_dm.schedules_raw."
        ),
        ids_flag="--years",
        ids_help=(
            "Explicit discovered calendar years to collect (e.g. 2021 2026), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=GermanyDmClient,
        land_chunk=land_schedules_chunk,
        ingest_schema="ingest_germany_dm",
        ids_type=parse_event_year_arg,
        concurrency=lambda settings: int(
            getattr(
                settings,
                "germany_dm_max_concurrent_requests",
                DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
            )
        ),
    )


if __name__ == "__main__":
    raise SystemExit(main())
