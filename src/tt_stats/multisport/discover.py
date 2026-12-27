"""Curated catalog discovery for ``ingest_multisport.event_targets``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging
from tt_stats.core.progress import plural
from tt_stats.multisport.catalog import (
    MULTISPORT_PAGE_CATALOG,
    PAGE_SPECS_BY_KEY,
    MultisportPageSpec,
)
from tt_stats.multisport.land import land_event_targets, validate_multisport_key


def parse_multisport_key_arg(raw: str) -> str:
    """Parse one ``--events`` or ``--pages`` CLI argument."""
    try:
        return validate_multisport_key(raw.strip(), name="key")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _dedupe_keys(raw_keys: Sequence[str], *, name: str) -> list[str]:
    if not raw_keys:
        raise ValueError(f"{name} cannot be empty")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in raw_keys:
        key = validate_multisport_key(raw, name=name)
        if key not in seen:
            seen.add(key)
            deduped.append(key)
    return deduped


def select_catalog_targets(
    *,
    event_keys: Sequence[str] | None = None,
    page_keys: Sequence[str] | None = None,
) -> list[MultisportPageSpec]:
    """Return catalog targets, optionally filtered by ``event_keys`` / ``page_keys``."""
    available_events = {spec.event_key for spec in MULTISPORT_PAGE_CATALOG}
    requested_events: set[str] | None = None
    requested_pages: set[str] | None = None

    if event_keys is not None:
        deduped_events = _dedupe_keys(event_keys, name="event_key")
        unknown_events = [k for k in deduped_events if k not in available_events]
        if unknown_events:
            raise ValueError(
                f"Unknown Multisport catalog event_key(s): {unknown_events}; "
                f"available: {sorted(available_events)}"
            )
        requested_events = set(deduped_events)

    if page_keys is not None:
        deduped_pages = _dedupe_keys(page_keys, name="page_key")
        unknown_pages = [k for k in deduped_pages if k not in PAGE_SPECS_BY_KEY]
        if unknown_pages:
            raise ValueError(
                f"Unknown Multisport catalog page_key(s): {unknown_pages}; "
                f"available: {sorted(PAGE_SPECS_BY_KEY)}"
            )
        requested_pages = set(deduped_pages)

    selected: list[MultisportPageSpec] = []
    for spec in MULTISPORT_PAGE_CATALOG:
        if requested_events is not None and spec.event_key not in requested_events:
            continue
        if requested_pages is not None and spec.page_key not in requested_pages:
            continue
        selected.append(spec)

    if (requested_events is not None or requested_pages is not None) and not selected:
        raise ValueError(
            "No Multisport catalog targets matched the combined "
            "--events and --pages filters"
        )
    return selected


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-multisport-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Seed curated Multisport Games Wikipedia targets into "
            "ingest_multisport.event_targets."
        )
    )
    parser.add_argument(
        "--events",
        nargs="+",
        type=parse_multisport_key_arg,
        default=None,
        help="Optional explicit event_key values to upsert.",
    )
    parser.add_argument(
        "--pages",
        nargs="+",
        type=parse_multisport_key_arg,
        default=None,
        help="Optional explicit page_key values to upsert.",
    )
    args = parser.parse_args(argv)
    configure_logging()

    try:
        targets = select_catalog_targets(
            event_keys=args.events,
            page_keys=args.pages,
        )
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)  # noqa: T201
        return 2

    with get_connection(autocommit=True) as connection:
        landed = land_event_targets(connection, targets)

    print(  # noqa: T201
        f"Multisport discovery complete: {landed} "
        f"{plural(landed, 'page target')} landed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
