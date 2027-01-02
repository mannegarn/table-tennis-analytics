"""Transactional PostgreSQL landers and shared keys for ``ingest_ttbl_damen``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.ttbl_damen_routes import _validate_competition_type
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_VALID_GROUP_TYPES_BY_COMP: dict[str, frozenset[str]] = {
    "ligen": frozenset({"RegularSeason", "PlayOff"}),
    "pokalspiele": frozenset({"PokalQuali", "PokalFinalFour"}),
}


@dataclass(frozen=True, slots=True)
class GroupTarget:
    """One discovered row for ``ingest_ttbl_damen.group_targets``."""

    season: str
    group_id: str
    season_slug: str
    competition_type: str
    group_slug: str
    group_name: str
    group_type: str
    is_current_season: bool = False


@dataclass(frozen=True, slots=True)
class GroupKey:
    """Natural key and routing metadata for one TTBL Damen group schedule."""

    season: str
    group_id: str
    season_slug: str
    competition_type: str
    group_slug: str
    group_type: str


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and routing metadata for one finished TTBL Damen tie."""

    meeting_id: str
    season: str
    group_id: str
    season_slug: str
    competition_type: str
    group_slug: str
    group_type: str
    meeting_state: str


@dataclass(frozen=True, slots=True)
class ClickTtGroupKey:
    """Natural key and routing metadata for one click-TT group schedule."""

    season: str
    group_id: str
    competition_type: str
    championship: str
    group_name: str
    group_type: str


@dataclass(frozen=True, slots=True)
class ClickTtMatchKey:
    """Natural key and routing metadata for one finished click-TT tie."""

    meeting_id: str
    season: str
    group_id: str
    competition_type: str
    championship: str
    group_type: str
    meeting_state: str


def group_entity_key(key: GroupKey) -> str:
    """Return the ``ingest_runs.entity_key`` representation for a group."""
    return f"{key.season}:{key.group_id}"


def clicktt_group_entity_key(key: ClickTtGroupKey) -> str:
    """Return the ``ingest_runs.entity_key`` representation for a click-TT group."""
    return f"{key.season}:{key.group_id}"


def _validate_non_blank(value: str, *, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}")
    return value


def _validate_group_type(competition_type: str, group_type: str) -> str:
    allowed = _VALID_GROUP_TYPES_BY_COMP[competition_type]
    if group_type not in allowed:
        raise ValueError(
            f"Invalid group_type {group_type!r} for competition_type "
            f"{competition_type!r}; expected one of {sorted(allowed)}"
        )
    return group_type


def _validate_summary[KeyT](summary: FetchSummary[KeyT], *, what: str) -> None:
    if summary.error is not None:
        raise ValueError(f"cannot land a failed {what}: {summary.error}")
    if summary.status_code is None or summary.payload_sha256 is None:
        raise ValueError(f"summary for {what} is missing status or payload hash")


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


def land_group_targets(
    connection: Connection[Any],
    targets: Sequence[GroupTarget],
    *,
    current_seasons: Mapping[str, str] | None = None,
) -> int:
    """Upsert discovered group targets and reconcile ``is_current_season``.

    Empty ``targets`` is a safe no-op so a partial/empty discovery never clears
    existing ``is_current_season`` flags.
    """
    if not targets:
        return 0

    if current_seasons is not None:
        for comp_type, season in current_seasons.items():
            _validate_competition_type(comp_type)
            _validate_non_blank(season, name=f"current_seasons[{comp_type!r}]")

    params: list[tuple[Any, ...]] = []
    for target in targets:
        _validate_non_blank(target.season, name="season")
        _validate_non_blank(target.group_id, name="group_id")
        _validate_non_blank(target.season_slug, name="season_slug")
        _validate_competition_type(target.competition_type)
        _validate_non_blank(target.group_slug, name="group_slug")
        _validate_non_blank(target.group_name, name="group_name")
        _validate_group_type(target.competition_type, target.group_type)
        params.append(
            (
                target.season,
                target.group_id,
                target.season_slug,
                target.competition_type,
                target.group_slug,
                target.group_name,
                target.group_type,
                target.is_current_season,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ttbl_damen.group_targets (
                season,
                group_id,
                season_slug,
                competition_type,
                group_slug,
                group_name,
                group_type,
                is_current_season
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, group_id) DO UPDATE SET
                season_slug = EXCLUDED.season_slug,
                competition_type = EXCLUDED.competition_type,
                group_slug = EXCLUDED.group_slug,
                group_name = EXCLUDED.group_name,
                group_type = EXCLUDED.group_type,
                is_current_season = EXCLUDED.is_current_season,
                last_seen_at = now();
            """,
            params,
        )
        if current_seasons is not None:
            for comp_type, current_season in current_seasons.items():
                if any(
                    t.competition_type == comp_type and t.season == current_season
                    for t in targets
                ):
                    cursor.execute(
                        """
                        UPDATE ingest_ttbl_damen.group_targets
                        SET is_current_season = FALSE
                        WHERE is_current_season
                          AND competition_type = %s
                          AND season <> %s;
                        """,
                        (comp_type, current_season),
                    )

    logger.info(
        "ttbl_damen_group_targets_landed",
        extra={
            "targets": len(targets),
            "current_seasons": dict(current_seasons) if current_seasons else None,
        },
    )
    return len(targets)


def land_group_raw(
    connection: Connection[Any],
    summary: FetchSummary[GroupKey],
    payload: Any,
) -> list[GroupKey]:
    """Upsert one schedule payload into ``ingest_ttbl_damen.groups_raw``."""
    return land_groups_chunk(connection, [(summary, payload)])


def land_groups_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[GroupKey], Any]],
) -> list[GroupKey]:
    """Upsert a chunk of group schedule payloads in one transaction.

    Uses a ``received_count`` empty-overwrite guard so an empty upstream
    response cannot clobber a previously populated group schedule.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="group")
        _validate_non_blank(summary.key.season, name="season")
        _validate_non_blank(summary.key.group_id, name="group_id")
        _validate_competition_type(summary.key.competition_type)
        raw_params.append(
            (
                summary.key.season,
                summary.key.group_id,
                summary.key.competition_type,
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
            INSERT INTO ingest_ttbl_damen.groups_raw (
                season,
                group_id,
                competition_type,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, group_id) DO UPDATE SET
                competition_type = EXCLUDED.competition_type,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl_damen.groups_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_damen_group_empty_overwrite_blocked",
            extra={
                "season": summary.key.season,
                "group_id": summary.key.group_id,
                "competition_type": summary.key.competition_type,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_damen_groups_chunk_landed",
        extra={"groups": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_match_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    payload: Any,
) -> list[MatchKey]:
    """Upsert one tie payload into ``ingest_ttbl_damen.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], Any]],
) -> list[MatchKey]:
    """Upsert a chunk of tie match reports in one transaction."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload in items:
        _validate_summary(summary, what="match")
        _validate_non_blank(summary.key.meeting_id, name="meeting_id")
        _validate_non_blank(summary.key.season, name="season")
        _validate_non_blank(summary.key.group_id, name="group_id")
        _validate_competition_type(summary.key.competition_type)
        _validate_non_blank(summary.key.meeting_state, name="meeting_state")
        raw_params.append(
            (
                summary.key.meeting_id,
                summary.key.season,
                summary.key.group_id,
                summary.key.competition_type,
                summary.key.meeting_state,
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
            INSERT INTO ingest_ttbl_damen.matches_raw (
                meeting_id,
                season,
                group_id,
                competition_type,
                meeting_state,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (meeting_id) DO UPDATE SET
                season = EXCLUDED.season,
                group_id = EXCLUDED.group_id,
                competition_type = EXCLUDED.competition_type,
                meeting_state = EXCLUDED.meeting_state,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl_damen.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_damen_match_empty_overwrite_blocked",
            extra={
                "meeting_id": summary.key.meeting_id,
                "season": summary.key.season,
                "group_id": summary.key.group_id,
                "competition_type": summary.key.competition_type,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_damen_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def _unpack_clicktt_payload(value: object, *, what: str) -> tuple[dict[str, Any], str]:
    """Validate and unpack ``(parsed_payload_dict, raw_html)`` for click-TT landers."""
    if not isinstance(value, tuple) or len(value) != 2:
        raise ValueError(
            f"expected (payload, raw_html) tuple for {what}, got {type(value).__name__}"
        )
    payload, raw_html = value
    if not isinstance(payload, dict):
        raise ValueError(
            f"expected dict payload for {what}, got {type(payload).__name__}"
        )
    _validate_non_blank(raw_html, name=f"{what} raw_html")
    return payload, raw_html


def land_clicktt_group_raw(
    connection: Connection[Any],
    summary: FetchSummary[ClickTtGroupKey],
    payload_and_html: tuple[dict[str, Any], str],
) -> list[ClickTtGroupKey]:
    """Upsert one click-TT schedule into ``ingest_ttbl_damen.clicktt_groups_raw``."""
    return land_clicktt_groups_chunk(connection, [(summary, payload_and_html)])


def land_clicktt_groups_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[ClickTtGroupKey], Any]],
) -> list[ClickTtGroupKey]:
    """Upsert a chunk of click-TT group schedule payloads in one transaction.

    Uses a ``received_count`` empty-overwrite guard so an empty upstream
    response cannot clobber a previously populated group schedule.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload_and_html in items:
        _validate_summary(summary, what="clicktt_group")
        _validate_non_blank(summary.key.season, name="season")
        _validate_non_blank(summary.key.group_id, name="group_id")
        _validate_competition_type(summary.key.competition_type)
        _validate_non_blank(summary.key.championship, name="championship")
        payload, raw_html = _unpack_clicktt_payload(
            payload_and_html, what="clicktt_group"
        )
        raw_params.append(
            (
                summary.key.season,
                summary.key.group_id,
                summary.key.competition_type,
                summary.key.championship,
                Jsonb(payload),
                raw_html,
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ttbl_damen.clicktt_groups_raw (
                season,
                group_id,
                competition_type,
                championship,
                payload,
                raw_html,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season, group_id) DO UPDATE SET
                competition_type = EXCLUDED.competition_type,
                championship = EXCLUDED.championship,
                payload = EXCLUDED.payload,
                raw_html = EXCLUDED.raw_html,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl_damen.clicktt_groups_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_damen_clicktt_group_empty_overwrite_blocked",
            extra={
                "season": summary.key.season,
                "group_id": summary.key.group_id,
                "competition_type": summary.key.competition_type,
                "championship": summary.key.championship,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_damen_clicktt_groups_chunk_landed",
        extra={"groups": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_clicktt_match_raw(
    connection: Connection[Any],
    summary: FetchSummary[ClickTtMatchKey],
    payload_and_html: tuple[dict[str, Any], str],
) -> list[ClickTtMatchKey]:
    """Upsert one click-TT tie report into ``clicktt_matches_raw``."""
    return land_clicktt_matches_chunk(connection, [(summary, payload_and_html)])


def land_clicktt_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[ClickTtMatchKey], Any]],
) -> list[ClickTtMatchKey]:
    """Upsert a chunk of click-TT tie match reports in one transaction."""
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    for summary, payload_and_html in items:
        _validate_summary(summary, what="clicktt_match")
        _validate_non_blank(summary.key.meeting_id, name="meeting_id")
        _validate_non_blank(summary.key.season, name="season")
        _validate_non_blank(summary.key.group_id, name="group_id")
        _validate_competition_type(summary.key.competition_type)
        _validate_non_blank(summary.key.championship, name="championship")
        _validate_non_blank(summary.key.meeting_state, name="meeting_state")
        payload, raw_html = _unpack_clicktt_payload(
            payload_and_html, what="clicktt_match"
        )
        raw_params.append(
            (
                summary.key.meeting_id,
                summary.key.season,
                summary.key.group_id,
                summary.key.competition_type,
                summary.key.championship,
                summary.key.meeting_state,
                Jsonb(payload),
                raw_html,
                summary.status_code,
                summary.received_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ttbl_damen.clicktt_matches_raw (
                meeting_id,
                season,
                group_id,
                competition_type,
                championship,
                meeting_state,
                payload,
                raw_html,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (meeting_id) DO UPDATE SET
                season = EXCLUDED.season,
                group_id = EXCLUDED.group_id,
                competition_type = EXCLUDED.competition_type,
                championship = EXCLUDED.championship,
                meeting_state = EXCLUDED.meeting_state,
                payload = EXCLUDED.payload,
                raw_html = EXCLUDED.raw_html,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_ttbl_damen.clicktt_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ttbl_damen_clicktt_match_empty_overwrite_blocked",
            extra={
                "meeting_id": summary.key.meeting_id,
                "season": summary.key.season,
                "group_id": summary.key.group_id,
                "competition_type": summary.key.competition_type,
                "championship": summary.key.championship,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ttbl_damen_clicktt_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
