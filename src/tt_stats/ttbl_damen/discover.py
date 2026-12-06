"""Discover DTTB Damen groups into ``ingest_ttbl_damen.group_targets``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.ttbl_damen_api import (
    DiscoveredChampionship,
    TtblDamenClient,
    parse_dttb_championships,
    parse_dttb_damen_groups,
)
from tt_stats.core.clients.ttbl_damen_routes import _validate_competition_type
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.ttbl_damen.land import GroupTarget, land_group_targets

logger = get_logger(__name__)

# Collect German Women's 1. Bundesliga ("ligen") and DTTB-Pokal Damen ("pokalspiele").
DEFAULT_COMPETITION_TYPES: tuple[str, ...] = ("ligen", "pokalspiele")


def merge_championships(
    home_champs: Sequence[DiscoveredChampionship],
    archive_champs: Sequence[DiscoveredChampionship],
    *,
    competition_types: Sequence[str] = DEFAULT_COMPETITION_TYPES,
) -> list[DiscoveredChampionship]:
    """Merge home and archive championships, preserving ``is_current_season=True``."""
    allowed_types = {_validate_competition_type(comp) for comp in competition_types}
    by_key: dict[tuple[str, str], DiscoveredChampionship] = {}

    for champ in (*home_champs, *archive_champs):
        if champ.competition_type not in allowed_types:
            continue
        key = (champ.season, champ.competition_type)
        if key not in by_key:
            by_key[key] = champ

    return sorted(
        by_key.values(),
        key=lambda champ: (-champ.season_start_year, champ.competition_type),
    )


async def discover_groups(
    client: TtblDamenClient,
    *,
    start_season: int,
    seasons: Sequence[str] | None = None,
    competition_types: Sequence[str] = DEFAULT_COMPETITION_TYPES,
) -> tuple[list[GroupTarget], dict[str, str]]:
    """Fetch click-TT discovery pages and return Women's group targets."""
    home_resp, archive_resp = await asyncio.gather(
        client.fetch_click_tt_home(),
        client.fetch_click_tt_archive(),
    )
    home_champs = parse_dttb_championships(home_resp.data, is_current_season=True)
    archive_champs = parse_dttb_championships(
        archive_resp.data, is_current_season=False
    )
    merged = merge_championships(
        home_champs,
        archive_champs,
        competition_types=competition_types,
    )
    if not merged:
        raise ApiPayloadError(
            "No DTTB championships found on click-TT home or archive pages"
        )

    current_seasons: dict[str, str] = {}
    for champ in merged:
        if champ.is_current_season:
            if champ.competition_type in current_seasons:
                raise ApiPayloadError(
                    f"Multiple current seasons for {champ.competition_type}: "
                    f"{current_seasons[champ.competition_type]!r}, {champ.season!r}"
                )
            current_seasons[champ.competition_type] = champ.season

    if seasons is not None:
        requested = list(dict.fromkeys(seasons))
        available = {champ.season for champ in merged}
        unknown = [s for s in requested if s not in available]
        if unknown:
            raise ValueError(
                f"Unknown TTBL Damen season(s): {', '.join(unknown)}; "
                f"available: {', '.join(sorted(available, reverse=True))}"
            )
        requested_set = set(requested)
        selected = [champ for champ in merged if champ.season in requested_set]
    else:
        selected = [
            champ for champ in merged if champ.season_start_year >= start_season
        ]

    if not selected:
        raise ApiPayloadError(
            f"No DTTB championships matched start_season >= {start_season}"
        )

    pages = await asyncio.gather(
        *(
            client.fetch_click_tt_league_page(champ.championship_code)
            for champ in selected
        )
    )

    targets: list[GroupTarget] = []
    for champ, page in zip(selected, pages, strict=True):
        groups = parse_dttb_damen_groups(
            page.data,
            season=champ.season,
            competition_type=champ.competition_type,
        )
        if not groups:
            logger.warning(
                "ttbl_damen_discover_empty_league_page",
                extra={
                    "season": champ.season,
                    "competition_type": champ.competition_type,
                    "championship_code": champ.championship_code,
                },
            )
        for group in groups:
            targets.append(
                GroupTarget(
                    season=group.season,
                    group_id=group.group_id,
                    season_slug=group.season_slug,
                    competition_type=group.competition_type,
                    group_slug=group.group_slug,
                    group_name=group.group_name,
                    group_type=group.group_type,
                    is_current_season=champ.is_current_season,
                )
            )
    return targets, current_seasons


async def _run_discover(
    *,
    start_season: int,
    seasons: Sequence[str] | None,
) -> tuple[list[GroupTarget], dict[str, str]]:
    async with TtblDamenClient() as client:
        return await discover_groups(
            client,
            start_season=start_season,
            seasons=seasons,
            competition_types=DEFAULT_COMPETITION_TYPES,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-damen-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover German Women's 1. Bundesliga and DTTB-Pokal Damen groups "
            "from dttb.click-tt.de into ingest_ttbl_damen.group_targets."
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
        targets, current_seasons = asyncio.run(
            _run_discover(
                start_season=settings.ttbl_damen_start_season,
                seasons=args.seasons,
            )
        )
    except (ApiError, ValueError) as error:
        logger.error("ttbl_damen_discover_failed", extra={"error": str(error)})
        print(f"TTBL Damen discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    with get_connection(autocommit=True) as connection:
        landed = land_group_targets(
            connection,
            targets,
            current_seasons=current_seasons,
        )

    seasons_count = len({target.season for target in targets})
    current_label = (
        ", ".join(
            f"{comp}={season}" for comp, season in sorted(current_seasons.items())
        )
        or "none"
    )
    logger.info(
        "ttbl_damen_discover_complete",
        extra={
            "seasons": seasons_count,
            "targets": landed,
            "current_seasons": current_seasons,
        },
    )
    print(  # noqa: T201
        f"Discovered {landed:,} {plural(landed, 'group')} across "
        f"{seasons_count:,} {plural(seasons_count, 'season')} "
        f"(current: {current_label}) -> ingest_ttbl_damen.group_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
