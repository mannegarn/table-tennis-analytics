"""WTT archived results: recover missing, 404/{}, or non-OFFICIAL details.

After WTT archives an event, individual ``/matchdata/matchcentre`` files return
404 and the whole tournament is published as one static JSON array at
``/websitearchivedresults/{event_id}/officialresult/officialresult.json``.
Each row carries a ``match_card`` (or ``null``) with the same schema as
``ingest_wtt.match_details_raw``.

Which events are asked for is derived in ``ingest_wtt.archived_results_pending``
(ADR 0005), never stored as a collect flag.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg import Connection

from tt_stats.core.clients.wtt_api import WttClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.config import Settings
from tt_stats.core.ingest_runs import ENDPOINT_WTT_ARCHIVED_RESULTS
from tt_stats.matches.collect.match_entries import validate_rows
from tt_stats.matches.land import land_archived_results

#: Events missing senior singles or team details first, then most recent.
_PENDING_EVENTS_SQL = """
SELECT p.event_id, p.reason
FROM ingest_wtt.archived_results_pending AS p
ORDER BY
    p.has_senior_missing DESC,
    GREATEST(p.start_date, p.end_date) DESC,
    p.event_id;
"""


def pending_events(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[int, str]]:
    """Return ``(event_id, reason)`` pairs to fetch, in queue order."""
    rows = connection.execute(_PENDING_EVENTS_SQL).fetchall()
    queue = [(int(row["event_id"]), str(row["reason"])) for row in rows]
    return queue[:limit]


def check_payload(event_id: int, payload: object) -> Checked:
    """Check one archived officialresult.json array for ``event_id``."""
    rows = object_rows(payload, what="archived result rows")
    problems = validate_rows(rows, event_id=event_id)
    seen_codes: set[str] = set()
    cards_found = 0

    for index, row in enumerate(rows):
        card = row.get("match_card")
        if card is None:
            continue
        if not isinstance(card, dict):
            problems.append(
                f"row {index} match_card is not an object: {type(card).__name__}"
            )
            continue

        card_event_id = card.get("eventId")
        if str(card_event_id) != str(event_id):
            problems.append(
                f"row {index} match_card eventId {card_event_id!r} does not "
                f"match requested event {event_id}"
            )

        card_code = card.get("documentCode")
        if not isinstance(card_code, str) or not card_code.strip():
            problems.append(f"row {index} match_card has no non-empty documentCode")
            continue

        normalized_card_code = card_code.strip()
        outer_code = row.get("documentCode")
        if (
            isinstance(outer_code, str)
            and outer_code.strip()
            and normalized_card_code != outer_code.strip()
        ):
            problems.append(
                f"row {index} match_card documentCode {normalized_card_code!r} "
                f"does not match outer documentCode {outer_code.strip()!r}"
            )

        if normalized_card_code in seen_codes:
            problems.append(
                f"row {index} duplicate match_card documentCode "
                f"{normalized_card_code!r}"
            )
            continue

        seen_codes.add(normalized_card_code)
        cards_found += 1

    return Checked(
        cards_found,
        error=rows_error(problems),
        facts={"rows_total": len(rows), "match_cards_found": cards_found},
    )


ARCHIVED_RESULTS = Endpoint[int](
    name="archived_results",
    endpoint=ENDPOINT_WTT_ARCHIVED_RESULTS,
    unit="event",
    found_label="match cards",
    fetch=WttClient.fetch_archived_results,
    check=check_payload,
    raw_table="ingest_wtt.match_details_raw",
    unpacked_table="ingest_wtt.match_details_players_unpacked",
    not_found_payload=[],
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[int, str | None]]:
    if event_ids is not None:
        return [(event_id, None) for event_id in event_ids]
    return pending_events(connection)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-match-details-archived-collect``."""
    return collector_main(
        ARCHIVED_RESULTS,
        argv,
        description=(
            "Fetch WTT archived officialresult.json payloads into "
            "ingest_wtt.match_details_raw to recover missing, 404/{}, or "
            "non-OFFICIAL rows. Without --event-ids, "
            "ingest_wtt.archived_results_pending decides the queue."
        ),
        ids_flag="--event-ids",
        ids_help="Explicit event ids to fetch, bypassing the pending view.",
        queue=_queue,
        land=land_archived_results,
        default_chunk_size=10,
    )


if __name__ == "__main__":
    raise SystemExit(main())
