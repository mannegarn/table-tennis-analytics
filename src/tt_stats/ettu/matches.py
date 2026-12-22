"""Collect ETTU category match payloads into ``ingest_ettu.category_matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.ettu_api import EttuClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_ETTU_CATEGORY_MATCHES
from tt_stats.ettu.discover import (
    parse_positive_event_id_arg,
    validate_event_id_list,
)
from tt_stats.ettu.land import CategoryKey, land_category_matches_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active / ongoing categories first, then stale catch-ups, then new events.
_PENDING_CATEGORIES_SQL = """
SELECT
    p.event_category_id,
    p.event_id,
    p.reason
FROM ingest_ettu.category_matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'ongoing' THEN 0
        WHEN 'active_window' THEN 1
        WHEN 'post_event_window' THEN 2
        WHEN 'stale_after_end' THEN 3
        ELSE 4
    END,
    GREATEST(p.start_date, p.end_date) DESC,
    p.event_id DESC,
    p.event_category_id ASC;
"""

_KNOWN_EVENTS_SQL = """
SELECT event_id
FROM ingest_ettu.event_targets
WHERE event_id = ANY(%(event_ids)s::bigint[]);
"""

_EXPLICIT_EVENT_CATEGORIES_SQL = """
SELECT
    ct.event_category_id,
    ct.event_id
FROM ingest_ettu.category_targets AS ct
WHERE ct.event_id = ANY(%(event_ids)s::bigint[])
ORDER BY ct.event_id DESC, ct.event_category_id ASC;
"""


def pending_categories(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[CategoryKey, str]]:
    """Return ``(CategoryKey, reason)`` pairs pending match collection."""
    rows = connection.execute(_PENDING_CATEGORIES_SQL).fetchall()
    queue = [
        (
            CategoryKey(
                event_category_id=int(row["event_category_id"]),
                event_id=int(row["event_id"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def _is_positive_int(raw: Any) -> bool:
    return not isinstance(raw, bool) and isinstance(raw, int) and raw > 0


def _id_matches(raw: Any, expected: int) -> bool:
    return not isinstance(raw, bool) and str(raw) == str(expected)


def check_payload(key: CategoryKey, payload: object) -> Checked:
    """Validate one Stupa ``/ott/v1/matches`` JSON array for ``key``."""
    rows = object_rows(payload, what="match rows")
    problems: list[str] = []
    sub_matches_count = 0

    for idx, row in enumerate(rows):
        if not _is_positive_int(row.get("id")):
            problems.append(f"row {idx} invalid 'id': {row.get('id')!r}")

        status = row.get("status")
        if not isinstance(status, str) or not status.strip():
            problems.append(f"row {idx} missing non-empty 'status': {status!r}")

        row_cat_id = row.get("event_category_id")
        if row_cat_id is not None and not _id_matches(
            row_cat_id, key.event_category_id
        ):
            problems.append(
                f"row {idx} event_category_id {row_cat_id!r} does not match "
                f"requested category {key.event_category_id}"
            )

        live_score = row.get("live_score_json")
        if isinstance(live_score, dict):
            ls_event_id = live_score.get("event_id")
            if ls_event_id is not None and not _id_matches(ls_event_id, key.event_id):
                problems.append(
                    f"row {idx} live_score_json.event_id {ls_event_id!r} does not "
                    f"match requested event {key.event_id}"
                )

        sub_matches = row.get("sub_matches")
        if sub_matches is not None:
            if not isinstance(sub_matches, list):
                problems.append(
                    f"row {idx} 'sub_matches' is not a list: "
                    f"{type(sub_matches).__name__}"
                )
            else:
                sub_matches_count += len(sub_matches)
                for s_idx, sub in enumerate(sub_matches):
                    if not isinstance(sub, dict):
                        problems.append(
                            f"row {idx} sub_matches[{s_idx}] is not an object"
                        )
                        continue
                    if not _is_positive_int(sub.get("id")):
                        problems.append(
                            f"row {idx} sub_matches[{s_idx}] invalid 'id': "
                            f"{sub.get('id')!r}"
                        )

    return Checked(
        len(rows),
        error=rows_error(problems),
        facts={"sub_matches": sub_matches_count},
    )


CATEGORY_MATCHES = Endpoint[CategoryKey, EttuClient](
    name="ettu_category_matches",
    endpoint=ENDPOINT_ETTU_CATEGORY_MATCHES,
    unit="category",
    found_label="matches",
    fetch=lambda client, key: client.fetch_matches(key.event_category_id),
    check=check_payload,
    raw_table="ingest_ettu.category_matches_raw",
    entity_key=lambda key: str(key.event_category_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[CategoryKey, str | None]]:
    if event_ids is None:
        return pending_categories(connection)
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
    rows = connection.execute(
        _EXPLICIT_EVENT_CATEGORIES_SQL,
        {"event_ids": requested},
    ).fetchall()
    return [
        (
            CategoryKey(
                event_category_id=int(row["event_category_id"]),
                event_id=int(row["event_id"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ettu-matches-collect``."""
    return collector_main(
        CATEGORY_MATCHES,
        argv,
        description=(
            "Fetch pending ETTU category match lists (with nested team rubbers) "
            "into ingest_ettu.category_matches_raw."
        ),
        ids_flag="--event-ids",
        ids_help=(
            "Explicit discovered Stupa event_ids whose categories to fetch, "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=EttuClient,
        land_chunk=land_category_matches_chunk,
        ingest_schema="ingest_ettu",
        ids_type=parse_positive_event_id_arg,
        concurrency=lambda settings: settings.ettu_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
