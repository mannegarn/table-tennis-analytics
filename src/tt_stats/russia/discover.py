"""Discover PLNT league targets and FNTR senior flagship championships."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.russia_api import (
    RussiaClient,
    classify_fntr_championship,
    parse_plnt_season_span,
    parse_russia_iso_date,
)
from tt_stats.core.clients.russia_routes import (
    parse_plnt_league_ids,
    validate_plnt_sex_id,
    validate_russia_positive_id,
    validate_russia_year,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.russia.land import (
    FntrEventTarget,
    PlntTarget,
    land_discovery_targets,
)

if TYPE_CHECKING:
    from psycopg import Connection

logger = get_logger(__name__)

_KNOWN_FNTR_EVENTS_SQL = """
SELECT championship_id
FROM ingest_russia.fntr_event_targets
WHERE championship_id = ANY(%(event_ids)s::integer[]);
"""


def check_known_fntr_events(
    connection: Connection[Any],
    event_ids: Sequence[int],
) -> list[int]:
    """Validate and confirm every requested ``championship_id`` exists in targets."""
    requested = validate_positive_id_list(event_ids, name="event_ids")
    rows = connection.execute(
        _KNOWN_FNTR_EVENTS_SQL,
        {"event_ids": requested},
    ).fetchall()
    known = {int(row["championship_id"]) for row in rows}
    unknown = [cid for cid in requested if cid not in known]
    if unknown:
        raise ValueError(
            f"Unknown FNTR championship_id(s) not in ingest_russia.fntr_event_targets: "
            f"{unknown}; run tt-russia-discover first"
        )
    return requested


def parse_positive_int_arg(raw: str) -> int:
    """Parse one positive integer CLI argument (rejecting 0 and negatives)."""
    try:
        value = int(raw.strip())
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"invalid positive integer: {raw!r}"
        ) from error
    try:
        return validate_russia_positive_id(value, name="id")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def parse_season_arg(raw: str) -> str:
    """Parse one ``--seasons`` CLI value (e.g. ``2025-2026`` or ``34``)."""
    cleaned = raw.strip()
    if cleaned.isascii() and cleaned.isdigit():
        try:
            return str(validate_russia_positive_id(int(cleaned), name="season_id"))
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from error
    span = parse_plnt_season_span(cleaned)
    if span is None:
        raise argparse.ArgumentTypeError(
            f"invalid PLNT season (expected YYYY-YYYY or positive season_id): {raw!r}"
        )
    return f"{span[0]}-{span[1]}"


def validate_positive_id_list(values: Sequence[int], *, name: str) -> list[int]:
    """Validate and deduplicate a non-empty list of positive integers."""
    if not values:
        raise ValueError(f"{name} cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in values:
        validated = validate_russia_positive_id(raw, name=name)
        if validated not in seen:
            seen.add(validated)
            deduped.append(validated)
    return deduped


def _extract_filter_items(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    section = payload.get(key)
    if not isinstance(section, dict):
        raise ApiPayloadError(f"PLNT calendar filters missing object {key!r}")
    items = section.get("items")
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ApiPayloadError(f"PLNT calendar filters {key}.items must be a list")
    return items


def build_plnt_targets(
    filters_payload: dict[str, Any],
    *,
    start_year: int = 2021,
    league_ids: Sequence[int] = (1, 2),
    seasons_filter: Sequence[str] | None = None,
) -> list[PlntTarget]:
    """Build in-scope PLNT ``(season, league, sex)`` targets from calendar filters.

    Computes ``current_season_id`` across ALL discovered seasons before
    applying any ``seasons_filter`` so filtered runs never promote a historical
    season to current.
    """
    validate_russia_year(start_year, name="start_year")
    allowed_leagues = set(
        validate_positive_id_list(list(league_ids), name="league_ids")
    )

    raw_seasons = _extract_filter_items(filters_payload, "season_filter")
    raw_leagues = _extract_filter_items(filters_payload, "league_filter")
    raw_genders = _extract_filter_items(filters_payload, "gender_filter")

    season_rows: list[tuple[int, str, int, int, dict[str, Any]]] = []
    for item in raw_seasons:
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        raw_name = item.get("name")
        span = parse_plnt_season_span(raw_name if isinstance(raw_name, str) else None)
        if span is None:
            continue
        s_start, s_end = span
        season_rows.append((raw_id, f"{s_start}-{s_end}", s_start, s_end, item))

    if not season_rows:
        raise ApiPayloadError("No valid PLNT seasons returned by calendar filters")

    # Determine current season across all seasons BEFORE applying filters.
    selected_id = filters_payload["season_filter"].get("selected_id")
    valid_season_ids = {row[0] for row in season_rows}
    if (
        not isinstance(selected_id, bool)
        and isinstance(selected_id, int)
        and selected_id in valid_season_ids
    ):
        current_season_id = selected_id
    else:
        current_season_id = max(season_rows, key=lambda row: (row[2], row[0]))[0]

    leagues: list[tuple[int, str, dict[str, Any]]] = []
    for item in raw_leagues:
        raw_id = item.get("id")
        raw_name = item.get("name")
        if (
            isinstance(raw_id, bool)
            or not isinstance(raw_id, int)
            or raw_id not in allowed_leagues
            or not isinstance(raw_name, str)
            or not raw_name.strip()
        ):
            continue
        leagues.append((raw_id, " ".join(raw_name.split()), item))

    if not leagues:
        raise ApiPayloadError(
            f"None of configured PLNT league_ids {sorted(allowed_leagues)} "
            "were found in calendar filters"
        )

    sexes: list[tuple[int, str, dict[str, Any]]] = []
    for item in raw_genders:
        raw_id = item.get("id")
        raw_name = item.get("name")
        if (
            isinstance(raw_id, bool)
            or raw_id not in (1, 2)
            or not isinstance(raw_name, str)
            or not raw_name.strip()
        ):
            continue
        sexes.append((validate_plnt_sex_id(raw_id), " ".join(raw_name.split()), item))

    if not sexes:
        raise ApiPayloadError("No valid PLNT genders (1, 2) returned by filters")

    in_scope_seasons = [row for row in season_rows if row[2] >= start_year]
    if seasons_filter is not None:
        wanted = list(dict.fromkeys(s.strip() for s in seasons_filter if s.strip()))
        if not wanted:
            raise ValueError("seasons_filter cannot be empty")
        wanted_set = set(wanted)
        matched_seasons = [
            row
            for row in in_scope_seasons
            if row[1] in wanted_set or str(row[0]) in wanted_set
        ]
        matched_tokens: set[str] = set()
        for row in matched_seasons:
            matched_tokens.add(row[1])
            matched_tokens.add(str(row[0]))
        missing = [w for w in wanted if w not in matched_tokens]
        if missing:
            raise ValueError(
                f"Unknown or out-of-scope PLNT season(s) in --seasons: {missing}"
            )
        selected_seasons = matched_seasons
    else:
        selected_seasons = in_scope_seasons

    targets: list[PlntTarget] = []
    for season_id, season_name, s_start, s_end, raw_s in selected_seasons:
        for league_id, league_name, raw_l in leagues:
            for sex_id, sex_name, raw_g in sexes:
                targets.append(
                    PlntTarget(
                        season_id=season_id,
                        league_id=league_id,
                        sex_id=sex_id,
                        season_name=season_name,
                        season_start_year=s_start,
                        season_end_year=s_end,
                        league_name=league_name,
                        sex_name=sex_name,
                        is_current_season=(season_id == current_season_id),
                        raw_filter_meta={
                            "season": raw_s,
                            "league": raw_l,
                            "gender": raw_g,
                        },
                    )
                )

    targets.sort(
        key=lambda t: (t.season_start_year, t.season_id, t.league_id, t.sex_id)
    )
    return targets


def build_fntr_event_targets(
    championships: Sequence[dict[str, Any]],
    *,
    start_year: int = 2021,
    event_ids: Sequence[int] | None = None,
) -> list[FntrEventTarget]:
    """Filter FNTR championship catalog items to senior national flagships."""
    validate_russia_year(start_year, name="start_year")
    requested_ids = (
        set(validate_positive_id_list(list(event_ids), name="event_ids"))
        if event_ids is not None
        else None
    )

    targets: list[FntrEventTarget] = []
    seen_ids: set[int] = set()
    for item in championships:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        family, _reason = classify_fntr_championship(item, start_year=start_year)
        if family is None:
            continue
        champ_id = validate_russia_positive_id(raw_id, name="championship_id")
        if champ_id in seen_ids:
            raise ApiPayloadError(
                f"FNTR championship catalog returned duplicate id={champ_id}"
            )
        seen_ids.add(champ_id)

        raw_title = item.get("title")
        raw_short = item.get("short_title")
        title = (
            " ".join(raw_title.split())
            if isinstance(raw_title, str) and raw_title.strip()
            else (
                " ".join(raw_short.split())
                if isinstance(raw_short, str) and raw_short.strip()
                else f"FNTR Championship {champ_id}"
            )
        )
        short_title = (
            " ".join(raw_short.split())
            if isinstance(raw_short, str) and raw_short.strip()
            else None
        )
        raw_city = item.get("city")
        city = (
            " ".join(raw_city.split())
            if isinstance(raw_city, str) and raw_city.strip()
            else None
        )
        raw_region = item.get("region")
        region = (
            " ".join(raw_region.split())
            if isinstance(raw_region, str) and raw_region.strip()
            else None
        )

        targets.append(
            FntrEventTarget(
                championship_id=champ_id,
                title=title,
                short_title=short_title,
                event_family=family,
                arrival_date=parse_russia_iso_date(item.get("arrival_date")),
                start_date=parse_russia_iso_date(item.get("start_date")),
                finish_date=parse_russia_iso_date(item.get("finish_date")),
                city=city,
                region=region,
                raw_catalog_item=item,
            )
        )

    if not targets:
        raise ApiPayloadError(
            f"No senior flagship FNTR championships found in {len(championships)} rows"
        )

    targets.sort(
        key=lambda ev: (
            ev.start_date or ev.arrival_date or ev.finish_date or datetime.min.date(),
            ev.championship_id,
        )
    )

    if requested_ids is not None:
        available = {ev.championship_id for ev in targets}
        unknown = sorted(requested_ids - available)
        if unknown:
            raise ValueError(
                f"Unknown or out-of-scope FNTR championship_id(s): {unknown}"
            )
        return [ev for ev in targets if ev.championship_id in requested_ids]

    return targets


async def discover_russia_targets(
    client: RussiaClient,
    *,
    start_year: int | None = None,
    plnt_league_ids: Sequence[int] | None = None,
    seasons: Sequence[str] | None = None,
    event_ids: Sequence[int] | None = None,
) -> tuple[
    list[PlntTarget], list[FntrEventTarget], list[dict[str, Any]], str, datetime
]:
    """Fetch PLNT filters and FNTR catalog and return targets plus catalog snapshot."""
    settings = get_settings()
    resolved_start = settings.russia_start_year if start_year is None else start_year
    resolved_leagues = (
        parse_plnt_league_ids(settings.russia_plnt_league_ids)
        if plnt_league_ids is None
        else tuple(plnt_league_ids)
    )

    filters_resp, catalog_resp = await asyncio.gather(
        client.fetch_plnt_calendar_filters(),
        client.fetch_fntr_championships(),
    )
    fetched_at = datetime.now(tz=UTC)
    catalog_payload: list[dict[str, Any]] = catalog_resp.data
    catalog_sha256 = hashlib.sha256(catalog_resp.content).hexdigest()

    plnt_targets = build_plnt_targets(
        filters_resp.data,
        start_year=resolved_start,
        league_ids=resolved_leagues,
        seasons_filter=seasons,
    )
    fntr_events = build_fntr_event_targets(
        catalog_payload,
        start_year=resolved_start,
        event_ids=event_ids,
    )
    return (
        plnt_targets,
        fntr_events,
        catalog_payload,
        catalog_sha256,
        fetched_at,
    )


async def _run_discover(
    *,
    start_year: int,
    plnt_league_ids: Sequence[int],
    seasons: Sequence[str] | None,
    event_ids: Sequence[int] | None,
) -> tuple[
    list[PlntTarget], list[FntrEventTarget], list[dict[str, Any]], str, datetime
]:
    async with RussiaClient() as client:
        return await discover_russia_targets(
            client,
            start_year=start_year,
            plnt_league_ids=plnt_league_ids,
            seasons=seasons,
            event_ids=event_ids,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-russia-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover PLNT (season, league, sex) targets and FNTR senior "
            "flagship championships into ingest_russia."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_season_arg,
        default=None,
        help="Optional PLNT season filter (e.g. 2025-2026 or 34).",
    )
    parser.add_argument(
        "--event-ids",
        nargs="+",
        type=parse_positive_int_arg,
        default=None,
        help="Optional FNTR championship_id filter (e.g. 738 1333).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        league_ids = parse_plnt_league_ids(settings.russia_plnt_league_ids)
        (
            plnt_targets,
            fntr_events,
            catalog_payload,
            catalog_sha256,
            fetched_at,
        ) = asyncio.run(
            _run_discover(
                start_year=settings.russia_start_year,
                plnt_league_ids=league_ids,
                seasons=args.seasons,
                event_ids=args.event_ids,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed_plnt, landed_events = land_discovery_targets(
                connection,
                plnt_targets,
                fntr_events,
                championships_payload=catalog_payload,
                championships_sha256=catalog_sha256,
                championships_fetched_at=fetched_at,
                reset_current_season=(args.seasons is None),
            )
    except (ApiError, ValueError) as error:
        logger.error("russia_discover_failed", extra={"error": str(error)})
        print(f"Russia discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed_plnt:,} PLNT {plural(landed_plnt, 'target')} and "
        f"{landed_events:,} FNTR {plural(landed_events, 'event')} -> "
        "ingest_russia.plnt_targets / fntr_event_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
