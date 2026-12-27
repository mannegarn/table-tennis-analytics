"""Collect pending Multisport Wikipedia pages into ``ingest_multisport.pages_raw``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import (
    chunk_count,
    progress_message,
    quiet_http_logs,
    report_collect_run,
    run_with_progress,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.multisport_api import MultisportClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    FetchSummary,
    PayloadShapeError,
    collect,
    object_rows,
    rows_error,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.ingest_runs import (
    ENDPOINT_MULTISPORT_WIKI_PAGE,
    record_runs,
)
from tt_stats.core.logging_config import configure_logging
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
from tt_stats.multisport.wikitext import (
    PARSER_VERSION,
    extract_linked_titles,
    parse_page_wikitext,
)

if TYPE_CHECKING:
    from psycopg import Connection

_PENDING_PAGES_SQL = """
SELECT
    p.page_key,
    p.event_key,
    p.lang,
    p.page_title,
    p.page_role,
    p.reason
FROM ingest_multisport.pages_pending AS p
WHERE (%(event_keys)s::text[] IS NULL OR p.event_key = ANY(%(event_keys)s::text[]))
  AND (%(page_keys)s::text[] IS NULL OR p.page_key = ANY(%(page_keys)s::text[]))
ORDER BY p.page_key ASC;
"""

_FORCE_PAGES_SQL = """
SELECT
    t.page_key,
    t.event_key,
    t.lang,
    t.page_title,
    t.page_role
FROM ingest_multisport.event_targets AS t
WHERE t.is_active
  AND t.superseded_by IS NULL
  AND (%(event_keys)s::text[] IS NULL OR t.event_key = ANY(%(event_keys)s::text[]))
  AND (%(page_keys)s::text[] IS NULL OR t.page_key = ANY(%(page_keys)s::text[]))
ORDER BY t.page_key ASC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def _row_to_key(row: MappingRow) -> MultisportPageKey:
    return MultisportPageKey(
        page_key=str(row["page_key"]),
        event_key=str(row["event_key"]),
        lang=str(row["lang"]),
        page_title=str(row["page_title"]),
        page_role=str(row["page_role"]),
    )


type MappingRow = dict[str, Any]


def pending_pages(
    connection: Connection[Any],
    *,
    event_keys: Sequence[str] | None = None,
    page_keys: Sequence[str] | None = None,
    limit: int | None = None,
    force: bool = False,
) -> list[tuple[MultisportPageKey, str | None]]:
    """Return ``(MultisportPageKey, reason)`` pairs pending collection."""
    validated_limit = _validate_optional_limit(limit)
    params = {
        "event_keys": list(event_keys) if event_keys is not None else None,
        "page_keys": list(page_keys) if page_keys is not None else None,
    }
    if force:
        rows = connection.execute(_FORCE_PAGES_SQL, params).fetchall()
        queue: list[tuple[MultisportPageKey, str | None]] = [
            (_row_to_key(row), None) for row in rows
        ]
    else:
        rows = connection.execute(_PENDING_PAGES_SQL, params).fetchall()
        queue = [(_row_to_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


async def _fetch_page(
    client: MultisportClient,
    key: MultisportPageKey,
) -> ApiResponse:
    spec = PAGE_SPECS_BY_KEY.get(key.page_key)
    if spec is None:
        raise ApiPayloadError(
            f"Unknown page_key {key.page_key!r} not present in MULTISPORT_PAGE_CATALOG"
        )

    wiki_resp = await client.fetch_page_wikitext(key.lang, key.page_title)
    linked_titles = extract_linked_titles(wiki_resp.wikitext)
    resolutions = await client.resolve_titles(key.lang, linked_titles)

    try:
        parsed = parse_page_wikitext(
            spec,
            wiki_resp.wikitext,
            redirect_map=resolutions.redirect_map,
            disambiguation_titles=resolutions.disambiguation_titles,
        )
    except ValueError as error:
        raise ApiPayloadError(
            f"Failed parsing wikitext for {key.page_key!r}: {error}",
            status_code=wiki_resp.http_status,
        ) from error

    if not isinstance(parsed, dict):
        raise ApiPayloadError(
            f"parse_page_wikitext returned {type(parsed).__name__}, expected dict",
            status_code=wiki_resp.http_status,
        )

    raw_diagnostics = parsed.get("diagnostics")
    diagnostics = raw_diagnostics if isinstance(raw_diagnostics, dict) else {}
    parser_version = str(parsed.get("parser_version") or PARSER_VERSION)

    landing_payload = MultisportPageLandingPayload(
        page_id=wiki_resp.page_id,
        revid=wiki_resp.revid,
        canonical_title=wiki_resp.canonical_title,
        raw_wikitext=wiki_resp.wikitext,
        title_resolutions=resolutions.to_dict(),
        parsed_payload=parsed,
        diagnostics=diagnostics,
        parser_version=parser_version,
    )
    return ApiResponse(
        status_code=wiki_resp.http_status,
        content=wiki_resp.content,
        data=landing_payload,
    )


def check_page_payload(key: MultisportPageKey, payload: object) -> Checked:
    """Validate one parsed Multisport page bundle before landing."""
    if not isinstance(payload, MultisportPageLandingPayload):
        raise PayloadShapeError(
            f"expected MultisportPageLandingPayload, got {type(payload).__name__}"
        )

    problems: list[str] = []
    if not payload.raw_wikitext.strip():
        problems.append("raw_wikitext is empty")

    parsed = payload.parsed_payload
    if not isinstance(parsed, dict):
        raise PayloadShapeError(
            f"expected parsed_payload dict, got {type(parsed).__name__}"
        )

    if parsed.get("page_key") != key.page_key:
        problems.append(
            f"parsed page_key {parsed.get('page_key')!r} != expected {key.page_key!r}"
        )
    if parsed.get("event_key") != key.event_key:
        problems.append(
            f"parsed event_key {parsed.get('event_key')!r} "
            f"!= expected {key.event_key!r}"
        )

    matches = object_rows(parsed.get("matches"), what="multisport matches")
    if len(matches) == 0:
        problems.append(f"page {key.page_key!r} parsed 0 matches")

    diagnostics = payload.diagnostics
    if not isinstance(diagnostics, dict):
        problems.append("diagnostics is not a dict")
    else:
        unparsed = diagnostics.get("unparsed_blocks")
        if not isinstance(unparsed, list):
            problems.append("diagnostics.unparsed_blocks must be a list")
        elif len(unparsed) > 0:
            problems.append(
                f"diagnostics.unparsed_blocks is non-empty ({len(unparsed)} blocks)"
            )

    return Checked(len(matches), error=rows_error(problems))


MULTISPORT_PAGES = Endpoint[MultisportPageKey, MultisportClient](
    name="multisport_pages",
    endpoint=ENDPOINT_MULTISPORT_WIKI_PAGE,
    unit="page",
    found_label="matches",
    fetch=_fetch_page,
    check=check_page_payload,
    raw_table="ingest_multisport.pages_raw",
    entity_key=lambda key: key.page_key,
)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-multisport-pages-collect``."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch pending Multisport Games Wikipedia pages into "
            "ingest_multisport.pages_raw."
        )
    )
    parser.add_argument(
        "--events",
        nargs="+",
        type=parse_multisport_key_arg,
        default=None,
        help="Optional explicit event_key values to collect.",
    )
    parser.add_argument(
        "--pages",
        nargs="+",
        type=parse_multisport_key_arg,
        default=None,
        help="Optional explicit page_key values to collect.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of pending pages to fetch.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass pages_pending and re-fetch active target pages even if landed.",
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
    settings = get_settings()
    quiet_http_logs(settings)

    with get_connection(autocommit=True) as connection:
        queue = pending_pages(
            connection,
            event_keys=args.events,
            page_keys=args.pages,
            limit=args.limit,
            force=args.force,
        )
        if not queue:
            print("Nothing pending in ingest_multisport.pages_pending.")  # noqa: T201
            return 0

        keys = [key for key, _ in queue]
        reasons: dict[MultisportPageKey, str] = {
            key: reason for key, reason in queue if reason is not None
        }
        land_fn = partial(land_pages_chunk, connection)
        record_fn = partial(record_runs, connection, schema="ingest_multisport")
        started_at = datetime.now(tz=UTC)
        chunks_total = chunk_count(len(keys), settings.chunk_size)

        async def _run(progress: Any) -> list[FetchSummary[MultisportPageKey]]:
            async with MultisportClient(settings=settings) as client:
                return await collect(
                    MULTISPORT_PAGES,
                    keys,
                    client=client,
                    land_chunk=land_fn,
                    record=record_fn,
                    progress=progress,
                    reasons=reasons or None,
                    chunk_size=settings.chunk_size,
                )

        summaries = run_with_progress(
            len(keys),
            description="Collecting multisport pages",
            unit=MULTISPORT_PAGES.unit,
            chunk_size=settings.chunk_size,
            settings=settings,
            message=lambda s: progress_message(
                s,
                key=MULTISPORT_PAGES.entity_key(s.key),
                count_label=MULTISPORT_PAGES.found_label,
            ),
            run=_run,
            reasons=reasons or None,
            concurrency=settings.multisport_max_concurrent_requests,
        )
        return report_collect_run(
            summaries,
            started_at=started_at,
            chunks_total=chunks_total,
            event=MULTISPORT_PAGES.name,
            unit=MULTISPORT_PAGES.unit,
            found_label=MULTISPORT_PAGES.found_label,
            raw_table=MULTISPORT_PAGES.raw_table,
        )


if __name__ == "__main__":
    raise SystemExit(main())
