"""Collect Omnipong ``t=112`` senior singles draws into ``ingest_usa.draws_raw``."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from tt_stats.core.cli import (
    add_queue_arguments,
    chunk_count,
    progress_message,
    quiet_http_logs,
    report_collect_run,
    run_with_progress,
    validate_queue_arguments,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.usa_api import UsaClient
from tt_stats.core.clients.usa_routes import (
    DEFAULT_USA_MAX_CONCURRENT_REQUESTS,
    validate_usa_category,
)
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
from tt_stats.core.ingest_runs import record_runs
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.usa.discover import (
    check_known_tournament_ids,
    parse_tournament_id_arg,
    validate_optional_limit,
)
from tt_stats.usa.land import (
    ENDPOINT_USA_DRAW,
    DrawKey,
    land_draws_chunk,
)
from tt_stats.usa.parse import count_finished_matches, parse_draw_page

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from psycopg import Connection

logger = get_logger(__name__)

_MAX_STAGE_DISCOVERY_PASSES = 3

_PENDING_DRAWS_SQL = """
SELECT
    p.tournament_id,
    p.ev,
    p.st,
    p.dv,
    p.category,
    p.event_label,
    GREATEST(p.start_date, p.end_date) AS effective_end_date,
    p.reason
FROM ingest_usa.draws_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'post_event_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        ELSE 3
    END,
    p.event_year DESC,
    p.tournament_id DESC,
    p.stage_order ASC,
    p.category ASC,
    p.ev ASC,
    p.st ASC;
"""

_EXPLICIT_TOURNAMENT_DRAWS_SQL = """
SELECT
    dt.tournament_id,
    dt.ev,
    dt.st,
    dt.dv,
    dt.category,
    dt.event_label,
    GREATEST(t.start_date, t.end_date) AS effective_end_date
FROM ingest_usa.draw_targets AS dt
INNER JOIN ingest_usa.tournament_targets AS t
    ON t.tournament_id = dt.tournament_id
WHERE dt.tournament_id = ANY(%(ids)s::integer[])
ORDER BY
    t.event_year DESC,
    dt.tournament_id DESC,
    dt.stage_order ASC,
    dt.category ASC,
    dt.ev ASC,
    dt.st ASC;
"""


def _row_to_draw_key(row: dict[str, Any]) -> DrawKey:
    return DrawKey(
        tournament_id=int(row["tournament_id"]),
        ev=int(row["ev"]),
        st=int(row["st"]),
        category=validate_usa_category(str(row["category"])),
        dv=int(row["dv"]),
        event_label=str(row["event_label"]),
        effective_end_date=row["effective_end_date"],
    )


def pending_draws(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[DrawKey, str]]:
    """Return ``(DrawKey, reason)`` pairs pending ``t=112`` draw fetches."""
    validated_limit = validate_optional_limit(limit)
    rows = connection.execute(_PENDING_DRAWS_SQL).fetchall()
    queue = [(_row_to_draw_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def explicit_tournament_draws(
    connection: Connection[Any],
    tournament_ids: Sequence[int],
) -> list[tuple[DrawKey, str | None]]:
    """Return all known ``draw_targets`` rows for explicit tournament IDs."""
    requested = check_known_tournament_ids(connection, tournament_ids)
    rows = connection.execute(
        _EXPLICIT_TOURNAMENT_DRAWS_SQL,
        {"ids": requested},
    ).fetchall()
    return [(_row_to_draw_key(row), None) for row in rows]


async def _fetch_draw(
    client: UsaClient,
    key: DrawKey,
) -> ApiResponse:
    response = await client.fetch_draw(
        key.tournament_id,
        key.ev,
        key.st,
        dv=key.dv,
    )
    try:
        parsed = parse_draw_page(
            response.data,
            tournament_id=key.tournament_id,
            ev=key.ev,
            st=key.st,
            category=key.category,
        )
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_payload(key: DrawKey, payload: object) -> Checked:
    """Validate one parsed Omnipong ``t=112`` draw payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed draw JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    for field_name, expected in (
        ("tournament_id", key.tournament_id),
        ("ev", key.ev),
        ("st", key.st),
    ):
        actual = payload.get(field_name)
        if (
            isinstance(actual, bool)
            or not isinstance(actual, int)
            or actual != expected
        ):
            problems.append(
                f"{field_name} {actual!r} does not match expected {expected}"
            )
    if payload.get("category") != key.category:
        problems.append(
            f"category {payload.get('category')!r} does not match "
            f"expected {key.category!r}"
        )

    stage_type = payload.get("stage_type")
    if stage_type not in {"rr", "ko", "empty"}:
        problems.append(f"invalid stage_type {stage_type!r}")

    matches = object_rows(payload.get("matches"), what="draw matches")
    finished_count = count_finished_matches(matches)

    if (
        finished_count == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed tournament {key.tournament_id} draw ev={key.ev} st={key.st} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 finished matches "
            f"(total slots={len(matches)})"
        )

    seen_match_keys: set[str] = set()
    for idx, match in enumerate(matches):
        mk = match.get("match_key")
        if not isinstance(mk, str) or not mk.strip():
            problems.append(f"match[{idx}] missing match_key")
        elif mk in seen_match_keys:
            problems.append(f"duplicate match_key {mk!r}")
        else:
            seen_match_keys.add(mk)
        if match.get("category") != key.category:
            problems.append(
                f"match[{idx}] category {match.get('category')!r} disagrees "
                f"with {key.category!r}"
            )

    return Checked(
        len(matches),
        error=rows_error(problems),
        facts={"finished_matches": finished_count, "stage_type": stage_type},
    )


DRAWS = Endpoint[DrawKey, UsaClient](
    name="usa_draws",
    endpoint=ENDPOINT_USA_DRAW,
    unit="draw",
    found_label="matches",
    fetch=_fetch_draw,
    check=check_payload,
    raw_table="ingest_usa.draws_raw",
    entity_key=lambda key: f"{key.tournament_id}:{key.ev}:{key.st}",
)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-usa-draws-collect``.

    Runs up to three passes so follow-up stage buttons discovered from Stage 1
    draws (for example Stage 2 knockout ``st=1001``) are collected in the same
    invocation without requiring a manual second command.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Fetch pending Omnipong t=112 senior singles draws (Stage 1 RR and "
            "Stage 2 KO) into ingest_usa.draws_raw."
        )
    )
    parser.add_argument(
        "--tournaments",
        dest="ids",
        nargs="+",
        type=parse_tournament_id_arg,
        default=None,
        help=(
            "Explicit discovered Omnipong tournament r= IDs (e.g. 4625 3912), "
            "bypassing the pending view."
        ),
    )
    add_queue_arguments(parser, unit=DRAWS.unit)
    args = parser.parse_args(argv)
    validate_queue_arguments(parser, args)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    chunk_size: int = args.chunk_size or settings.chunk_size
    effective_concurrency = getattr(
        settings,
        "usa_max_concurrent_requests",
        DEFAULT_USA_MAX_CONCURRENT_REQUESTS,
    )
    started_at = datetime.now(tz=UTC)
    all_results: list[FetchSummary[DrawKey]] = []
    attempted_keys: set[tuple[int, int, int]] = set()
    remaining_limit: int | None = args.limit
    total_chunks = 0

    with get_connection(autocommit=True) as connection:
        for pass_index in range(1, _MAX_STAGE_DISCOVERY_PASSES + 1):
            if remaining_limit is not None and remaining_limit <= 0:
                break

            if args.ids is None:
                queued: Sequence[tuple[DrawKey, str | None]] = pending_draws(connection)
            else:
                queued = explicit_tournament_draws(connection, args.ids)

            fresh = [
                (key, reason)
                for key, reason in queued
                if (key.tournament_id, key.ev, key.st) not in attempted_keys
            ]
            if remaining_limit is not None:
                fresh = fresh[:remaining_limit]

            if not fresh:
                break

            keys = [key for key, _ in fresh]
            reasons = {key: reason for key, reason in fresh if reason is not None}
            for key in keys:
                attempted_keys.add((key.tournament_id, key.ev, key.st))
            if remaining_limit is not None:
                remaining_limit -= len(keys)

            pass_chunks = chunk_count(len(keys), chunk_size)
            total_chunks += pass_chunks
            logger.info(
                "usa_draws_queue",
                extra={
                    "pass": pass_index,
                    "draws": len(keys),
                    "reasons": dict(Counter(reason or "manual" for _, reason in fresh)),
                    "concurrency": effective_concurrency,
                },
            )

            async def _run_pass(
                advance: Callable[[FetchSummary[DrawKey]], None],
                *,
                pass_keys: list[DrawKey] = keys,
                pass_reasons: dict[DrawKey, str] = reasons,
            ) -> list[FetchSummary[DrawKey]]:
                async with UsaClient() as client:
                    return await collect(
                        DRAWS,
                        pass_keys,
                        client=client,
                        land_chunk=partial(land_draws_chunk, connection),
                        record=partial(record_runs, connection, schema="ingest_usa"),
                        progress=advance,
                        chunk_size=chunk_size,
                        reasons=pass_reasons or None,
                    )

            pass_results = run_with_progress(
                len(keys),
                description=f"Collecting usa draws (pass {pass_index})",
                unit=DRAWS.unit,
                chunk_size=chunk_size,
                settings=settings,
                message=lambda summary: progress_message(
                    summary,
                    key=f"{DRAWS.unit}={DRAWS.entity_key(summary.key)}",
                    count_label=DRAWS.found_label,
                ),
                run=_run_pass,
                reasons=reasons or None,
                concurrency=effective_concurrency,
            )
            all_results.extend(pass_results)

    if not all_results:
        logger.info("usa_draws_nothing_pending")
        print("Nothing pending: every draw is already fetched.")  # noqa: T201
        return 0

    return report_collect_run(
        all_results,
        started_at=started_at,
        chunks_total=total_chunks,
        event=DRAWS.name,
        unit=DRAWS.unit,
        found_label=DRAWS.found_label,
        raw_table=DRAWS.raw_table,
        unpacked_table=DRAWS.unpacked_table,
    )


if __name__ == "__main__":
    raise SystemExit(main())
