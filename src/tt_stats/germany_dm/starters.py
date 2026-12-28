"""Collect German National Championships starter lists into ``starters_raw``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.germany_dm_api import GermanyDmClient
from tt_stats.core.clients.germany_dm_routes import (
    DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.germany_dm.discover import (
    check_known_event_years,
    parse_event_year_arg,
)
from tt_stats.germany_dm.land import (
    ENDPOINT_GERMANY_DM_STARTERS,
    EditionKey,
    land_starters_chunk,
)
from tt_stats.germany_dm.parse import parse_starters_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_STARTERS_SQL = """
SELECT
    p.event_year,
    p.subdir,
    p.start_date,
    p.effective_end_date,
    p.reason
FROM ingest_germany_dm.starters_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.event_year DESC;
"""

_EXPLICIT_YEAR_STARTERS_SQL = """
SELECT
    et.event_year,
    et.subdir,
    et.start_date,
    GREATEST(et.start_date, et.end_date) AS effective_end_date
FROM ingest_germany_dm.edition_targets AS et
WHERE et.event_year = ANY(%(years)s::integer[])
ORDER BY et.event_year DESC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def pending_starters(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[EditionKey, str]]:
    """Return ``(EditionKey, reason)`` pairs pending ``starters.html`` collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_STARTERS_SQL).fetchall()
    queue = [
        (
            EditionKey(
                event_year=int(row["event_year"]),
                subdir=str(row["subdir"]),
                start_date=row["start_date"],
                effective_end_date=row["effective_end_date"],
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_starters(
    client: GermanyDmClient,
    key: EditionKey,
) -> ApiResponse:
    response = await client.fetch_starters(key.subdir)
    try:
        parsed = parse_starters_page(response.data, event_year=key.event_year)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: EditionKey, payload: object) -> Checked:
    """Validate one parsed ``starters.html`` JSON payload against ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed starters JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_year = payload.get("event_year")
    if (
        isinstance(raw_year, bool)
        or not isinstance(raw_year, int)
        or raw_year != key.event_year
    ):
        problems.append(
            f"event_year {raw_year!r} does not match expected {key.event_year}"
        )

    players = object_rows(payload.get("players"), what="starter players")
    if (
        len(players) == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed edition {key.event_year} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 starters"
        )

    seen_ids: set[str] = set()
    for idx, player in enumerate(players):
        pid = player.get("player_id")
        cat = player.get("category")
        gender = player.get("gender")
        sno = player.get("starter_no")
        name = player.get("full_name")
        if cat not in ("MS", "WS"):
            problems.append(f"player[{idx}] invalid category {cat!r}")
        if gender not in ("M", "F"):
            problems.append(f"player[{idx}] invalid gender {gender!r}")
        if isinstance(sno, bool) or not isinstance(sno, int) or sno < 1:
            problems.append(f"player[{idx}] invalid starter_no {sno!r}")
        if not isinstance(pid, str) or not pid.strip():
            problems.append(f"player[{idx}] missing player_id")
        elif pid in seen_ids:
            problems.append(f"duplicate player_id {pid!r}")
        else:
            seen_ids.add(pid)
        if not isinstance(name, str) or not name.strip():
            problems.append(f"player[{idx}] missing full_name")

    return Checked(len(players), error=rows_error(problems))


STARTERS = Endpoint[EditionKey, GermanyDmClient](
    name="germany_dm_starters",
    endpoint=ENDPOINT_GERMANY_DM_STARTERS,
    unit="edition",
    found_label="players",
    fetch=_fetch_starters,
    check=check_payload,
    raw_table="ingest_germany_dm.starters_raw",
    entity_key=lambda key: str(key.event_year),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    years: list[int] | None,
) -> Sequence[tuple[EditionKey, str | None]]:
    if years is None:
        return pending_starters(connection)
    requested = check_known_event_years(connection, years)
    rows = connection.execute(
        _EXPLICIT_YEAR_STARTERS_SQL,
        {"years": requested},
    ).fetchall()
    return [
        (
            EditionKey(
                event_year=int(row["event_year"]),
                subdir=str(row["subdir"]),
                start_date=row["start_date"],
                effective_end_date=row["effective_end_date"],
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-germany-dm-starters-collect``."""
    return collector_main(
        STARTERS,
        argv,
        description=(
            "Fetch pending German National Championships starters.html pages "
            "into ingest_germany_dm.starters_raw."
        ),
        ids_flag="--years",
        ids_help=(
            "Explicit discovered calendar years to collect (e.g. 2021 2026), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=GermanyDmClient,
        land_chunk=land_starters_chunk,
        ingest_schema="ingest_germany_dm",
        ids_type=parse_event_year_arg,
        concurrency=lambda settings: int(
            getattr(
                settings,
                "germany_dm_max_concurrent_requests",
                DEFAULT_GERMANY_DM_MAX_CONCURRENT_REQUESTS,
            )
        ),
    )


if __name__ == "__main__":
    raise SystemExit(main())
