"""Discover Polish top-flight leagues into ``ingest_pl_superliga.league_targets``."""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections.abc import Sequence
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.pl_superliga_api import (
    PL_SUPERLIGA_DIVISIONS,
    PlSuperligaClient,
)
from tt_stats.core.clients.pl_superliga_routes import (
    MAX_PL_SUPERLIGA_SEASON_YEAR,
    MIN_PL_SUPERLIGA_SEASON_YEAR,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.pl_superliga.land import LeagueTarget, land_league_targets
from tt_stats.pl_superliga.parse import parse_index_page, parse_season_page

logger = get_logger(__name__)

_SEASON_SLUG_RE = re.compile(r"^([1-9][0-9]{3})-([1-9][0-9]{3})$", re.ASCII)
_VALID_DIVISIONS = frozenset(PL_SUPERLIGA_DIVISIONS)

_KNOWN_SEASONS_SQL = """
SELECT DISTINCT season
FROM ingest_pl_superliga.league_targets
WHERE season = ANY(%(seasons)s::text[]);
"""


def parse_season_arg(raw: str) -> str:
    """Validate one ``--seasons`` CLI value (e.g. ``2025-2026``)."""
    cleaned = raw.strip()
    match = _SEASON_SLUG_RE.match(cleaned)
    if match is None:
        raise argparse.ArgumentTypeError(
            f"invalid season slug {raw!r}; expected YYYY-YYYY (e.g. 2025-2026)"
        )
    start_year = int(match.group(1))
    end_year = int(match.group(2))
    if end_year != start_year + 1 or not (
        MIN_PL_SUPERLIGA_SEASON_YEAR <= start_year <= MAX_PL_SUPERLIGA_SEASON_YEAR
    ):
        raise argparse.ArgumentTypeError(
            f"invalid season range {raw!r}; expected consecutive years in "
            f"{MIN_PL_SUPERLIGA_SEASON_YEAR}..{MAX_PL_SUPERLIGA_SEASON_YEAR}"
        )
    return cleaned


def validate_season_list(seasons: Sequence[str]) -> list[str]:
    """Validate and deduplicate explicit ``--seasons`` values before DB/API lookup."""
    if not seasons:
        raise ValueError("seasons cannot be empty")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in seasons:
        if not isinstance(raw, str):
            raise ValueError(f"season must be a string, got {raw!r}")
        cleaned = raw.strip()
        match = _SEASON_SLUG_RE.match(cleaned)
        if match is None:
            raise ValueError(
                f"invalid season slug {raw!r}; expected YYYY-YYYY (e.g. 2025-2026)"
            )
        start_year = int(match.group(1))
        end_year = int(match.group(2))
        if end_year != start_year + 1 or not (
            MIN_PL_SUPERLIGA_SEASON_YEAR <= start_year <= MAX_PL_SUPERLIGA_SEASON_YEAR
        ):
            raise ValueError(
                f"invalid season range {raw!r}; expected consecutive years in "
                f"{MIN_PL_SUPERLIGA_SEASON_YEAR}..{MAX_PL_SUPERLIGA_SEASON_YEAR}"
            )
        if cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)
    return deduped


def check_known_seasons(
    connection: Connection[Any],
    seasons: Sequence[str],
) -> list[str]:
    """Validate ``seasons`` and verify every one exists in ``league_targets``."""
    requested = validate_season_list(seasons)
    rows = connection.execute(_KNOWN_SEASONS_SQL, {"seasons": requested}).fetchall()
    known = {str(row["season"]) for row in rows}
    unknown = [season for season in requested if season not in known]
    if unknown:
        raise ValueError(
            f"Unknown pl_superliga season(s) not in "
            f"ingest_pl_superliga.league_targets: {unknown}; "
            "run tt-pl-superliga-discover first"
        )
    return requested


def _extract_in_scope_targets(
    leagues: Sequence[dict[str, Any]],
    *,
    season_id: int | None,
    season: str,
    season_start_year: int,
    is_current_season: bool,
) -> list[LeagueTarget]:
    results: list[LeagueTarget] = []
    for league in leagues:
        division = league.get("division")
        if division is None:
            continue
        if not isinstance(division, str) or division not in _VALID_DIVISIONS:
            raise ApiPayloadError(f"Invalid division {division!r} in season {season}")
        league_id = league.get("league_id")
        league_name = league.get("league_name")
        if (
            isinstance(league_id, bool)
            or not isinstance(league_id, int)
            or league_id <= 0
        ):
            raise ApiPayloadError(f"Invalid league_id {league_id!r} in season {season}")
        if not isinstance(league_name, str) or not league_name.strip():
            raise ApiPayloadError(
                f"Blank league_name for league_id={league_id} in season {season}"
            )
        results.append(
            LeagueTarget(
                league_id=league_id,
                season_id=season_id,
                season=season,
                season_start_year=season_start_year,
                division=division,
                league_name=league_name.strip(),
                is_current_season=is_current_season,
            )
        )
    return results


async def _fetch_season_targets(
    client: PlSuperligaClient,
    *,
    season_id: int,
    expected_season: str,
    expected_start_year: int,
) -> list[LeagueTarget]:
    response = await client.fetch_season(season_id)
    try:
        parsed = parse_season_page(response.data, expected_season_id=season_id)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error

    if (
        parsed["season"] != expected_season
        or parsed["season_start_year"] != expected_start_year
    ):
        raise ApiPayloadError(
            f"Season page sezon/{season_id} returned {parsed['season']!r}, "
            f"expected {expected_season!r}",
            status_code=response.status_code,
        )
    targets = _extract_in_scope_targets(
        parsed["leagues"],
        season_id=season_id,
        season=parsed["season"],
        season_start_year=parsed["season_start_year"],
        is_current_season=False,
    )
    if not targets:
        raise ApiPayloadError(
            f"Season page sezon/{season_id} ({expected_season}) had no in-scope "
            "top-flight leagues",
            status_code=response.status_code,
        )
    return targets


async def discover_targets(
    client: PlSuperligaClient,
    *,
    start_season: int,
    seasons: Sequence[str] | None = None,
) -> tuple[list[LeagueTarget], str]:
    """Fetch ``pzts.pl/rozgrywki-ligowe/`` and past season pages for top leagues."""
    if (
        isinstance(start_season, bool)
        or not isinstance(start_season, int)
        or not (
            MIN_PL_SUPERLIGA_SEASON_YEAR <= start_season <= MAX_PL_SUPERLIGA_SEASON_YEAR
        )
    ):
        raise ValueError(f"Invalid start_season: {start_season!r}")

    requested = validate_season_list(seasons) if seasons is not None else None

    index_resp = await client.fetch_index()
    try:
        index = parse_index_page(index_resp.data)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=index_resp.status_code) from error

    current_season: str = index["current_season"]
    current_start_year: int = index["current_season_start_year"]
    past_seasons: list[dict[str, Any]] = index["seasons"]
    past_by_season: dict[str, dict[str, Any]] = {}
    for row in past_seasons:
        slug = row["season"]
        if (
            slug in past_by_season
            and past_by_season[slug]["season_id"] != row["season_id"]
        ):
            raise ApiPayloadError(
                f"Duplicate season slug {slug!r} with conflicting season_id "
                f"({past_by_season[slug]['season_id']} vs {row['season_id']})"
            )
        past_by_season[slug] = row

    available_seasons = {current_season, *past_by_season}
    if requested is not None:
        unknown = [slug for slug in requested if slug not in available_seasons]
        if unknown:
            raise ValueError(
                f"Unknown Polish league season(s): {', '.join(unknown)}; "
                f"available: {', '.join(sorted(available_seasons, reverse=True))}"
            )
        requested_set = set(requested)
        include_current = current_season in requested_set
        seasons_to_fetch = [
            row
            for row in past_seasons
            if row["season"] in requested_set and row["season"] != current_season
        ]
    else:
        include_current = current_start_year >= start_season
        seasons_to_fetch = [
            row
            for row in past_seasons
            if row["season_start_year"] >= start_season
            and row["season"] != current_season
        ]

    targets: list[LeagueTarget] = []
    if include_current:
        current_season_id = (
            past_by_season[current_season]["season_id"]
            if current_season in past_by_season
            else None
        )
        current_targets = _extract_in_scope_targets(
            index["current_leagues"],
            season_id=current_season_id,
            season=current_season,
            season_start_year=current_start_year,
            is_current_season=True,
        )
        if not current_targets:
            raise ApiPayloadError(
                f"Active season {current_season} on pzts.pl had no in-scope "
                "top-flight leagues"
            )
        targets.extend(current_targets)

    if seasons_to_fetch:
        validated_season_rows: list[tuple[int, str, int]] = []
        for row in seasons_to_fetch:
            sid = row.get("season_id")
            s_year = row.get("season_start_year")
            s_slug = row.get("season")
            if isinstance(sid, bool) or not isinstance(sid, int) or sid <= 0:
                raise ApiPayloadError(f"Invalid season_id in index page: {sid!r}")
            if isinstance(s_year, bool) or not isinstance(s_year, int):
                raise ApiPayloadError(
                    f"Invalid season_start_year in index page: {s_year!r}"
                )
            if not isinstance(s_slug, str) or not s_slug.strip():
                raise ApiPayloadError(f"Invalid season slug in index page: {s_slug!r}")
            validated_season_rows.append((sid, s_slug, s_year))

        tasks: list[asyncio.Task[list[LeagueTarget]]] = []
        try:
            async with asyncio.TaskGroup() as group:
                for sid, s_slug, s_year in validated_season_rows:
                    tasks.append(
                        group.create_task(
                            _fetch_season_targets(
                                client,
                                season_id=sid,
                                expected_season=s_slug,
                                expected_start_year=s_year,
                            )
                        )
                    )
        except* (ApiError, ValueError) as eg:
            raise eg.exceptions[0] from eg

        for task in tasks:
            targets.extend(task.result())

    if not targets:
        raise ApiPayloadError(
            f"No in-scope Polish top-flight leagues found (start_season={start_season})"
        )

    seen_league_ids: set[int] = set()
    for target in targets:
        if target.league_id in seen_league_ids:
            raise ApiPayloadError(
                f"Duplicate league_id={target.league_id} discovered across seasons"
            )
        seen_league_ids.add(target.league_id)

    targets.sort(key=lambda t: (-t.season_start_year, t.division, t.league_id))
    return targets, current_season


async def _run_discover(
    *,
    start_season: int,
    seasons: Sequence[str] | None,
) -> tuple[list[LeagueTarget], str]:
    async with PlSuperligaClient() as client:
        return await discover_targets(
            client,
            start_season=start_season,
            seasons=seasons,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-pl-superliga-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover Polish LOTTO Superliga Men and Ekstraklasa Women leagues "
            "from pzts.pl/rozgrywki-ligowe/ into ingest_pl_superliga.league_targets."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_season_arg,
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
                start_season=settings.pl_superliga_start_season,
                seasons=args.seasons,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed = land_league_targets(
                connection,
                targets,
                current_season=current_season,
            )
    except (ApiError, ValueError) as error:
        logger.error("pl_superliga_discover_failed", extra={"error": str(error)})
        print(  # noqa: T201
            f"Polish Superliga discovery failed: {error}", file=sys.stderr
        )
        return 1

    logger.info(
        "pl_superliga_discover_complete",
        extra={"leagues": landed, "current_season": current_season},
    )
    print(  # noqa: T201
        f"Discovered {landed:,} {plural(landed, 'league')} "
        f"(current season: {current_season}) -> ingest_pl_superliga.league_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
