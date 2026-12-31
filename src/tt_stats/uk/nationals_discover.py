"""Seed curated English Senior National Championships event targets."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from typing import Any

from psycopg import Connection

from tt_stats.core.clients.uk_routes import validate_uk_positive_id
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.uk.nationals_land import (
    KNOWN_UK_NATIONALS_BY_ID,
    KNOWN_UK_NATIONALS_BY_YEAR,
    KNOWN_UK_NATIONALS_EVENTS,
    MAX_UK_NATIONALS_YEAR,
    MIN_UK_NATIONALS_YEAR,
    NationalsEventTarget,
    land_nationals_event_targets,
)

logger = get_logger(__name__)

_KNOWN_EVENT_IDS_SQL = """
SELECT event_id
FROM ingest_uk.nationals_event_targets
WHERE event_id = ANY(%(event_ids)s::integer[]);
"""


def parse_nationals_event_id_arg(raw: str) -> int:
    """Validate one ``--event-ids`` CLI value."""
    try:
        return validate_uk_positive_id(raw.strip(), name="event_id")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def parse_nationals_year_arg(raw: str) -> int:
    """Validate one ``--years`` CLI value."""
    try:
        year = validate_uk_positive_id(raw.strip(), name="year")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    if not (MIN_UK_NATIONALS_YEAR <= year <= MAX_UK_NATIONALS_YEAR):
        raise argparse.ArgumentTypeError(
            f"invalid year {raw!r}; expected {MIN_UK_NATIONALS_YEAR}.."
            f"{MAX_UK_NATIONALS_YEAR}"
        )
    return year


def validate_nationals_event_ids(event_ids: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit English Nationals EventIds."""
    if not event_ids:
        raise ValueError("event_ids cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in event_ids:
        eid = validate_uk_positive_id(raw, name="event_id")
        if eid not in seen:
            seen.add(eid)
            deduped.append(eid)
    return deduped


def check_known_nationals_event_ids(
    connection: Connection[Any],
    event_ids: Sequence[int],
) -> list[int]:
    """Validate ``event_ids`` and confirm each exists in ``nationals_event_targets``."""
    requested = validate_nationals_event_ids(event_ids)
    rows = connection.execute(
        _KNOWN_EVENT_IDS_SQL,
        {"event_ids": requested},
    ).fetchall()
    known = {int(row["event_id"]) for row in rows}
    unknown = [eid for eid in requested if eid not in known]
    if unknown:
        raise ValueError(
            f"Unknown UK Nationals event_id(s) not in "
            f"ingest_uk.nationals_event_targets: {unknown}; "
            "run tt-uk-nationals-discover first"
        )
    return requested


def select_nationals_targets(
    *,
    event_ids: Sequence[int] | None = None,
    years: Sequence[int] | None = None,
) -> list[NationalsEventTarget]:
    """Return curated English Nationals targets, optionally filtered."""
    requested_ids: set[int] | None = None
    requested_years: set[int] | None = None

    if event_ids is not None:
        deduped_ids = validate_nationals_event_ids(event_ids)
        unknown_ids = [
            eid for eid in deduped_ids if eid not in KNOWN_UK_NATIONALS_BY_ID
        ]
        if unknown_ids:
            raise ValueError(
                f"Unknown UK Nationals event_id(s): {unknown_ids}; "
                f"known: {sorted(KNOWN_UK_NATIONALS_BY_ID)}"
            )
        requested_ids = set(deduped_ids)

    if years is not None:
        if not years:
            raise ValueError("years cannot be empty")
        deduped_years: list[int] = []
        seen_years: set[int] = set()
        for raw_year in years:
            if isinstance(raw_year, bool) or not isinstance(raw_year, int):
                raise ValueError(f"invalid year: {raw_year!r}")
            if raw_year not in seen_years:
                seen_years.add(raw_year)
                deduped_years.append(raw_year)
        unknown_years = [
            yr for yr in deduped_years if yr not in KNOWN_UK_NATIONALS_BY_YEAR
        ]
        if unknown_years:
            raise ValueError(
                f"Unknown UK Nationals year(s): {unknown_years}; "
                f"known: {sorted(KNOWN_UK_NATIONALS_BY_YEAR)}"
            )
        requested_years = set(deduped_years)

    selected = [
        target
        for target in KNOWN_UK_NATIONALS_EVENTS
        if (requested_ids is None or target.event_id in requested_ids)
        and (requested_years is None or target.event_year in requested_years)
    ]
    if (requested_ids is not None or requested_years is not None) and not selected:
        raise ValueError(
            "No UK Nationals targets matched the combined "
            "--event-ids and --years filters"
        )
    return selected


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-uk-nationals-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Register curated English Senior National Championships EventIds "
            "into ingest_uk.nationals_event_targets."
        )
    )
    parser.add_argument(
        "--event-ids",
        nargs="+",
        type=parse_nationals_event_id_arg,
        default=None,
        help="Optional explicit English Nationals EventIds (e.g. 6002 6014).",
    )
    parser.add_argument(
        "--years",
        nargs="+",
        type=parse_nationals_year_arg,
        default=None,
        help="Optional explicit championship years (e.g. 2022 2026).",
    )
    args = parser.parse_args(argv)
    configure_logging()

    try:
        targets = select_nationals_targets(
            event_ids=args.event_ids,
            years=args.years,
        )
        with get_connection(autocommit=True) as connection:
            landed = land_nationals_event_targets(connection, targets)
    except ValueError as error:
        logger.error("uk_nationals_discover_failed", extra={"error": str(error)})
        print(f"UK Nationals discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Registered {landed:,} UK Nationals {plural(landed, 'event')} -> "
        "ingest_uk.nationals_event_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
