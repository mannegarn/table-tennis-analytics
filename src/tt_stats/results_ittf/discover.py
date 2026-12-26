"""Discover in-scope senior ``results.ittf.com`` events into ``ingest_results_ittf``."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError, ApiRequestError
from tt_stats.core.clients.results_ittf_api import (
    ResultsIttfClient,
    classify_results_ittf_event,
    extract_logo_country_code,
    is_denylisted_champ,
    is_excluded_event_name,
    is_senior_able_bodied_event_key,
    normalize_event_name,
    parse_wtt_event_id,
)
from tt_stats.core.clients.results_ittf_routes import (
    validate_champ_code,
    validate_match_date,
    validate_results_ittf_year,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.results_ittf.land import (
    ChampPayloadRecord,
    EventTarget,
    land_discovery_targets,
)

logger = get_logger(__name__)


def parse_year_arg(raw: str) -> int:
    """Parse one ``--years`` CLI integer."""
    try:
        value = int(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"invalid year: {raw!r}") from error
    try:
        return validate_results_ittf_year(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_year_list(years: Sequence[int]) -> list[int]:
    """Validate, deduplicate, and sort an explicit list of calendar years."""
    if not years:
        raise ValueError("years cannot be empty")
    return sorted({validate_results_ittf_year(y) for y in years})


def default_discovery_years(
    *,
    start_year: int | None = None,
    end_year: int | None = None,
) -> list[int]:
    """Return ``start_year..end_year`` inclusive (defaults to config start..current)."""
    resolved_start = (
        start_year if start_year is not None else get_settings().results_ittf_start_year
    )
    resolved_end = end_year if end_year is not None else datetime.now(UTC).year
    validate_results_ittf_year(resolved_start)
    validate_results_ittf_year(resolved_end)
    if resolved_end < resolved_start:
        raise ValueError(
            f"end_year ({resolved_end}) must be >= start_year ({resolved_start})"
        )
    return list(range(resolved_start, resolved_end + 1))


def _extract_champ_dates(champ_payload: dict[str, Any]) -> tuple[str, ...]:
    """Extract sorted unique ISO date strings from ``champ.json`` ``dates``."""
    raw_dates = champ_payload.get("dates")
    if not isinstance(raw_dates, list):
        return ()
    parsed: set[str] = set()
    for item in raw_dates:
        if not isinstance(item, dict):
            continue
        raw_val = item.get("raw")
        if not isinstance(raw_val, str):
            continue
        try:
            parsed.add(validate_match_date(raw_val.strip()))
        except ValueError:
            continue
    return tuple(sorted(parsed))


def _extract_event_keys(champ_payload: dict[str, Any]) -> tuple[str, ...]:
    """Extract ordered unique non-empty ODF event keys from ``champ.json``."""
    raw_events = champ_payload.get("events")
    if not isinstance(raw_events, list):
        return ()
    seen: set[str] = set()
    ordered: list[str] = []
    for item in raw_events:
        if not isinstance(item, dict):
            continue
        key = item.get("Key")
        if isinstance(key, str) and key.strip() and key.strip() not in seen:
            cleaned = key.strip()
            seen.add(cleaned)
            ordered.append(cleaned)
    return tuple(ordered)


async def _fetch_candidate_champ(
    client: ResultsIttfClient,
    champ_code: str,
    index_item: dict[str, Any],
    *,
    min_year: int,
) -> tuple[EventTarget | None, ChampPayloadRecord | None, str, ApiError | None]:
    """Fetch ``champ.json`` for one pre-filtered index item and classify it."""
    try:
        response = await client.fetch_champ(champ_code)
    except ApiRequestError as error:
        if error.status_code == 404:
            return None, None, f"{champ_code}:404", None
        logger.warning(
            "results_ittf_champ_fetch_failed",
            extra={
                "champ_code": champ_code,
                "status_code": error.status_code,
                "error": str(error),
            },
        )
        return None, None, f"{champ_code}:error", error
    except ApiError as error:
        logger.warning(
            "results_ittf_champ_fetch_failed",
            extra={"champ_code": champ_code, "error": str(error)},
        )
        return None, None, f"{champ_code}:error", error

    fetched_at = datetime.now(UTC)
    payload: dict[str, Any] = response.data
    dates = _extract_champ_dates(payload)
    if not dates:
        return None, None, f"{champ_code}:no_dates", None

    start_dt = date.fromisoformat(dates[0])
    end_dt = date.fromisoformat(dates[-1])
    if start_dt.year < min_year:
        return (
            None,
            None,
            f"{champ_code}:out_of_window({start_dt.year}<{min_year})",
            None,
        )

    all_keys = _extract_event_keys(payload)
    raw_title = payload.get("champDesc") or index_item.get("Desc")
    title = normalize_event_name(raw_title)
    family = classify_results_ittf_event(champ_code, title, all_keys)
    if family is None:
        return None, None, f"{champ_code}:{title or '<unnamed>'}", None

    senior_keys = tuple(k for k in all_keys if is_senior_able_bodied_event_key(k))
    raw_loc = payload.get("location") or index_item.get("Location")
    location = normalize_event_name(raw_loc) or None
    logo_ioc = extract_logo_country_code(index_item.get("Logo"))

    target = EventTarget(
        champ_code=champ_code,
        event_year=start_dt.year,
        event_name=title,
        competition_family=family,
        start_date=start_dt,
        end_date=end_dt,
        champ_dates=dates,
        event_keys=senior_keys,
        wtt_event_id=parse_wtt_event_id(champ_code),
        location=location,
        logo_country_code=logo_ioc,
    )
    champ_record = ChampPayloadRecord(
        champ_code=champ_code,
        payload=payload,
        http_status=response.status_code,
        received_count=len(dates),
        payload_sha256=hashlib.sha256(response.content).hexdigest(),
        fetched_at=fetched_at,
    )
    return target, champ_record, "", None


async def discover_targets(
    client: ResultsIttfClient,
    *,
    years: Sequence[int] | None = None,
    champ_codes: Sequence[str] | None = None,
    min_year: int | None = None,
) -> tuple[list[EventTarget], list[ChampPayloadRecord]]:
    """Discover in-scope senior ``results.ittf.com`` events and ``champ.json`` data."""
    target_years = (
        validate_year_list(years) if years is not None else default_discovery_years()
    )
    resolved_min_year = min_year if min_year is not None else min(target_years)
    requested_codes = (
        {validate_champ_code(c) for c in champ_codes}
        if champ_codes is not None
        else None
    )

    by_code: dict[str, dict[str, Any]] = {}
    succeeded_years = 0
    for yr in target_years:
        try:
            resp = await client.fetch_year_index(yr)
        except ApiRequestError as error:
            if error.status_code == 404:
                logger.warning(
                    "results_ittf_year_index_404",
                    extra={"year": yr},
                )
                continue
            raise
        succeeded_years += 1
        for item in resp.data:
            raw_code = item.get("Champ")
            if not isinstance(raw_code, str):
                continue
            cleaned = raw_code.strip()
            try:
                validated = validate_champ_code(cleaned)
            except ValueError:
                continue
            # Later year index wins when Bornan reuses a folder code.
            by_code[validated] = item

    if succeeded_years == 0:
        raise ApiPayloadError(
            f"No results.ittf.com year indexes available for years={target_years}"
        )

    candidates: list[tuple[str, dict[str, Any]]] = []
    skipped_prefilter: list[str] = []
    for code, item in sorted(by_code.items()):
        if requested_codes is not None and code not in requested_codes:
            continue
        if is_denylisted_champ(code) or is_excluded_event_name(item.get("Desc")):
            skipped_prefilter.append(f"{code}:{normalize_event_name(item.get('Desc'))}")
            continue
        candidates.append((code, item))

    if requested_codes is not None:
        missing = sorted(requested_codes - set(by_code))
        if missing:
            raise ValueError(
                f"Unknown results.ittf.com champ_code(s) in years {target_years}: "
                f"{missing}"
            )

    tasks: list[
        asyncio.Task[
            tuple[EventTarget | None, ChampPayloadRecord | None, str, ApiError | None]
        ]
    ] = []
    async with asyncio.TaskGroup() as group:
        for code, item in candidates:
            tasks.append(
                group.create_task(
                    _fetch_candidate_champ(
                        client, code, item, min_year=resolved_min_year
                    )
                )
            )

    events: list[EventTarget] = []
    champs: list[ChampPayloadRecord] = []
    skipped_post: list[str] = []
    fetch_errors: list[ApiError] = []
    for task in tasks:
        target, champ_record, skip_label, fetch_error = task.result()
        if fetch_error is not None:
            fetch_errors.append(fetch_error)
        if target is None or champ_record is None:
            if skip_label:
                skipped_post.append(skip_label)
            continue
        events.append(target)
        champs.append(champ_record)

    if fetch_errors and (
        requested_codes is not None or len(fetch_errors) == len(candidates)
    ):
        raise fetch_errors[0]

    events.sort(key=lambda ev: (ev.start_date, ev.champ_code))
    champs.sort(key=lambda ch: ch.champ_code)

    logger.info(
        "results_ittf_discover_complete",
        extra={
            "years": target_years,
            "in_scope": len(events),
            "skipped_prefilter": len(skipped_prefilter),
            "skipped_postfilter": len(skipped_post),
            "fetch_errors": len(fetch_errors),
        },
    )
    if not events and requested_codes is None:
        raise ApiPayloadError(
            f"No in-scope senior results.ittf.com events found for years={target_years}"
        )
    return events, champs


async def _run_discover(
    *,
    years: Sequence[int] | None,
    champ_codes: Sequence[str] | None,
) -> tuple[list[EventTarget], list[ChampPayloadRecord]]:
    async with ResultsIttfClient() as client:
        return await discover_targets(client, years=years, champ_codes=champ_codes)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-results-ittf-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope senior results.ittf.com events into "
            "ingest_results_ittf.event_targets and ingest_results_ittf.champs_raw."
        )
    )
    parser.add_argument(
        "--years",
        nargs="+",
        type=parse_year_arg,
        default=None,
        help="Optional calendar years to scan (e.g. 2024 2025 2026).",
    )
    parser.add_argument(
        "--champ-codes",
        nargs="+",
        type=validate_champ_code,
        default=None,
        help="Optional Bornan champ_code filter (e.g. TTE3471 TTE2994).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        events, champs = asyncio.run(
            _run_discover(years=args.years, champ_codes=args.champ_codes)
        )
        with get_connection(autocommit=True) as connection:
            landed_events, landed_champs = land_discovery_targets(
                connection, events, champs
            )
    except (ApiError, ValueError) as error:
        logger.error("results_ittf_discover_failed", extra={"error": str(error)})
        print(  # noqa: T201
            f"results.ittf.com discovery failed: {error}", file=sys.stderr
        )
        return 1

    print(  # noqa: T201
        f"Discovered {landed_events:,} {plural(landed_events, 'event')} and "
        f"landed {landed_champs:,} champ {plural(landed_champs, 'payload')} -> "
        "ingest_results_ittf.event_targets / ingest_results_ittf.champs_raw"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
