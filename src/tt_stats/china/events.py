"""Collect pending Chinese domestic tournaments into ``ingest_china.events_raw``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from tt_stats.china.discover import check_known_event_keys, parse_event_key_arg
from tt_stats.china.land import EventKey, land_events_chunk
from tt_stats.china.parse_eleven import parse_eleven_cttsl_finals, parse_eleven_event
from tt_stats.china.parse_takkyu_topic import parse_takkyu_topic_cttsl
from tt_stats.china.parse_ttmedia import parse_ttmedia_event
from tt_stats.china.parse_xaviru import parse_xaviru_cttsl
from tt_stats.china.parse_zhwiki import parse_zhwiki_national_games
from tt_stats.core.cli import (
    chunk_count,
    progress_message,
    quiet_http_logs,
    report_collect_run,
    run_with_progress,
)
from tt_stats.core.clients.china_api import ChinaClient
from tt_stats.core.clients.china_routes import (
    parse_china_slug_list,
    parse_eleven_source_identifier,
)
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    FetchSummary,
    PayloadShapeError,
    collect,
    object_rows,
    rows_error,
)
from tt_stats.core.config import Settings, get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.ingest_runs import (
    ENDPOINT_CHINA_ELEVEN,
    ENDPOINT_CHINA_TAKKYU_TOPIC,
    ENDPOINT_CHINA_TTMEDIA_EVENT,
    ENDPOINT_CHINA_XAVIRU,
    ENDPOINT_CHINA_ZHWIKI_PAGE,
    record_runs,
)
from tt_stats.core.logging_config import configure_logging

if TYPE_CHECKING:
    from psycopg import Connection

_PENDING_EVENTS_SQL = """
SELECT
    p.event_key,
    p.upstream_source,
    p.competition_type,
    p.gender_scope,
    p.source_identifier,
    p.is_first_to_8_games,
    GREATEST(p.start_date, p.end_date) AS effective_end_date,
    p.reason
FROM ingest_china.events_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_window' THEN 0
        WHEN 'stale_after_end' THEN 1
        ELSE 2
    END,
    p.season DESC,
    p.event_key ASC;
"""

_EXPLICIT_EVENTS_SQL = """
SELECT
    et.event_key,
    et.upstream_source,
    et.competition_type,
    et.gender_scope,
    et.source_identifier,
    et.is_first_to_8_games,
    GREATEST(et.start_date, et.end_date) AS effective_end_date
FROM ingest_china.event_targets AS et
WHERE et.event_key = ANY(%(event_keys)s::text[])
ORDER BY et.season DESC, et.event_key ASC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def _row_to_key(row: dict[str, Any]) -> EventKey:
    return EventKey(
        event_key=str(row["event_key"]),
        upstream_source=str(row["upstream_source"]),
        competition_type=str(row["competition_type"]),
        gender_scope=str(row["gender_scope"]),
        source_identifier=str(row["source_identifier"]),
        is_first_to_8_games=bool(row["is_first_to_8_games"]),
        effective_end_date=row["effective_end_date"],
    )


def pending_events(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[EventKey, str]]:
    """Return ``(EventKey, reason)`` pairs pending collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_EVENTS_SQL).fetchall()
    queue = [(_row_to_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


async def _fetch_zhwiki_event(client: ChinaClient, key: EventKey) -> ApiResponse:
    response = await client.fetch_zhwiki_page(key.source_identifier)
    try:
        parsed = parse_zhwiki_national_games(
            response.data,
            event_key=key.event_key,
        )
    except ValueError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


async def _fetch_ttmedia_event(client: ChinaClient, key: EventKey) -> ApiResponse:
    if key.gender_scope not in {"M", "F"}:
        raise ValueError(
            f"tabletennis_media event {key.event_key!r} requires gender_scope "
            f"'M' or 'F', got {key.gender_scope!r}"
        )
    response = await client.fetch_ttmedia_event(key.source_identifier)
    gender = key.gender_scope
    try:
        parsed = parse_ttmedia_event(
            response.data,
            event_key=key.event_key,
            competition_type=key.competition_type,
            gender_category=gender,
            is_first_to_8_games=key.is_first_to_8_games,
        )
    except ValueError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


async def _fetch_takkyu_topic_event(client: ChinaClient, key: EventKey) -> ApiResponse:
    if key.gender_scope not in {"M", "F"}:
        raise ValueError(
            f"takkyu_topic event {key.event_key!r} requires gender_scope "
            f"'M' or 'F', got {key.gender_scope!r}"
        )
    slugs = parse_china_slug_list(key.source_identifier, name="takkyu_topic_slug")
    pages: list[str] = []
    contents: list[bytes] = []
    last_status = 200
    for slug in slugs:
        response = await client.fetch_takkyu_topic_cttsl(slug)
        last_status = response.status_code
        pages.append(str(response.data))
        contents.append(response.content)
    try:
        parsed = parse_takkyu_topic_cttsl(
            pages,
            event_key=key.event_key,
            gender_category=key.gender_scope,
            is_first_to_8_games=key.is_first_to_8_games,
        )
    except ValueError as error:
        raise ApiPayloadError(str(error), status_code=last_status) from error
    return ApiResponse(
        status_code=last_status,
        content=b"\n<!--PAGE_SPLIT-->\n".join(contents),
        data=parsed,
    )


async def _fetch_xaviru_event(client: ChinaClient, key: EventKey) -> ApiResponse:
    if key.gender_scope not in {"M", "F"}:
        raise ValueError(
            f"xaviru event {key.event_key!r} requires gender_scope "
            f"'M' or 'F', got {key.gender_scope!r}"
        )
    slugs = parse_china_slug_list(key.source_identifier, name="xaviru_slug")
    pages: list[str] = []
    contents: list[bytes] = []
    last_status = 200
    for slug in slugs:
        response = await client.fetch_xaviru_event(slug)
        last_status = response.status_code
        pages.append(str(response.data))
        contents.append(response.content)
    try:
        parsed = parse_xaviru_cttsl(
            pages,
            event_key=key.event_key,
            gender_category=key.gender_scope,
            is_first_to_8_games=key.is_first_to_8_games,
        )
    except ValueError as error:
        raise ApiPayloadError(str(error), status_code=last_status) from error
    return ApiResponse(
        status_code=last_status,
        content=b"\n<!--PAGE_SPLIT-->\n".join(contents),
        data=parsed,
    )


async def _fetch_eleven_event(client: ChinaClient, key: EventKey) -> ApiResponse:
    mode, paths = parse_eleven_source_identifier(key.source_identifier)
    pages: list[str] = []
    contents: list[bytes] = []
    last_status = 200
    for page_path in paths:
        response = await client.fetch_eleven_page(page_path)
        last_status = response.status_code
        pages.append(str(response.data))
        contents.append(response.content)
    try:
        if mode == "cttsl_finals":
            parsed = parse_eleven_cttsl_finals(
                pages,
                event_key=key.event_key,
                gender_scope=key.gender_scope,
                is_first_to_8_games=key.is_first_to_8_games,
            )
        else:
            if len(pages) != 1:
                raise ValueError(
                    f"eleven mode {mode!r} expects exactly 1 event page, "
                    f"got {len(pages)}"
                )
            parsed = parse_eleven_event(
                pages[0],
                event_key=key.event_key,
                mode=mode,
                gender_scope=key.gender_scope,
            )
    except ValueError as error:
        raise ApiPayloadError(str(error), status_code=last_status) from error
    return ApiResponse(
        status_code=last_status,
        content=b"\n<!--PAGE_SPLIT-->\n".join(contents),
        data=parsed,
    )


def check_event_payload(key: EventKey, payload: object) -> Checked:
    """Validate one parsed China event payload before landing."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed event JSON object, got {type(payload).__name__}"
        )

    problems: list[str] = []
    upstream = payload.get("upstream_source")
    if upstream != key.upstream_source:
        problems.append(
            f"upstream_source {upstream!r} does not match expected "
            f"{key.upstream_source!r}"
        )

    matches = object_rows(payload.get("matches"), what="china event matches")
    if (
        len(matches) == 0
        and key.effective_end_date is not None
        and datetime.now(UTC).date() > key.effective_end_date
    ):
        problems.append(
            f"completed event {key.event_key!r} "
            f"(ended {key.effective_end_date.isoformat()}) returned 0 matches"
        )

    ties = object_rows(payload.get("ties", []), what="china event ties")
    players = object_rows(payload.get("players", []), what="china event players")

    seen_tie_keys: set[str] = set()
    for idx, tie in enumerate(ties):
        tkey = tie.get("tie_key")
        if not isinstance(tkey, str) or not tkey.strip():
            problems.append(f"tie[{idx}] missing tie_key")
        elif tkey in seen_tie_keys:
            problems.append(f"duplicate tie_key {tkey!r}")
        else:
            seen_tie_keys.add(tkey)

    seen_player_ids: set[str] = set()
    for idx, player in enumerate(players):
        pid = player.get("source_player_id")
        if not isinstance(pid, str) or not pid.strip():
            problems.append(f"player[{idx}] missing source_player_id")
        elif pid in seen_player_ids:
            problems.append(f"duplicate source_player_id {pid!r}")
        else:
            seen_player_ids.add(pid)

    seen_ids: set[str] = set()
    for idx, match in enumerate(matches):
        mid = match.get("source_match_id")
        if not isinstance(mid, str) or not mid.strip():
            problems.append(f"match[{idx}] missing source_match_id")
        elif mid in seen_ids:
            problems.append(f"duplicate source_match_id {mid!r}")
        else:
            seen_ids.add(mid)

        if match.get("is_team_rubber"):
            tkey = match.get("tie_key")
            if not isinstance(tkey, str) or tkey not in seen_tie_keys:
                problems.append(
                    f"match[{idx}] team rubber references unknown tie_key {tkey!r}"
                )

        for field in (
            "p1_source_player_id",
            "p2_source_player_id",
            "overall_score_raw",
        ):
            val = match.get(field)
            if not isinstance(val, str) or not val.strip():
                problems.append(f"match[{idx}] missing {field}")

    return Checked(len(matches), error=rows_error(problems))


ZHWIKI_EVENTS = Endpoint[EventKey, ChinaClient](
    name="china_zhwiki_events",
    endpoint=ENDPOINT_CHINA_ZHWIKI_PAGE,
    unit="event",
    found_label="matches",
    fetch=_fetch_zhwiki_event,
    check=check_event_payload,
    raw_table="ingest_china.events_raw",
    entity_key=lambda key: key.event_key,
)

TTMEDIA_EVENTS = Endpoint[EventKey, ChinaClient](
    name="china_ttmedia_events",
    endpoint=ENDPOINT_CHINA_TTMEDIA_EVENT,
    unit="event",
    found_label="matches",
    fetch=_fetch_ttmedia_event,
    check=check_event_payload,
    raw_table="ingest_china.events_raw",
    entity_key=lambda key: key.event_key,
)

TAKKYU_TOPIC_EVENTS = Endpoint[EventKey, ChinaClient](
    name="china_takkyu_topic_events",
    endpoint=ENDPOINT_CHINA_TAKKYU_TOPIC,
    unit="event",
    found_label="matches",
    fetch=_fetch_takkyu_topic_event,
    check=check_event_payload,
    raw_table="ingest_china.events_raw",
    entity_key=lambda key: key.event_key,
)

XAVIRU_EVENTS = Endpoint[EventKey, ChinaClient](
    name="china_xaviru_events",
    endpoint=ENDPOINT_CHINA_XAVIRU,
    unit="event",
    found_label="matches",
    fetch=_fetch_xaviru_event,
    check=check_event_payload,
    raw_table="ingest_china.events_raw",
    entity_key=lambda key: key.event_key,
)

ELEVEN_EVENTS = Endpoint[EventKey, ChinaClient](
    name="china_eleven_events",
    endpoint=ENDPOINT_CHINA_ELEVEN,
    unit="event",
    found_label="matches",
    fetch=_fetch_eleven_event,
    check=check_event_payload,
    raw_table="ingest_china.events_raw",
    entity_key=lambda key: key.event_key,
)


def _endpoint_for_upstream(upstream_source: str) -> Endpoint[EventKey, ChinaClient]:
    if upstream_source == "zh_wikipedia":
        return ZHWIKI_EVENTS
    if upstream_source == "tabletennis_media":
        return TTMEDIA_EVENTS
    if upstream_source == "takkyu_topic":
        return TAKKYU_TOPIC_EVENTS
    if upstream_source == "xaviru":
        return XAVIRU_EVENTS
    if upstream_source == "eleven":
        return ELEVEN_EVENTS
    raise ValueError(f"Unsupported China event upstream_source: {upstream_source!r}")


def _collect_group(
    endpoint: Endpoint[EventKey, ChinaClient],
    items: Sequence[tuple[EventKey, str | None]],
    *,
    connection: Connection[Any],
    settings: Settings,
) -> int:
    keys = [key for key, _ in items]
    reasons: dict[EventKey, str] = {
        key: reason for key, reason in items if reason is not None
    }
    land_fn = partial(land_events_chunk, connection)
    record_fn = partial(record_runs, connection, schema="ingest_china")
    started_at = datetime.now(tz=UTC)
    chunks_total = chunk_count(len(keys), settings.chunk_size)

    async def _run(progress: Any) -> list[FetchSummary[EventKey]]:
        async with ChinaClient(settings=settings) as client:
            return await collect(
                endpoint,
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
        description=endpoint.name,
        unit=endpoint.unit,
        chunk_size=settings.chunk_size,
        settings=settings,
        message=lambda s: progress_message(
            s,
            key=endpoint.entity_key(s.key),
            count_label=endpoint.found_label,
        ),
        run=_run,
        reasons=reasons or None,
        concurrency=settings.china_max_concurrent_requests,
    )
    return report_collect_run(
        summaries,
        started_at=started_at,
        chunks_total=chunks_total,
        event=endpoint.name,
        unit=endpoint.unit,
        found_label=endpoint.found_label,
        raw_table=endpoint.raw_table,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-china-events-collect``."""
    parser = argparse.ArgumentParser(
        description=(
            "Fetch pending Chinese domestic tournament pages into "
            "ingest_china.events_raw."
        )
    )
    parser.add_argument(
        "--event-keys",
        nargs="+",
        type=parse_event_key_arg,
        default=None,
        help="Explicit discovered event_key values to fetch, bypassing pending view.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of pending events to fetch.",
    )
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        print("error: --limit must be a positive integer", file=sys.stderr)  # noqa: T201
        return 2

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    with get_connection(autocommit=True) as connection:
        if args.event_keys is not None:
            try:
                requested = check_known_event_keys(connection, args.event_keys)
            except ValueError as error:
                print(f"error: {error}", file=sys.stderr)  # noqa: T201
                return 2
            rows = connection.execute(
                _EXPLICIT_EVENTS_SQL, {"event_keys": requested}
            ).fetchall()
            queue: list[tuple[EventKey, str | None]] = [
                (_row_to_key(row), None) for row in rows
            ]
        else:
            queue = list(pending_events(connection, limit=args.limit))

        if not queue:
            print("Nothing pending in ingest_china.events_pending.")  # noqa: T201
            return 0

        # Group by upstream_source so each run logs the exact endpoint name
        # matching ingest_china.events_pending cooldowns.
        groups: dict[str, list[tuple[EventKey, str | None]]] = {}
        for item in queue:
            groups.setdefault(item[0].upstream_source, []).append(item)

        failed_any = False
        for upstream, items in groups.items():
            endpoint = _endpoint_for_upstream(upstream)
            rc = _collect_group(
                endpoint,
                items,
                connection=connection,
                settings=settings,
            )
            if rc != 0:
                failed_any = True

    return 1 if failed_any else 0


if __name__ == "__main__":
    raise SystemExit(main())
