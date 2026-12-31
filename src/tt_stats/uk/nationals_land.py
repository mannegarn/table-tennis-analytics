"""Transactional PostgreSQL landers and catalog keys for UK Nationals."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.uk_routes import (
    validate_uk_nationals_document_code,
    validate_uk_positive_id,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

MIN_UK_NATIONALS_YEAR = 2021
MAX_UK_NATIONALS_YEAR = 2100
MAX_PG_INT32 = 2_147_483_647
MAX_PG_INT64 = 9_223_372_036_854_775_807

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class NationalsEventTarget:
    """One curated English Senior National Championships edition."""

    event_id: int
    event_year: int
    event_label: str
    is_active: bool = False


@dataclass(frozen=True, slots=True)
class NationalsEventKey:
    """Natural key for one edition's ``GetEventName`` or ``GetOfficialResult`` fetch."""

    event_id: int
    event_year: int


@dataclass(frozen=True, slots=True)
class NationalsMatchCardKey:
    """Natural key and list provenance for one ``GetMatchCardDetails`` fetch."""

    event_id: int
    document_code: str
    event_year: int
    official_result_id: int | None = None
    sub_event_type: str | None = None


# Curated English Senior National Championships EventIds on the licensed
# results API gateway. 2021 was cancelled due to COVID-19; 6002 is missing from
# GetAllEventsOnlyWithEventName; SIM test IDs (6001, 6003, 6004, 6007..6011,
# 6013) are deliberately excluded.
KNOWN_UK_NATIONALS_EVENTS: tuple[NationalsEventTarget, ...] = (
    NationalsEventTarget(
        event_id=6002,
        event_year=2022,
        event_label="English Senior National Championships 2022",
        is_active=False,
    ),
    NationalsEventTarget(
        event_id=6005,
        event_year=2023,
        event_label="English Senior National Championships 2023",
        is_active=False,
    ),
    NationalsEventTarget(
        event_id=6006,
        event_year=2024,
        event_label="English Senior National Championships 2024",
        is_active=False,
    ),
    NationalsEventTarget(
        event_id=6012,
        event_year=2025,
        event_label="English Senior National Championships 2025",
        is_active=False,
    ),
    NationalsEventTarget(
        event_id=6014,
        event_year=2026,
        event_label="English Senior National Championships 2026",
        is_active=False,
    ),
)

KNOWN_UK_NATIONALS_BY_ID: dict[int, NationalsEventTarget] = {
    item.event_id: item for item in KNOWN_UK_NATIONALS_EVENTS
}
KNOWN_UK_NATIONALS_BY_YEAR: dict[int, NationalsEventTarget] = {
    item.event_year: item for item in KNOWN_UK_NATIONALS_EVENTS
}


def _validate_positive_int32(value: Any, *, name: str) -> int:
    validated = validate_uk_positive_id(value, name=name)
    if validated > MAX_PG_INT32:
        raise ValueError(f"{name} exceeds 32-bit integer maximum: {value!r}")
    return validated


def _validate_optional_positive_int64(value: Any, *, name: str) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value <= 0
        or value > MAX_PG_INT64
    ):
        raise ValueError(
            f"{name} must be a positive 64-bit integer or None, got {value!r}"
        )
    return value


def _validate_year(value: Any) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not (MIN_UK_NATIONALS_YEAR <= value <= MAX_UK_NATIONALS_YEAR)
    ):
        raise ValueError(
            f"event_year must be an integer between {MIN_UK_NATIONALS_YEAR} and "
            f"{MAX_UK_NATIONALS_YEAR}, got {value!r}"
        )
    return value


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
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
    if (
        isinstance(summary.status_code, bool)
        or not isinstance(summary.status_code, int)
        or not (100 <= summary.status_code <= 599)
    ):
        raise ValueError(
            f"summary for {what} has invalid status_code: {summary.status_code!r}"
        )
    if (
        not isinstance(summary.payload_sha256, str)
        or _SHA256_RE.fullmatch(summary.payload_sha256) is None
    ):
        raise ValueError(
            f"summary for {what} has invalid payload_sha256: {summary.payload_sha256!r}"
        )
    if (
        isinstance(summary.received_count, bool)
        or not isinstance(summary.received_count, int)
        or summary.received_count < 0
    ):
        raise ValueError(
            f"summary for {what} has invalid received_count: {summary.received_count!r}"
        )
    if (
        not isinstance(summary.fetched_at, datetime)
        or summary.fetched_at.tzinfo is None
        or summary.fetched_at.utcoffset() is None
    ):
        raise ValueError(
            f"summary for {what} requires timezone-aware fetched_at, "
            f"got {summary.fetched_at!r}"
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


def count_official_results(payload: Any) -> tuple[int, int]:
    """Return ``(total_rows, unique_document_codes)`` for ``GetOfficialResult``."""
    if not isinstance(payload, list):
        return 0, 0
    unique_codes: set[str] = set()
    for item in payload:
        if not isinstance(item, dict):
            continue
        raw_code = item.get("documentCode")
        if isinstance(raw_code, str) and raw_code.strip():
            unique_codes.add(raw_code.strip())
    return len(payload), len(unique_codes)


def count_match_card_received(payload: Any) -> int:
    """Return ``1`` for a populated match card object, else ``0``."""
    if not isinstance(payload, dict) or not payload:
        return 0
    raw_code = payload.get("documentCode")
    if isinstance(raw_code, str) and raw_code.strip():
        return 1
    return 0


def extract_match_card_result_status(payload: Any) -> str | None:
    """Extract trimmed ``resultStatus`` from a match card JSON object."""
    if not isinstance(payload, dict):
        return None
    raw = payload.get("resultStatus")
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    return stripped if stripped else None


def land_nationals_event_targets(
    connection: Connection[Any],
    targets: Sequence[NationalsEventTarget],
) -> int:
    """Upsert curated English Nationals event targets in one transaction."""
    if not targets:
        return 0

    rows: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    seen_years: set[int] = set()
    for target in targets:
        event_id = _validate_positive_int32(target.event_id, name="event_id")
        if event_id in seen_ids:
            raise ValueError(f"duplicate event_id in nationals targets: {event_id}")
        seen_ids.add(event_id)

        event_year = _validate_year(target.event_year)
        if event_year in seen_years:
            raise ValueError(f"duplicate event_year in nationals targets: {event_year}")
        seen_years.add(event_year)

        label = (
            target.event_label.strip() if isinstance(target.event_label, str) else ""
        )
        if not label:
            raise ValueError(f"nationals event {event_id} has blank event_label")

        is_active = _validate_bool(target.is_active, name="is_active")
        rows.append((event_id, event_year, label, is_active))

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_uk.nationals_event_targets (
                event_id,
                event_year,
                event_label,
                is_active
            )
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (event_id) DO UPDATE SET
                event_year = EXCLUDED.event_year,
                event_label = EXCLUDED.event_label,
                is_active = EXCLUDED.is_active,
                last_seen_at = now();
            """,
            rows,
        )

    logger.info("uk_nationals_event_targets_landed", extra={"events": len(rows)})
    return len(rows)


def land_nationals_events_raw(
    connection: Connection[Any],
    summary: FetchSummary[NationalsEventKey],
    payload: Any,
) -> list[NationalsEventKey]:
    """Upsert one ``/GetEventName/{eventId}`` raw JSON array."""
    return land_nationals_events_chunk(connection, [(summary, payload)])


def land_nationals_events_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[NationalsEventKey], Any]],
) -> list[NationalsEventKey]:
    """Upsert a chunk of ``/GetEventName`` payloads with empty-overwrite guard."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="nationals event name")
        event_id = _validate_positive_int32(summary.key.event_id, name="event_id")
        if event_id in seen_ids:
            raise ValueError(f"duplicate event_id in landing chunk: {event_id}")
        seen_ids.add(event_id)

        event_year = _validate_year(summary.key.event_year)
        if not isinstance(payload, list):
            raise ValueError(
                f"nationals event name payload for {event_id} must be a JSON array"
            )
        if summary.received_count != len(payload):
            raise ValueError(
                f"nationals event {event_id} received_count ({summary.received_count}) "
                f"does not match array length ({len(payload)})"
            )
        raw_params.append(
            (
                event_id,
                event_year,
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
            INSERT INTO ingest_uk.nationals_events_raw (
                event_id,
                event_year,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id) DO UPDATE SET
                event_year = EXCLUDED.event_year,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_uk.nationals_events_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "uk_nationals_event_name_empty_overwrite_blocked",
            extra={
                "event_id": summary.key.event_id,
                "event_year": summary.key.event_year,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_nationals_official_results_raw(
    connection: Connection[Any],
    summary: FetchSummary[NationalsEventKey],
    payload: Any,
) -> list[NationalsEventKey]:
    """Upsert one ``/GetOfficialResult`` raw JSON array."""
    return land_nationals_official_results_chunk(connection, [(summary, payload)])


def land_nationals_official_results_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[NationalsEventKey], Any]],
) -> list[NationalsEventKey]:
    """Upsert a chunk of ``/GetOfficialResult`` payloads with empty-overwrite guard."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="nationals official results")
        event_id = _validate_positive_int32(summary.key.event_id, name="event_id")
        if event_id in seen_ids:
            raise ValueError(f"duplicate event_id in landing chunk: {event_id}")
        seen_ids.add(event_id)

        event_year = _validate_year(summary.key.event_year)
        if not isinstance(payload, list):
            raise ValueError(
                f"nationals official results payload for {event_id} "
                "must be a JSON array"
            )
        total_rows, unique_docs = count_official_results(payload)
        if summary.received_count != total_rows:
            raise ValueError(
                f"nationals official results {event_id} received_count "
                f"({summary.received_count}) does not match row count ({total_rows})"
            )
        raw_params.append(
            (
                event_id,
                event_year,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                unique_docs,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_uk.nationals_official_results_raw (
                event_id,
                event_year,
                payload,
                http_status,
                received_count,
                unique_document_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id) DO UPDATE SET
                event_year = EXCLUDED.event_year,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                unique_document_count = EXCLUDED.unique_document_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_uk.nationals_official_results_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "uk_nationals_official_results_empty_overwrite_blocked",
            extra={
                "event_id": summary.key.event_id,
                "event_year": summary.key.event_year,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_nationals_match_cards_raw(
    connection: Connection[Any],
    summary: FetchSummary[NationalsMatchCardKey],
    payload: Any,
) -> list[NationalsMatchCardKey]:
    """Upsert one ``/GetMatchCardDetails`` JSON object."""
    return land_nationals_match_cards_chunk(connection, [(summary, payload)])


def land_nationals_match_cards_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[NationalsMatchCardKey], Any]],
) -> list[NationalsMatchCardKey]:
    """Upsert a chunk of ``/GetMatchCardDetails`` payloads with empty guard."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[int, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="nationals match card")
        event_id = _validate_positive_int32(summary.key.event_id, name="event_id")
        doc_code = validate_uk_nationals_document_code(summary.key.document_code)
        pair = (event_id, doc_code)
        if pair in seen_keys:
            raise ValueError(
                f"duplicate (event_id, document_code) in landing chunk: {pair!r}"
            )
        seen_keys.add(pair)

        event_year = _validate_year(summary.key.event_year)
        official_result_id = _validate_optional_positive_int64(
            summary.key.official_result_id,
            name="official_result_id",
        )
        sub_event_type = _validate_optional_text(
            summary.key.sub_event_type,
            name="sub_event_type",
        )
        if not isinstance(payload, dict):
            raise ValueError(
                f"nationals match card payload for {event_id}/{doc_code} "
                f"must be a JSON object, got {type(payload).__name__}"
            )
        expected_received = count_match_card_received(payload)
        if summary.received_count != expected_received:
            raise ValueError(
                f"nationals match card {event_id}/{doc_code} received_count "
                f"({summary.received_count}) does not match payload state "
                f"({expected_received})"
            )
        result_status = extract_match_card_result_status(payload)
        raw_params.append(
            (
                event_id,
                doc_code,
                event_year,
                official_result_id,
                sub_event_type,
                result_status,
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
            INSERT INTO ingest_uk.nationals_match_cards_raw (
                event_id,
                document_code,
                event_year,
                official_result_id,
                sub_event_type,
                result_status,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_id, document_code) DO UPDATE SET
                event_year = EXCLUDED.event_year,
                official_result_id = COALESCE(
                    EXCLUDED.official_result_id,
                    ingest_uk.nationals_match_cards_raw.official_result_id
                ),
                sub_event_type = COALESCE(
                    EXCLUDED.sub_event_type,
                    ingest_uk.nationals_match_cards_raw.sub_event_type
                ),
                result_status = EXCLUDED.result_status,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_uk.nationals_match_cards_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "uk_nationals_match_card_empty_overwrite_blocked",
            extra={
                "event_id": summary.key.event_id,
                "document_code": summary.key.document_code,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "uk_nationals_match_cards_chunk_landed",
        extra={"cards": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
