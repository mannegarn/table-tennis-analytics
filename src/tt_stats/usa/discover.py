"""Discover in-scope USA National Championships and US Open editions from Omnipong."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.usa_api import UsaClient
from tt_stats.core.clients.usa_routes import (
    DEFAULT_USA_START_YEAR,
    validate_usa_event_family,
    validate_usa_tournament_id,
    validate_usa_year,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.usa.land import TournamentTarget, land_discovery_targets
from tt_stats.usa.parse import parse_listing_years, parse_year_listing

logger = get_logger(__name__)

_KNOWN_TOURNAMENTS_SQL = """
SELECT tournament_id
FROM ingest_usa.tournament_targets
WHERE tournament_id = ANY(%(ids)s::integer[]);
"""


def parse_year_arg(raw: str) -> int:
    """Parse one ``--years`` calendar year CLI argument (e.g. ``2025``)."""
    try:
        return validate_usa_year(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def parse_tournament_id_arg(raw: str) -> int:
    """Parse one ``--tournaments`` Omnipong ``r=`` CLI argument (e.g. ``4625``)."""
    try:
        return validate_usa_tournament_id(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_optional_limit(limit: int | None) -> int | None:
    """Validate an optional positive integer queue limit."""
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def validate_year_list(years: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit calendar years."""
    if not years:
        raise ValueError("years cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in years:
        y = validate_usa_year(raw)
        if y not in seen:
            seen.add(y)
            deduped.append(y)
    return deduped


def check_known_tournament_ids(
    connection: Connection[Any],
    tournament_ids: Sequence[int],
) -> list[int]:
    """Validate tournament IDs and ensure each exists in ``tournament_targets``."""
    if not tournament_ids:
        raise ValueError("tournament_ids cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in tournament_ids:
        tid = validate_usa_tournament_id(raw)
        if tid not in seen:
            seen.add(tid)
            deduped.append(tid)
    rows = connection.execute(_KNOWN_TOURNAMENTS_SQL, {"ids": deduped}).fetchall()
    known = {int(row["tournament_id"]) for row in rows}
    unknown = [tid for tid in deduped if tid not in known]
    if unknown:
        raise ValueError(
            f"Unknown USA tournament_id(s) not in ingest_usa.tournament_targets: "
            f"{unknown}; run tt-usa-discover first"
        )
    return deduped


async def discover_targets(
    client: UsaClient,
    *,
    years: Sequence[int] | None = None,
    start_year: int | None = None,
) -> tuple[list[TournamentTarget], int]:
    """Discover US National Championships and US Open editions from ``T-tourney.asp``.

    Fetches the year dropdown on ``T-tourney.asp?e=0`` and POSTs each in-scope
    calendar year to ``T-tourney.asp?t=9&e=0`` to capture exact date ranges,
    cities/states, and 2027+ editions.
    """
    settings = get_settings()
    resolved_start = validate_usa_year(
        getattr(settings, "usa_start_year", DEFAULT_USA_START_YEAR)
        if start_year is None
        else start_year
    )

    if years is not None:
        query_years = validate_year_list(years)
        current_event_year = max(query_years)
    else:
        index_resp = await client.fetch_listing_index()
        try:
            available_years = parse_listing_years(index_resp.data)
        except ApiPayloadError as error:
            raise ApiPayloadError(
                str(error), status_code=index_resp.status_code
            ) from error
        utc_year = datetime.now(UTC).year
        query_years = sorted(
            {y for y in available_years if y >= resolved_start}
            | set(range(resolved_start, utc_year + 1))
        )
        current_event_year = max(query_years)

    merged: dict[int, dict[str, Any]] = {}
    for y in query_years:
        resp = await client.fetch_year_listing(y)
        try:
            items = parse_year_listing(resp.data, year=y)
        except ApiPayloadError as error:
            raise ApiPayloadError(str(error), status_code=resp.status_code) from error
        for item in items:
            tid = int(item["tournament_id"])
            if tid not in merged or (
                item.get("state") is not None and merged[tid].get("state") is None
            ):
                merged[tid] = item

    if not merged:
        raise ApiPayloadError(
            "No in-scope USA Nationals / US Open tournaments found "
            f"for years {query_years}"
        )

    max_found_year = max(int(item["event_year"]) for item in merged.values())
    effective_current_year = max_found_year if years is None else current_event_year

    targets: list[TournamentTarget] = []
    for item in sorted(
        merged.values(),
        key=lambda row: (row["event_year"], row["start_date"], row["tournament_id"]),
    ):
        ev_year = int(item["event_year"])
        targets.append(
            TournamentTarget(
                tournament_id=int(item["tournament_id"]),
                event_family=validate_usa_event_family(str(item["event_family"])),
                event_year=ev_year,
                tournament_name=str(item["tournament_name"]),
                city=item.get("city"),
                state=item.get("state"),
                start_date=date.fromisoformat(str(item["start_date"])),
                end_date=date.fromisoformat(str(item["end_date"])),
                ball_info=item.get("ball_info"),
                has_results_link=bool(item.get("has_results_link")),
                is_current_edition=(ev_year == effective_current_year),
                raw_listing=item,
            )
        )

    return targets, effective_current_year


async def _run_discover(
    *,
    years: Sequence[int] | None,
    start_year: int,
) -> tuple[list[TournamentTarget], int]:
    async with UsaClient() as client:
        return await discover_targets(
            client,
            years=years,
            start_year=start_year,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-usa-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope US National Championships and US Open editions "
            "from www.omnipong.com into ingest_usa.tournament_targets."
        )
    )
    parser.add_argument(
        "--years",
        nargs="+",
        type=parse_year_arg,
        default=None,
        help="Optional calendar years to query (e.g. 2025 2026).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)
    start_year = getattr(settings, "usa_start_year", DEFAULT_USA_START_YEAR)

    try:
        targets, current_event_year = asyncio.run(
            _run_discover(years=args.years, start_year=start_year)
        )
        with get_connection(autocommit=True) as connection:
            landed = land_discovery_targets(
                connection,
                targets,
                current_event_year=current_event_year if args.years is None else None,
            )
    except (ApiError, ValueError) as error:
        logger.error("usa_discover_failed", extra={"error": str(error)}, exc_info=True)
        print(f"USA discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed:,} {plural(landed, 'tournament')} -> "
        "ingest_usa.tournament_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
