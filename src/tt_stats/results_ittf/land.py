"""Transactional PostgreSQL landers and shared keys for ``ingest_results_ittf``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.results_ittf_api import RESULTS_ITTF_COMPETITION_FAMILIES
from tt_stats.core.clients.results_ittf_routes import (
    validate_champ_code,
    validate_match_date,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_VALID_FAMILIES = frozenset(RESULTS_ITTF_COMPETITION_FAMILIES)
_VALID_UPSTREAMS = frozenset({"results_ittf", "bornan_v2"})


@dataclass(frozen=True, slots=True)
class EventTarget:
    """One discovered senior event for ``ingest_results_ittf.event_targets``."""

    champ_code: str
    event_year: int
    event_name: str
    competition_family: str
    start_date: date
    end_date: date
    champ_dates: tuple[str, ...]
    event_keys: tuple[str, ...]
    wtt_event_id: int | None = None
    location: str | None = None
    logo_country_code: str | None = None
    upstream_source: str = "results_ittf"
    is_active: bool = True


@dataclass(frozen=True, slots=True)
class ChampPayloadRecord:
    """One ``champ.json`` raw payload captured during discovery."""

    champ_code: str
    payload: dict[str, Any]
    http_status: int
    received_count: int
    payload_sha256: str
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class DayMatchesKey:
    """Natural key for one Bornan daily match file ``match/d{date}.json``."""

    champ_code: str
    match_date: date

    @property
    def entity_key(self) -> str:
        """Stable text key used in ``ingest_runs`` and cooldown views."""
        return f"{self.champ_code}:{self.match_date.isoformat()}"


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
    champs: Sequence[ChampPayloadRecord] = (),
) -> tuple[int, int]:
    """Upsert discovered event targets and ``champs_raw`` payloads in one transaction.

    An empty ``champs`` payload (``received_count = 0``) never overwrites an
    existing non-empty ``champs_raw`` row.
    """
    if not events:
        if champs:
            raise ValueError("cannot land champs_raw without event_targets")
        return 0, 0

    event_params: list[tuple[Any, ...]] = []
    seen_codes: set[str] = set()
    for ev in events:
        code = validate_champ_code(ev.champ_code)
        if code in seen_codes:
            raise ValueError(f"duplicate champ_code in discovery batch: {code}")
        seen_codes.add(code)
        if ev.upstream_source not in _VALID_UPSTREAMS:
            raise ValueError(f"invalid upstream_source: {ev.upstream_source!r}")
        if ev.competition_family not in _VALID_FAMILIES:
            raise ValueError(f"invalid competition_family: {ev.competition_family!r}")
        if (
            isinstance(ev.event_year, bool)
            or not isinstance(ev.event_year, int)
            or not (2018 <= ev.event_year <= 2100)
        ):
            raise ValueError(f"event {code} has invalid event_year: {ev.event_year!r}")
        clean_name = ev.event_name.strip() if isinstance(ev.event_name, str) else ""
        if not clean_name:
            raise ValueError(f"event {code} has blank event_name")
        if ev.wtt_event_id is not None and (
            isinstance(ev.wtt_event_id, bool)
            or not isinstance(ev.wtt_event_id, int)
            or ev.wtt_event_id <= 0
        ):
            raise ValueError(f"event {code} invalid wtt_event_id: {ev.wtt_event_id!r}")
        clean_loc = _validate_optional_text(ev.location, name="location")
        clean_ioc = _validate_optional_text(
            ev.logo_country_code, name="logo_country_code"
        )
        if clean_ioc is not None and (
            len(clean_ioc) != 3 or not clean_ioc.isalpha() or not clean_ioc.isupper()
        ):
            raise ValueError(
                f"event {code} invalid logo_country_code: {ev.logo_country_code!r}"
            )
        start_dt = _validate_date(ev.start_date, name="start_date")
        end_dt = _validate_date(ev.end_date, name="end_date")
        validated_dates = [validate_match_date(d) for d in ev.champ_dates]
        clean_keys = [
            k.strip() for k in ev.event_keys if isinstance(k, str) and k.strip()
        ]

        event_params.append(
            (
                code,
                ev.upstream_source,
                ev.wtt_event_id,
                ev.event_year,
                clean_name,
                ev.competition_family,
                clean_loc,
                clean_ioc,
                start_dt,
                end_dt,
                Jsonb(validated_dates),
                Jsonb(clean_keys),
                bool(ev.is_active),
            )
        )

    champ_params: list[tuple[Any, ...]] = []
    seen_champ_codes: set[str] = set()
    for ch in champs:
        code = validate_champ_code(ch.champ_code)
        if code not in seen_codes:
            raise ValueError(f"champ payload {code} not present in event_targets batch")
        if code in seen_champ_codes:
            raise ValueError(f"duplicate champ payload in batch: {code}")
        seen_champ_codes.add(code)
        if not isinstance(ch.payload, dict):
            raise ValueError(f"champ payload for {code} must be a dict")
        if (
            isinstance(ch.received_count, bool)
            or not isinstance(ch.received_count, int)
            or ch.received_count < 0
        ):
            raise ValueError(
                f"champ payload {code} invalid received_count: {ch.received_count!r}"
            )
        champ_params.append(
            (
                code,
                Jsonb(ch.payload),
                ch.http_status,
                ch.received_count,
                ch.payload_sha256,
                ch.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_results_ittf.event_targets (
                champ_code,
                upstream_source,
                wtt_event_id,
                event_year,
                event_name,
                competition_family,
                location,
                logo_country_code,
                start_date,
                end_date,
                champ_dates,
                event_keys,
                is_active
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (champ_code) DO UPDATE SET
                upstream_source = EXCLUDED.upstream_source,
                wtt_event_id = EXCLUDED.wtt_event_id,
                event_year = EXCLUDED.event_year,
                event_name = EXCLUDED.event_name,
                competition_family = EXCLUDED.competition_family,
                location = EXCLUDED.location,
                logo_country_code = COALESCE(
                    EXCLUDED.logo_country_code,
                    ingest_results_ittf.event_targets.logo_country_code
                ),
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                champ_dates = CASE
                    WHEN jsonb_array_length(EXCLUDED.champ_dates) > 0
                      OR jsonb_array_length(
                          ingest_results_ittf.event_targets.champ_dates
                      ) = 0
                        THEN EXCLUDED.champ_dates
                    ELSE ingest_results_ittf.event_targets.champ_dates
                END,
                event_keys = CASE
                    WHEN jsonb_array_length(EXCLUDED.event_keys) > 0
                      OR jsonb_array_length(
                          ingest_results_ittf.event_targets.event_keys
                      ) = 0
                        THEN EXCLUDED.event_keys
                    ELSE ingest_results_ittf.event_targets.event_keys
                END,
                is_active = EXCLUDED.is_active,
                last_seen_at = now();
            """,
            event_params,
        )
        if champ_params:
            cursor.executemany(
                """
                INSERT INTO ingest_results_ittf.champs_raw (
                    champ_code,
                    payload,
                    http_status,
                    received_count,
                    payload_sha256,
                    fetched_at
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (champ_code) DO UPDATE SET
                    payload = EXCLUDED.payload,
                    http_status = EXCLUDED.http_status,
                    received_count = EXCLUDED.received_count,
                    payload_sha256 = EXCLUDED.payload_sha256,
                    fetched_at = EXCLUDED.fetched_at,
                    ingested_at = now()
                WHERE ingest_results_ittf.champs_raw.received_count = 0
                   OR EXCLUDED.received_count > 0;
                """,
                champ_params,
            )

    logger.info(
        "results_ittf_discovery_targets_landed",
        extra={"events": len(event_params), "champs": len(champ_params)},
    )
    return len(event_params), len(champ_params)


def land_day_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[DayMatchesKey],
    payload: Any,
) -> list[DayMatchesKey]:
    """Upsert one day-matches payload into ``ingest_results_ittf.day_matches_raw``."""
    return land_day_matches_chunk(connection, [(summary, payload)])


def land_day_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[DayMatchesKey], Any]],
) -> list[DayMatchesKey]:
    """Upsert a chunk of daily match arrays in one transaction.

    An empty payload (``received_count = 0``) never replaces existing non-empty
    data. ``received_count`` must equal ``len(payload)`` so a mismatched count
    can never bypass the overwrite guard.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[str, date]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="day matches")
        code = validate_champ_code(summary.key.champ_code)
        match_dt = _validate_date(summary.key.match_date, name="match_date")
        pair = (code, match_dt)
        if pair in seen_keys:
            raise ValueError(
                f"duplicate (champ_code, match_date) in landing chunk: {pair}"
            )
        seen_keys.add(pair)
        if not isinstance(payload, list) or not all(
            isinstance(row, dict) for row in payload
        ):
            raise ValueError(
                f"day matches payload for {code}:{match_dt} must be a list of dicts"
            )
        if summary.received_count != len(payload):
            raise ValueError(
                f"day matches received_count ({summary.received_count}) does not "
                f"match payload length ({len(payload)}) for {code}:{match_dt}"
            )
        raw_params.append(
            (
                code,
                match_dt,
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
            INSERT INTO ingest_results_ittf.day_matches_raw (
                champ_code,
                match_date,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (champ_code, match_date) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_results_ittf.day_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "results_ittf_day_matches_empty_overwrite_blocked",
            extra={
                "champ_code": summary.key.champ_code,
                "match_date": summary.key.match_date.isoformat(),
                "received_count": summary.received_count,
            },
        )
    return [summary.key for summary in blocked]
