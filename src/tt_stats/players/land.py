"""Land player_details payloads in chunked transactions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)


def land_player_details(
    connection: Connection[Any],
    summary: FetchSummary[int],
    payload: Any,
) -> list[int]:
    """Upsert one player's raw details payload."""
    return land_player_details_chunk(connection, [(summary, payload)])


def land_player_details_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[int], Any]],
) -> list[int]:
    """Upsert a chunk of player_details payloads in a single transaction."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        if summary.error is not None:
            raise ValueError(f"cannot land a failed player: {summary.error}")
        if summary.status_code is None or summary.payload_sha256 is None:
            raise ValueError("summary is missing status or payload hash")

        raw_params.append(
            (
                summary.key,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    blocked: list[FetchSummary[int]] = []
    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_wtt.player_details_raw (
                player_id,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_wtt.player_details_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )

        for index, (summary, _payload) in enumerate(items):
            if index > 0 and not cursor.nextset():
                break
            if cursor.fetchone() is None:
                blocked.append(summary)

    for summary in blocked:
        logger.warning(
            "player_details_empty_overwrite_blocked",
            extra={
                "player_id": summary.key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "player_details_chunk_landed",
        extra={"players": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_player_directory_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[int], Any]],
) -> list[int]:
    """Upsert a chunk of paged GetPlayers responses into ``player_directory_raw``.

    Each item is one fetched page (``summary.key`` is the 1-based page number).
    Empty pages carry zero rows and never overwrite existing players. When the
    same ``IttfId`` appears on adjacent pages in one chunk, the later occurrence
    wins so every ``player_id`` is written once per transaction.
    """
    if not items:
        return []

    by_player_id: dict[int, tuple[Any, ...]] = {}
    for summary, payload in items:
        if summary.error is not None:
            raise ValueError(f"cannot land a failed directory page: {summary.error}")
        if summary.status_code is None or summary.payload_sha256 is None:
            raise ValueError("summary is missing status or payload hash")

        rows = payload.get("Result") if isinstance(payload, dict) else None
        if not rows:
            continue
        for row in rows:
            raw_id = str(row.get("IttfId") or "").strip()
            if not (raw_id.isascii() and raw_id.isdigit()) or int(raw_id) <= 0:
                raise ValueError(
                    f"invalid IttfId {raw_id!r} on directory page {summary.key}"
                )
            player_id = int(raw_id)
            by_player_id[player_id] = (
                player_id,
                Jsonb(row),
                summary.key,
                summary.status_code,
                summary.payload_sha256,
                summary.fetched_at,
            )

    if not by_player_id:
        return []

    params = list(by_player_id.values())
    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_wtt.player_directory_raw (
                player_id,
                payload,
                page_number,
                http_status,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                page_number = EXCLUDED.page_number,
                http_status = EXCLUDED.http_status,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now();
            """,
            params,
        )

    logger.debug(
        "player_directory_chunk_landed",
        extra={"pages": len(items), "players": len(params)},
    )
    return []
