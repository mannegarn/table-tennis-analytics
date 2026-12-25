"""Collect Bordtennis-SM senior singles matches from SBTF Stupa API."""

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
from tt_stats.core.ingest_runs import ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES
from tt_stats.sweden.land import SbtfCategoryKey, land_sbtf_category_matches_chunk

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_CATEGORIES_SQL = """
SELECT
    p.event_category_id,
    p.event_id,
    p.event_year,
    p.gender_category,
    p.reason
FROM ingest_sweden.sbtf_category_matches_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'ongoing' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.event_year DESC,
    p.event_category_id ASC;
"""

_EXPLICIT_EVENT_CATEGORIES_SQL = """
SELECT
    ct.event_category_id,
    ct.event_id,
    et.event_year,
    ct.gender_category
FROM ingest_sweden.sbtf_category_targets AS ct
INNER JOIN ingest_sweden.sbtf_event_targets AS et
    ON et.event_id = ct.event_id
WHERE ct.event_id = ANY(%(event_ids)s::integer[])
ORDER BY et.event_year DESC, ct.event_category_id ASC;
"""


def _positive_int_arg(raw: str) -> int:
    try:
        return validate_sweden_positive_id(raw, name="event_id")
    except ValueError as exc:
        raise ValueError(f"invalid event_id: {raw!r}") from exc


def _row_to_key(row: dict[str, Any]) -> SbtfCategoryKey:
    return SbtfCategoryKey(
        event_category_id=int(row["event_category_id"]),
        event_id=int(row["event_id"]),
        event_year=int(row["event_year"]),
        gender_category=str(row["gender_category"]),
    )


def pending_categories(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[SbtfCategoryKey, str]]:
    """Return ``(SbtfCategoryKey, reason)`` pairs pending Stupa match collection."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    rows = connection.execute(_PENDING_CATEGORIES_SQL).fetchall()
    queue = [(_row_to_key(r), str(r["reason"])) for r in rows]
    return queue[:limit]


async def fetch_category_matches(
    client: SwedenClient,
    key: SbtfCategoryKey,
) -> ApiResponse:
    """Fetch all matches for one Bordtennis-SM senior singles category."""
    return await client.fetch_sbtf_category_matches(key.event_category_id)


def check_payload(key: SbtfCategoryKey, payload: object) -> Checked:
    """Validate one Stupa SBTF category matches JSON array."""
    if not isinstance(payload, list):
        raise PayloadShapeError(
            f"Expected list for SBTF category {key.event_category_id}, "
            f"got {type(payload).__name__}"
        )
    for idx, row in enumerate(payload):
        if not isinstance(row, dict):
            raise PayloadShapeError(
                f"Expected match dict at index {idx} for category "
                f"{key.event_category_id}"
            )
        row_cat = row.get("event_category_id")
        if row_cat is not None and (
            isinstance(row_cat, bool) or str(row_cat) != str(key.event_category_id)
        ):
            raise PayloadShapeError(
                f"Cross-category match in category {key.event_category_id}: "
                f"got event_category_id={row_cat!r}"
            )
    return Checked(received_count=len(payload))


ENDPOINT = Endpoint[SbtfCategoryKey, SwedenClient](
    name="sweden_sbtf_matches",
    endpoint=ENDPOINT_SWEDEN_SBTF_CATEGORY_MATCHES,
    unit="category",
    found_label="matches",
    fetch=fetch_category_matches,
    check=check_payload,
    raw_table="ingest_sweden.sbtf_category_matches_raw",
    entity_key=lambda k: str(k.event_category_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    event_ids: list[int] | None,
) -> Sequence[tuple[SbtfCategoryKey, str | None]]:
    if event_ids is None:
        return pending_categories(connection)
    unique_ids = list(dict.fromkeys(event_ids))
    rows = connection.execute(
        _EXPLICIT_EVENT_CATEGORIES_SQL, {"event_ids": unique_ids}
    ).fetchall()
    if not rows:
        raise ValueError(
            f"No discovered Bordtennis-SM categories for event_ids={unique_ids}"
        )
    return [(_row_to_key(r), None) for r in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for ``tt-sweden-sm-matches-collect``."""
    return collector_main(
        ENDPOINT,
        argv,
        description="Collect Bordtennis-SM senior singles matches from Stupa SBTF.",
        ids_flag="--event-ids",
        ids_help="Explicit Stupa SBTF Bordtennis-SM event IDs.",
        queue=_queue,
        client_factory=SwedenClient,
        land_chunk=land_sbtf_category_matches_chunk,
        ingest_schema="ingest_sweden",
        ids_type=_positive_int_arg,
        concurrency=lambda s: s.sweden_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
