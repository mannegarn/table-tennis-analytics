"""Full WTT player directory into ``ingest_wtt.player_directory_raw``.

Uses the shared chunked collector loop (:mod:`tt_stats.core.collector`) with
pages as units (1,000 players per page, 10 pages per DB transaction by default).
Eligibility is derived in ``ingest_wtt.player_directory_pending`` (ADR 0005):
a full sync runs when the table is empty, incomplete, or has not completed since
Monday 00:00 UTC of the current week. Pass ``--force`` to refresh any day, or
``--pages`` to fetch explicit page numbers.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import (
    add_queue_arguments,
    chunk_count,
    progress_message,
    quiet_http_logs,
    report_collect_run,
    run_with_progress,
    validate_queue_arguments,
)
from tt_stats.core.clients.wtt_api import WttClient
from tt_stats.core.clients.wtt_routes import DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE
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
    ENDPOINT_WTT_PLAYER_DIRECTORY,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    RunRecord,
    record_run,
    record_runs,
    safe_record_run,
)
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.players.land import land_player_directory_chunk

logger = get_logger(__name__)

DEFAULT_DIRECTORY_CHUNK_SIZE = 10
DEFAULT_INITIAL_PAGE_ESTIMATE = 60
MAX_DIRECTORY_PAGES = 500
FULL_SYNC_ENTITY_KEY = "full_sync"

_PENDING_SYNC_SQL = """
SELECT reason, existing_players, last_full_sync_at
FROM ingest_wtt.player_directory_pending
LIMIT 1;
"""

_EXISTING_COUNT_SQL = """
SELECT COUNT(*)::bigint AS existing_players
FROM ingest_wtt.player_directory_raw;
"""


@dataclass(frozen=True, slots=True)
class PendingDirectorySync:
    """One row from ``ingest_wtt.player_directory_pending``."""

    reason: str
    existing_players: int
    last_full_sync_at: datetime | None


def pending_directory_sync(
    connection: Connection[Any],
) -> PendingDirectorySync | None:
    """Return pending sync metadata when due, or ``None`` when fresh this week."""
    row = connection.execute(_PENDING_SYNC_SQL).fetchone()
    if row is None:
        return None
    return PendingDirectorySync(
        reason=str(row["reason"]),
        existing_players=int(row["existing_players"]),
        last_full_sync_at=row["last_full_sync_at"],
    )


def existing_directory_player_count(connection: Connection[Any]) -> int:
    """Return the current row count in ``ingest_wtt.player_directory_raw``."""
    row = connection.execute(_EXISTING_COUNT_SQL).fetchone()
    return int(row["existing_players"]) if row is not None else 0


def check_payload(page: int, payload: object) -> Checked:
    """Check one paged ``/Players/GetPlayers`` envelope and validate player IDs."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a player directory envelope object, got {type(payload).__name__}"
        )

    result = payload.get("Result")
    if result is None:
        return Checked(0)

    rows = object_rows(result, what="players in Result")
    problems: list[str] = []
    for index, row in enumerate(rows):
        raw_id = str(row.get("IttfId") or "").strip()
        if not (raw_id.isascii() and raw_id.isdigit()) or int(raw_id) <= 0:
            problems.append(f"page {page} row {index} has invalid IttfId {raw_id!r}")

    error = rows_error(problems)
    return Checked(0 if error is not None else len(rows), error=error)


PLAYER_DIRECTORY = Endpoint[int](
    name="player_directory",
    endpoint=ENDPOINT_WTT_PLAYER_DIRECTORY,
    unit="page",
    found_label="players",
    fetch=WttClient.fetch_player_directory_page,
    check=check_payload,
    raw_table="ingest_wtt.player_directory_raw",
    entity_key=lambda page: f"page:{page}",
)


async def collect_directory_pages(
    *,
    client: WttClient,
    chunk_size: int = DEFAULT_DIRECTORY_CHUNK_SIZE,
    page_size: int = DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE,
    pages: Sequence[int] | None = None,
    limit: int | None = None,
    reason: str | None = None,
    land_chunk: (
        Callable[[Sequence[tuple[FetchSummary[int], Any]]], Sequence[int] | None] | None
    ) = None,
    record: Callable[[Sequence[RunRecord]], None] | None = None,
    progress: Callable[[FetchSummary[int]], None] | None = None,
    max_pages: int = MAX_DIRECTORY_PAGES,
) -> tuple[list[FetchSummary[int]], bool]:
    """Fetch player directory pages via the shared chunked collector loop.

    When ``pages`` is given, only those pages are fetched. Otherwise pages are
    fetched in waves of ``chunk_size`` starting at page 1 until a page returns
    fewer than ``page_size`` players (end of directory), ``limit`` is reached,
    or an entire wave fails.

    Returns ``(summaries, reached_end)``.
    """
    endpoint = (
        PLAYER_DIRECTORY
        if page_size == DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE
        else replace(
            PLAYER_DIRECTORY,
            fetch=lambda c, p: c.fetch_player_directory_page(p, page_size=page_size),
        )
    )

    if pages is not None:
        target_pages = list(pages)[:limit]
        results = await collect(
            endpoint,
            target_pages,
            client=client,
            land_chunk=land_chunk,
            record=record,
            progress=progress,
            chunk_size=chunk_size,
            reasons=None,
        )
        return results, False

    all_results: list[FetchSummary[int]] = []
    reached_end = False
    wave_start = 1
    cap = min(limit, max_pages) if limit is not None else max_pages

    while wave_start <= cap:
        wave_len = min(chunk_size, cap - wave_start + 1)
        wave_pages = list(range(wave_start, wave_start + wave_len))
        wave_reasons = dict.fromkeys(wave_pages, reason) if reason else None
        wave_results = await collect(
            endpoint,
            wave_pages,
            client=client,
            land_chunk=land_chunk,
            record=record,
            progress=progress,
            chunk_size=chunk_size,
            reasons=wave_reasons,
        )
        all_results.extend(wave_results)

        if any(
            summary.error is None and summary.received_count < page_size
            for summary in wave_results
        ):
            reached_end = True
            break
        if all(summary.error is not None for summary in wave_results):
            break

        wave_start += wave_len

    return all_results, reached_end


def _record_full_sync_outcome(
    connection: Connection[Any],
    *,
    started_at: datetime,
    results: Sequence[FetchSummary[int]],
    reached_end: bool,
) -> bool:
    """Write the weekly sentinel row into ``ingest_wtt.ingest_runs``.

    Returns True when the full sync succeeded, False otherwise.
    """
    failed = sum(1 for summary in results if summary.error is not None)
    total_players = sum(
        summary.received_count for summary in results if summary.error is None
    )
    succeeded = reached_end and failed == 0 and total_players > 0

    if succeeded:
        record = RunRecord(
            endpoint=ENDPOINT_WTT_PLAYER_DIRECTORY,
            entity_key=FULL_SYNC_ENTITY_KEY,
            status=STATUS_SUCCEEDED,
            started_at=started_at,
            http_status=200,
            received_count=total_players,
        )
    else:
        if failed > 0:
            err = f"full sync incomplete: {failed} page(s) failed"
        elif not reached_end:
            err = "full sync incomplete: end of directory was not reached"
        else:
            err = "full sync incomplete: directory returned 0 players"
        record = RunRecord(
            endpoint=ENDPOINT_WTT_PLAYER_DIRECTORY,
            entity_key=FULL_SYNC_ENTITY_KEY,
            status=STATUS_FAILED,
            started_at=started_at,
            received_count=total_players,
            error=err,
        )

    safe_record_run(partial(record_run, connection, schema="ingest_wtt"), record)
    return succeeded


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-player-directory-collect``."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch the full WTT player directory into ingest_wtt.player_directory_raw "
            "in chunked pages (weekly Monday-reset cadence by default)."
        )
    )
    parser.add_argument(
        "--pages",
        dest="pages",
        nargs="+",
        type=int,
        default=None,
        help="Explicit 1-based page numbers to fetch, bypassing the weekly check.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run a full directory sync even if already synced this week.",
    )
    add_queue_arguments(parser, unit=PLAYER_DIRECTORY.unit)
    args = parser.parse_args(argv)
    validate_queue_arguments(parser, args)
    if args.pages is not None and any(page < 1 for page in args.pages):
        parser.error("--pages values must be at least 1")

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    chunk_size: int = args.chunk_size or DEFAULT_DIRECTORY_CHUNK_SIZE
    started_at = datetime.now(tz=UTC)
    page_size = DEFAULT_WTT_PLAYER_DIRECTORY_PAGE_SIZE
    is_full_sync = args.pages is None and args.limit is None

    with get_connection(autocommit=True) as connection:
        reason: str | None = None
        existing_players = 0
        if args.pages is None:
            pending = pending_directory_sync(connection)
            if pending is None and not args.force:
                logger.info("player_directory_nothing_pending")
                print(  # noqa: T201
                    "Nothing pending: player directory is already up to date "
                    "for this week."
                )
                return 0
            if pending is not None:
                reason = pending.reason
                existing_players = pending.existing_players
            else:
                reason = "force"
                existing_players = existing_directory_player_count(connection)

        if args.pages is not None:
            target_pages = list(args.pages)[: args.limit]
            estimated_total = len(target_pages)
            reasons_map: dict[int, str] | None = None
        else:
            estimated_total = (
                args.limit
                if args.limit is not None
                else (
                    max(chunk_size, chunk_count(existing_players, page_size))
                    if existing_players > 0
                    else DEFAULT_INITIAL_PAGE_ESTIMATE
                )
            )
            reasons_map = (
                dict.fromkeys(range(1, estimated_total + 1), reason) if reason else None
            )

        logger.info(
            "player_directory_started",
            extra={
                "reason": reason or "manual",
                "chunk_size": chunk_size,
                "estimated_pages": estimated_total,
                "concurrency": settings.wtt_max_concurrent_requests,
            },
        )

        reached_end_box = [False]

        async def run(
            advance: Callable[[FetchSummary[int]], None],
        ) -> list[FetchSummary[int]]:
            async with WttClient() as client:
                summaries, reached_end = await collect_directory_pages(
                    client=client,
                    chunk_size=chunk_size,
                    page_size=page_size,
                    pages=args.pages,
                    limit=args.limit,
                    reason=reason,
                    land_chunk=partial(land_player_directory_chunk, connection),
                    record=partial(record_runs, connection, schema="ingest_wtt"),
                    progress=advance,
                )
                reached_end_box[0] = reached_end
                return summaries

        results = run_with_progress(
            estimated_total,
            description="Collecting player directory",
            unit=PLAYER_DIRECTORY.unit,
            chunk_size=chunk_size,
            settings=settings,
            message=lambda summary: progress_message(
                summary,
                key=f"page={summary.key}",
                count_label=PLAYER_DIRECTORY.found_label,
            ),
            run=run,
            reasons=reasons_map,
            concurrency=settings.wtt_max_concurrent_requests,
        )

        full_sync_ok = True
        if is_full_sync:
            full_sync_ok = _record_full_sync_outcome(
                connection,
                started_at=started_at,
                results=results,
                reached_end=reached_end_box[0],
            )

    chunks_total = chunk_count(len(results), chunk_size) if results else 0
    rc = report_collect_run(
        results,
        started_at=started_at,
        chunks_total=chunks_total,
        event=PLAYER_DIRECTORY.name,
        unit=PLAYER_DIRECTORY.unit,
        found_label=PLAYER_DIRECTORY.found_label,
        raw_table=PLAYER_DIRECTORY.raw_table,
    )
    return rc if full_sync_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
