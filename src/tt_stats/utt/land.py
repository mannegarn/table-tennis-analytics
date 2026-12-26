"""Transactional PostgreSQL landers and shared keys for ``ingest_utt``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.utt_routes import (
    validate_utt_document_id,
    validate_utt_season_number,
    validate_utt_slug,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

MAX_PG_INT16 = 32_767
MAX_PG_INT32 = 2_147_483_647

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class SeasonTarget:
    """One discovered in-scope season for ``ingest_utt.season_targets``."""

    season_number: int
    season_document_id: str
    season_api_id: int | None
    published_at: datetime | None
    is_active_upstream: bool
    is_current_season: bool
    raw_season: dict[str, Any]


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and schedule metadata for one UTT match-center fetch."""

    tie_slug: str
    season_number: int
    schedule_team1_score: int | None = None
    schedule_team2_score: int | None = None
    schedule_event_status: str | None = None


def _validate_optional_non_negative_int(
    value: Any,
    *,
    name: str,
    maximum: int = MAX_PG_INT32,
) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > maximum
    ):
        raise ValueError(
            f"{name} must be a non-negative integer <= {maximum} or None, got {value!r}"
        )
    return value


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_optional_aware_datetime(value: Any, *, name: str) -> datetime | None:
    if value is None:
        return None
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(f"{name} must be a timezone-aware datetime or None: {value!r}")
    return value


def _validate_optional_text(value: Any, *, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string or None, got {value!r}")
    stripped = value.strip()
    return stripped if stripped else None


def parse_optional_non_negative_score(
    value: Any,
    *,
    maximum: int = MAX_PG_INT16,
) -> int | None:
    """Parse an optional non-negative UTT integer/digit-string score, or ``None``.

    Treats ``None`` and blank strings as ``None``; raises ``ValueError`` on
    booleans, floats, negative numbers, non-digit strings, or oversized values.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"invalid score: {value!r}")
    if isinstance(value, int):
        if 0 <= value <= maximum:
            return value
        raise ValueError(f"score out of range: {value!r}")
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        if len(stripped) <= 9 and stripped.isascii() and stripped.isdigit():
            parsed = int(stripped)
            if parsed <= maximum:
                return parsed
            raise ValueError(f"score out of range: {value!r}")
    raise ValueError(f"invalid score: {value!r}")


def _positive_score(value: Any) -> bool:
    try:
        parsed = parse_optional_non_negative_score(value)
    except ValueError:
        return False
    return parsed is not None and parsed > 0


def _has_real_player(players: Any) -> bool:
    """Return True when ``players`` contains at least one non-blank player entry."""
    if not isinstance(players, list):
        return False
    for player in players:
        if not isinstance(player, dict):
            continue
        for field in ("player_id", "player_name"):
            raw = player.get(field)
            if isinstance(raw, str) and raw.strip():
                return True
    return False


def _has_nonzero_game(games: Any) -> bool:
    """Return True when ``games`` contains at least one game with positive points."""
    if not isinstance(games, list):
        return False
    for game in games:
        if not isinstance(game, dict):
            continue
        if _positive_score(game.get("team_1_Game_Score")) or _positive_score(
            game.get("team_2_Game_Score")
        ):
            return True
    return False


def _rubber_is_populated(rubber: Any) -> bool:
    """Return True when one UTT rubber object holds players, scores, or game points."""
    if not isinstance(rubber, dict):
        return False
    if _has_real_player(rubber.get("team_1_players")) or _has_real_player(
        rubber.get("team_2_players")
    ):
        return True
    if _positive_score(rubber.get("team_1_score")) or _positive_score(
        rubber.get("team_2_score")
    ):
        return True
    return _has_nonzero_game(rubber.get("games"))


def count_fixture_ties(payload: Any) -> int:
    """Count fixture tie rows in a UTT ``/api/fixtures`` payload."""
    if not isinstance(payload, dict):
        return 0
    data = payload.get("data")
    if not isinstance(data, dict):
        return 0
    fixtures = data.get("fixturesAndResults")
    if not isinstance(fixtures, list):
        return 0
    return len(fixtures)


def count_populated_rubbers(payload: Any) -> int:
    """Count populated rubbers in a UTT ``/api/utt/match-center`` payload.

    Shared by ``utt.matches.check_payload`` and ``land_matches_chunk`` so
    ``received_count`` is always derived identically: real ties return ``> 0``
    while empty or all-zero placeholder shells return ``0``, preventing empty
    overwrites of already-landed match-center payloads.
    """
    if not isinstance(payload, dict):
        return 0
    data = payload.get("data")
    if not isinstance(data, dict):
        return 0
    matches = data.get("matches")
    if not isinstance(matches, list):
        return 0
    return sum(1 for rubber in matches if _rubber_is_populated(rubber))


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


def land_season_targets(
    connection: Connection[Any],
    seasons: Sequence[SeasonTarget],
    *,
    current_season_number: int | None = None,
) -> int:
    """Upsert discovered UTT seasons into ``ingest_utt.season_targets``.

    Empty ``seasons`` is a safe no-op that preserves existing
    ``is_current_season`` flags. When ``current_season_number`` is absent from
    both this batch and Postgres, existing ``is_current_season`` flags are
    preserved so targeted ``--seasons`` discovery never clears the active
    current-season marker.
    """
    if not seasons:
        return 0

    validated_current: int | None = (
        validate_utt_season_number(current_season_number)
        if current_season_number is not None
        else None
    )

    season_rows: list[tuple[Any, ...]] = []
    season_numbers_seen: set[int] = set()
    doc_ids_seen: set[str] = set()
    incoming_by_doc_id: dict[str, int] = {}
    marked_current_numbers: set[int] = set()

    for target in seasons:
        snum = validate_utt_season_number(target.season_number)
        if snum in season_numbers_seen:
            raise ValueError(f"duplicate season_number in discovery batch: {snum}")
        season_numbers_seen.add(snum)

        doc_id = validate_utt_document_id(
            target.season_document_id, name="season_document_id"
        )
        if doc_id in doc_ids_seen:
            raise ValueError(f"duplicate season_document_id in batch: {doc_id}")
        doc_ids_seen.add(doc_id)
        incoming_by_doc_id[doc_id] = snum

        api_id = _validate_optional_non_negative_int(
            target.season_api_id, name="season_api_id"
        )
        pub_at = _validate_optional_aware_datetime(
            target.published_at, name="published_at"
        )
        is_active = _validate_bool(target.is_active_upstream, name="is_active_upstream")
        is_current = _validate_bool(target.is_current_season, name="is_current_season")
        if is_current:
            marked_current_numbers.add(snum)
            if len(marked_current_numbers) > 1:
                raise ValueError(
                    "multiple seasons marked is_current_season=True in batch: "
                    f"{sorted(marked_current_numbers)}"
                )
        if validated_current is not None and is_current != (snum == validated_current):
            raise ValueError(
                f"season {snum} is_current_season={is_current} disagrees with "
                f"current_season_number={validated_current}"
            )
        if not isinstance(target.raw_season, dict):
            raise ValueError(f"season {snum} raw_season must be a JSON object")

        season_rows.append(
            (
                snum,
                doc_id,
                api_id,
                pub_at,
                is_active,
                is_current,
                Jsonb(target.raw_season),
            )
        )

    effective_current = (
        validated_current
        if validated_current is not None
        else (next(iter(marked_current_numbers)) if marked_current_numbers else None)
    )

    with connection.transaction(), connection.cursor() as cursor:
        existing_rows = cursor.execute(
            """
            SELECT season_number, season_document_id
            FROM ingest_utt.season_targets;
            """
        ).fetchall()
        existing_numbers = {int(row["season_number"]) for row in existing_rows}
        existing_by_doc_id = {
            str(row["season_document_id"]): int(row["season_number"])
            for row in existing_rows
        }
        for doc_id, snum in incoming_by_doc_id.items():
            existing_snum = existing_by_doc_id.get(doc_id)
            if existing_snum is not None and existing_snum != snum:
                raise ValueError(
                    f"season_document_id {doc_id!r} already belongs to season "
                    f"{existing_snum}; refusing conflicting season_number {snum}"
                )

        # Only overwrite is_current_season flags when the target current season
        # is either in this batch or already exists in season_targets.
        apply_current_flag = effective_current is not None and (
            effective_current in season_numbers_seen
            or effective_current in existing_numbers
        )
        season_params = [(*row, apply_current_flag) for row in season_rows]

        cursor.executemany(
            """
            INSERT INTO ingest_utt.season_targets (
                season_number,
                season_document_id,
                season_api_id,
                published_at,
                is_active_upstream,
                is_current_season,
                raw_season
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (season_number) DO UPDATE SET
                season_document_id = EXCLUDED.season_document_id,
                season_api_id = EXCLUDED.season_api_id,
                published_at = EXCLUDED.published_at,
                is_active_upstream = EXCLUDED.is_active_upstream,
                is_current_season = CASE
                    WHEN %s THEN EXCLUDED.is_current_season
                    ELSE ingest_utt.season_targets.is_current_season
                END,
                raw_season = EXCLUDED.raw_season,
                updated_at = now();
            """,
            season_params,
        )
        if apply_current_flag and effective_current is not None:
            cursor.execute(
                """
                UPDATE ingest_utt.season_targets
                SET is_current_season = (season_number = %s),
                    updated_at = now()
                WHERE is_current_season IS DISTINCT FROM (season_number = %s);
                """,
                (effective_current, effective_current),
            )

    logger.info(
        "utt_season_targets_landed",
        extra={"seasons": len(season_params)},
    )
    return len(season_params)


def land_fixtures_raw(
    connection: Connection[Any],
    summary: FetchSummary[int],
    payload: Any,
) -> list[int]:
    """Upsert one UTT season fixtures payload into ``ingest_utt.fixtures_raw``."""
    return land_fixtures_chunk(connection, [(summary, payload)])


def land_fixtures_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[int], Any]],
) -> list[int]:
    """Upsert a chunk of UTT season fixture payloads in one transaction.

    An empty payload (``received_count = 0``) never replaces existing non-empty
    data, and ``summary.received_count`` must match ``count_fixture_ties(payload)``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_seasons: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="fixtures")
        snum = validate_utt_season_number(summary.key)
        if snum in seen_seasons:
            raise ValueError(f"duplicate season_number in landing chunk: {snum}")
        seen_seasons.add(snum)

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("data"), dict)
            or not isinstance(payload["data"].get("fixturesAndResults"), list)
            or not all(
                isinstance(row, dict) for row in payload["data"]["fixturesAndResults"]
            )
        ):
            raise ValueError(
                f"fixtures payload for season {snum} must be an object with "
                "data.fixturesAndResults list of JSON objects"
            )
        actual_count = count_fixture_ties(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"fixtures received_count ({summary.received_count}) does not "
                f"match payload length ({actual_count}) for season {snum}"
            )
        raw_params.append(
            (
                snum,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_utt.fixtures_raw (
                season_number,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (season_number) DO UPDATE SET
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_utt.fixtures_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "utt_fixtures_empty_overwrite_blocked",
            extra={
                "season_number": summary.key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "utt_fixtures_chunk_landed",
        extra={"seasons": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    payload: Any,
) -> list[MatchKey]:
    """Upsert one UTT match-center payload into ``ingest_utt.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], Any]],
) -> list[MatchKey]:
    """Upsert a chunk of UTT match-center payloads in one transaction.

    An empty payload (``received_count = 0`` populated rubbers) never replaces
    existing populated data, and ``summary.received_count`` must match
    ``count_populated_rubbers(payload)``. Transient ``NULL`` schedule scores or
    eventStatus do not erase stored schedule metadata on conflict.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_slugs: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="match center")
        slug = validate_utt_slug(summary.key.tie_slug)
        snum = validate_utt_season_number(summary.key.season_number)
        if slug in seen_slugs:
            raise ValueError(f"duplicate tie_slug in landing chunk: {slug}")
        seen_slugs.add(slug)

        score1 = _validate_optional_non_negative_int(
            summary.key.schedule_team1_score,
            name="schedule_team1_score",
            maximum=MAX_PG_INT16,
        )
        score2 = _validate_optional_non_negative_int(
            summary.key.schedule_team2_score,
            name="schedule_team2_score",
            maximum=MAX_PG_INT16,
        )
        event_status = _validate_optional_text(
            summary.key.schedule_event_status,
            name="schedule_event_status",
        )
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("data"), dict)
            or not isinstance(payload["data"].get("matches"), list)
            or not all(isinstance(row, dict) for row in payload["data"]["matches"])
        ):
            raise ValueError(
                f"match-center payload for {slug} must be an object with "
                "data.matches list of JSON objects"
            )
        actual_count = count_populated_rubbers(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"match-center received_count ({summary.received_count}) does not "
                f"match populated rubbers ({actual_count}) for tie {slug}"
            )
        raw_params.append(
            (
                slug,
                snum,
                score1,
                score2,
                event_status,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_utt.matches_raw (
                tie_slug,
                season_number,
                schedule_team1_score,
                schedule_team2_score,
                schedule_event_status,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tie_slug) DO UPDATE SET
                season_number = EXCLUDED.season_number,
                schedule_team1_score = COALESCE(
                    EXCLUDED.schedule_team1_score,
                    ingest_utt.matches_raw.schedule_team1_score
                ),
                schedule_team2_score = COALESCE(
                    EXCLUDED.schedule_team2_score,
                    ingest_utt.matches_raw.schedule_team2_score
                ),
                schedule_event_status = COALESCE(
                    EXCLUDED.schedule_event_status,
                    ingest_utt.matches_raw.schedule_event_status
                ),
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_utt.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "utt_match_center_empty_overwrite_blocked",
            extra={
                "tie_slug": summary.key.tie_slug,
                "season_number": summary.key.season_number,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "utt_matches_chunk_landed",
        extra={"ties": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
