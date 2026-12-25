"""Transactional PostgreSQL landers and shared keys for ``ingest_jtta``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.jtta_routes import (
    JttaCategory,
    validate_jtta_category,
    validate_jtta_fiscal_year,
    validate_jtta_timetable_file,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class EditionTarget:
    """One discovered in-scope All-Japan edition for ``ingest_jtta.edition_targets``."""

    fiscal_year: int
    event_year: int
    edition_label: str
    start_date: date
    end_date: date
    is_current_edition: bool
    raw_edition: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TimetableTarget:
    """One linked timetable file for ``ingest_jtta.timetable_targets``."""

    fiscal_year: int
    timetable_file: str
    day_label: str
    first_date: date
    last_date: date


@dataclass(frozen=True, slots=True)
class TimetableKey:
    """Natural key for one JTTA daily timetable fetch."""

    fiscal_year: int
    timetable_file: str


@dataclass(frozen=True, slots=True)
class MatchSheetKey:
    """Natural key for one JTTA ``show.cgi`` senior singles match sheet fetch."""

    fiscal_year: int
    category: JttaCategory
    effective_end_date: date | None = None


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_date(value: Any, *, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date, got {value!r}")
    return value


def _validate_non_blank_text(value: Any, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string, got {value!r}")
    return value.strip()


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


def land_discovery_targets(
    connection: Connection[Any],
    editions: Sequence[EditionTarget],
    timetables: Sequence[TimetableTarget],
    *,
    current_fiscal_year: int | None = None,
) -> tuple[int, int]:
    """Upsert discovered All-Japan editions and timetable targets in one transaction.

    Empty ``editions`` with empty ``timetables`` is a safe no-op that preserves
    existing ``is_current_edition`` flags. Any timetable referencing a fiscal
    year absent from ``editions`` raises ``ValueError`` before touching
    Postgres. If ``current_fiscal_year`` is absent from both this batch and
    Postgres, existing ``is_current_edition`` flags are preserved.
    """
    if not editions:
        if timetables:
            raise ValueError("cannot land timetable_targets without edition_targets")
        return 0, 0

    validated_current: int | None = (
        validate_jtta_fiscal_year(current_fiscal_year)
        if current_fiscal_year is not None
        else None
    )

    edition_rows: list[tuple[Any, ...]] = []
    fiscal_years_seen: set[int] = set()
    marked_current_years: set[int] = set()

    for edition in editions:
        fy = validate_jtta_fiscal_year(edition.fiscal_year)
        if fy in fiscal_years_seen:
            raise ValueError(f"duplicate fiscal_year in discovery batch: {fy}")
        fiscal_years_seen.add(fy)

        if (
            isinstance(edition.event_year, bool)
            or not isinstance(edition.event_year, int)
            or edition.event_year != fy + 1
        ):
            raise ValueError(
                f"edition {fy} event_year={edition.event_year!r} must equal {fy + 1}"
            )
        label = _validate_non_blank_text(edition.edition_label, name="edition_label")
        start_dt = _validate_date(edition.start_date, name="start_date")
        end_dt = _validate_date(edition.end_date, name="end_date")
        is_current = _validate_bool(
            edition.is_current_edition, name="is_current_edition"
        )
        if is_current:
            marked_current_years.add(fy)
            if len(marked_current_years) > 1:
                raise ValueError(
                    "multiple editions marked is_current_edition=True in batch: "
                    f"{sorted(marked_current_years)}"
                )
        if validated_current is not None and is_current != (fy == validated_current):
            raise ValueError(
                f"edition {fy} is_current_edition={is_current} disagrees with "
                f"current_fiscal_year={validated_current}"
            )
        if not isinstance(edition.raw_edition, dict):
            raise ValueError(f"edition {fy} raw_edition must be a JSON object")

        edition_rows.append(
            (
                fy,
                edition.event_year,
                label,
                start_dt,
                end_dt,
                is_current,
                Jsonb(edition.raw_edition),
            )
        )

    effective_current = (
        validated_current
        if validated_current is not None
        else (next(iter(marked_current_years)) if marked_current_years else None)
    )

    timetable_params: list[tuple[Any, ...]] = []
    seen_tt_keys: set[tuple[int, str]] = set()
    for tt in timetables:
        fy = validate_jtta_fiscal_year(tt.fiscal_year)
        if fy not in fiscal_years_seen:
            raise ValueError(
                f"timetable {tt.timetable_file!r} references fiscal_year={fy} "
                "not present in edition batch"
            )
        fname = validate_jtta_timetable_file(tt.timetable_file)
        if (fy, fname) in seen_tt_keys:
            raise ValueError(
                f"duplicate timetable target ({fy}, {fname!r}) in discovery batch"
            )
        seen_tt_keys.add((fy, fname))
        day_label = _validate_non_blank_text(tt.day_label, name="day_label")
        first_dt = _validate_date(tt.first_date, name="first_date")
        last_dt = _validate_date(tt.last_date, name="last_date")
        timetable_params.append((fy, fname, day_label, first_dt, last_dt))

    with connection.transaction(), connection.cursor() as cursor:
        existing_years = {
            int(row["fiscal_year"])
            for row in cursor.execute(
                "SELECT fiscal_year FROM ingest_jtta.edition_targets;"
            ).fetchall()
        }
        apply_current_flag = effective_current is not None and (
            effective_current in fiscal_years_seen
            or effective_current in existing_years
        )
        edition_params = [(*row, apply_current_flag) for row in edition_rows]

        cursor.executemany(
            """
            INSERT INTO ingest_jtta.edition_targets (
                fiscal_year,
                event_year,
                edition_label,
                start_date,
                end_date,
                is_current_edition,
                raw_edition
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (fiscal_year) DO UPDATE SET
                event_year = EXCLUDED.event_year,
                edition_label = EXCLUDED.edition_label,
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                is_current_edition = CASE
                    WHEN %s THEN EXCLUDED.is_current_edition
                    ELSE ingest_jtta.edition_targets.is_current_edition
                END,
                raw_edition = EXCLUDED.raw_edition,
                last_seen_at = now();
            """,
            edition_params,
        )
        if apply_current_flag and effective_current is not None:
            cursor.execute(
                """
                UPDATE ingest_jtta.edition_targets
                SET is_current_edition = (fiscal_year = %s)
                WHERE is_current_edition IS DISTINCT FROM (fiscal_year = %s);
                """,
                (effective_current, effective_current),
            )
        if timetable_params:
            cursor.executemany(
                """
                INSERT INTO ingest_jtta.timetable_targets (
                    fiscal_year,
                    timetable_file,
                    day_label,
                    first_date,
                    last_date
                )
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (fiscal_year, timetable_file) DO UPDATE SET
                    day_label = EXCLUDED.day_label,
                    first_date = EXCLUDED.first_date,
                    last_date = EXCLUDED.last_date,
                    last_seen_at = now();
                """,
                timetable_params,
            )

    logger.info(
        "jtta_discovery_targets_landed",
        extra={"editions": len(edition_params), "timetables": len(timetable_params)},
    )
    return len(edition_params), len(timetable_params)


def land_timetables_raw(
    connection: Connection[Any],
    summary: FetchSummary[TimetableKey],
    payload: Any,
) -> list[TimetableKey]:
    """Upsert one parsed timetable JSON object into ``ingest_jtta.timetables_raw``."""
    return land_timetables_chunk(connection, [(summary, payload)])


def land_timetables_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[TimetableKey], Any]],
) -> list[TimetableKey]:
    """Upsert a chunk of parsed timetable payloads in one transaction.

    An empty payload (``received_count = 0`` slots) never replaces existing
    non-empty data, and ``summary.received_count`` must equal
    ``len(payload["slots"])``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[int, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="timetable")
        fy = validate_jtta_fiscal_year(summary.key.fiscal_year)
        fname = validate_jtta_timetable_file(summary.key.timetable_file)
        if (fy, fname) in seen_keys:
            raise ValueError(
                f"duplicate timetable key ({fy}, {fname!r}) in landing chunk"
            )
        seen_keys.add((fy, fname))

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("slots"), list)
            or not all(isinstance(row, dict) for row in payload["slots"])
        ):
            raise ValueError(
                f"timetable payload for ({fy}, {fname!r}) must be a JSON object "
                "with a 'slots' list of JSON objects"
            )
        actual_count = len(payload["slots"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"timetable received_count ({summary.received_count}) does not "
                f"match slots length ({actual_count}) for ({fy}, {fname!r})"
            )
        raw_params.append(
            (
                fy,
                fname,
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
            INSERT INTO ingest_jtta.timetables_raw (
                fiscal_year,
                timetable_file,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (fiscal_year, timetable_file) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_jtta.timetables_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "jtta_timetable_empty_overwrite_blocked",
            extra={
                "fiscal_year": summary.key.fiscal_year,
                "timetable_file": summary.key.timetable_file,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "jtta_timetables_chunk_landed",
        extra={"timetables": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchSheetKey],
    payload: Any,
) -> list[MatchSheetKey]:
    """Upsert one parsed match sheet JSON object into ``ingest_jtta.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchSheetKey], Any]],
) -> list[MatchSheetKey]:
    """Upsert a chunk of parsed senior singles match sheets in one transaction.

    An empty match sheet (``received_count = 0`` matches) never replaces
    existing non-empty data, and ``summary.received_count`` must equal
    ``len(payload["matches"])``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[int, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="match sheet")
        fy = validate_jtta_fiscal_year(summary.key.fiscal_year)
        cat = validate_jtta_category(summary.key.category)
        if (fy, cat) in seen_keys:
            raise ValueError(
                f"duplicate match sheet key ({fy}, {cat!r}) in landing chunk"
            )
        seen_keys.add((fy, cat))

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("matches"), list)
            or not all(isinstance(row, dict) for row in payload["matches"])
        ):
            raise ValueError(
                f"match sheet payload for ({fy}, {cat!r}) must be a JSON object "
                "with a 'matches' list of JSON objects"
            )
        actual_count = len(payload["matches"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"match sheet received_count ({summary.received_count}) does not "
                f"match matches length ({actual_count}) for ({fy}, {cat!r})"
            )
        raw_params.append(
            (
                fy,
                cat,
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
            INSERT INTO ingest_jtta.matches_raw (
                fiscal_year,
                category,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (fiscal_year, category) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_jtta.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "jtta_matches_empty_overwrite_blocked",
            extra={
                "fiscal_year": summary.key.fiscal_year,
                "category": summary.key.category,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "jtta_matches_chunk_landed",
        extra={"match_sheets": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
