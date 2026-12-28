"""Discover German National Championships editions and senior singles draw files."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.germany_dm_api import GermanyDmClient
from tt_stats.core.clients.germany_dm_routes import (
    DEFAULT_GERMANY_DM_START_YEAR,
    GERMANY_DM_SINGLES_CATEGORIES,
    GERMANY_DM_TYPE_FOR_CATEGORY,
    GermanyDmCategory,
    validate_germany_dm_year,
)
from tt_stats.core.clients.http import ApiError, ApiPayloadError, ApiRequestError
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.germany_dm.land import (
    DrawTarget,
    EditionTarget,
    land_discovery_targets,
)
from tt_stats.germany_dm.parse import (
    parse_archive_index,
    parse_subdir_response,
    parse_turnierinfo_xml,
    parse_type_navigation,
)

logger = get_logger(__name__)

_DEFAULT_EVENT_SPAN_DAYS = 3
_MAX_UPDATE_END_SPAN_DAYS = 7

_KNOWN_YEARS_SQL = """
SELECT event_year
FROM ingest_germany_dm.edition_targets
WHERE event_year = ANY(%(years)s::integer[]);
"""


def parse_event_year_arg(raw: str) -> int:
    """Parse one ``--years`` CLI calendar year argument (e.g. ``2026``)."""
    try:
        return validate_germany_dm_year(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_event_year_list(years: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit Germany DM calendar years."""
    if not years:
        raise ValueError("years cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in years:
        yr = validate_germany_dm_year(raw)
        if yr not in seen:
            seen.add(yr)
            deduped.append(yr)
    return deduped


def check_known_event_years(
    connection: Connection[Any],
    years: Sequence[int],
) -> list[int]:
    """Validate years and verify every one exists in ``edition_targets``."""
    requested = validate_event_year_list(years)
    rows = connection.execute(_KNOWN_YEARS_SQL, {"years": requested}).fetchall()
    known = {int(row["event_year"]) for row in rows}
    unknown = [yr for yr in requested if yr not in known]
    if unknown:
        raise ValueError(
            f"Unknown Germany DM year(s) not in ingest_germany_dm.edition_targets: "
            f"{unknown}; run tt-germany-dm-discover first"
        )
    return requested


def _derive_end_date(start_dt: date, update_date_iso: str | None) -> date:
    """Derive a clean event end_date from start_date and turnierinfo <update>."""
    if update_date_iso:
        try:
            upd_dt = date.fromisoformat(update_date_iso)
        except ValueError:
            upd_dt = None
        if upd_dt is not None and start_dt <= upd_dt <= start_dt + timedelta(
            days=_MAX_UPDATE_END_SPAN_DAYS
        ):
            return upd_dt
    return start_dt + timedelta(days=_DEFAULT_EVENT_SPAN_DAYS)


async def _fetch_category_draws(
    client: GermanyDmClient,
    *,
    subdir: str,
    category: GermanyDmCategory,
) -> dict[str, Any]:
    """Inspect ``type_{1|2}.html`` (with KO fallback on 404) for draw links."""
    type_num = GERMANY_DM_TYPE_FOR_CATEGORY[category]
    default_ko = f"ko_type_{type_num}_0_0.html"
    try:
        response = await client.fetch_type_page(subdir, category)
    except ApiRequestError as error:
        if error.status_code != 404:
            raise
        response = await client.fetch_draw(subdir, default_ko)
    try:
        return parse_type_navigation(response.data, category=category)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error


async def _fetch_edition_detail(
    client: GermanyDmClient,
    *,
    index_item: dict[str, Any],
) -> tuple[EditionTarget, list[DrawTarget]]:
    mktt_id = str(index_item["mktt_id"])
    event_year = int(index_item["event_year"])

    subdir_resp = await client.fetch_subdir(mktt_id)
    subdir = parse_subdir_response(subdir_resp.data, mktt_id=mktt_id)

    info_resp = await client.fetch_turnierinfo(subdir)
    info = parse_turnierinfo_xml(info_resp.data)

    start_dt = date.fromisoformat(str(info["start_date"]))
    end_dt = _derive_end_date(start_dt, info.get("last_updated_date"))
    last_updated_at = (
        datetime.fromisoformat(str(info["last_updated_at"]))
        if info.get("last_updated_at")
        else None
    )
    edition_label = str(info.get("edition_label") or index_item["edition_label"])
    city = str(info.get("city") or index_item["city"])

    draws: list[DrawTarget] = []
    nav_details: dict[str, Any] = {}
    for category in GERMANY_DM_SINGLES_CATEGORIES:
        nav = await _fetch_category_draws(client, subdir=subdir, category=category)
        nav_details[category] = nav
        for grp in nav["groups"]:
            draws.append(
                DrawTarget(
                    event_year=event_year,
                    draw_file=str(grp["draw_file"]),
                    category=category,
                    stage="group",
                    group_label=str(grp["group_label"]),
                )
            )
        for ko_file in nav["ko_files"]:
            draws.append(
                DrawTarget(
                    event_year=event_year,
                    draw_file=str(ko_file),
                    category=category,
                    stage="ko",
                    group_label=None,
                )
            )

    raw_edition = {
        "index": index_item,
        "subdir": subdir,
        "turnierinfo": info,
        "navigation": nav_details,
    }
    edition = EditionTarget(
        event_year=event_year,
        mktt_id=mktt_id,
        subdir=subdir,
        edition_number=index_item.get("edition_number"),
        edition_label=edition_label,
        city=city,
        start_date=start_dt,
        end_date=end_dt,
        last_updated_at=last_updated_at,
        is_current_edition=False,
        raw_edition=raw_edition,
    )
    return edition, draws


async def discover_targets(
    client: GermanyDmClient,
    *,
    years: Sequence[int] | None = None,
    start_year: int | None = None,
) -> tuple[list[EditionTarget], list[DrawTarget], int]:
    """Discover in-scope Germany DM editions and senior singles draw files."""
    requested = validate_event_year_list(years) if years is not None else None
    requested_set = set(requested) if requested is not None else None

    default_start = int(
        getattr(
            get_settings(),
            "germany_dm_start_year",
            DEFAULT_GERMANY_DM_START_YEAR,
        )
    )
    resolved_start = validate_germany_dm_year(
        default_start if start_year is None else start_year
    )

    index_resp = await client.fetch_archive_index()
    try:
        all_editions = parse_archive_index(index_resp.data)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=index_resp.status_code) from error

    in_scope = [
        item
        for item in all_editions
        if int(item["event_year"]) >= resolved_start
        or (requested_set is not None and int(item["event_year"]) in requested_set)
    ]
    if not in_scope:
        raise ApiPayloadError(
            f"No in-scope Germany DM editions >= {resolved_start} found on index.php"
        )

    current_event_year = max(int(item["event_year"]) for item in in_scope)

    if requested is not None and requested_set is not None:
        available = {int(item["event_year"]) for item in in_scope}
        unknown = [yr for yr in requested if yr not in available]
        if unknown:
            raise ValueError(
                f"Unknown Germany DM year(s): {unknown}; available: {sorted(available)}"
            )
        selected = [
            item for item in in_scope if int(item["event_year"]) in requested_set
        ]
    else:
        selected = in_scope

    editions: list[EditionTarget] = []
    draws: list[DrawTarget] = []

    for item in selected:
        edition, edition_draws = await _fetch_edition_detail(client, index_item=item)
        editions.append(
            EditionTarget(
                event_year=edition.event_year,
                mktt_id=edition.mktt_id,
                subdir=edition.subdir,
                edition_number=edition.edition_number,
                edition_label=edition.edition_label,
                city=edition.city,
                start_date=edition.start_date,
                end_date=edition.end_date,
                last_updated_at=edition.last_updated_at,
                is_current_edition=(edition.event_year == current_event_year),
                raw_edition=edition.raw_edition,
            )
        )
        draws.extend(edition_draws)

    editions.sort(key=lambda item: item.event_year)
    draws.sort(
        key=lambda item: (item.event_year, item.category, item.stage, item.draw_file)
    )
    return editions, draws, current_event_year


async def _run_discover(
    *,
    years: Sequence[int] | None,
    start_year: int,
) -> tuple[list[EditionTarget], list[DrawTarget], int]:
    async with GermanyDmClient() as client:
        return await discover_targets(
            client,
            years=years,
            start_year=start_year,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-germany-dm-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope German National Championships editions and "
            "senior singles draw files from tischtennis.de/fileadmin/mktt/."
        )
    )
    parser.add_argument(
        "--years",
        nargs="+",
        type=parse_event_year_arg,
        default=None,
        help="Optional calendar years to discover (e.g. 2021 2026).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)
    start_year = int(
        getattr(settings, "germany_dm_start_year", DEFAULT_GERMANY_DM_START_YEAR)
    )

    try:
        editions, draws, current_year = asyncio.run(
            _run_discover(years=args.years, start_year=start_year)
        )
        with get_connection(autocommit=True) as connection:
            landed_editions, landed_draws = land_discovery_targets(
                connection,
                editions,
                draws,
                current_event_year=current_year,
            )
    except (ApiError, ValueError) as error:
        logger.error(
            "germany_dm_discover_failed",
            extra={"error": str(error)},
            exc_info=True,
        )
        return 1

    logger.info(
        "germany_dm_discover_complete",
        extra={
            "editions": landed_editions,
            "draws": landed_draws,
            "current_event_year": current_year,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
