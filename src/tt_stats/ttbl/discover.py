"""Discover TTBL seasons and gamedays into ``ingest_ttbl.gameday_targets``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.clients.ttbl_routes import (
    TTBL_COMPETITIONS,
    validate_ttbl_competition,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.ttbl.land import GamedayTarget, land_gameday_targets

logger = get_logger(__name__)

DEFAULT_COMPETITIONS: tuple[str, ...] = TTBL_COMPETITIONS


def _page_props(next_data: Mapping[str, Any]) -> Mapping[str, Any]:
    props = next_data.get("props")
    if not isinstance(props, Mapping):
        raise ApiPayloadError("Missing 'props' object in __NEXT_DATA__")
    page_props = props.get("pageProps")
    if not isinstance(page_props, Mapping):
        raise ApiPayloadError("Missing 'props.pageProps' object in __NEXT_DATA__")
    return page_props


def _positive_int(value: object, *, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ApiPayloadError(f"Expected positive int for {label}, got {value!r}")
    return value


def parse_seasons(next_data: Mapping[str, Any]) -> tuple[list[str], str]:
    """Extract ordered season slugs and the single ``isCurrentSeason`` slug."""
    page_props = _page_props(next_data)
    raw_seasons = page_props.get("seasons")
    if not isinstance(raw_seasons, list) or not raw_seasons:
        raise ApiPayloadError("Missing or empty 'props.pageProps.seasons' list")

    slugs: list[str] = []
    seen: set[str] = set()
    current_seasons: list[str] = []

    for index, item in enumerate(raw_seasons):
        if not isinstance(item, Mapping):
            raise ApiPayloadError(f"Season entry {index} is not an object")
        start_year = _positive_int(
            item.get("startYear"), label=f"seasons[{index}].startYear"
        )
        end_year = _positive_int(item.get("endYear"), label=f"seasons[{index}].endYear")
        slug = f"{start_year}-{end_year}"
        if slug not in seen:
            seen.add(slug)
            slugs.append(slug)
        if item.get("isCurrentSeason") is True:
            current_seasons.append(slug)

    if len(current_seasons) != 1:
        raise ApiPayloadError(
            "Expected exactly 1 season with isCurrentSeason=True, "
            f"got {current_seasons!r}"
        )
    return slugs, current_seasons[0]


def parse_gamedays(
    next_data: Mapping[str, Any],
    *,
    season: str,
    is_current_season: bool,
    competition: str = "bundesliga",
) -> list[GamedayTarget]:
    """Extract :class:`GamedayTarget` entries from one season's ``__NEXT_DATA__``."""
    validated_comp = validate_ttbl_competition(competition)
    page_props = _page_props(next_data)
    raw_gamedays = page_props.get("gamedays")
    if not isinstance(raw_gamedays, list):
        raise ApiPayloadError("Missing 'props.pageProps.gamedays' list")

    targets: list[GamedayTarget] = []
    seen_indices: set[int] = set()
    for pos, item in enumerate(raw_gamedays):
        if not isinstance(item, Mapping):
            raise ApiPayloadError(f"Gameday entry {pos} in {season} is not an object")
        gameday_index = _positive_int(item.get("index"), label=f"gamedays[{pos}].index")
        if gameday_index in seen_indices:
            raise ApiPayloadError(
                f"Duplicate gameday index {gameday_index} in season {season}"
            )
        seen_indices.add(gameday_index)

        raw_name = item.get("name")
        raw_type = item.get("type")
        targets.append(
            GamedayTarget(
                season=season,
                gameday_index=gameday_index,
                gameday_name=raw_name if isinstance(raw_name, str) else None,
                gameday_type=raw_type if isinstance(raw_type, str) else None,
                is_current_season=is_current_season,
                competition=validated_comp,
            )
        )

    targets.sort(key=lambda t: t.gameday_index)
    return targets


async def discover_gamedays(
    client: TtblClient,
    *,
    seasons: Sequence[str] | None = None,
    competitions: Sequence[str] = DEFAULT_COMPETITIONS,
) -> tuple[list[GamedayTarget], dict[str, str]]:
    """Fetch schedule ``__NEXT_DATA__`` pages and return gameday targets."""
    selected_comps = list(
        dict.fromkeys(validate_ttbl_competition(comp) for comp in competitions)
    )
    if not selected_comps:
        raise ValueError("competitions must contain at least one competition")

    roots = await asyncio.gather(
        *(client.fetch_schedule_page(competition=comp) for comp in selected_comps)
    )

    available_by_comp: dict[str, list[str]] = {}
    current_seasons: dict[str, str] = {}
    roots_by_comp: dict[str, Mapping[str, Any]] = {}
    for comp, root in zip(selected_comps, roots, strict=True):
        available_seasons, current_season = parse_seasons(root.data)
        available_by_comp[comp] = available_seasons
        current_seasons[comp] = current_season
        roots_by_comp[comp] = root.data

    requested_seasons: list[str] | None = None
    if seasons is not None:
        requested_seasons = list(dict.fromkeys(seasons))
        all_available = {s for slugs in available_by_comp.values() for s in slugs}
        unknown = [s for s in requested_seasons if s not in all_available]
        if unknown:
            raise ValueError(
                f"Unknown TTBL season(s): {', '.join(unknown)}; "
                f"available: {', '.join(sorted(all_available, reverse=True))}"
            )

    targets: list[GamedayTarget] = []
    for comp in selected_comps:
        available_seasons = available_by_comp[comp]
        current_season = current_seasons[comp]
        if requested_seasons is not None:
            target_seasons = [s for s in requested_seasons if s in available_seasons]
        else:
            target_seasons = available_seasons

        other_seasons = [slug for slug in target_seasons if slug != current_season]
        fetched_pages = await asyncio.gather(
            *(
                client.fetch_schedule_page(season=slug, competition=comp)
                for slug in other_seasons
            )
        )
        pages_by_season: dict[str, Mapping[str, Any]] = {
            slug: resp.data
            for slug, resp in zip(other_seasons, fetched_pages, strict=True)
        }
        pages_by_season[current_season] = roots_by_comp[comp]

        for slug in target_seasons:
            targets.extend(
                parse_gamedays(
                    pages_by_season[slug],
                    season=slug,
                    is_current_season=(slug == current_season),
                    competition=comp,
                )
            )
    return targets, current_seasons


async def _run_discover(
    seasons: Sequence[str] | None,
) -> tuple[list[GamedayTarget], dict[str, str]]:
    async with TtblClient() as client:
        return await discover_gamedays(
            client,
            seasons=seasons,
            competitions=DEFAULT_COMPETITIONS,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover TTBL Bundesliga and Pokal seasons and gamedays from "
            "__NEXT_DATA__ into ingest_ttbl.gameday_targets."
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
        targets, current_seasons = asyncio.run(_run_discover(args.seasons))
    except (ApiError, ValueError) as error:
        logger.error("ttbl_discover_failed", extra={"error": str(error)})
        print(f"TTBL discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    with get_connection(autocommit=True) as connection:
        landed = land_gameday_targets(
            connection, targets, current_seasons=current_seasons
        )

    seasons_count = len({target.season for target in targets})
    current_label = (
        ", ".join(
            f"{comp}={season}" for comp, season in sorted(current_seasons.items())
        )
        or "none"
    )
    logger.info(
        "ttbl_discover_complete",
        extra={
            "seasons": seasons_count,
            "targets": landed,
            "current_seasons": current_seasons,
        },
    )
    print(  # noqa: T201
        f"Discovered {landed:,} {plural(landed, 'gameday')} across "
        f"{seasons_count:,} {plural(seasons_count, 'season')} "
        f"(current: {current_label}) -> ingest_ttbl.gameday_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
