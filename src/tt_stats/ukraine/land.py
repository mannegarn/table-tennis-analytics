"""Transactional PostgreSQL landers and shared keys for ``ingest_ukraine``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, TypeGuard

from psycopg.types.json import Jsonb

from tt_stats.core.clients.ukraine_routes import (
    validate_ukraine_player_id,
    validate_ukraine_slug,
)
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


@dataclass(frozen=True, slots=True)
class PlayerKey:
    """Natural key and current slug for one Ukraine player overview fetch."""

    player_id: str
    player_slug: str


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _match_or_game_has_result(item: Any) -> bool:
    """Return True when a match/rubber dict carries a played score or -1 walkover."""
    if not isinstance(item, dict):
        return False
    pa = item.get("pointsA")
    px = item.get("pointsX")
    if not (_is_int(pa) and _is_int(px)):
        return False
    if pa < 0 or px < 0:
        return True
    return (pa + px) > 0


def count_tournament_rubbers(payload: Any) -> int:
    """Count non-cloned scored/walkover rubbers or matches in a tournament payload.

    Shared by ``ukraine.tournaments.check_payload`` and ``land_tournaments_chunk``
    so ``received_count`` is always derived identically: real tournaments return
    ``> 0`` while empty/unplayed shells return ``0``, blocking empty overwrites.
    """
    if not isinstance(payload, dict):
        return 0
    stages = payload.get("stages")
    if not isinstance(stages, list):
        return 0

    total = 0
    for stage in stages:
        if not isinstance(stage, dict):
            continue
        draws = stage.get("draws")
        if not isinstance(draws, list):
            continue
        for draw in draws:
            if not isinstance(draw, dict):
                continue
            matches = draw.get("matches")
            if not isinstance(matches, list):
                continue
            for match in matches:
                if not isinstance(match, dict):
                    continue
                if match.get("isCloned") is True:
                    continue
                games = match.get("games")
                if isinstance(games, list) and games:
                    counted = sum(1 for g in games if _match_or_game_has_result(g))
                    if counted > 0:
                        total += counted
                    elif _match_or_game_has_result(match):
                        total += 1
                elif _match_or_game_has_result(match):
                    total += 1
    return total


def count_player_overview_items(payload: Any) -> int:
    """Return ``1`` for a populated player overview object, ``0`` otherwise."""
    if not isinstance(payload, dict):
        return 0
    raw_name = payload.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        return 1
    return 0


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


def land_tournament_targets(
    connection: Connection[Any],
    slugs: Sequence[str],
) -> int:
    """Upsert discovered candidate slugs into ``ingest_ukraine.tournament_targets``.

    Preserves ``is_active = FALSE`` on slugs already deactivated with a
    non-null ``exclusion_reason`` so discovery runs never re-queue confirmed
    out-of-scope or pre-2021 tournaments.
    """
    if not slugs:
        return 0

    validated: list[str] = []
    seen: set[str] = set()
    for raw_slug in slugs:
        slug = validate_ukraine_slug(raw_slug, name="tournament_slug")
        if slug not in seen:
            seen.add(slug)
            validated.append(slug)

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ukraine.tournament_targets (
                tournament_slug,
                is_active
            )
            VALUES (%s, TRUE)
            ON CONFLICT (tournament_slug) DO UPDATE SET
                is_active = CASE
                    WHEN ingest_ukraine.tournament_targets.exclusion_reason IS NOT NULL
                        THEN FALSE
                    ELSE TRUE
                END,
                updated_at = now();
            """,
            [(slug,) for slug in validated],
        )

    logger.info(
        "ukraine_tournament_targets_landed",
        extra={"tournaments": len(validated)},
    )
    return len(validated)


def land_tournaments_raw(
    connection: Connection[Any],
    summary: FetchSummary[str],
    payload: Any,
) -> list[str]:
    """Upsert one Ukrainian tournament payload into ``tournaments_raw``."""
    return land_tournaments_chunk(connection, [(summary, payload)])


def land_tournaments_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[str], Any]],
) -> list[str]:
    """Upsert a chunk of Ukrainian tournament payloads in one transaction.

    Items flagged with ``summary.facts["excluded_reason"]`` deactivate the
    corresponding ``tournament_targets`` row instead of landing raw data.
    In-scope items enforce empty-overwrite protection (``received_count = 0``
    never replaces populated data) and assert ``summary.received_count`` matches
    ``count_tournament_rubbers(payload)``.
    """
    if not items:
        return []

    to_deactivate: list[tuple[str, str]] = []
    raw_items: list[tuple[FetchSummary[str], Any]] = []
    raw_params: list[tuple[Any, ...]] = []
    seen_slugs: set[str] = set()

    for summary, payload in items:
        _validate_summary(summary, what="tournament")
        slug = validate_ukraine_slug(summary.key, name="tournament_slug")
        if slug in seen_slugs:
            raise ValueError(f"duplicate tournament_slug in landing chunk: {slug}")
        seen_slugs.add(slug)

        excluded_reason = summary.facts.get("excluded_reason")
        if excluded_reason is not None:
            if not isinstance(excluded_reason, str) or not excluded_reason.strip():
                raise ValueError(
                    f"invalid excluded_reason for {slug}: {excluded_reason!r}"
                )
            to_deactivate.append((excluded_reason.strip(), slug))
            continue

        if not isinstance(payload, dict):
            raise ValueError(
                f"tournament payload for {slug} must be a JSON object, "
                f"got {type(payload).__name__}"
            )
        raw_id = payload.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError(f"tournament payload for {slug} missing non-blank id")
        series = payload.get("series")
        raw_series_slug = series.get("slug") if isinstance(series, dict) else None
        if not isinstance(raw_series_slug, str) or not raw_series_slug.strip():
            raise ValueError(
                f"tournament payload for {slug} missing non-blank series.slug"
            )
        actual_count = count_tournament_rubbers(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"tournament received_count ({summary.received_count}) does not "
                f"match counted rubbers ({actual_count}) for {slug}"
            )

        raw_items.append((summary, payload))
        raw_params.append(
            (
                slug,
                raw_id.strip(),
                raw_series_slug.strip().lower(),
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    blocked: list[FetchSummary[str]] = []
    with connection.transaction(), connection.cursor() as cursor:
        if to_deactivate:
            cursor.executemany(
                """
                UPDATE ingest_ukraine.tournament_targets
                SET is_active = FALSE,
                    exclusion_reason = %s,
                    updated_at = now()
                WHERE tournament_slug = %s;
                """,
                to_deactivate,
            )
        if raw_params:
            cursor.executemany(
                """
                INSERT INTO ingest_ukraine.tournaments_raw (
                    tournament_slug,
                    tournament_id,
                    series_slug,
                    payload,
                    payload_sha256,
                    received_count,
                    fetched_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tournament_slug) DO UPDATE SET
                    tournament_id = EXCLUDED.tournament_id,
                    series_slug = EXCLUDED.series_slug,
                    payload = EXCLUDED.payload,
                    payload_sha256 = EXCLUDED.payload_sha256,
                    received_count = EXCLUDED.received_count,
                    fetched_at = EXCLUDED.fetched_at
                WHERE ingest_ukraine.tournaments_raw.received_count = 0
                   OR EXCLUDED.received_count > 0
                RETURNING 1;
                """,
                raw_params,
                returning=True,
            )
            blocked = _collect_blocked(cursor, raw_items)

    for reason, slug in to_deactivate:
        logger.info(
            "ukraine_tournament_excluded_after_fetch",
            extra={"tournament_slug": slug, "exclusion_reason": reason},
        )
    for summary in blocked:
        logger.warning(
            "ukraine_tournament_empty_overwrite_blocked",
            extra={
                "tournament_slug": summary.key,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ukraine_tournaments_chunk_landed",
        extra={
            "landed": len(raw_items) - len(blocked),
            "excluded": len(to_deactivate),
            "blocked": len(blocked),
        },
    )
    return [summary.key for summary in blocked]


def land_players_raw(
    connection: Connection[Any],
    summary: FetchSummary[PlayerKey],
    payload: Any,
) -> list[PlayerKey]:
    """Upsert one Ukrainian player overview payload into ``players_raw``."""
    return land_players_chunk(connection, [(summary, payload)])


def land_players_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[PlayerKey], Any]],
) -> list[PlayerKey]:
    """Upsert a chunk of Ukrainian player overview payloads in one transaction.

    An empty payload (``received_count = 0``) never replaces an existing
    populated player overview, and ``summary.received_count`` must match
    ``count_player_overview_items(payload)``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[str] = set()
    for summary, payload in items:
        _validate_summary(summary, what="player overview")
        player_id = validate_ukraine_player_id(summary.key.player_id)
        player_slug = validate_ukraine_slug(summary.key.player_slug, name="player_slug")
        if player_id in seen_ids:
            raise ValueError(f"duplicate player_id in landing chunk: {player_id}")
        seen_ids.add(player_id)

        if not isinstance(payload, dict):
            raise ValueError(
                f"player overview payload for {player_id} must be a JSON object, "
                f"got {type(payload).__name__}"
            )
        actual_count = count_player_overview_items(payload)
        if summary.received_count != actual_count:
            raise ValueError(
                f"player overview received_count ({summary.received_count}) does not "
                f"match payload count ({actual_count}) for {player_id}"
            )
        raw_params.append(
            (
                player_id,
                player_slug,
                Jsonb(payload),
                summary.payload_sha256,
                summary.received_count,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_ukraine.players_raw (
                player_id,
                player_slug,
                payload,
                payload_sha256,
                received_count,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (player_id) DO UPDATE SET
                player_slug = EXCLUDED.player_slug,
                payload = EXCLUDED.payload,
                payload_sha256 = EXCLUDED.payload_sha256,
                received_count = EXCLUDED.received_count,
                fetched_at = EXCLUDED.fetched_at
            WHERE ingest_ukraine.players_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "ukraine_player_empty_overwrite_blocked",
            extra={
                "player_id": summary.key.player_id,
                "player_slug": summary.key.player_slug,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "ukraine_players_chunk_landed",
        extra={"players": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
