"""Collect FNTR championship details and extract senior discipline targets."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.russia_api import RussiaClient, parse_russia_iso_date
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_RUSSIA_FNTR_DETAILS
from tt_stats.russia.discover import parse_positive_int_arg, validate_positive_id_list
from tt_stats.russia.land import (
    FntrEventKey,
    extract_fntr_senior_disciplines,
    land_fntr_details_chunk,
)
from tt_stats.russia.plnt_results import validate_optional_limit

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_DETAILS_SQL = """
SELECT
    p.championship_id,
    p.effective_end_date,
    p.reason
FROM ingest_russia.fntr_championship_details_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'grace_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        WHEN 'empty_retry' THEN 2
        ELSE 3
    END,
    p.effective_start_date DESC NULLS LAST,
    p.championship_id ASC;
"""

_EXPLICIT_EVENTS_SQL = """
SELECT
    et.championship_id,
    CASE
        WHEN et.start_date IS NOT NULL AND et.finish_date IS NOT NULL
            THEN GREATEST(et.start_date, et.finish_date)
        ELSE COALESCE(et.finish_date, et.start_date, et.arrival_date)
    END AS effective_end_date
FROM ingest_russia.fntr_event_targets AS et
WHERE et.championship_id = ANY(%(event_ids)s::integer[])
ORDER BY et.championship_id ASC;
"""

_EMPTY_SHELL_GRACE_DAYS = 30


def pending_fntr_details(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[FntrEventKey, str]]:
    """Return ``(FntrEventKey, reason)`` pairs pending championship detail fetch."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_DETAILS_SQL).fetchall()
    queue = [
        (
            FntrEventKey(
                championship_id=int(row["championship_id"]),
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


def check_payload(
    key: FntrEventKey,
    payload: object,
    *,
    today_utc: date | None = None,
) -> Checked:
    """Validate one ``/api/fntr/championship/{id}`` payload and detect empty shells.

    Only marks an empty event for deactivation (``empty_historical_shell``)
    when its effective finish date is strictly older than ``today_utc - 30``
    days so upcoming events (e.g. future 2027 championships) are never killed.
    """
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected JSON object for FNTR championship {key.championship_id}, "
            f"got {type(payload).__name__}"
        )
    raw_id = payload.get("id")
    if isinstance(raw_id, bool) or raw_id != key.championship_id:
        raise PayloadShapeError(
            f"FNTR championship id {raw_id!r} missing or does not match requested "
            f"{key.championship_id}"
        )
    raw_agd = payload.get("age_group_disciplines")
    if not isinstance(raw_agd, list):
        raise PayloadShapeError(
            f"expected list for age_group_disciplines on {key.championship_id}, "
            f"got {type(raw_agd).__name__}"
        )

    disciplines = extract_fntr_senior_disciplines(key.championship_id, payload)
    active_count = sum(1 for disc in disciplines if disc.is_active)
    facts: dict[str, Any] = {
        "active_disciplines": active_count,
        "excluded_disciplines": len(disciplines) - active_count,
    }

    if not disciplines:
        ref_today = today_utc if today_utc is not None else datetime.now(tz=UTC).date()
        candidate_dates = [
            d
            for d in (
                key.effective_end_date,
                parse_russia_iso_date(payload.get("finish_date")),
                parse_russia_iso_date(payload.get("start_date")),
            )
            if d is not None
        ]
        effective_end = max(candidate_dates) if candidate_dates else None
        if effective_end is not None and effective_end < ref_today - timedelta(
            days=_EMPTY_SHELL_GRACE_DAYS
        ):
            facts["deactivate_reason"] = "empty_historical_shell"

    return Checked(
        received_count=len(disciplines),
        facts=facts,
    )


FNTR_DETAILS = Endpoint[FntrEventKey, RussiaClient](
    name="russia_fntr_details",
    endpoint=ENDPOINT_RUSSIA_FNTR_DETAILS,
    unit="event",
    found_label="disciplines",
    fetch=lambda client, key: client.fetch_fntr_championship_detail(
        key.championship_id
    ),
    check=check_payload,
    raw_table="ingest_russia.fntr_championship_details_raw",
    unpacked_table="ingest_russia.fntr_discipline_targets",
    entity_key=lambda key: key.entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[FntrEventKey, str | None]]:
    if event_ids is None:
        return pending_fntr_details(connection)
    requested = validate_positive_id_list(event_ids, name="event_ids")
    rows = connection.execute(
        _EXPLICIT_EVENTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    by_id = {int(row["championship_id"]): row["effective_end_date"] for row in rows}
    unknown = [cid for cid in requested if cid not in by_id]
    if unknown:
        raise ValueError(
            f"Unknown FNTR championship_id(s) not in ingest_russia.fntr_event_targets: "
            f"{unknown}; run tt-russia-discover first"
        )
    return [
        (FntrEventKey(championship_id=cid, effective_end_date=by_id[cid]), None)
        for cid in requested
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-fntr-details-collect``."""
    return collector_main(
        FNTR_DETAILS,
        argv,
        description=(
            "Fetch pending FNTR flagship championship details and extract "
            "senior discipline targets into ingest_russia."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit discovered FNTR championship IDs to collect, "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=RussiaClient,
        land_chunk=land_fntr_details_chunk,
        ingest_schema="ingest_russia",
        ids_type=parse_positive_int_arg,
        concurrency=lambda settings: settings.russia_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
