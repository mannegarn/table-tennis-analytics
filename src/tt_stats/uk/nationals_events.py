"""Collect English Nationals event names into ``ingest_uk.nationals_events_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.uk_api import UkNationalsClient, _matches_event_id
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_UK_NATIONALS_EVENT_NAME
from tt_stats.uk.divisions import _validate_optional_limit
from tt_stats.uk.nationals_discover import (
    check_known_nationals_event_ids,
    parse_nationals_event_id_arg,
)
from tt_stats.uk.nationals_land import (
    NationalsEventKey,
    land_nationals_events_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_EVENTS_SQL = """
SELECT
    p.event_id,
    p.event_year,
    p.reason
FROM ingest_uk.nationals_events_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_event' THEN 0
        WHEN 'empty_retry' THEN 1
        ELSE 2
    END,
    p.event_year DESC,
    p.event_id ASC;
"""

_EXPLICIT_EVENTS_SQL = """
SELECT
    t.event_id,
    t.event_year
FROM ingest_uk.nationals_event_targets AS t
WHERE t.event_id = ANY(%(event_ids)s::integer[])
ORDER BY t.event_year DESC, t.event_id ASC;
"""


def _row_to_event_key(row: dict[str, Any]) -> NationalsEventKey:
    return NationalsEventKey(
        event_id=int(row["event_id"]),
        event_year=int(row["event_year"]),
    )


def pending_nationals_events(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[NationalsEventKey, str]]:
    """Return ``(NationalsEventKey, reason)`` pairs pending ``GetEventName``."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_EVENTS_SQL).fetchall()
    queue = [(_row_to_event_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(key: NationalsEventKey, payload: object) -> Checked:
    """Validate one ``/GetEventName/{eventId}`` JSON array payload."""
    if not isinstance(payload, list):
        raise PayloadShapeError(
            f"expected a JSON array for nationals event name, "
            f"got {type(payload).__name__}"
        )
    problems: list[str] = []
    if not payload:
        problems.append(f"empty GetEventName response for event_id={key.event_id}")
    for index, item in enumerate(payload):
        if not isinstance(item, dict):
            problems.append(f"row {index} is not an object")
            continue
        raw_id = item.get("eventId")
        if not _matches_event_id(raw_id, key.event_id):
            problems.append(f"row {index} eventId {raw_id!r} != {key.event_id}")
        raw_name = item.get("eventName")
        if not isinstance(raw_name, str) or not raw_name.strip():
            problems.append(f"row {index} missing or blank eventName")
    return Checked(
        len(payload),
        error=rows_error(problems),
    )


NATIONALS_EVENTS = Endpoint[NationalsEventKey, UkNationalsClient](
    name="uk_nationals_event_name",
    endpoint=ENDPOINT_UK_NATIONALS_EVENT_NAME,
    unit="event",
    found_label="events",
    fetch=lambda client, key: client.fetch_event_name(key.event_id),
    check=check_payload,
    raw_table="ingest_uk.nationals_events_raw",
    entity_key=lambda key: str(key.event_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[NationalsEventKey, str | None]]:
    if event_ids is None:
        return pending_nationals_events(connection)
    requested = check_known_nationals_event_ids(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_EVENTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [(_row_to_event_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-uk-nationals-events-collect``."""
    return collector_main(
        NATIONALS_EVENTS,
        argv,
        description=(
            "Fetch pending English Senior National Championships event names "
            "into ingest_uk.nationals_events_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit registered UK Nationals EventIds to collect (e.g. 6002 6014), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UkNationalsClient,
        land_chunk=land_nationals_events_chunk,
        ingest_schema="ingest_uk",
        ids_type=parse_nationals_event_id_arg,
        concurrency=lambda settings: settings.uk_nationals_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
