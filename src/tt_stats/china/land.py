"""Transactional PostgreSQL landers and shared keys for ``ingest_china``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.china_routes import validate_ttmedia_slug
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_EVENT_KEY_RE = re.compile(r"^[a-z0-9_]+$", re.ASCII)
_IOC_RE = re.compile(r"^[A-Z]{3}$", re.ASCII)

VALID_UPSTREAM_SOURCES = frozenset(
    {
        "zh_wikipedia",
        "tabletennis_media",
        "takkyu_topic",
        "xaviru",
        "eleven",
        "ctta_scorecard",
        "chinese_archive",
    }
)
VALID_COMPETITION_TYPES = frozenset(
    {
        "national_games",
        "national_championships",
        "cttsl",
    }
)
VALID_GENDER_SCOPES = frozenset({"M", "F", "BOTH"})


@dataclass(frozen=True, slots=True)
class EventTarget:
    """One curated Chinese domestic tournament target for ``event_targets``."""

    event_key: str
    upstream_source: str
    competition_type: str
    season: int
    event_name: str
    gender_scope: str
    source_identifier: str
    start_date: date
    end_date: date
    country: str
    city: str | None
    is_first_to_8_games: bool
    is_current_season: bool
    is_active: bool
    stage_dates: dict[str, str]


@dataclass(frozen=True, slots=True)
class EventKey:
    """Natural key and target metadata for one China event collection."""

    event_key: str
    upstream_source: str
    competition_type: str
    gender_scope: str
    source_identifier: str
    is_first_to_8_games: bool
    effective_end_date: date | None = None


@dataclass(frozen=True, slots=True)
class PlayerSlugKey:
    """Natural key for one ``tabletennis.media`` player profile fetch."""

    player_slug: str


def validate_event_key(value: Any) -> str:
    """Validate a lowercase snake_case China event key."""
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or _EVENT_KEY_RE.fullmatch(value) is None
    ):
        raise ValueError(f"Invalid China event_key: {value!r}")
    return value


def _validate_non_blank_text(value: Any, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-blank string, got {value!r}")
    return value.strip()


def _validate_date(value: Any, *, name: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date, got {value!r}")
    return value


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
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
    targets: Sequence[EventTarget],
) -> int:
    """Upsert curated Chinese domestic event targets into ``event_targets``."""
    if not targets:
        return 0

    rows: list[tuple[Any, ...]] = []
    seen_keys: set[str] = set()
    for target in targets:
        event_key = validate_event_key(target.event_key)
        if event_key in seen_keys:
            raise ValueError(f"duplicate event_key in discovery batch: {event_key!r}")
        seen_keys.add(event_key)

        if target.upstream_source not in VALID_UPSTREAM_SOURCES:
            raise ValueError(f"invalid upstream_source: {target.upstream_source!r}")
        if target.competition_type not in VALID_COMPETITION_TYPES:
            raise ValueError(f"invalid competition_type: {target.competition_type!r}")
        if (
            isinstance(target.season, bool)
            or not isinstance(target.season, int)
            or not (2020 <= target.season <= 2100)
        ):
            raise ValueError(f"invalid season: {target.season!r}")
        event_name = _validate_non_blank_text(target.event_name, name="event_name")
        if target.gender_scope not in VALID_GENDER_SCOPES:
            raise ValueError(f"invalid gender_scope: {target.gender_scope!r}")
        source_id = _validate_non_blank_text(
            target.source_identifier, name="source_identifier"
        )
        start_dt = _validate_date(target.start_date, name="start_date")
        end_dt = _validate_date(target.end_date, name="end_date")
        if (
            not isinstance(target.country, str)
            or _IOC_RE.fullmatch(target.country) is None
        ):
            raise ValueError(f"invalid country IOC code: {target.country!r}")
        city = (
            _validate_non_blank_text(target.city, name="city")
            if target.city is not None
            else None
        )
        is_f8 = _validate_bool(target.is_first_to_8_games, name="is_first_to_8_games")
        is_curr = _validate_bool(target.is_current_season, name="is_current_season")
        is_act = _validate_bool(target.is_active, name="is_active")
        if not isinstance(target.stage_dates, dict):
            raise ValueError("stage_dates must be a dict")
        for stage_key, stage_val in target.stage_dates.items():
            if not isinstance(stage_key, str) or not stage_key.strip():
                raise ValueError(f"invalid stage_dates key: {stage_key!r}")
            if not isinstance(stage_val, str):
                raise ValueError(
                    f"invalid stage_dates value for {stage_key!r}: {stage_val!r}"
                )
            try:
                date.fromisoformat(stage_val)
            except ValueError as err:
                raise ValueError(
                    f"invalid ISO date in stage_dates[{stage_key!r}]: {stage_val!r}"
                ) from err

        rows.append(
            (
                event_key,
                target.upstream_source,
                target.competition_type,
                target.season,
                event_name,
                target.gender_scope,
                source_id,
                start_dt,
                end_dt,
                target.country,
                city,
                is_f8,
                is_curr,
                is_act,
                Jsonb(target.stage_dates),
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_china.event_targets (
                event_key,
                upstream_source,
                competition_type,
                season,
                event_name,
                gender_scope,
                source_identifier,
                start_date,
                end_date,
                country,
                city,
                is_first_to_8_games,
                is_current_season,
                is_active,
                stage_dates
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_key) DO UPDATE SET
                upstream_source = EXCLUDED.upstream_source,
                competition_type = EXCLUDED.competition_type,
                season = EXCLUDED.season,
                event_name = EXCLUDED.event_name,
                gender_scope = EXCLUDED.gender_scope,
                source_identifier = EXCLUDED.source_identifier,
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                country = EXCLUDED.country,
                city = EXCLUDED.city,
                is_first_to_8_games = EXCLUDED.is_first_to_8_games,
                is_current_season = EXCLUDED.is_current_season,
                is_active = EXCLUDED.is_active,
                stage_dates = EXCLUDED.stage_dates,
                last_seen_at = now();
            """,
            rows,
        )

    logger.info("china_event_targets_landed", extra={"events": len(rows)})
    return len(rows)


def land_events_raw(
    connection: Connection[Any],
    summary: FetchSummary[EventKey],
    payload: Any,
) -> list[EventKey]:
    """Upsert one parsed China event JSON object into ``ingest_china.events_raw``."""
    return land_events_chunk(connection, [(summary, payload)])


def land_events_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[EventKey], Any]],
) -> list[EventKey]:
    """Upsert a chunk of parsed China event payloads in one transaction.

    An empty payload (``received_count = 0`` matches) never replaces existing
    non-empty data, and ``summary.received_count`` must equal
    ``len(payload["matches"])``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_keys: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="china event")
        event_key = validate_event_key(summary.key.event_key)
        if event_key in seen_keys:
            raise ValueError(f"duplicate event_key {event_key!r} in landing chunk")
        seen_keys.add(event_key)

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("matches"), list)
            or not all(isinstance(row, dict) for row in payload["matches"])
        ):
            raise ValueError(
                f"china event payload for {event_key!r} must be a JSON object "
                "with a 'matches' list of JSON objects"
            )
        actual_count = len(payload["matches"])
        if summary.received_count != actual_count:
            raise ValueError(
                f"china event received_count ({summary.received_count}) does not "
                f"match matches length ({actual_count}) for {event_key!r}"
            )
        upstream = payload.get("upstream_source")
        if upstream != summary.key.upstream_source:
            raise ValueError(
                f"china event payload upstream_source {upstream!r} does not "
                f"match target {summary.key.upstream_source!r}"
            )

        raw_params.append(
            (
                event_key,
                summary.key.upstream_source,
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
            INSERT INTO ingest_china.events_raw (
                event_key,
                upstream_source,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (event_key) DO UPDATE SET
                upstream_source = EXCLUDED.upstream_source,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_china.events_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "china_event_empty_overwrite_blocked",
            extra={
                "event_key": summary.key.event_key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]


def land_players_raw(
    connection: Connection[Any],
    summary: FetchSummary[PlayerSlugKey],
    payload: Any,
) -> list[PlayerSlugKey]:
    """Upsert one parsed player profile into ``ingest_china.players_raw``."""
    return land_players_chunk(connection, [(summary, payload)])


PLAYER_BIO_FIELDS: tuple[str, ...] = (
    "player_name",
    "player_name_zh",
    "dob",
    "height_cm",
    "country_code",
    "hand",
    "grip",
    "style",
)


def count_player_bio_fields(payload: dict[str, Any]) -> int:
    """Count populated structured bio fields in one player profile payload."""
    return sum(
        1
        for field in PLAYER_BIO_FIELDS
        if payload.get(field) is not None
        and (not isinstance(payload.get(field), str) or payload[field].strip() != "")
    )


def land_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[PlayerSlugKey], Any]],
) -> list[PlayerSlugKey]:
    """Upsert a chunk of parsed ``tabletennis.media`` player profiles.

    An empty profile (``received_count = 0`` populated bio fields) never
    replaces an existing non-empty profile, and ``summary.received_count``
    must match the actual populated bio field count.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_slugs: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="china player profile")
        slug = validate_ttmedia_slug(summary.key.player_slug, name="player_slug")
        if slug in seen_slugs:
            raise ValueError(f"duplicate player_slug {slug!r} in landing chunk")
        seen_slugs.add(slug)

        if not isinstance(payload, dict) or payload.get("player_slug") != slug:
            raise ValueError(
                f"player profile payload for {slug!r} must be a JSON object "
                "with matching player_slug"
            )
        actual_bio_count = count_player_bio_fields(payload)
        if summary.received_count != actual_bio_count:
            raise ValueError(
                f"china player received_count ({summary.received_count}) does not "
                f"match populated bio field count ({actual_bio_count}) for {slug!r}"
            )

        raw_params.append(
            (
                slug,
                "tabletennis_media",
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
            INSERT INTO ingest_china.players_raw (
                player_slug,
                upstream_source,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_slug) DO UPDATE SET
                upstream_source = EXCLUDED.upstream_source,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_china.players_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "china_player_empty_overwrite_blocked",
            extra={
                "player_slug": summary.key.player_slug,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )
    return [summary.key for summary in blocked]
