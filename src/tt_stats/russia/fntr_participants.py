"""Collect FNTR discipline participant rosters into ``fntr_participants_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.russia_api import RussiaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_FNTR_PARTICIPANTS
from tt_stats.russia.discover import check_known_fntr_events, parse_positive_int_arg
from tt_stats.russia.land import (
    FntrDisciplineKey,
    count_fntr_participants,
    land_fntr_participants_chunk,
)
from tt_stats.russia.plnt_results import validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PARTICIPANTS_SQL = """
SELECT
    p.championship_id,
    p.discipline_id,
    p.reason
FROM ingest_russia.fntr_participants_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_end_date DESC NULLS LAST,
    p.championship_id ASC,
    p.discipline_id ASC;
"""

_EXPLICIT_PARTICIPANTS_SQL = """
SELECT
    dt.championship_id,
    dt.discipline_id
FROM ingest_russia.fntr_discipline_targets AS dt
INNER JOIN ingest_russia.fntr_event_targets AS et
    ON et.championship_id = dt.championship_id
   AND et.is_active
WHERE dt.is_active
  AND dt.championship_id = ANY(%(event_ids)s::integer[])
ORDER BY dt.championship_id ASC, dt.discipline_id ASC;
"""


def pending_fntr_participants(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[FntrDisciplineKey, str]]:
    """Return ``(FntrDisciplineKey, reason)`` pairs pending participant fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_PARTICIPANTS_SQL).fetchall()
    queue = [
        (
            FntrDisciplineKey(
                championship_id=int(row["championship_id"]),
                discipline_id=int(row["discipline_id"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: FntrDisciplineKey, payload: object) -> Checked:
    """Validate one ``/championship/{id}/participants?discipline={d}`` JSON array."""
    if not isinstance(payload, list):
        raise PayloadShapeError(
            f"expected JSON array for FNTR participants {key.entity_key}, "
            f"got {type(payload).__name__}"
        )

    problems: list[str] = []
    competitor_count = 0
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            problems.append(f"participants[{idx}] is not an object")
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            problems.append(f"participants[{idx}].id invalid: {raw_id!r}")
        competitors = item.get("competitors")
        if competitors is not None:
            if not isinstance(competitors, list) or not all(
                isinstance(c, dict) for c in competitors
            ):
                problems.append(f"participants[{idx}].competitors must be object list")
            else:
                competitor_count += len(competitors)

    return Checked(
        received_count=count_fntr_participants(payload),
        error=rows_error(problems),
        facts={"team_competitors": competitor_count},
    )


FNTR_PARTICIPANTS = Endpoint[FntrDisciplineKey, RussiaClient](
    name="russia_fntr_participants",
    endpoint=ENDPOINT_RUSSIA_FNTR_PARTICIPANTS,
    unit="discipline",
    found_label="entries",
    fetch=lambda client, key: client.fetch_fntr_participants(
        key.championship_id, key.discipline_id
    ),
    check=check_payload,
    raw_table="ingest_russia.fntr_participants_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[FntrDisciplineKey, str | None]]:
    if event_ids is None:
        return pending_fntr_participants(connection)
    requested = check_known_fntr_events(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_PARTICIPANTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [
        (
            FntrDisciplineKey(
                championship_id=int(row["championship_id"]),
                discipline_id=int(row["discipline_id"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-fntr-participants-collect``."""
    return collector_main(
        FNTR_PARTICIPANTS,
        argv,
        description=(
            "Fetch pending FNTR discipline participants into "
            "ingest_russia.fntr_participants_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit FNTR championship IDs whose active disciplines should be "
            "collected, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_fntr_participants_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
