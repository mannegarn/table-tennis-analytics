"""Collect All-Japan daily timetable pages into ``ingest_jtta.timetables_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.jtta_api import JttaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_JTTA_TIMETABLE
from tt_stats.jtta.discover import check_known_fiscal_years, parse_fiscal_year_arg
from tt_stats.jtta.land import TimetableKey, land_timetables_chunk
from tt_stats.jtta.parse import parse_timetable_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_TIMETABLES_SQL = """
SELECT
    p.fiscal_year,
    p.timetable_file,
    p.reason
FROM ingest_jtta.timetables_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.fiscal_year DESC,
    p.first_date ASC,
    p.timetable_file ASC;
"""

_EXPLICIT_YEAR_TIMETABLES_SQL = """
SELECT
    tt.fiscal_year,
    tt.timetable_file
FROM ingest_jtta.timetable_targets AS tt
WHERE tt.fiscal_year = ANY(%(years)s::integer[])
ORDER BY tt.fiscal_year DESC, tt.first_date ASC, tt.timetable_file ASC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def pending_timetables(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[TimetableKey, str]]:
    """Return ``(TimetableKey, reason)`` pairs pending timetable collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_TIMETABLES_SQL).fetchall()
    queue = [
        (
            TimetableKey(
                fiscal_year=int(row["fiscal_year"]),
                timetable_file=str(row["timetable_file"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:validated_limit]


async def _fetch_timetable(
    client: JttaClient,
    key: TimetableKey,
) -> ApiResponse:
    """Fetch timetable HTML, parse to JSONB, and keep raw HTTP bytes for hashing."""
    response = await client.fetch_timetable(key.fiscal_year, key.timetable_file)
    try:
        parsed = parse_timetable_page(
            response.data,
            fiscal_year=key.fiscal_year,
            timetable_file=key.timetable_file,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: TimetableKey, payload: object) -> Checked:
    """Validate one parsed All-Japan timetable payload against ``key``."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed timetable JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    raw_fy = payload.get("fiscal_year")
    if (
        isinstance(raw_fy, bool)
        or not isinstance(raw_fy, int)
        or raw_fy != key.fiscal_year
    ):
        problems.append(
            f"fiscal_year {raw_fy!r} does not match expected {key.fiscal_year}"
        )
    raw_file = payload.get("timetable_file")
    if raw_file != key.timetable_file:
        problems.append(
            f"timetable_file {raw_file!r} does not match "
            f"expected {key.timetable_file!r}"
        )

    day_headings = payload.get("day_headings")
    if not isinstance(day_headings, list) or not day_headings:
        problems.append("missing non-empty 'day_headings'")

    slots = object_rows(payload.get("slots"), what="timetable slots")
    seen_codes: set[str] = set()
    for idx, slot in enumerate(slots):
        code = slot.get("match_code")
        cat = slot.get("category")
        mdate = slot.get("match_date")
        if cat not in ("MS", "WS"):
            problems.append(f"slot[{idx}] invalid category {cat!r}")
        if (
            not isinstance(code, str)
            or len(code) != 6
            or code[:2] not in ("MS", "WS")
            or not code[2:].isascii()
            or not code[2:].isdigit()
        ):
            problems.append(f"slot[{idx}] invalid match_code {code!r}")
        else:
            if cat in ("MS", "WS") and not code.startswith(cat):
                problems.append(
                    f"slot[{idx}] match_code {code!r} disagrees with category {cat!r}"
                )
            if code in seen_codes:
                problems.append(f"duplicate slot match_code {code!r}")
            else:
                seen_codes.add(code)
        if not isinstance(mdate, str) or not mdate.strip():
            problems.append(f"slot[{idx}] missing match_date")

    return Checked(
        len(slots),
        error=rows_error(problems),
        facts={
            "day_headings": len(day_headings) if isinstance(day_headings, list) else 0
        },
    )


TIMETABLES = Endpoint[TimetableKey, JttaClient](
    name="jtta_timetable",
    endpoint=ENDPOINT_JTTA_TIMETABLE,
    unit="timetable",
    found_label="slots",
    fetch=_fetch_timetable,
    check=check_payload,
    raw_table="ingest_jtta.timetables_raw",
    entity_key=lambda key: f"{key.fiscal_year}:{key.timetable_file}",
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    years: list[int] | None,
) -> Sequence[tuple[TimetableKey, str | None]]:
    if years is None:
        return pending_timetables(connection)
    requested = check_known_fiscal_years(connection, years)
    rows = connection.execute(
        _EXPLICIT_YEAR_TIMETABLES_SQL,
        {"years": requested},
    ).fetchall()
    return [
        (
            TimetableKey(
                fiscal_year=int(row["fiscal_year"]),
                timetable_file=str(row["timetable_file"]),
            ),
            None,
        )
        for row in rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-jtta-timetables-collect``."""
    return collector_main(
        TIMETABLES,
        argv,
        description=(
            "Fetch pending All-Japan Championships daily timetable pages into "
            "ingest_jtta.timetables_raw."
        ),
        ids_flag="--years",
        ids_help=(
            "Explicit discovered JTTA fiscal years to collect (e.g. 2020 2025), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=JttaClient,
        land_chunk=land_timetables_chunk,
        ingest_schema="ingest_jtta",
        ids_type=parse_fiscal_year_arg,
        concurrency=lambda settings: settings.jtta_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
