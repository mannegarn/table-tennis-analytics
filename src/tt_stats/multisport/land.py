"""Transactional PostgreSQL landers and shared keys for ``ingest_multisport``."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.multisport_routes import (
    validate_multisport_lang,
    validate_wiki_title,
)
from tt_stats.core.logging_config import get_logger
from tt_stats.multisport.catalog import MultisportPageSpec

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$", re.ASCII)

VALID_PAGE_ROLES: frozenset[str] = frozenset({"ms", "ws", "mt", "wt", "both_singles"})


@dataclass(frozen=True, slots=True)
class MultisportPageKey:
    """Natural key and target metadata for one Multisport Wikipedia page fetch."""

    page_key: str
    event_key: str
    lang: str
    page_title: str
    page_role: str


@dataclass(frozen=True, slots=True)
class MultisportPageLandingPayload:
    """Complete parsed page bundle landed into ``ingest_multisport.pages_raw``."""

    page_id: int
    revid: int
    canonical_title: str
    raw_wikitext: str
    title_resolutions: dict[str, Any]
    parsed_payload: dict[str, Any]
    diagnostics: dict[str, Any]
    parser_version: str


def validate_multisport_key(value: Any, *, name: str) -> str:
    """Validate a lowercase snake_case Multisport page_key or event_key."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or _KEY_RE.fullmatch(value) is None
    ):
        raise ValueError(f"Invalid Multisport {name}: {value!r}")
    return value


def _validate_non_blank_text(value: Any, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string, got {value!r}")
    return value.strip()


def _coerce_iso_date(value: Any, *, name: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip())
        except ValueError as err:
            raise ValueError(f"invalid ISO date for {name}: {value!r}") from err
    raise ValueError(f"{name} must be a date or ISO date string, got {value!r}")


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_positive_int(value: Any, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return value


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


def land_event_targets(
    connection: Connection[Any],
    targets: Sequence[MultisportPageSpec],
) -> int:
    """Upsert curated Multisport Wikipedia targets into ``event_targets``."""
    if not targets:
        return 0

    rows: list[tuple[Any, ...]] = []
    seen_page_keys: set[str] = set()
    seen_lang_titles: set[tuple[str, str]] = set()
    for target in targets:
        page_key = validate_multisport_key(target.page_key, name="page_key")
        if page_key in seen_page_keys:
            raise ValueError(f"duplicate page_key in discovery batch: {page_key!r}")
        seen_page_keys.add(page_key)

        event_key = validate_multisport_key(target.event_key, name="event_key")
        event_name = _validate_non_blank_text(target.event_name, name="event_name")
        event_type = _validate_non_blank_text(target.event_type, name="event_type")
        lang = validate_multisport_lang(target.lang)
        page_title = validate_wiki_title(target.page_title)
        if (lang, page_title) in seen_lang_titles:
            raise ValueError(
                f"duplicate (lang, page_title) in discovery batch: "
                f"({lang!r}, {page_title!r})"
            )
        seen_lang_titles.add((lang, page_title))

        if target.page_role not in VALID_PAGE_ROLES:
            raise ValueError(f"invalid page_role: {target.page_role!r}")

        city = _validate_non_blank_text(target.city, name="city")
        country = _validate_non_blank_text(target.country, name="country")
        continent_code = _validate_non_blank_text(
            target.continent_code, name="continent_code"
        )
        timezone = _validate_non_blank_text(target.timezone, name="timezone")
        start_dt = _coerce_iso_date(target.event_start_date, name="event_start_date")
        end_dt = _coerce_iso_date(target.event_end_date, name="event_end_date")
        if end_dt < start_dt:
            raise ValueError(
                f"event_end_date ({end_dt}) precedes event_start_date ({start_dt}) "
                f"for {page_key!r}"
            )

        if not isinstance(target.round_dates, Mapping):
            raise ValueError(f"round_dates must be a mapping for {page_key!r}")
        validated_round_dates: dict[str, str] = {}
        for round_key, round_val in target.round_dates.items():
            if not isinstance(round_key, str) or not round_key.strip():
                raise ValueError(
                    f"invalid round_dates key {round_key!r} for {page_key!r}"
                )
            round_dt = _coerce_iso_date(round_val, name=f"round_dates[{round_key!r}]")
            validated_round_dates[round_key] = round_dt.isoformat()

        is_active = _validate_bool(target.is_active, name="is_active")
        superseded_by = (
            _validate_non_blank_text(target.superseded_by, name="superseded_by")
            if target.superseded_by is not None
            else None
        )

        rows.append(
            (
                page_key,
                event_key,
                event_name,
                event_type,
                lang,
                page_title,
                target.page_role,
                city,
                country,
                continent_code,
                timezone,
                start_dt,
                end_dt,
                Jsonb(validated_round_dates),
                is_active,
                superseded_by,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_multisport.event_targets (
                page_key,
                event_key,
                event_name,
                event_type,
                lang,
                page_title,
                page_role,
                city,
                country,
                continent_code,
                timezone,
                event_start_date,
                event_end_date,
                round_dates,
                is_active,
                superseded_by
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (page_key) DO UPDATE SET
                event_key = EXCLUDED.event_key,
                event_name = EXCLUDED.event_name,
                event_type = EXCLUDED.event_type,
                lang = EXCLUDED.lang,
                page_title = EXCLUDED.page_title,
                page_role = EXCLUDED.page_role,
                city = EXCLUDED.city,
                country = EXCLUDED.country,
                continent_code = EXCLUDED.continent_code,
                timezone = EXCLUDED.timezone,
                event_start_date = EXCLUDED.event_start_date,
                event_end_date = EXCLUDED.event_end_date,
                round_dates = EXCLUDED.round_dates,
                is_active = EXCLUDED.is_active,
                superseded_by = EXCLUDED.superseded_by,
                last_seen_at = now();
            """,
            rows,
        )

    logger.info("multisport_event_targets_landed", extra={"pages": len(rows)})
    return len(rows)


def land_page_raw(
    connection: Connection[Any],
    summary: FetchSummary[MultisportPageKey],
    payload: MultisportPageLandingPayload,
) -> list[MultisportPageKey]:
    """Upsert one parsed Multisport Wikipedia page into ``pages_raw``."""
    return land_pages_chunk(connection, [(summary, payload)])


def land_pages_chunk(
    connection: Connection[Any],
    items: Sequence[
        tuple[FetchSummary[MultisportPageKey], MultisportPageLandingPayload]
    ],
) -> list[MultisportPageKey]:
    """Upsert a chunk of parsed Multisport Wikipedia pages in one transaction.

    Computes ``received_count`` directly from ``len(parsed_payload["matches"])``
    and requires non-blank ``raw_wikitext`` (otherwise forcing ``received_count``
    to ``0``) so neither empty wikitext nor a 0-match parser bug can overwrite
    already-landed real data.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_page_keys: set[str] = set()
    seen_lang_page_ids: set[tuple[str, int]] = set()

    for summary, payload in items:
        _validate_summary(summary, what="multisport page")
        if not isinstance(payload, MultisportPageLandingPayload):
            raise ValueError(
                f"multisport page payload must be MultisportPageLandingPayload, "
                f"got {type(payload).__name__}"
            )

        page_key = validate_multisport_key(summary.key.page_key, name="page_key")
        if page_key in seen_page_keys:
            raise ValueError(f"duplicate page_key {page_key!r} in landing chunk")
        seen_page_keys.add(page_key)

        event_key = validate_multisport_key(summary.key.event_key, name="event_key")
        lang = validate_multisport_lang(summary.key.lang)
        page_id = _validate_positive_int(payload.page_id, name="page_id")
        revid = _validate_positive_int(payload.revid, name="revid")
        if (lang, page_id) in seen_lang_page_ids:
            raise ValueError(
                f"duplicate (lang, page_id) ({lang!r}, {page_id}) in landing chunk"
            )
        seen_lang_page_ids.add((lang, page_id))

        canonical_title = _validate_non_blank_text(
            payload.canonical_title, name="canonical_title"
        )
        if not isinstance(payload.raw_wikitext, str):
            raise ValueError(f"raw_wikitext must be a string for {page_key!r}")
        if not isinstance(payload.title_resolutions, dict):
            raise ValueError(f"title_resolutions must be a dict for {page_key!r}")
        if (
            not isinstance(payload.parsed_payload, dict)
            or not isinstance(payload.parsed_payload.get("matches"), list)
            or not all(
                isinstance(row, dict) for row in payload.parsed_payload["matches"]
            )
        ):
            raise ValueError(
                f"parsed_payload for {page_key!r} must be a JSON object "
                "with a 'matches' list of JSON objects"
            )
        if not isinstance(payload.diagnostics, dict):
            raise ValueError(f"diagnostics must be a dict for {page_key!r}")
        parser_version = _validate_non_blank_text(
            str(payload.parser_version), name="parser_version"
        )

        # Compute received_count strictly here from parsed matches + non-blank
        # wikitext so neither blank wikitext nor a 0-match bug can bypass the
        # SQL empty-overwrite guard.
        has_wikitext = bool(payload.raw_wikitext.strip())
        computed_received_count = (
            len(payload.parsed_payload["matches"]) if has_wikitext else 0
        )

        raw_params.append(
            (
                page_key,
                event_key,
                lang,
                page_id,
                revid,
                canonical_title,
                payload.raw_wikitext,
                Jsonb(payload.title_resolutions),
                Jsonb(payload.parsed_payload),
                Jsonb(payload.diagnostics),
                parser_version,
                summary.status_code,
                computed_received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_multisport.pages_raw (
                page_key,
                event_key,
                lang,
                page_id,
                revid,
                canonical_title,
                raw_wikitext,
                title_resolutions,
                parsed_payload,
                diagnostics,
                parser_version,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (page_key) DO UPDATE SET
                event_key = EXCLUDED.event_key,
                lang = EXCLUDED.lang,
                page_id = EXCLUDED.page_id,
                revid = EXCLUDED.revid,
                canonical_title = EXCLUDED.canonical_title,
                raw_wikitext = EXCLUDED.raw_wikitext,
                title_resolutions = EXCLUDED.title_resolutions,
                parsed_payload = EXCLUDED.parsed_payload,
                diagnostics = EXCLUDED.diagnostics,
                parser_version = EXCLUDED.parser_version,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_multisport.pages_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "multisport_page_empty_overwrite_blocked",
            extra={
                "page_key": summary.key.page_key,
                "event_key": summary.key.event_key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]
