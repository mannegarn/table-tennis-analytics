"""Transactional PostgreSQL landers and shared keys for ``ingest_ettu``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.ettu_api import ETTU_COMPETITION_FAMILIES
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_VALID_FAMILIES = frozenset(ETTU_COMPETITION_FAMILIES)


@dataclass(frozen=True, slots=True)
class EventTarget:
    """One discovered in-scope senior event for ``ingest_ettu.event_targets``."""

    event_id: int
    competition_family: str
    event_name: str
    event_type: str | None
    event_status: int
    start_date: date
    end_date: date
    raw_event: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CategoryTarget:
    """One discovered category + stage metadata for ``ingest_ettu.category_targets``."""

    event_category_id: int
    event_id: int
    category_abbr: str | None
    category_name: str
    participant_type_id: int | None
    gender_id: int | None
    raw_category: dict[str, Any]
    stages_json: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class CategoryKey:
    """Natural key for one ETTU category matches fetch."""

    event_category_id: int
    event_id: int


@dataclass(frozen=True, slots=True)
class EventKey:
    """Natural key for one ETTU event participants fetch."""

    event_id: int


def _validate_positive_int(value: int, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


def _validate_non_negative_int(value: int, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {value!r}")
    return value


def _validate_date(value: date, *, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date, got {value!r}")
    return value


def _validate_optional_text(value: Any, *, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string or None, got {value!r}")
    stripped = value.strip()
    return stripped if stripped else None


def _validate_summary[KeyT](summary: FetchSummary[KeyT], *, what: str) -> None:
    if summary.error is not None:
        raise ValueError(f"cannot land a failed {what}: {summary.error}")
    if summary.status_code is None or summary.payload_sha256 is None:
        raise ValueError(f"summary for {what} is missing status or payload hash")
    if (
        isinstance(summary.received_count, bool)
        or not isinstance(summary.received_count, int)
        or summary.received_count < 0
    ):
        raise ValueError(
            f"summary for {what} has invalid received_count: {summary.received_count!r}"
        )


def _collect_blocked[KeyT](
    cursor: Any,
    items: Sequence[tuple[FetchSummary[KeyT], Any]],
) -> list[FetchSummary[KeyT]]:
    blocked: list[FetchSummary[KeyT]] = []
    for index, (summary, _payload) in enumerate(items):
        if index > 0 and not cursor.nextset():
            break
        if cursor.fetchone() is None:
            blocked.append(summary)
    return blocked


def land_discovery_targets(
    connection: Connection[Any],
    events: Sequence[EventTarget],
    categories: Sequence[CategoryTarget],
) -> tuple[int, int]:
    """Upsert discovered ETTU events and categories in one transaction.

    Empty ``events`` with empty ``categories`` is a safe no-op. Any category
    whose ``event_id`` is missing from ``events`` raises ``ValueError`` before
    touching the database so orphan targets cannot be written.
    """
    if not events:
        if categories:
            raise ValueError("cannot land category_targets without event_targets")
        return 0, 0

    event_params: list[tuple[Any, ...]] = []
    event_ids_seen: set[int] = set()
    for ev in events:
        ev_id = _validate_positive_int(ev.event_id, name="event_id")
        if ev_id in event_ids_seen:
            raise ValueError(f"duplicate event_id in discovery batch: {ev_id}")
        event_ids_seen.add(ev_id)
        if ev.competition_family not in _VALID_FAMILIES:
            raise ValueError(
                f"invalid competition_family {ev.competition_family!r}; "
                f"expected one of {sorted(_VALID_FAMILIES)}"
            )
        clean_name = ev.event_name.strip() if isinstance(ev.event_name, str) else ""
        if not clean_name:
            raise ValueError(f"event {ev_id} has blank event_name")
        clean_type = _validate_optional_text(ev.event_type, name="event_type")
        status = _validate_non_negative_int(ev.event_status, name="event_status")
        start_dt = _validate_date(ev.start_date, name="start_date")
        end_dt = _validate_date(ev.end_date, name="end_date")
        if not isinstance(ev.raw_event, dict):
            raise ValueError(f"event {ev_id} raw_event must be a JSON object")
        event_params.append(
            (
                ev_id,
                ev.competition_family,
                clean_name,
                clean_type,
                status,
                start_dt,
                end_dt,
                Jsonb(ev.raw_event),
            )
        )

    category_params: list[tuple[Any, ...]] = []
    category_ids_seen: set[int] = set()
    for cat in categories:
        cat_id = _validate_positive_int(cat.event_category_id, name="event_category_id")
        if cat_id in category_ids_seen:
            raise ValueError(
                f"duplicate event_category_id in discovery batch: {cat_id}"
            )
        category_ids_seen.add(cat_id)
        ev_id = _validate_positive_int(cat.event_id, name="event_id")
        if ev_id not in event_ids_seen:
            raise ValueError(
                f"category {cat_id} references event_id {ev_id} not present in batch"
            )
        clean_cat_name = (
            cat.category_name.strip() if isinstance(cat.category_name, str) else ""
        )
        if not clean_cat_name:
            raise ValueError(f"category {cat_id} has blank category_name")
        clean_abbr = _validate_optional_text(cat.category_abbr, name="category_abbr")
        ptype = (
            _validate_non_negative_int(
                cat.participant_type_id, name="participant_type_id"
            )
            if cat.participant_type_id is not None
            else None
        )
        gid = (
            _validate_non_negative_int(cat.gender_id, name="gender_id")
            if cat.gender_id is not None
            else None
        )
        if not isinstance(cat.raw_category, dict):
            raise ValueError(f"category {cat_id} raw_category must be a JSON object")
        if not isinstance(cat.stages_json, list) or not all(
            isinstance(stage, dict) for stage in cat.stages_json
        ):
            raise ValueError(
                f"category {cat_id} stages_json must be a list of JSON objects"
            )
        category_params.append(
            (
                cat_id,
                ev_id,
                clean_abbr,
                clean_cat_name,
                ptype,
                gid,
                Jsonb(cat.raw_category),
                Jsonb(cat.stages_json),
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ettu.event_targets (
                event_id,
                competition_family,
                event_name,
                event_type,
                event_status,
                start_date,
                end_date,
                raw_event
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id) DO UPDATE SET
                competition_family = EXCLUDED.competition_family,
                event_name = EXCLUDED.event_name,
                event_type = EXCLUDED.event_type,
                event_status = EXCLUDED.event_status,
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                raw_event = EXCLUDED.raw_event,
                last_seen_at = now();
            """,
            event_params,
        )
        if category_params:
            cursor.executemany(
                """
                INSERT INTO ingest_ettu.category_targets (
                    event_category_id,
                    event_id,
                    category_abbr,
                    category_name,
                    participant_type_id,
                    gender_id,
                    raw_category,
                    stages_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (event_category_id) DO UPDATE SET
                    event_id = EXCLUDED.event_id,
                    category_abbr = EXCLUDED.category_abbr,
                    category_name = EXCLUDED.category_name,
                    participant_type_id = EXCLUDED.participant_type_id,
                    gender_id = EXCLUDED.gender_id,
                    raw_category = EXCLUDED.raw_category,
                    stages_json = CASE
                        WHEN jsonb_array_length(EXCLUDED.stages_json) > 0
                          OR jsonb_array_length(
                              ingest_ettu.category_targets.stages_json
                          ) = 0
                            THEN EXCLUDED.stages_json
                        ELSE ingest_ettu.category_targets.stages_json
                    END,
                    last_seen_at = now();
                """,
                category_params,
            )

    logger.info(
        "ettu_discovery_targets_landed",
        extra={"events": len(event_params), "categories": len(category_params)},
    )
    return len(event_params), len(category_params)


def land_category_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[CategoryKey],
    payload: Any,
) -> list[CategoryKey]:
    """Upsert one category match payload into ``ingest_ettu.category_matches_raw``."""
    return land_category_matches_chunk(connection, [(summary, payload)])


def land_category_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[CategoryKey], Any]],
) -> list[CategoryKey]:
    """Upsert a chunk of category match arrays in one transaction.

    An empty payload (``received_count = 0``) never replaces existing non-empty
    data. ``received_count`` must equal ``len(payload)`` so a mismatched count
    can never bypass the overwrite guard.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="category matches")
        cat_id = _validate_positive_int(
            summary.key.event_category_id, name="event_category_id"
        )
        ev_id = _validate_positive_int(summary.key.event_id, name="event_id")
        if cat_id in seen_ids:
            raise ValueError(f"duplicate event_category_id in landing chunk: {cat_id}")
        seen_ids.add(cat_id)
        if not isinstance(payload, list) or not all(
            isinstance(row, dict) for row in payload
        ):
            raise ValueError(
                f"category matches payload for {cat_id} must be a list of JSON objects"
            )
        if summary.received_count != len(payload):
            raise ValueError(
                f"category matches received_count ({summary.received_count}) does not "
                f"match payload length ({len(payload)}) for category {cat_id}"
            )
        raw_params.append(
            (
                cat_id,
                ev_id,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ettu.category_matches_raw (
                event_category_id,
                event_id,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_category_id) DO UPDATE SET
                event_id = EXCLUDED.event_id,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ettu.category_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ettu_category_matches_empty_overwrite_blocked",
            extra={
                "event_category_id": summary.key.event_category_id,
                "event_id": summary.key.event_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ettu_category_matches_chunk_landed",
        extra={"categories": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_event_participants_raw(
    connection: Connection[Any],
    summary: FetchSummary[EventKey],
    payload: Any,
) -> list[EventKey]:
    """Upsert one participant roster into ``ingest_ettu.event_participants_raw``."""
    return land_event_participants_chunk(connection, [(summary, payload)])


def land_event_participants_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[EventKey], Any]],
) -> list[EventKey]:
    """Upsert a chunk of event participant payloads in one transaction.

    An empty roster (``received_count = 0``) never replaces existing non-empty
    data. ``received_count`` must equal ``len(payload["data"]["participants"])``
    so a mismatched count can never bypass the overwrite guard.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="event participants")
        ev_id = _validate_positive_int(summary.key.event_id, name="event_id")
        if ev_id in seen_ids:
            raise ValueError(f"duplicate event_id in landing chunk: {ev_id}")
        seen_ids.add(ev_id)
        if not isinstance(payload, dict):
            raise ValueError(
                f"event participants payload for {ev_id} must be a JSON object, "
                f"got {type(payload).__name__}"
            )
        data = payload.get("data")
        participants = data.get("participants") if isinstance(data, dict) else None
        if not isinstance(participants, list) or not all(
            isinstance(row, dict) for row in participants
        ):
            raise ValueError(
                f"event participants payload for {ev_id} must contain a list of "
                "JSON objects at data.participants"
            )
        if summary.received_count != len(participants):
            raise ValueError(
                f"event participants received_count ({summary.received_count}) does "
                f"not match data.participants length ({len(participants)}) for "
                f"event {ev_id}"
            )
        raw_params.append(
            (
                ev_id,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ettu.event_participants_raw (
                event_id,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ettu.event_participants_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ettu_event_participants_empty_overwrite_blocked",
            extra={
                "event_id": summary.key.event_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ettu_event_participants_chunk_landed",
        extra={"events": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
