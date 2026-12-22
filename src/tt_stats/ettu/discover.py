"""Discover in-scope senior ETTU events and categories into ``ingest_ettu``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.ettu_api import EttuClient, classify_ettu_competition
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.ettu.land import CategoryTarget, EventTarget, land_discovery_targets

logger = get_logger(__name__)

_CategoryMeta = tuple[
    int,
    str | None,
    str,
    int | None,
    int | None,
    dict[str, Any],
]


def parse_positive_event_id_arg(raw: str) -> int:
    """Parse one positive integer ``--event-ids`` CLI value."""
    try:
        value = int(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"invalid positive integer event_id: {raw!r}"
        ) from error
    if value <= 0:
        raise argparse.ArgumentTypeError(
            f"--event-ids values must be positive integers, got {value}"
        )
    return value


def validate_event_id_list(event_ids: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit ``event_ids`` before DB/API lookup."""
    if not event_ids:
        raise ValueError("event_ids cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw_id in event_ids:
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            raise ValueError(
                f"event_ids values must be positive integers, got {raw_id!r}"
            )
        if raw_id not in seen:
            seen.add(raw_id)
            deduped.append(raw_id)
    return deduped


def _parse_iso_date(raw: Any, *, field_name: str, event_id: int) -> date:
    if not isinstance(raw, str) or not raw.strip():
        raise ApiPayloadError(
            f"ETTU event {event_id} missing or invalid {field_name}: {raw!r}"
        )
    cleaned = raw.strip()
    try:
        return datetime.fromisoformat(cleaned).date()
    except ValueError as error:
        raise ApiPayloadError(
            f"ETTU event {event_id} unparseable {field_name}: {raw!r}"
        ) from error


def _parse_positive_int(raw: Any, *, field_name: str, context: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    return raw


def _parse_optional_non_negative_int(
    raw: Any,
    *,
    field_name: str,
    context: str,
) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    return raw


def _parse_event_target(raw_event: dict[str, Any]) -> tuple[EventTarget | None, str]:
    """Parse one Stupa ``get_events`` item into an ``EventTarget``, or skip it."""
    event_id = _parse_positive_int(
        raw_event.get("id"), field_name="id", context="ETTU event"
    )
    raw_name = raw_event.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    family = classify_ettu_competition(
        name,
        published=raw_event.get("published"),
        is_deleted=raw_event.get("is_deleted"),
    )
    if family is None:
        return None, f"{event_id}:{name or '<unnamed>'}"

    raw_status = raw_event.get("event_status")
    if (
        isinstance(raw_status, bool)
        or not isinstance(raw_status, int)
        or raw_status < 0
    ):
        raise ApiPayloadError(
            f"ETTU event {event_id} missing or invalid event_status: {raw_status!r}"
        )
    start_dt = _parse_iso_date(
        raw_event.get("event_start_date"),
        field_name="event_start_date",
        event_id=event_id,
    )
    end_dt = _parse_iso_date(
        raw_event.get("event_end_date"),
        field_name="event_end_date",
        event_id=event_id,
    )
    raw_type = raw_event.get("event_type")
    event_type: str | None = None
    if isinstance(raw_type, str) and raw_type.strip():
        event_type = raw_type.strip()
    elif raw_type is not None and not isinstance(raw_type, str):
        raise ApiPayloadError(f"ETTU event {event_id} invalid event_type: {raw_type!r}")

    return (
        EventTarget(
            event_id=event_id,
            competition_family=family,
            event_name=name,
            event_type=event_type,
            event_status=raw_status,
            start_date=start_dt,
            end_date=end_dt,
            raw_event=raw_event,
        ),
        "",
    )


def _extract_category_id(raw_category: dict[str, Any], *, event_id: int) -> int:
    ctx = f"ETTU event {event_id} category"
    raw_ec_id = raw_category.get("event_category_id")
    raw_id = raw_category.get("id")
    ec_id = (
        _parse_positive_int(raw_ec_id, field_name="event_category_id", context=ctx)
        if raw_ec_id is not None
        else None
    )
    plain_id = (
        _parse_positive_int(raw_id, field_name="id", context=ctx)
        if raw_id is not None
        else None
    )
    if ec_id is not None and plain_id is not None and ec_id != plain_id:
        raise ApiPayloadError(
            f"{ctx} has mismatched id={plain_id!r} and event_category_id={ec_id!r}"
        )
    chosen = ec_id if ec_id is not None else plain_id
    if chosen is None:
        raise ApiPayloadError(f"{ctx} missing event_category_id")
    return chosen


def _extract_category_name(raw_category: dict[str, Any], *, fallback: str) -> str:
    for field in ("name", "category_display_label", "abbr"):
        value = raw_category.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return fallback


async def _fetch_event_categories_with_stages(
    client: EttuClient,
    event: EventTarget,
) -> list[CategoryTarget]:
    """Fetch categories and stage metadata for one discovered ETTU event."""
    cat_response = await client.fetch_event_categories(event.event_id)
    raw_categories: list[dict[str, Any]] = cat_response.data["data"]
    if not raw_categories:
        logger.warning(
            "ettu_discover_event_has_no_categories",
            extra={"event_id": event.event_id, "event_name": event.event_name},
        )
        return []

    parsed_meta: list[_CategoryMeta] = []
    seen_cat_ids: set[int] = set()
    for raw_cat in raw_categories:
        cat_id = _extract_category_id(raw_cat, event_id=event.event_id)
        if cat_id in seen_cat_ids:
            raise ApiPayloadError(
                f"ETTU event {event.event_id} returned duplicate "
                f"event_category_id={cat_id}"
            )
        seen_cat_ids.add(cat_id)
        ctx = f"ETTU event {event.event_id} category {cat_id}"
        raw_abbr = raw_cat.get("abbr")
        if raw_abbr is not None and not isinstance(raw_abbr, str):
            raise ApiPayloadError(f"{ctx} invalid abbr: {raw_abbr!r}")
        abbr = (
            raw_abbr.strip() if isinstance(raw_abbr, str) and raw_abbr.strip() else None
        )
        cat_name = _extract_category_name(raw_cat, fallback=event.event_name)
        ptype = _parse_optional_non_negative_int(
            raw_cat.get("participant_type_id"),
            field_name="participant_type_id",
            context=ctx,
        )
        gid = _parse_optional_non_negative_int(
            raw_cat.get("gender_id"),
            field_name="gender_id",
            context=ctx,
        )
        parsed_meta.append((cat_id, abbr, cat_name, ptype, gid, raw_cat))

    stage_tasks: list[asyncio.Task[Any]] = []
    try:
        async with asyncio.TaskGroup() as group:
            for cat_id, *_ in parsed_meta:
                stage_tasks.append(
                    group.create_task(client.fetch_stages(event.event_id, cat_id))
                )
    except* ApiError as eg:
        raise eg.exceptions[0] from eg

    results: list[CategoryTarget] = []
    for (cat_id, abbr, cat_name, ptype, gid, raw_cat), task in zip(
        parsed_meta, stage_tasks, strict=True
    ):
        stages_list: list[dict[str, Any]] = task.result().data["data"]
        results.append(
            CategoryTarget(
                event_category_id=cat_id,
                event_id=event.event_id,
                category_abbr=abbr,
                category_name=cat_name,
                participant_type_id=ptype,
                gender_id=gid,
                raw_category=raw_cat,
                stages_json=stages_list,
            )
        )
    return results


async def discover_targets(
    client: EttuClient,
    *,
    event_ids: Sequence[int] | None = None,
) -> tuple[list[EventTarget], list[CategoryTarget]]:
    """Discover in-scope ETTU events, categories, and stages from ``ettu.tv``."""
    requested = validate_event_id_list(event_ids) if event_ids is not None else None

    raw_events = await client.fetch_all_events(published=True)
    if not raw_events:
        raise ApiPayloadError("No published ETTU events returned by get_events")

    in_scope: list[EventTarget] = []
    skipped: list[str] = []
    seen_event_ids: set[int] = set()
    for raw_event in raw_events:
        target, skipped_label = _parse_event_target(raw_event)
        if target is None:
            skipped.append(skipped_label)
            continue
        if target.event_id in seen_event_ids:
            raise ApiPayloadError(
                f"ETTU get_events returned duplicate event_id={target.event_id}"
            )
        seen_event_ids.add(target.event_id)
        in_scope.append(target)

    if skipped:
        logger.info(
            "ettu_discover_skipped_events",
            extra={"count": len(skipped), "events": skipped},
        )

    if not in_scope:
        raise ApiPayloadError(
            f"No in-scope senior ETTU events found among {len(raw_events)} "
            "published events"
        )

    in_scope.sort(key=lambda ev: ev.event_id)

    if requested is not None:
        available = {ev.event_id for ev in in_scope}
        unknown = [req_id for req_id in requested if req_id not in available]
        if unknown:
            raise ValueError(
                f"Unknown or out-of-scope ETTU event_id(s): {unknown}; "
                f"available in-scope: {sorted(available)}"
            )
        requested_set = set(requested)
        selected_events = [ev for ev in in_scope if ev.event_id in requested_set]
    else:
        selected_events = in_scope

    cat_tasks: list[asyncio.Task[list[CategoryTarget]]] = []
    try:
        async with asyncio.TaskGroup() as group:
            for ev in selected_events:
                cat_tasks.append(
                    group.create_task(_fetch_event_categories_with_stages(client, ev))
                )
    except* ApiError as eg:
        raise eg.exceptions[0] from eg

    categories: list[CategoryTarget] = []
    global_cat_ids: set[int] = set()
    for task in cat_tasks:
        for cat in task.result():
            if cat.event_category_id in global_cat_ids:
                raise ApiPayloadError(
                    "ETTU discovery returned duplicate event_category_id="
                    f"{cat.event_category_id} across events"
                )
            global_cat_ids.add(cat.event_category_id)
            categories.append(cat)

    categories.sort(key=lambda cat: (cat.event_id, cat.event_category_id))
    return selected_events, categories


async def _run_discover(
    *,
    event_ids: Sequence[int] | None,
) -> tuple[list[EventTarget], list[CategoryTarget]]:
    async with EttuClient() as client:
        return await discover_targets(client, event_ids=event_ids)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ettu-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope senior ETTU events and categories from ettu.tv "
            "into ingest_ettu.event_targets and ingest_ettu.category_targets."
        )
    )
    parser.add_argument(
        "--event-ids",
        nargs="+",
        type=parse_positive_event_id_arg,
        default=None,
        help="Optional Stupa event_id filter (e.g. 167 96).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        events, categories = asyncio.run(_run_discover(event_ids=args.event_ids))
        with get_connection(autocommit=True) as connection:
            landed_events, landed_categories = land_discovery_targets(
                connection, events, categories
            )
    except (ApiError, ValueError) as error:
        logger.error("ettu_discover_failed", extra={"error": str(error)})
        print(f"ETTU discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed_events:,} {plural(landed_events, 'event')} and "
        f"{landed_categories:,} {plural(landed_categories, 'category')} -> "
        "ingest_ettu.event_targets / ingest_ettu.category_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
