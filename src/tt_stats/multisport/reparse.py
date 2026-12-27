"""Offline reparser for already-landed ``ingest_multisport.pages_raw`` rows.

Re-runs ``parse_page_wikitext`` strictly from stored ``raw_wikitext`` and
``title_resolutions`` with zero network calls. Refuses to overwrite any row if
the reparse yields 0 matches, empty wikitext, or non-empty ``unparsed_blocks``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.multisport_api import TitleResolutions
from tt_stats.core.collector import FetchSummary
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.multisport.catalog import PAGE_SPECS_BY_KEY
from tt_stats.multisport.discover import (
    parse_multisport_key_arg,
    select_catalog_targets,
)
from tt_stats.multisport.land import (
    MultisportPageKey,
    MultisportPageLandingPayload,
    land_pages_chunk,
)
from tt_stats.multisport.wikitext import PARSER_VERSION, parse_page_wikitext

if TYPE_CHECKING:
    from psycopg import Connection

logger = get_logger(__name__)

_LANDED_PAGES_SQL = """
SELECT
    r.page_key,
    r.event_key,
    r.lang,
    r.page_id,
    r.revid,
    r.canonical_title,
    r.raw_wikitext,
    r.title_resolutions,
    r.http_status,
    r.received_count,
    r.payload_sha256,
    r.fetched_at
FROM ingest_multisport.pages_raw AS r
WHERE (%(event_keys)s::text[] IS NULL OR r.event_key = ANY(%(event_keys)s::text[]))
  AND (%(page_keys)s::text[] IS NULL OR r.page_key = ANY(%(page_keys)s::text[]))
ORDER BY r.page_key ASC;
"""


@dataclass(frozen=True, slots=True)
class ReparseOutcome:
    """Summary counters from one offline reparse invocation."""

    total: int
    updated: int
    skipped_or_failed: int
    failures: tuple[str, ...]


def reparse_landed_pages(
    connection: Connection[Any],
    *,
    event_keys: Sequence[str] | None = None,
    page_keys: Sequence[str] | None = None,
    limit: int | None = None,
) -> ReparseOutcome:
    """Reparse landed ``pages_raw`` rows offline without any HTTP traffic."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")

    params = {
        "event_keys": list(event_keys) if event_keys is not None else None,
        "page_keys": list(page_keys) if page_keys is not None else None,
    }
    rows = connection.execute(_LANDED_PAGES_SQL, params).fetchall()
    if limit is not None:
        rows = rows[:limit]

    to_land: list[
        tuple[FetchSummary[MultisportPageKey], MultisportPageLandingPayload]
    ] = []
    failures: list[str] = []

    for row in rows:
        page_key = str(row["page_key"])
        spec = PAGE_SPECS_BY_KEY.get(page_key)
        if spec is None:
            msg = f"{page_key}: missing from MULTISPORT_PAGE_CATALOG"
            logger.error(
                "multisport_reparse_missing_spec", extra={"page_key": page_key}
            )
            failures.append(msg)
            continue

        raw_wikitext = row["raw_wikitext"]
        if not isinstance(raw_wikitext, str) or not raw_wikitext.strip():
            msg = f"{page_key}: stored raw_wikitext is empty; refusing overwrite"
            logger.error(
                "multisport_reparse_empty_wikitext", extra={"page_key": page_key}
            )
            failures.append(msg)
            continue

        try:
            resolutions = TitleResolutions.from_dict(row["title_resolutions"])
            parsed = parse_page_wikitext(
                spec,
                raw_wikitext,
                redirect_map=resolutions.redirect_map,
                disambiguation_titles=resolutions.disambiguation_titles,
            )
        except Exception as error:
            msg = f"{page_key}: parse failed: {error}"
            logger.error(
                "multisport_reparse_error",
                extra={"page_key": page_key, "error": str(error)},
            )
            failures.append(msg)
            continue

        matches = parsed.get("matches") if isinstance(parsed, dict) else None
        if not isinstance(matches, list) or len(matches) == 0:
            msg = f"{page_key}: reparse produced 0 matches; refusing overwrite"
            logger.warning(
                "multisport_reparse_zero_matches_refused",
                extra={"page_key": page_key},
            )
            failures.append(msg)
            continue

        raw_diagnostics = parsed.get("diagnostics")
        diagnostics = raw_diagnostics if isinstance(raw_diagnostics, dict) else {}
        unparsed = diagnostics.get("unparsed_blocks")
        if not isinstance(unparsed, list) or len(unparsed) > 0:
            msg = (
                f"{page_key}: reparse left unparsed_blocks "
                f"({unparsed!r}); refusing overwrite"
            )
            logger.warning(
                "multisport_reparse_unparsed_blocks_refused",
                extra={"page_key": page_key},
            )
            failures.append(msg)
            continue

        key = MultisportPageKey(
            page_key=page_key,
            event_key=str(row["event_key"]),
            lang=str(row["lang"]),
            page_title=spec.page_title,
            page_role=spec.page_role,
        )
        summary = FetchSummary(
            key=key,
            status_code=int(row["http_status"]),
            received_count=len(matches),
            payload_sha256=str(row["payload_sha256"]),
            fetched_at=row["fetched_at"],
            error=None,
            reason="reparse",
        )
        payload = MultisportPageLandingPayload(
            page_id=int(row["page_id"]),
            revid=int(row["revid"]),
            canonical_title=str(row["canonical_title"]),
            raw_wikitext=raw_wikitext,
            title_resolutions=resolutions.to_dict(),
            parsed_payload=parsed,
            diagnostics=diagnostics,
            parser_version=str(parsed.get("parser_version") or PARSER_VERSION),
        )
        to_land.append((summary, payload))

    blocked = land_pages_chunk(connection, to_land) if to_land else []
    for key in blocked:
        failures.append(f"{key.page_key}: overwrite guard blocked reparse landing")

    updated = len(to_land) - len(blocked)
    return ReparseOutcome(
        total=len(rows),
        updated=updated,
        skipped_or_failed=len(failures),
        failures=tuple(failures),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-multisport-reparse``."""
    parser = argparse.ArgumentParser(
        description=(
            "Offline re-parse already-landed Multisport Wikipedia pages from "
            "stored raw_wikitext and title_resolutions (zero network calls)."
        )
    )
    parser.add_argument(
        "--events",
        nargs="+",
        type=parse_multisport_key_arg,
        default=None,
        help="Optional explicit event_key values to reparse.",
    )
    parser.add_argument(
        "--pages",
        nargs="+",
        type=parse_multisport_key_arg,
        default=None,
        help="Optional explicit page_key values to reparse.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of landed pages to reparse.",
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        print("error: --limit must be a positive integer", file=sys.stderr)  # noqa: T201
        return 2

    if args.events is not None or args.pages is not None:
        try:
            select_catalog_targets(event_keys=args.events, page_keys=args.pages)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)  # noqa: T201
            return 2

    configure_logging()

    with get_connection(autocommit=True) as connection:
        outcome = reparse_landed_pages(
            connection,
            event_keys=args.events,
            page_keys=args.pages,
            limit=args.limit,
        )

    if outcome.total == 0:
        print("No landed rows matched in ingest_multisport.pages_raw.")  # noqa: T201
        return 0

    print(  # noqa: T201
        f"Multisport reparse complete: {outcome.updated}/{outcome.total} "
        f"{plural(outcome.total, 'page')} updated, "
        f"{outcome.skipped_or_failed} refused/failed."
    )
    for detail in outcome.failures:
        print(f"  - {detail}", file=sys.stderr)  # noqa: T201
    return 1 if outcome.skipped_or_failed > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
