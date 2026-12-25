"""Discover British Clubs League Premier divisions into ``ingest_uk``."""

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
from tt_stats.core.clients.uk_api import (
    UkClient,
    UkCompetitionGroup,
    parse_uk_premier_competition,
    parse_uk_premier_division_stage,
)
from tt_stats.core.clients.uk_routes import validate_uk_positive_id
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.uk.land import (
    MAX_UK_SEASON_YEAR,
    MIN_UK_SEASON_YEAR,
    DivisionTarget,
    land_division_targets,
)

logger = get_logger(__name__)

_SEASON_ARG_RE = re.compile(r"^(\d{4})-(\d{4})$", re.ASCII)

_KNOWN_SEASONS_SQL = """
SELECT DISTINCT season
FROM ingest_uk.division_targets
WHERE season = ANY(%(seasons)s::text[]);
"""


def parse_uk_season_arg(raw: str) -> str:
    """Validate one ``--seasons`` CLI value (``YYYY-YYYY``, e.g. ``2025-2026``)."""
    cleaned = raw.strip()
    match = _SEASON_ARG_RE.fullmatch(cleaned)
    if match is None:
        raise argparse.ArgumentTypeError(
            f"invalid season {raw!r}; expected YYYY-YYYY (e.g. 2025-2026)"
        )
    start_year = int(match.group(1))
    end_year = int(match.group(2))
    if end_year != start_year + 1 or not (
        MIN_UK_SEASON_YEAR <= start_year <= MAX_UK_SEASON_YEAR
    ):
        raise argparse.ArgumentTypeError(
            f"invalid season {raw!r}; expected consecutive years between "
            f"{MIN_UK_SEASON_YEAR} and {MAX_UK_SEASON_YEAR}"
        )
    return cleaned


def validate_season_list(seasons: Sequence[str]) -> list[str]:
    """Validate and deduplicate explicit ``YYYY-YYYY`` season slugs."""
    if not seasons:
        raise ValueError("seasons cannot be empty")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in seasons:
        if not isinstance(raw, str):
            raise ValueError(f"invalid season: {raw!r}")
        try:
            cleaned = parse_uk_season_arg(raw)
        except argparse.ArgumentTypeError as error:
            raise ValueError(str(error)) from error
        if cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)
    return deduped


def check_known_seasons(
    connection: Connection[Any],
    seasons: Sequence[str],
) -> list[str]:
    """Validate seasons and verify every one exists in ``division_targets``."""
    requested = validate_season_list(seasons)
    rows = connection.execute(_KNOWN_SEASONS_SQL, {"seasons": requested}).fetchall()
    known = {str(row["season"]) for row in rows}
    unknown = [slug for slug in requested if slug not in known]
    if unknown:
        raise ValueError(
            f"Unknown UK season(s) not in ingest_uk.division_targets: "
            f"{unknown}; run tt-uk-discover first"
        )
    return requested


def _parse_id_or_payload_error(raw: Any, *, name: str, context: str) -> int:
    try:
        return validate_uk_positive_id(raw, name=name)
    except ValueError as error:
        raise ApiPayloadError(f"{context} invalid {name}: {raw!r}") from error


async def discover_targets(
    client: UkClient,
    *,
    seasons: Sequence[str] | None = None,
    start_season: int | None = None,
) -> tuple[list[DivisionTarget], int]:
    """Discover British League Premier divisions from ``british.ttleagues.com``.

    Returns ``(division_targets, current_season_start_year)`` where
    ``current_season_start_year`` is the highest discovered in-scope season year
    across active + archived competitions so targeted ``--seasons`` discovery
    never clobbers ``is_current_season``.
    """
    requested = validate_season_list(seasons) if seasons is not None else None
    requested_set = set(requested) if requested is not None else None

    resolved_start = (
        get_settings().uk_start_season if start_season is None else start_season
    )
    if (
        isinstance(resolved_start, bool)
        or not isinstance(resolved_start, int)
        or not (MIN_UK_SEASON_YEAR <= resolved_start <= MAX_UK_SEASON_YEAR)
    ):
        raise ValueError(
            f"start_season must be between {MIN_UK_SEASON_YEAR} and "
            f"{MAX_UK_SEASON_YEAR}, got {resolved_start!r}"
        )

    active_resp = await client.fetch_competitions(archived=False)
    archived_resp = await client.fetch_competitions(archived=True)

    # Active wins over archive if a competition ever appears in both lists.
    comp_candidates: dict[
        int, tuple[UkCompetitionGroup, int, str, str, bool, dict[str, Any]]
    ] = {}
    skipped: list[str] = []

    for is_archived, rows in (
        (False, active_resp.data),
        (True, archived_resp.data),
    ):
        for raw_comp in rows:
            raw_name = raw_comp.get("name")
            name = raw_name.strip() if isinstance(raw_name, str) else ""
            parsed = parse_uk_premier_competition(name)
            if parsed is None:
                skipped.append(f"{raw_comp.get('id')!r}:{name or '<unnamed>'}")
                continue
            group, start_year, season = parsed
            if start_year < resolved_start and (
                requested_set is None or season not in requested_set
            ):
                skipped.append(
                    f"{raw_comp.get('id')!r}:{name} (< start_season={resolved_start})"
                )
                continue
            comp_id = _parse_id_or_payload_error(
                raw_comp.get("id"),
                name="competition_id",
                context=f"UK competition {name!r}",
            )
            if comp_id in comp_candidates:
                continue
            comp_candidates[comp_id] = (
                group,
                start_year,
                season,
                name,
                is_archived,
                raw_comp,
            )

    if skipped:
        logger.info(
            "uk_discover_skipped_competitions",
            extra={"count": len(skipped), "sample": skipped[:10]},
        )

    if not comp_candidates:
        raise ApiPayloadError("No in-scope British League Premier competitions found")

    current_season_start_year = max(item[1] for item in comp_candidates.values())

    selected_comps: list[
        tuple[int, UkCompetitionGroup, int, str, str, bool, dict[str, Any]]
    ] = []
    if requested is not None and requested_set is not None:
        available_seasons = {item[2] for item in comp_candidates.values()}
        unknown = [slug for slug in requested if slug not in available_seasons]
        if unknown:
            raise ValueError(
                f"Unknown UK season(s): {unknown}; "
                f"available: {sorted(available_seasons)}"
            )
        for comp_id, info in comp_candidates.items():
            if info[2] in requested_set:
                selected_comps.append((comp_id, *info))
    else:
        for comp_id, info in comp_candidates.items():
            selected_comps.append((comp_id, *info))

    selected_comps.sort(key=lambda row: (row[2], row[1], row[0]))

    targets: list[DivisionTarget] = []
    seen_div_ids: set[int] = set()
    for (
        comp_id,
        group,
        start_year,
        season,
        comp_name,
        is_archived,
        raw_comp,
    ) in selected_comps:
        div_resp = await client.fetch_competition_divisions(comp_id)
        for raw_div in div_resp.data:
            raw_div_name = raw_div.get("name")
            div_name = raw_div_name.strip() if isinstance(raw_div_name, str) else ""
            stage = parse_uk_premier_division_stage(div_name)
            if stage is None:
                continue
            div_id = _parse_id_or_payload_error(
                raw_div.get("id"),
                name="division_id",
                context=f"UK competition {comp_id} division {div_name!r}",
            )
            if div_id in seen_div_ids:
                raise ApiPayloadError(
                    f"Duplicate Premier division_id={div_id} across UK competitions"
                )
            seen_div_ids.add(div_id)
            targets.append(
                DivisionTarget(
                    division_id=div_id,
                    competition_id=comp_id,
                    competition_group=group,
                    season=season,
                    season_start_year=start_year,
                    competition_name=comp_name,
                    division_name=div_name,
                    division_stage=stage,
                    is_archived=is_archived,
                    is_current_season=(start_year == current_season_start_year),
                    raw_competition=raw_comp,
                    raw_division=raw_div,
                )
            )

    if not targets:
        raise ApiPayloadError(
            "No Premier Division buckets found in selected British League competitions"
        )

    targets.sort(
        key=lambda t: (t.season_start_year, t.competition_group, t.division_id)
    )
    return targets, current_season_start_year


async def _run_discover(
    *,
    seasons: Sequence[str] | None,
    start_season: int,
) -> tuple[list[DivisionTarget], int]:
    async with UkClient() as client:
        return await discover_targets(
            client,
            seasons=seasons,
            start_season=start_season,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-uk-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover British Clubs League Premier Division buckets from "
            "british.ttleagues.com into ingest_uk.division_targets."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_uk_season_arg,
        default=None,
        help="Optional season slugs to discover (e.g. 2025-2026 2026-2027).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        targets, current_season_start_year = asyncio.run(
            _run_discover(
                seasons=args.seasons,
                start_season=settings.uk_start_season,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed = land_division_targets(
                connection,
                targets,
                current_season_start_year=current_season_start_year,
            )
    except (ApiError, ValueError) as error:
        logger.error("uk_discover_failed", extra={"error": str(error)})
        print(f"UK discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed:,} Premier {plural(landed, 'division')} -> "
        "ingest_uk.division_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
