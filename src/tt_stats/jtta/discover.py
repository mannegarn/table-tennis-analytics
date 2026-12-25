"""Discover in-scope All-Japan Championships editions and timetable targets."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.jtta_api import JttaClient
from tt_stats.core.clients.jtta_routes import validate_jtta_fiscal_year
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.jtta.land import (
    EditionTarget,
    TimetableTarget,
    land_discovery_targets,
)
from tt_stats.jtta.parse import parse_archive_index, parse_edition_index

logger = get_logger(__name__)

_KNOWN_FISCAL_YEARS_SQL = """
SELECT fiscal_year
FROM ingest_jtta.edition_targets
WHERE fiscal_year = ANY(%(years)s::integer[]);
"""


def parse_fiscal_year_arg(raw: str) -> int:
    """Parse one ``--years`` CLI fiscal-year argument (e.g. ``2025`` for Jan 2026)."""
    try:
        return validate_jtta_fiscal_year(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_fiscal_year_list(years: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit JTTA fiscal years before lookup."""
    if not years:
        raise ValueError("years cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in years:
        fy = validate_jtta_fiscal_year(raw)
        if fy not in seen:
            seen.add(fy)
            deduped.append(fy)
    return deduped


def check_known_fiscal_years(
    connection: Connection[Any],
    years: Sequence[int],
) -> list[int]:
    """Validate fiscal years and verify every one exists in ``edition_targets``."""
    requested = validate_fiscal_year_list(years)
    rows = connection.execute(_KNOWN_FISCAL_YEARS_SQL, {"years": requested}).fetchall()
    known = {int(row["fiscal_year"]) for row in rows}
    unknown = [fy for fy in requested if fy not in known]
    if unknown:
        raise ValueError(
            f"Unknown JTTA fiscal year(s) not in ingest_jtta.edition_targets: "
            f"{unknown}; run tt-jtta-discover first"
        )
    return requested


async def _fetch_edition_detail(
    client: JttaClient,
    *,
    fiscal_year: int,
) -> dict[str, Any]:
    response = await client.fetch_edition_index(fiscal_year)
    try:
        return parse_edition_index(response.data, fiscal_year=fiscal_year)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error


async def discover_targets(
    client: JttaClient,
    *,
    years: Sequence[int] | None = None,
    start_fiscal_year: int | None = None,
) -> tuple[list[EditionTarget], list[TimetableTarget], int]:
    """Discover All-Japan editions and linked timetable files from ``/AJ/``.

    ``years`` filters by archive fiscal year (``result{fy}/``, e.g. ``2025`` for
    January 2026). ``current_fiscal_year`` is always the highest discovered
    in-scope fiscal year so targeted ``--years`` discovery never clobbers
    ``is_current_edition`` in PostgreSQL.
    """
    requested = validate_fiscal_year_list(years) if years is not None else None
    requested_set = set(requested) if requested is not None else None

    resolved_start = validate_jtta_fiscal_year(
        get_settings().jtta_start_fiscal_year
        if start_fiscal_year is None
        else start_fiscal_year
    )

    index_response = await client.fetch_archive_index()
    try:
        all_editions = parse_archive_index(index_response.data)
    except ApiPayloadError as error:
        raise ApiPayloadError(
            str(error), status_code=index_response.status_code
        ) from error

    in_scope = [
        item
        for item in all_editions
        if item["fiscal_year"] >= resolved_start
        or (requested_set is not None and item["fiscal_year"] in requested_set)
    ]
    if not in_scope:
        raise ApiPayloadError(
            f"No in-scope JTTA editions >= {resolved_start} found on /AJ/ index"
        )

    current_fiscal_year = max(item["fiscal_year"] for item in in_scope)

    if requested is not None and requested_set is not None:
        available = {item["fiscal_year"] for item in in_scope}
        unknown = [fy for fy in requested if fy not in available]
        if unknown:
            raise ValueError(
                f"Unknown JTTA fiscal year(s): {unknown}; "
                f"available: {sorted(available)}"
            )
        selected = [item for item in in_scope if item["fiscal_year"] in requested_set]
    else:
        selected = in_scope

    detail_tasks: list[asyncio.Task[dict[str, Any]]] = []
    try:
        async with asyncio.TaskGroup() as group:
            for item in selected:
                detail_tasks.append(
                    group.create_task(
                        _fetch_edition_detail(
                            client,
                            fiscal_year=item["fiscal_year"],
                        )
                    )
                )
    except* (ApiError, ValueError) as eg:
        raise eg.exceptions[0] from eg

    edition_targets: list[EditionTarget] = []
    timetable_targets: list[TimetableTarget] = []

    for item, task in zip(selected, detail_tasks, strict=True):
        detail = task.result()
        fy = int(item["fiscal_year"])
        start_dt = date.fromisoformat(detail["start_date"])
        end_dt = date.fromisoformat(detail["end_date"])
        edition_targets.append(
            EditionTarget(
                fiscal_year=fy,
                event_year=fy + 1,
                edition_label=str(item["edition_label"]),
                start_date=start_dt,
                end_date=end_dt,
                is_current_edition=(fy == current_fiscal_year),
                raw_edition=detail,
            )
        )
        for tt in detail["timetables"]:
            timetable_targets.append(
                TimetableTarget(
                    fiscal_year=fy,
                    timetable_file=str(tt["timetable_file"]),
                    day_label=str(tt["day_label"]),
                    first_date=date.fromisoformat(tt["first_date"]),
                    last_date=date.fromisoformat(tt["last_date"]),
                )
            )

    edition_targets.sort(key=lambda item: item.fiscal_year)
    timetable_targets.sort(
        key=lambda item: (item.fiscal_year, item.first_date, item.timetable_file)
    )
    return edition_targets, timetable_targets, current_fiscal_year


async def _run_discover(
    *,
    years: Sequence[int] | None,
    start_fiscal_year: int,
) -> tuple[list[EditionTarget], list[TimetableTarget], int]:
    async with JttaClient() as client:
        return await discover_targets(
            client,
            years=years,
            start_fiscal_year=start_fiscal_year,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-jtta-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope All-Japan Championships editions and linked "
            "timetable pages from japantabletennis.com/AJ/ into ingest_jtta."
        )
    )
    parser.add_argument(
        "--years",
        nargs="+",
        type=parse_fiscal_year_arg,
        default=None,
        help="Optional archive fiscal years to discover (e.g. 2020 2025).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        edition_targets, timetable_targets, current_fiscal_year = asyncio.run(
            _run_discover(
                years=args.years,
                start_fiscal_year=settings.jtta_start_fiscal_year,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed_editions, landed_timetables = land_discovery_targets(
                connection,
                edition_targets,
                timetable_targets,
                current_fiscal_year=current_fiscal_year,
            )
    except (ApiError, ValueError) as error:
        logger.error("jtta_discover_failed", extra={"error": str(error)})
        print(f"JTTA discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed_editions:,} {plural(landed_editions, 'edition')} and "
        f"{landed_timetables:,} {plural(landed_timetables, 'timetable')} -> "
        "ingest_jtta.edition_targets / ingest_jtta.timetable_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
