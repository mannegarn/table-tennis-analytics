"""Collect FNTR player yearly meetings into ``fntr_player_meetings_raw``."""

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
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_FNTR_PLAYER_MEETINGS
from tt_stats.russia.discover import parse_positive_int_arg, validate_positive_id_list
from tt_stats.russia.land import (
    FntrMeetingsKey,
    count_fntr_meetings_events,
    land_fntr_meetings_chunk,
)
from tt_stats.russia.plnt_results import validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_MEETINGS_SQL = """
SELECT
    p.player_id,
    p.year,
    p.reason
FROM ingest_russia.fntr_player_meetings_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'truncated_retry' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.year DESC,
    p.group_event_count DESC,
    p.player_id ASC;
"""

_EXPLICIT_PLAYER_MEETINGS_SQL = """
WITH group_participants AS (
    SELECT
        dt.discipline_kind,
        EXTRACT(
            YEAR FROM COALESCE(et.start_date, et.finish_date, et.arrival_date)
        )::integer AS event_year,
        pr.payload
    FROM ingest_russia.fntr_participants_raw AS pr
    INNER JOIN ingest_russia.fntr_discipline_targets AS dt
        ON dt.championship_id = pr.championship_id
       AND dt.discipline_id = pr.discipline_id
       AND dt.is_active
       AND dt.has_group_stage
    INNER JOIN ingest_russia.fntr_event_targets AS et
        ON et.championship_id = pr.championship_id
       AND et.is_active
    WHERE COALESCE(et.start_date, et.finish_date, et.arrival_date) IS NOT NULL
),
extracted AS (
    SELECT
        CASE
            WHEN jsonb_typeof(elem.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(elem.value -> 'id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(elem.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(elem.value ->> 'id')::integer
        END AS player_id,
        gp.event_year AS year
    FROM group_participants AS gp
    CROSS JOIN LATERAL jsonb_array_elements(gp.payload) AS elem (value)
    WHERE gp.discipline_kind IN ('mens_singles', 'womens_singles')

    UNION ALL

    SELECT
        CASE
            WHEN jsonb_typeof(comp.value) IS DISTINCT FROM 'object' THEN NULL
            WHEN COALESCE(jsonb_typeof(comp.value -> 'id'), '')
                NOT IN ('number', 'string') THEN NULL
            WHEN btrim(comp.value ->> 'id') !~ '^[1-9][0-9]{0,8}$' THEN NULL
            ELSE btrim(comp.value ->> 'id')::integer
        END AS player_id,
        gp.event_year AS year
    FROM group_participants AS gp
    CROSS JOIN LATERAL jsonb_array_elements(gp.payload) AS elem (value)
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE
            WHEN jsonb_typeof(elem.value) = 'object'
             AND jsonb_typeof(elem.value -> 'competitors') = 'array'
                THEN elem.value -> 'competitors'
            ELSE '[]'::jsonb
        END
    ) AS comp (value)
    WHERE gp.discipline_kind IN ('mens_team', 'womens_team')
)
SELECT DISTINCT
    e.player_id,
    e.year
FROM extracted AS e
WHERE e.player_id = ANY(%(player_ids)s::integer[])
  AND e.year BETWEEN 2018 AND 2100
ORDER BY e.year DESC, e.player_id ASC;
"""


def pending_fntr_meetings(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[FntrMeetingsKey, str]]:
    """Return ``(FntrMeetingsKey, reason)`` pairs pending ``/meetings?year=Y`` fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_MEETINGS_SQL).fetchall()
    queue = [
        (
            FntrMeetingsKey(
                player_id=int(row["player_id"]),
                year=int(row["year"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: FntrMeetingsKey, payload: object) -> Checked:
    """Validate one ``/api/fntr/player/{id}/meetings?year={Y}`` JSON envelope."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for FNTR meetings {key.entity_key}, "
            f"got {type(payload).__name__}"
        )
    data = payload.get("data")
    if not isinstance(data, list):
        raise PayloadShapeError(
            f"expected list 'data' in FNTR meetings {key.entity_key}, "
            f"got {type(data).__name__}"
        )

    problems: list[str] = []
    for idx, event_item in enumerate(data):
        if not isinstance(event_item, dict):
            problems.append(f"data[{idx}] is not an object")

    raw_count = payload.get("count")
    if (
        isinstance(raw_count, int)
        and not isinstance(raw_count, bool)
        and raw_count > len(data)
    ):
        problems.append(
            f"truncated meetings payload: received {len(data)} of {raw_count}"
        )

    return Checked(
        received_count=count_fntr_meetings_events(payload),
        error=rows_error(problems),
        facts={"reported_count": raw_count},
    )


FNTR_MEETINGS = Endpoint[FntrMeetingsKey, RussiaClient](
    name="russia_fntr_meetings",
    endpoint=ENDPOINT_RUSSIA_FNTR_PLAYER_MEETINGS,
    unit="player-year",
    found_label="events",
    fetch=lambda client, key: client.fetch_fntr_player_meetings(
        key.player_id, key.year
    ),
    check=check_payload,
    raw_table="ingest_russia.fntr_player_meetings_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    player_ids: list[int] | None,
) -> Sequence[tuple[FntrMeetingsKey, str | None]]:
    if player_ids is None:
        return pending_fntr_meetings(connection)
    requested = validate_positive_id_list(player_ids, name="player_ids")
    rows = connection.execute(
        _EXPLICIT_PLAYER_MEETINGS_SQL,
        {"player_ids": requested},
    ).fetchall()
    matched = {int(row["player_id"]) for row in rows}
    missing = [pid for pid in requested if pid not in matched]
    if missing:
        raise ValueError(
            f"No active FNTR group-stage appearances found for player_id(s) "
            f"{missing}; run tt-russia-fntr-participants-collect first"
        )
    return [
        (FntrMeetingsKey(player_id=int(row["player_id"]), year=int(row["year"])), None)
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-fntr-meetings-collect``."""
    return collector_main(
        FNTR_MEETINGS,
        argv,
        description=(
            "Fetch pending FNTR player yearly meetings (for group-stage set "
            "scores) into ingest_russia.fntr_player_meetings_raw."
        ),
        ids_flag="--player-ids",
        ids_help=(
            "Explicit global FNTR player IDs to collect for their active "
            "group-stage years, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_fntr_meetings_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
