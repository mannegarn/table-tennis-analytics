"""Collect Bordtennis-SM participant rosters from SBTF Stupa API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiResponse
from tt_stats.core.clients.sweden_api import SwedenClient
from tt_stats.core.clients.sweden_routes import validate_sweden_positive_id
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_SWEDEN_SBTF_EVENT_PARTICIPANTS
from tt_stats.sweden.land import land_sbtf_event_participants_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PARTICIPANTS_SQL = """
SELECT
    p.event_id,
    p.reason
FROM ingest_sweden.sbtf_event_participants_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'ongoing' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.event_year DESC,
    p.event_id ASC;
"""


def _positive_int_arg(raw: str) -> int:
    try:
        return validate_sweden_positive_id(raw, name="event_id")
    except ValueError as exc:
        raise ValueError(f"invalid event_id: {raw!r}") from exc


def pending_participants(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[int, str]]:
    """Return ``(event_id, reason)`` pairs pending Stupa participant collection."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    rows = connection.execute(_PENDING_PARTICIPANTS_SQL).fetchall()
    queue = [(int(r["event_id"]), str(r["reason"])) for r in rows]
    return queue[:limit]


async def fetch_event_participants(
    client: SwedenClient,
    event_id: int,
) -> ApiResponse:
    """Fetch all participant pages for one Bordtennis-SM edition."""
    return await client.fetch_all_sbtf_event_participants(event_id)


def check_payload(event_id: int, payload: object) -> Checked:
    """Validate one combined Stupa SBTF participant bundle."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"Expected dict for SBTF event {event_id} participants, "
            f"got {type(payload).__name__}"
        )
    participants = payload.get("participants")
    if not isinstance(participants, list):
        raise PayloadShapeError(
            f"Missing 'participants' list for SBTF event {event_id}"
        )
    for idx, row in enumerate(participants):
        if not isinstance(row, dict):
            raise PayloadShapeError(
                f"Expected participant dict at index {idx} for event {event_id}"
            )
        row_ev = row.get("event_id")
        if row_ev is not None and (
            isinstance(row_ev, bool) or str(row_ev) != str(event_id)
        ):
            raise PayloadShapeError(
                f"Cross-event participant in event {event_id}: got event_id={row_ev!r}"
            )
    return Checked(received_count=len(participants))


ENDPOINT = Endpoint[int, SwedenClient](
    name="sweden_sbtf_participants",
    endpoint=ENDPOINT_SWEDEN_SBTF_EVENT_PARTICIPANTS,
    unit="event",
    found_label="participants",
    fetch=fetch_event_participants,
    check=check_payload,
    raw_table="ingest_sweden.sbtf_event_participants_raw",
    entity_key=str,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[int, str | None]]:
    if event_ids is None:
        return pending_participants(connection)
    unique_ids = list(dict.fromkeys(event_ids))
    rows = connection.execute(
        """
        SELECT event_id
        FROM ingest_sweden.sbtf_event_targets
        WHERE event_id = ANY(%(event_ids)s::integer[])
        ORDER BY event_year DESC, event_id ASC;
        """,
        {"event_ids": unique_ids},
    ).fetchall()
    found = {int(r["event_id"]) for r in rows}
    missing = [eid for eid in unique_ids if eid not in found]
    if missing:
        raise ValueError(
            f"Unknown Bordtennis-SM event_ids={missing}. Run tt-sweden-discover first."
        )
    return [(int(r["event_id"]), None) for r in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-sweden-sm-participants-collect``."""
    return collector_main(
        ENDPOINT,
        argv,
        description="Collect Bordtennis-SM participant rosters from Stupa SBTF.",
        ids_flag="--event-ids",
        ids_help="Explicit Stupa SBTF Bordtennis-SM event IDs.",
        queue=_queue,
        client_factory=SwedenClient,
        land_chunk=land_sbtf_event_participants_chunk,
        ingest_schema="ingest_sweden",
        ids_type=_positive_int_arg,
        concurrency=lambda s: s.sweden_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
