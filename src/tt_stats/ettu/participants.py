"""Collect ETTU participant rosters into ``ingest_ettu.event_participants_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ettu_api import EttuClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_ETTU_EVENT_PARTICIPANTS
from tt_stats.ettu.discover import (
    parse_positive_event_id_arg,
    validate_event_id_list,
)
from tt_stats.ettu.land import EventKey, land_event_participants_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active / ongoing events first, then stale catch-ups, then new events.
_PENDING_EVENTS_SQL = """
SELECT
    p.event_id,
    p.reason
FROM ingest_ettu.event_participants_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'ongoing' THEN 0
        WHEN 'active_window' THEN 1
        WHEN 'post_event_window' THEN 2
        WHEN 'stale_after_end' THEN 3
        ELSE 4
    END,
    GREATEST(p.start_date, p.end_date) DESC,
    p.event_id DESC;
"""

_KNOWN_EVENTS_SQL = """
SELECT event_id
FROM ingest_ettu.event_targets
WHERE event_id = ANY(%(event_ids)s::bigint[]);
"""


def pending_events(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[EventKey, str]]:
    """Return ``(EventKey, reason)`` pairs pending participant roster collection."""
    rows = connection.execute(_PENDING_EVENTS_SQL).fetchall()
    queue = [
        (EventKey(event_id=int(row["event_id"])), str(row["reason"])) for row in rows
    ]
    return queue[:limit]


def check_payload(key: EventKey, payload: object) -> Checked:
    """Validate one Stupa ``/ott/v1/get_event_participants`` envelope for ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected participant envelope object, got {type(payload).__name__}"
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PayloadShapeError(
            f"expected 'data' object in participant envelope, got {type(data).__name__}"
        )
    participants = object_rows(data.get("participants"), what="participant rows")

    problems: list[str] = []
    for idx, participant in enumerate(participants):
        raw_id = participant.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            problems.append(f"participants[{idx}] invalid 'id': {raw_id!r}")
        raw_ev_id = participant.get("event_id")
        if raw_ev_id is not None and (
            isinstance(raw_ev_id, bool) or str(raw_ev_id) != str(key.event_id)
        ):
            problems.append(
                f"participants[{idx}] event_id {raw_ev_id!r} does not match "
                f"requested event {key.event_id}"
            )

    return Checked(len(participants), error=rows_error(problems))


EVENT_PARTICIPANTS = Endpoint[EventKey, EttuClient](
    name="ettu_event_participants",
    endpoint=ENDPOINT_ETTU_EVENT_PARTICIPANTS,
    unit="event",
    found_label="participants",
    fetch=lambda client, key: client.fetch_all_event_participants(key.event_id),
    check=check_payload,
    raw_table="ingest_ettu.event_participants_raw",
    entity_key=lambda key: str(key.event_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[EventKey, str | None]]:
    if event_ids is None:
        return pending_events(connection)
    requested = validate_event_id_list(event_ids)
    known_rows = connection.execute(
        _KNOWN_EVENTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    known = {int(row["event_id"]) for row in known_rows}
    unknown = [eid for eid in requested if eid not in known]
    if unknown:
        raise ValueError(
            f"Unknown ETTU event_id(s) not in ingest_ettu.event_targets: {unknown}; "
            "run tt-ettu-discover first"
        )
    return [(EventKey(event_id=eid), None) for eid in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ettu-participants-collect``."""
    return collector_main(
        EVENT_PARTICIPANTS,
        argv,
        description=(
            "Fetch pending ETTU event participant rosters into "
            "ingest_ettu.event_participants_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit discovered Stupa event_ids to fetch, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=EttuClient,
        land_chunk=land_event_participants_chunk,
        ingest_schema="ingest_ettu",
        ids_type=parse_positive_event_id_arg,
        concurrency=lambda settings: settings.ettu_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
