"""Discover candidate Ukrainian senior tournaments into ``ingest_ukraine``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.ukraine_api import (
    CORE_UKRAINE_SERIES,
    UkraineClient,
    is_candidate_tournament_slug,
)
from tt_stats.core.clients.ukraine_routes import (
    validate_ukraine_slug,
    validate_ukraine_start_year,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.ukraine.land import land_tournament_targets

logger = get_logger(__name__)

_KNOWN_SLUGS_SQL = """
SELECT tournament_slug
FROM ingest_ukraine.tournament_targets
WHERE tournament_slug = ANY(%(slugs)s::text[]);
"""


def parse_tournament_slug_arg(raw: str) -> str:
    """Validate one ``--slugs`` CLI argument."""
    try:
        return validate_ukraine_slug(raw.strip(), name="tournament_slug")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_slug_list(slugs: Sequence[str]) -> list[str]:
    """Validate and deduplicate explicit tournament slugs."""
    if not slugs:
        raise ValueError("slugs cannot be empty")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in slugs:
        validated = validate_ukraine_slug(raw, name="tournament_slug")
        if validated not in seen:
            seen.add(validated)
            deduped.append(validated)
    return deduped


def check_known_slugs(
    connection: Connection[Any],
    slugs: Sequence[str],
) -> list[str]:
    """Validate slugs and verify every one exists in ``tournament_targets``."""
    requested = validate_slug_list(slugs)
    rows = connection.execute(_KNOWN_SLUGS_SQL, {"slugs": requested}).fetchall()
    known = {str(row["tournament_slug"]) for row in rows}
    unknown = [slug for slug in requested if slug not in known]
    if unknown:
        raise ValueError(
            f"Unknown Ukraine tournament slug(s) not in "
            f"ingest_ukraine.tournament_targets: {unknown}; "
            "run tt-ukraine-discover first"
        )
    return requested


async def discover_tournament_slugs(
    client: UkraineClient,
    *,
    slugs: Sequence[str] | None = None,
    start_year: int | None = None,
) -> list[str]:
    """Discover candidate senior Ukrainian tournament slugs from XML sitemaps.

    Fetches both ``/sitemap/series.xml`` (sanitizing that core series exist) and
    ``/sitemap/tournaments.xml``, applies the permissive candidate pre-filter
    (never hardcoding season slug spellings), and returns sorted slugs.
    """
    resolved_start = (
        get_settings().ukraine_start_year if start_year is None else start_year
    )
    validate_ukraine_start_year(resolved_start)

    requested = validate_slug_list(slugs) if slugs is not None else None
    requested_set = set(requested) if requested is not None else None

    series_slugs, tournament_slugs = await asyncio.gather(
        client.fetch_series_sitemap(),
        client.fetch_tournaments_sitemap(),
    )
    if not tournament_slugs:
        raise ApiPayloadError("No tournament slugs returned by tournaments sitemap")

    missing_core_series = sorted(CORE_UKRAINE_SERIES - set(series_slugs))
    if missing_core_series:
        logger.warning(
            "ukraine_discover_missing_core_series",
            extra={"missing_series": missing_core_series},
        )

    candidates = [
        slug
        for slug in tournament_slugs
        if is_candidate_tournament_slug(slug, start_year=resolved_start)
    ]

    if requested is not None and requested_set is not None:
        available = set(tournament_slugs)
        unknown = [slug for slug in requested if slug not in available]
        if unknown:
            raise ValueError(f"Unknown tournament slug(s) not in sitemap: {unknown}")
        return sorted(requested_set)

    if not candidates:
        raise ApiPayloadError(
            f"No candidate senior Ukrainian tournaments found among "
            f"{len(tournament_slugs)} sitemap URLs"
        )

    logger.info(
        "ukraine_discover_filtered_sitemap",
        extra={
            "sitemap_total": len(tournament_slugs),
            "candidates": len(candidates),
            "start_year": resolved_start,
        },
    )
    return candidates


async def _run_discover(
    *,
    slugs: Sequence[str] | None,
    start_year: int,
) -> list[str]:
    async with UkraineClient() as client:
        return await discover_tournament_slugs(
            client,
            slugs=slugs,
            start_year=start_year,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ukraine-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover candidate Ukrainian senior tournament slugs from "
            "ua-tabletennis.com XML sitemaps into ingest_ukraine.tournament_targets."
        )
    )
    parser.add_argument(
        "--slugs",
        nargs="+",
        type=parse_tournament_slug_arg,
        default=None,
        help="Optional explicit tournament slugs to register.",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        discovered = asyncio.run(
            _run_discover(
                slugs=args.slugs,
                start_year=settings.ukraine_start_year,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed = land_tournament_targets(connection, discovered)
    except (ApiError, ValueError) as error:
        logger.error("ukraine_discover_failed", extra={"error": str(error)})
        print(f"Ukraine discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed:,} candidate {plural(landed, 'tournament')} -> "
        "ingest_ukraine.tournament_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
