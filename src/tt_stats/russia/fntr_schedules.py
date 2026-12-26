"""Collect FNTR group and final stage schedules into ``fntr_schedules_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, cast

from tt_stats.core.clients.russia_api import RussiaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_FNTR_SCHEDULE
from tt_stats.russia.discover import check_known_fntr_events, parse_positive_int_arg
from tt_stats.russia.land import (
    FntrScheduleKey,
    count_fntr_schedule_items,
    land_fntr_schedules_chunk,
)
from tt_stats.russia.plnt_results import validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_SCHEDULES_SQL = """
SELECT
    p.championship_id,
    p.discipline_id,
    p.stage_type,
    p.stage_id,
    p.reason
FROM ingest_russia.fntr_schedules_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_end_date DESC NULLS LAST,
    p.championship_id ASC,
    p.discipline_id ASC,
    p.stage_type ASC,
    p.stage_id ASC;
"""

_EXPLICIT_SCHEDULES_SQL = """
WITH active_disciplines AS (
    SELECT
        dt.championship_id,
        dt.discipline_id,
        dt.has_group_stage,
        dt.final_stages
    FROM ingest_russia.fntr_discipline_targets AS dt
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = dt.championship_id
       AND et.is_active
    WHERE dt.is_active
      AND dt.championship_id = ANY(%(event_ids)s::integer[])
),
stages AS (
    SELECT
        ad.championship_id,
        ad.discipline_id,
        'group'::text AS stage_type,
        0 AS stage_id
    FROM active_disciplines AS ad
    WHERE ad.has_group_stage

    UNION ALL

    SELECT
        ad.championship_id,
        ad.discipline_id,
        'final'::text AS stage_type,
        CASE
            WHEN jsonb_typeof(st.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(st.value -> 'stage_id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(st.value ->> 'stage_id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(st.value ->> 'stage_id')::integer
        END AS stage_id
    FROM active_disciplines AS ad
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(ad.final_stages) = 'array' THEN ad.final_stages
            ELSE '[]'::jsonb
        END
    ) AS st (value)
)
SELECT DISTINCT
    s.championship_id,
    s.discipline_id,
    s.stage_type,
    s.stage_id
FROM stages AS s
WHERE s.stage_id IS NOT NULL
ORDER BY s.championship_id ASC, s.discipline_id ASC, s.stage_type ASC, s.stage_id ASC;
"""


def pending_fntr_schedules(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[FntrScheduleKey, str]]:
    """Return ``(FntrScheduleKey, reason)`` pairs pending schedule fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_SCHEDULES_SQL).fetchall()
    queue = [
        (
            FntrScheduleKey(
                championship_id=int(row["championship_id"]),
                discipline_id=int(row["discipline_id"]),
                stage_type=cast(Literal["group", "final"], str(row["stage_type"])),
                stage_id=int(row["stage_id"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: FntrScheduleKey, payload: object) -> Checked:
    """Validate one ``/championship/{id}/schedule`` JSON array."""
    if not isinstance(payload, list):
        raise PayloadShapeError(
            f"expected JSON array for FNTR schedule {key.entity_key}, "
            f"got {type(payload).__name__}"
        )

    problems: list[str] = []
    for idx, elem in enumerate(payload):
        if not isinstance(elem, dict):
            problems.append(f"schedule[{idx}] is not an object")
            continue
        table = elem.get("table")
        if table is not None and not isinstance(table, dict):
            problems.append(f"schedule[{idx}].table is not an object")
        groups = elem.get("groups")
        if groups is not None and not isinstance(groups, list):
            problems.append(f"schedule[{idx}].groups is not a list")

    return Checked(
        received_count=count_fntr_schedule_items(payload),
        error=rows_error(problems),
        facts={"stage_type": key.stage_type, "blocks": len(payload)},
    )


FNTR_SCHEDULES = Endpoint[FntrScheduleKey, RussiaClient](
    name="russia_fntr_schedules",
    endpoint=ENDPOINT_RUSSIA_FNTR_SCHEDULE,
    unit="stage",
    found_label="matches",
    fetch=lambda client, key: client.fetch_fntr_schedule(
        key.championship_id,
        key.discipline_id,
        key.stage_type,
        key.stage_id,
    ),
    check=check_payload,
    raw_table="ingest_russia.fntr_schedules_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[FntrScheduleKey, str | None]]:
    if event_ids is None:
        return pending_fntr_schedules(connection)
    requested = check_known_fntr_events(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_SCHEDULES_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [
        (
            FntrScheduleKey(
                championship_id=int(row["championship_id"]),
                discipline_id=int(row["discipline_id"]),
                stage_type=cast(Literal["group", "final"], str(row["stage_type"])),
                stage_id=int(row["stage_id"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-fntr-schedules-collect``."""
    return collector_main(
        FNTR_SCHEDULES,
        argv,
        description=(
            "Fetch pending FNTR group and final stage schedules into "
            "ingest_russia.fntr_schedules_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit FNTR championship IDs whose active stages should be "
            "collected, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_fntr_schedules_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
