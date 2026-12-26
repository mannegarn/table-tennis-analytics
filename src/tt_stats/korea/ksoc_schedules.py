"""Collect KSOC senior singles schedules (``INF301.do``) into ``ksoc_schedules_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.korea_api import KsocClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KSOC_SCHEDULE
from tt_stats.korea.discover import (
    check_known_ksoc_events,
    parse_ksoc_to_cd_arg,
    validate_optional_limit,
)
from tt_stats.korea.land import (
    KsocDivisionKey,
    count_ksoc_schedule_matches,
    land_ksoc_schedules_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_SCHEDULES_SQL = """
SELECT
    p.to_cd,
    p.kind_cd,
    p.detail_class_cd,
    p.reason
FROM ingest_korea.ksoc_schedules_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_end_date DESC NULLS LAST,
    p.to_cd ASC,
    p.detail_class_cd ASC;
"""

_EXPLICIT_SCHEDULES_SQL = """
SELECT
    dt.to_cd,
    dt.kind_cd,
    dt.detail_class_cd
FROM ingest_korea.ksoc_division_targets AS dt
INNER JOIN ingest_korea.ksoc_event_targets AS et
    ON et.to_cd = dt.to_cd
   AND et.is_active
WHERE dt.is_active
  AND dt.to_cd = ANY(%(event_ids)s::text[])
ORDER BY dt.to_cd ASC, dt.detail_class_cd ASC;
"""


def pending_ksoc_schedules(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[KsocDivisionKey, str]]:
    """Return ``(KsocDivisionKey, reason)`` pairs pending schedule fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_SCHEDULES_SQL).fetchall()
    queue = [
        (
            KsocDivisionKey(
                to_cd=str(row["to_cd"]),
                kind_cd=str(row["kind_cd"]),
                detail_class_cd=str(row["detail_class_cd"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(key: KsocDivisionKey, payload: object) -> Checked:
    """Validate one parsed ``INF301.do`` schedule JSON object."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for KSOC schedule {key.entity_key}, "
            f"got {type(payload).__name__}"
        )
    if (
        payload.get("to_cd") != key.to_cd
        or payload.get("kind_cd") != key.kind_cd
        or payload.get("detail_class_cd") != key.detail_class_cd
    ):
        raise PayloadShapeError(
            f"KSOC schedule payload keys mismatch requested {key.entity_key}"
        )
    search_vo = payload.get("search_vo")
    if not isinstance(search_vo, dict):
        raise PayloadShapeError(
            f"KSOC schedule {key.entity_key} missing 'search_vo' object"
        )
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise PayloadShapeError(
            f"KSOC schedule {key.entity_key} missing 'matches' list"
        )

    problems: list[str] = []
    played_count = 0
    for idx, item in enumerate(matches):
        if not isinstance(item, dict):
            problems.append(f"matches[{idx}] is not an object")
            continue
        if item.get("gubun") not in {"T", "L"}:
            problems.append(f"matches[{idx}].gubun invalid: {item.get('gubun')!r}")
        slot = item.get("match_slot_key")
        if not isinstance(slot, str) or not slot.strip() or "|" in slot:
            problems.append(f"matches[{idx}].match_slot_key invalid: {slot!r}")
        if item.get("is_unplayed_stub") is not True:
            played_count += 1

    return Checked(
        received_count=count_ksoc_schedule_matches(payload),
        error=rows_error(problems),
        facts={"played_matches": played_count},
    )


KSOC_SCHEDULES = Endpoint[KsocDivisionKey, KsocClient](
    name="korea_ksoc_schedules",
    endpoint=ENDPOINT_KOREA_KSOC_SCHEDULE,
    unit="division",
    found_label="matches",
    fetch=lambda client, key: client.fetch_schedule(
        key.to_cd,
        key.kind_cd,
        key.detail_class_cd,
    ),
    check=check_payload,
    raw_table="ingest_korea.ksoc_schedules_raw",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[str] | None,
) -> Sequence[tuple[KsocDivisionKey, str | None]]:
    if event_ids is None:
        return pending_ksoc_schedules(connection)
    requested = check_known_ksoc_events(connection, event_ids)
    rows = connection.execute(
        _EXPLICIT_SCHEDULES_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [
        (
            KsocDivisionKey(
                to_cd=str(row["to_cd"]),
                kind_cd=str(row["kind_cd"]),
                detail_class_cd=str(row["detail_class_cd"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-ksoc-schedules-collect``."""
    return collector_main(
        KSOC_SCHEDULES,
        argv,
        description=(
            "Fetch pending KSOC senior singles schedules via INF301.do into "
            "ingest_korea.ksoc_schedules_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit KSOC to_cd codes whose active divisions should be "
            "collected, bypassing the pending view."
        ),
        queue=_queue,
        client_factory=KsocClient,
        land_chunk=land_ksoc_schedules_chunk,
        ingest_schema="ingest_korea",
        ids_type=parse_ksoc_to_cd_arg,
        concurrency=lambda settings: settings.korea_ksoc_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
