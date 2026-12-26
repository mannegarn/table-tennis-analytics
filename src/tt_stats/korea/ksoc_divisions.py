"""Collect KSOC divisions (``INF202.do`` + ``selectDetailClassCdListAjax.do``)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.korea_api import KsocClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_KOREA_KSOC_DIVISIONS
from tt_stats.korea.discover import (
    parse_ksoc_to_cd_arg,
    validate_ksoc_to_cd_list,
    validate_optional_limit,
)
from tt_stats.korea.land import (
    KsocEventKey,
    count_ksoc_divisions_items,
    land_ksoc_divisions_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_DIVISIONS_SQL = """
SELECT
    p.to_cd,
    p.effective_end_date,
    p.reason
FROM ingest_korea.ksoc_divisions_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_start_date DESC NULLS LAST,
    p.to_cd ASC;
"""

_EXPLICIT_EVENTS_SQL = """
SELECT
    et.to_cd,
    CASE
        WHEN et.start_date IS NOT NULL AND et.end_date IS NOT NULL
            THEN GREATEST(et.start_date, et.end_date)
        ELSE COALESCE(et.end_date, et.start_date)
    END AS effective_end_date
FROM ingest_korea.ksoc_event_targets AS et
WHERE et.to_cd = ANY(%(event_ids)s::text[])
ORDER BY et.to_cd ASC;
"""

_EMPTY_EVENT_GRACE_DAYS = 7


def pending_ksoc_divisions(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[KsocEventKey, str]]:
    """Return ``(KsocEventKey, reason)`` pairs pending KSOC division discovery."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_DIVISIONS_SQL).fetchall()
    queue = [
        (
            KsocEventKey(
                to_cd=str(row["to_cd"]),
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(
    key: KsocEventKey,
    payload: object,
    *,
    today_utc: date | None = None,
) -> Checked:
    """Validate KSOC divisions and flag 0-senior-singles events to deactivate."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for KSOC divisions {key.to_cd}, "
            f"got {type(payload).__name__}"
        )
    if payload.get("to_cd") != key.to_cd:
        raise PayloadShapeError(
            f"KSOC divisions to_cd {payload.get('to_cd')!r} != requested {key.to_cd!r}"
        )
    divisions = payload.get("divisions")
    if not isinstance(divisions, list) or not all(
        isinstance(item, dict) for item in divisions
    ):
        raise PayloadShapeError(
            f"KSOC divisions payload for {key.to_cd} missing list 'divisions'"
        )

    active_count = count_ksoc_divisions_items(payload)
    facts: dict[str, Any] = {
        "total_divisions": len(divisions),
        "active_senior_singles": active_count,
    }

    if active_count == 0:
        ref_today = today_utc if today_utc is not None else datetime.now(tz=UTC).date()
        if key.effective_end_date is not None and key.effective_end_date < (
            ref_today - timedelta(days=_EMPTY_EVENT_GRACE_DAYS)
        ):
            facts["deactivate_reason"] = "no_senior_singles_divisions"

    return Checked(
        received_count=active_count,
        facts=facts,
    )


KSOC_DIVISIONS = Endpoint[KsocEventKey, KsocClient](
    name="korea_ksoc_divisions",
    endpoint=ENDPOINT_KOREA_KSOC_DIVISIONS,
    unit="event",
    found_label="divisions",
    fetch=lambda client, key: client.fetch_event_divisions(key.to_cd),
    check=check_payload,
    raw_table="ingest_korea.ksoc_division_targets",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[str] | None,
) -> Sequence[tuple[KsocEventKey, str | None]]:
    if event_ids is None:
        return pending_ksoc_divisions(connection)
    requested = validate_ksoc_to_cd_list(event_ids)
    rows = connection.execute(
        _EXPLICIT_EVENTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    by_id = {str(row["to_cd"]): row["effective_end_date"] for row in rows}
    unknown = [to_cd for to_cd in requested if to_cd not in by_id]
    if unknown:
        raise ValueError(
            f"Unknown KSOC to_cd(s) not in ingest_korea.ksoc_event_targets: "
            f"{unknown}; run tt-korea-discover first"
        )
    return [
        (KsocEventKey(to_cd=to_cd, effective_end_date=by_id[to_cd]), None)
        for to_cd in requested
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-korea-ksoc-divisions-collect``."""
    return collector_main(
        KSOC_DIVISIONS,
        argv,
        description=(
            "Fetch KSOC tournament divisions via INF202.do + "
            "selectDetailClassCdListAjax.do into ingest_korea.ksoc_division_targets."
        ),
        ids_flag="--event-ids",
        ids_help="Explicit KSOC to_cd codes to collect, bypassing the pending view.",
        queue=_queue,
        client_factory=KsocClient,
        land_chunk=land_ksoc_divisions_chunk,
        ingest_schema="ingest_korea",
        ids_type=parse_ksoc_to_cd_arg,
        concurrency=lambda settings: settings.korea_ksoc_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
