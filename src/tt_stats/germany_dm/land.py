"""Transactional PostgreSQL landers and keys for ``ingest_germany_dm``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.germany_dm_routes import (
    GermanyDmCategory,
    GermanyDmDrawStage,
    validate_germany_dm_category,
    validate_germany_dm_draw_file,
    validate_germany_dm_mktt_id,
    validate_germany_dm_stage,
    validate_germany_dm_subdir,
    validate_germany_dm_year,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_GERMANY_DM_DRAW as ENDPOINT_GERMANY_DM_DRAW,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_GERMANY_DM_SCHEDULE as ENDPOINT_GERMANY_DM_SCHEDULE,
)
from tt_stats.core.ingest_runs import (
    ENDPOINT_GERMANY_DM_STARTERS as ENDPOINT_GERMANY_DM_STARTERS,
)
from tt_stats.core.logging_config import get_logger
from tt_stats.germany_dm.parse import count_decided_matches

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class EditionTarget:
    """One discovered German National Championships edition."""

    event_year: int
    mktt_id: str
    subdir: str
    edition_number: int | None
    edition_label: str
    city: str
    start_date: date
    end_date: date
    last_updated_at: datetime | None
    is_current_edition: bool
    raw_edition: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DrawTarget:
    """One discovered senior singles KO or group HTML file for an edition."""

    event_year: int
    draw_file: str
    category: GermanyDmCategory
    stage: GermanyDmDrawStage
    group_label: str | None = None


@dataclass(frozen=True, slots=True)
class EditionKey:
    """Natural key for edition-level fetches (``starters.html`` / ``zeitplan.html``)."""

    event_year: int
    subdir: str
    start_date: date | None = None
    effective_end_date: date | None = None


@dataclass(frozen=True, slots=True)
class DrawKey:
    """Natural key for one KO bracket or group detail page fetch."""

    event_year: int
    subdir: str
    draw_file: str
    category: GermanyDmCategory
    stage: GermanyDmDrawStage
    group_label: str | None = None
    start_date: date | None = None
    effective_end_date: date | None = None


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_date(value: Any, *, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date, got {value!r}")
    return value


def _validate_optional_aware_datetime(value: Any, *, name: str) -> datetime | None:
    if value is None:
        return None
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(
            f"{name} must be timezone-aware datetime or None, got {value!r}"
        )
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
    draws: Sequence[DrawTarget],
    *,
    current_event_year: int | None = None,
) -> tuple[int, int]:
    """Upsert discovered Germany DM editions and draw targets in one transaction."""
    if not editions:
        if draws:
            raise ValueError("cannot land draw_targets without edition_targets")
        return 0, 0

    validated_current: int | None = (
        validate_germany_dm_year(current_event_year)
        if current_event_year is not None
        else None
    )

    edition_rows: list[tuple[Any, ...]] = []
    years_seen: set[int] = set()
    mktt_ids_seen: set[str] = set()
    marked_current_years: set[int] = set()

    for edition in editions:
        yr = validate_germany_dm_year(edition.event_year)
        if yr in years_seen:
            raise ValueError(f"duplicate event_year in discovery batch: {yr}")
        years_seen.add(yr)

        mktt_id = validate_germany_dm_mktt_id(edition.mktt_id)
        if mktt_id in mktt_ids_seen:
            raise ValueError(f"duplicate mktt_id in discovery batch: {mktt_id!r}")
        mktt_ids_seen.add(mktt_id)

        subdir = validate_germany_dm_subdir(edition.subdir)
        if edition.edition_number is not None and (
            isinstance(edition.edition_number, bool)
            or not isinstance(edition.edition_number, int)
            or edition.edition_number <= 0
        ):
            raise ValueError(
                f"edition {yr} edition_number must be positive int or None, "
                f"got {edition.edition_number!r}"
            )
        label = _validate_non_blank_text(edition.edition_label, name="edition_label")
        city = _validate_non_blank_text(edition.city, name="city")
        start_dt = _validate_date(edition.start_date, name="start_date")
        end_dt = _validate_date(edition.end_date, name="end_date")
        updated_at = _validate_optional_aware_datetime(
            edition.last_updated_at, name="last_updated_at"
        )
        is_current = _validate_bool(
            edition.is_current_edition, name="is_current_edition"
        )
        if is_current:
            marked_current_years.add(yr)
            if len(marked_current_years) > 1:
                raise ValueError(
                    "multiple editions marked is_current_edition=True in batch: "
                    f"{sorted(marked_current_years)}"
                )
        if validated_current is not None and is_current != (yr == validated_current):
            raise ValueError(
                f"edition {yr} is_current_edition={is_current} disagrees with "
                f"current_event_year={validated_current}"
            )
        if not isinstance(edition.raw_edition, dict):
            raise ValueError(f"edition {yr} raw_edition must be a JSON object")

        edition_rows.append(
            (
                yr,
                mktt_id,
                subdir,
                edition.edition_number,
                label,
                city,
                start_dt,
                end_dt,
                updated_at,
                is_current,
                Jsonb(edition.raw_edition),
            )
        )

    effective_current = (
        validated_current
        if validated_current is not None
        else (next(iter(marked_current_years)) if marked_current_years else None)
    )

    draw_params: list[tuple[Any, ...]] = []
    seen_draw_keys: set[tuple[int, str]] = set()
    for draw in draws:
        yr = validate_germany_dm_year(draw.event_year)
        if yr not in years_seen:
            raise ValueError(
                f"draw {draw.draw_file!r} references event_year={yr} "
                "not present in edition batch"
            )
        fname = validate_germany_dm_draw_file(draw.draw_file)
        if (yr, fname) in seen_draw_keys:
            raise ValueError(
                f"duplicate draw target ({yr}, {fname!r}) in discovery batch"
            )
        seen_draw_keys.add((yr, fname))
        cat = validate_germany_dm_category(draw.category)
        stage = validate_germany_dm_stage(draw.stage)
        if stage == "group":
            group_label: str | None = _validate_non_blank_text(
                draw.group_label, name="group_label"
            )
        else:
            if draw.group_label is not None:
                raise ValueError(
                    f"KO draw ({yr}, {fname!r}) must have group_label=None"
                )
            group_label = None
        draw_params.append((yr, fname, cat, stage, group_label))

    with connection.transaction(), connection.cursor() as cursor:
        existing_years = {
            int(row["event_year"])
            for row in cursor.execute(
                "SELECT event_year FROM ingest_germany_dm.edition_targets;"
            ).fetchall()
        }
        apply_current_flag = effective_current is not None and (
            effective_current in years_seen or effective_current in existing_years
        )
        edition_params = [(*row, apply_current_flag) for row in edition_rows]

        cursor.executemany(
            """
            INSERT INTO ingest_germany_dm.edition_targets (
                event_year,
                mktt_id,
                subdir,
                edition_number,
                edition_label,
                city,
                start_date,
                end_date,
                last_updated_at,
                is_current_edition,
                raw_edition
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_year) DO UPDATE SET
                mktt_id = EXCLUDED.mktt_id,
                subdir = EXCLUDED.subdir,
                edition_number = EXCLUDED.edition_number,
                edition_label = EXCLUDED.edition_label,
                city = EXCLUDED.city,
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                last_updated_at = EXCLUDED.last_updated_at,
                is_current_edition = CASE
                    WHEN %s THEN EXCLUDED.is_current_edition
                    ELSE ingest_germany_dm.edition_targets.is_current_edition
                END,
                raw_edition = EXCLUDED.raw_edition,
                last_seen_at = now();
            """,
            edition_params,
        )
        if apply_current_flag and effective_current is not None:
            cursor.execute(
                """
                UPDATE ingest_germany_dm.edition_targets
                SET is_current_edition = (event_year = %s)
                WHERE is_current_edition IS DISTINCT FROM (event_year = %s);
                """,
                (effective_current, effective_current),
            )
        if draw_params:
            cursor.executemany(
                """
                INSERT INTO ingest_germany_dm.draw_targets (
                    event_year,
                    draw_file,
                    category,
                    stage,
                    group_label
                )
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (event_year, draw_file) DO UPDATE SET
                    category = EXCLUDED.category,
                    stage = EXCLUDED.stage,
                    group_label = EXCLUDED.group_label,
                    last_seen_at = now();
                """,
                draw_params,
            )

    logger.info(
        "germany_dm_discovery_targets_landed",
        extra={"editions": len(edition_params), "draws": len(draw_params)},
    )
    return len(edition_params), len(draw_params)


def land_starters_raw(
    connection: Connection[Any],
    summary: FetchSummary[EditionKey],
    payload: Any,
) -> list[EditionKey]:
    """Upsert one parsed ``starters.html`` payload into ``starters_raw``."""
    return land_starters_chunk(connection, [(summary, payload)])


def land_starters_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[EditionKey], Any]],
) -> list[EditionKey]:
    """Upsert a chunk of parsed starter lists with empty-overwrite protection."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_years: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="starters")
        yr = validate_germany_dm_year(summary.key.event_year)
        if yr in seen_years:
            raise ValueError(f"duplicate starters event_year ({yr}) in landing chunk")
        seen_years.add(yr)

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("players"), list)
            or not all(isinstance(row, dict) for row in payload["players"])
        ):
            raise ValueError(
                f"starters payload for {yr} must be a JSON object with a 'players' list"
            )
        actual_count = len(payload["players"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"starters received_count ({summary.received_count}) does not "
                f"match players length ({actual_count}) for {yr}"
            )
        raw_params.append(
            (
                yr,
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
            INSERT INTO ingest_germany_dm.starters_raw (
                event_year,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_year) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_germany_dm.starters_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "germany_dm_starters_empty_overwrite_blocked",
            extra={
                "event_year": summary.key.event_year,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_schedules_raw(
    connection: Connection[Any],
    summary: FetchSummary[EditionKey],
    payload: Any,
) -> list[EditionKey]:
    """Upsert one parsed ``zeitplan.html`` payload into ``schedules_raw``."""
    return land_schedules_chunk(connection, [(summary, payload)])


def land_schedules_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[EditionKey], Any]],
) -> list[EditionKey]:
    """Upsert a chunk of parsed schedules with empty-overwrite protection."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_years: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="schedule")
        yr = validate_germany_dm_year(summary.key.event_year)
        if yr in seen_years:
            raise ValueError(f"duplicate schedule event_year ({yr}) in landing chunk")
        seen_years.add(yr)

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("slots"), list)
            or not all(isinstance(row, dict) for row in payload["slots"])
        ):
            raise ValueError(
                f"schedule payload for {yr} must be a JSON object with a 'slots' list"
            )
        actual_count = len(payload["slots"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"schedule received_count ({summary.received_count}) does not "
                f"match slots length ({actual_count}) for {yr}"
            )
        raw_params.append(
            (
                yr,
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
            INSERT INTO ingest_germany_dm.schedules_raw (
                event_year,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_year) DO UPDATE SET
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_germany_dm.schedules_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "germany_dm_schedule_empty_overwrite_blocked",
            extra={
                "event_year": summary.key.event_year,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_draws_raw(
    connection: Connection[Any],
    summary: FetchSummary[DrawKey],
    payload: Any,
) -> list[DrawKey]:
    """Upsert one parsed KO or group draw payload into ``draws_raw``."""
    return land_draws_chunk(connection, [(summary, payload)])


def land_draws_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[DrawKey], Any]],
) -> list[DrawKey]:
    """Upsert a chunk of parsed draw pages with decided-match overwrite protection.

    ``summary.received_count`` must equal ``count_decided_matches(payload)`` so
    an empty or unscored stub (``0`` decided matches) can never replace real
    landed results.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_keys: set[tuple[int, str]] = set()
    for summary, payload in items:
        _validate_summary(summary, what="draw")
        yr = validate_germany_dm_year(summary.key.event_year)
        fname = validate_germany_dm_draw_file(summary.key.draw_file)
        cat = validate_germany_dm_category(summary.key.category)
        stage = validate_germany_dm_stage(summary.key.stage)
        if (yr, fname) in seen_keys:
            raise ValueError(f"duplicate draw key ({yr}, {fname!r}) in landing chunk")
        seen_keys.add((yr, fname))

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("matches"), list)
            or not all(isinstance(row, dict) for row in payload["matches"])
        ):
            raise ValueError(
                f"draw payload for ({yr}, {fname!r}) must be a JSON object "
                "with a 'matches' list"
            )
        decided_count = count_decided_matches(payload)
        if summary.received_count != decided_count:
            raise ValueError(
                f"draw received_count ({summary.received_count}) does not "
                f"match decided matches count ({decided_count}) for ({yr}, {fname!r})"
            )
        raw_params.append(
            (
                yr,
                fname,
                cat,
                stage,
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
            INSERT INTO ingest_germany_dm.draws_raw (
                event_year,
                draw_file,
                category,
                stage,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_year, draw_file) DO UPDATE SET
                category = EXCLUDED.category,
                stage = EXCLUDED.stage,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_germany_dm.draws_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "germany_dm_draw_empty_overwrite_blocked",
            extra={
                "event_year": summary.key.event_year,
                "draw_file": summary.key.draw_file,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]
