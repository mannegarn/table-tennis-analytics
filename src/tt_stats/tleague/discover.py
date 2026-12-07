"""Discover T.League seasons into ``ingest_tleague.season_targets``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.tleague_api import (
    TleagueClient,
    parse_tleague_seasons,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.tleague.land import SeasonTarget, land_season_targets

logger = get_logger(__name__)


async def discover_seasons(
    client: TleagueClient,
    *,
    start_season: int,
    seasons: Sequence[str] | None = None,
) -> tuple[list[SeasonTarget], str | None]:
    """Fetch ``tleague.jp/schedule/`` and return filtered season targets."""
    response = await client.fetch_schedule()
    discovered = parse_tleague_seasons(response.data)
    if not discovered:
        raise ApiPayloadError(
            "No T.League seasons found in tleague.jp/schedule/ dropdown"
        )

    current_seasons = [s.season for s in discovered if s.is_current_season]
    if len(current_seasons) > 1:
        raise ApiPayloadError(
            f"Multiple current seasons marked in tleague.jp dropdown: {current_seasons}"
        )
    current_season = current_seasons[0] if current_seasons else None

    if seasons is not None:
        requested = list(dict.fromkeys(seasons))
        available = {s.season for s in discovered}
        unknown = [s for s in requested if s not in available]
        if unknown:
            raise ValueError(
                f"Unknown T.League season(s): {', '.join(unknown)}; "
                f"available: {', '.join(sorted(available, reverse=True))}"
            )
        requested_set = set(requested)
        selected = [s for s in discovered if s.season in requested_set]
    else:
        selected = [s for s in discovered if s.season_start_year >= start_season]

    if not selected:
        raise ApiPayloadError(
            f"No T.League seasons matched start_season >= {start_season}"
        )

    targets = [
        SeasonTarget(
            season=s.season,
            season_start_year=s.season_start_year,
            is_current_season=s.is_current_season,
        )
        for s in sorted(selected, key=lambda item: -item.season_start_year)
    ]
    return targets, current_season


async def _run_discover(
    *,
    start_season: int,
    seasons: Sequence[str] | None,
) -> tuple[list[SeasonTarget], str | None]:
    async with TleagueClient() as client:
        return await discover_seasons(
            client,
            start_season=start_season,
            seasons=seasons,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-tleague-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover Japan Nojima T.League seasons from tleague.jp/schedule/ "
            "into ingest_tleague.season_targets."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=str,
        default=None,
        help="Optional season slugs (e.g. 2025-2026 2026-2027) to refresh.",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        targets, current_season = asyncio.run(
            _run_discover(
                start_season=settings.tleague_start_season,
                seasons=args.seasons,
            )
        )
    except (ApiError, ValueError) as error:
        logger.error("tleague_discover_failed", extra={"error": str(error)})
        print(f"T.League discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    with get_connection(autocommit=True) as connection:
        landed = land_season_targets(
            connection,
            targets,
            current_season=current_season,
        )

    logger.info(
        "tleague_discover_complete",
        extra={"seasons": landed, "current_season": current_season},
    )
    print(  # noqa: T201
        f"Discovered {landed:,} {plural(landed, 'season')} "
        f"(current: {current_season or 'none'}) -> ingest_tleague.season_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
