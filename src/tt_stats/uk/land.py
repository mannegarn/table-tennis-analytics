"""Transactional PostgreSQL landers and shared keys for ``ingest_uk``."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from tt_stats.core.clients.uk_api import UkCompetitionGroup, UkDivisionStage
from tt_stats.core.clients.uk_routes import validate_uk_positive_id
from tt_stats.core.logging_config import get_logger

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.collector import FetchSummary

logger = get_logger(__name__)

MIN_UK_SEASON_YEAR = 2020
MAX_UK_SEASON_YEAR = 2100
MAX_PG_INT32 = 2_147_483_647

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_VALID_GROUPS: frozenset[str] = frozenset({"senior_premier", "women_premier"})
_VALID_STAGES: frozenset[str] = frozenset({"regular", "top_half", "bottom_half"})


@dataclass(frozen=True, slots=True)
class DivisionTarget:
    """One discovered Premier Division bucket for ``ingest_uk.division_targets``."""

    division_id: int
    competition_id: int
    competition_group: UkCompetitionGroup
    season: str
    season_start_year: int
    competition_name: str
    division_name: str
    division_stage: UkDivisionStage
    is_archived: bool
    is_current_season: bool
    raw_competition: dict[str, Any]
    raw_division: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DivisionKey:
    """Natural key for one division results + upcoming fetch."""

    division_id: int
    competition_id: int
    competition_group: UkCompetitionGroup
    season: str
    season_start_year: int


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Natural key and summary metadata for one UK team tie match card fetch."""

    match_id: int
    division_id: int
    competition_id: int
    competition_group: UkCompetitionGroup
    season: str
    season_start_year: int
    division_home_score: int | None = None
    division_away_score: int | None = None
    division_updated_at: str | None = None


def _validate_positive_int32(value: Any, *, name: str) -> int:
    validated = validate_uk_positive_id(value, name=name)
    if validated > MAX_PG_INT32:
        raise ValueError(f"{name} exceeds 32-bit integer maximum: {value!r}")
    return validated


def _validate_optional_non_negative_int(value: Any, *, name: str) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > MAX_PG_INT32
    ):
        raise ValueError(
            f"{name} must be a non-negative 32-bit integer or None, got {value!r}"
        )
    return value


def _validate_group(value: Any) -> UkCompetitionGroup:
    if not isinstance(value, str) or value not in _VALID_GROUPS:
        raise ValueError(f"invalid competition_group: {value!r}")
    return value  # type: ignore[return-value]


def _validate_stage(value: Any) -> UkDivisionStage:
    if not isinstance(value, str) or value not in _VALID_STAGES:
        raise ValueError(f"invalid division_stage: {value!r}")
    return value  # type: ignore[return-value]


def _validate_bool(value: Any, *, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean, got {value!r}")
    return value


def _validate_season_pair(season: Any, season_start_year: Any) -> tuple[str, int]:
    if (
        isinstance(season_start_year, bool)
        or not isinstance(season_start_year, int)
        or not (MIN_UK_SEASON_YEAR <= season_start_year <= MAX_UK_SEASON_YEAR)
    ):
        raise ValueError(
            f"season_start_year must be an integer between "
            f"{MIN_UK_SEASON_YEAR} and {MAX_UK_SEASON_YEAR}, "
            f"got {season_start_year!r}"
        )
    expected = f"{season_start_year}-{season_start_year + 1}"
    if not isinstance(season, str) or season != expected:
        raise ValueError(
            f"season {season!r} does not match season_start_year {season_start_year} "
            f"(expected {expected!r})"
        )
    return season, season_start_year


def _validate_optional_text(value: Any, *, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string or None, got {value!r}")
    stripped = value.strip()
    return stripped if stripped else None


def count_division_ties(payload: Any) -> tuple[int, int]:
    """Return ``(results_count, upcoming_count)`` for a combined division payload."""
    if not isinstance(payload, dict):
        return 0, 0
    results_obj = payload.get("results")
    upcoming_obj = payload.get("upcoming")
    results_list = results_obj.get("matches") if isinstance(results_obj, dict) else None
    upcoming_list = (
        upcoming_obj.get("matches") if isinstance(upcoming_obj, dict) else None
    )
    results_count = len(results_list) if isinstance(results_list, list) else 0
    upcoming_count = len(upcoming_list) if isinstance(upcoming_list, list) else 0
    return results_count, upcoming_count


def count_match_card_sets(payload: Any) -> int:
    """Return the number of rubber/set entries in a ``/matches/{id}/card`` payload."""
    if not isinstance(payload, dict):
        return 0
    sets = payload.get("sets")
    return len(sets) if isinstance(sets, list) else 0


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


def land_division_targets(
    connection: Connection[Any],
    targets: Sequence[DivisionTarget],
    *,
    current_season_start_year: int | None = None,
) -> int:
    """Upsert discovered British League Premier divisions in one transaction.

    An empty batch is a safe no-op. If ``current_season_start_year`` is absent
    from both this batch and Postgres, existing ``is_current_season`` flags are
    preserved so targeted single-season discovery never leaves zero current
    seasons.
    """
    if not targets:
        return 0

    validated_current: int | None = None
    if current_season_start_year is not None:
        if (
            isinstance(current_season_start_year, bool)
            or not isinstance(current_season_start_year, int)
            or not (
                MIN_UK_SEASON_YEAR <= current_season_start_year <= MAX_UK_SEASON_YEAR
            )
        ):
            raise ValueError(
                f"invalid current_season_start_year: {current_season_start_year!r}"
            )
        validated_current = current_season_start_year

    rows: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    incoming_years: set[int] = set()
    marked_current_years: set[int] = set()

    for target in targets:
        div_id = _validate_positive_int32(target.division_id, name="division_id")
        if div_id in seen_ids:
            raise ValueError(f"duplicate division_id in discovery batch: {div_id}")
        seen_ids.add(div_id)

        comp_id = _validate_positive_int32(target.competition_id, name="competition_id")
        group = _validate_group(target.competition_group)
        season, start_year = _validate_season_pair(
            target.season, target.season_start_year
        )
        incoming_years.add(start_year)

        comp_name = (
            target.competition_name.strip()
            if isinstance(target.competition_name, str)
            else ""
        )
        if not comp_name:
            raise ValueError(f"division {div_id} has blank competition_name")

        div_name = (
            target.division_name.strip()
            if isinstance(target.division_name, str)
            else ""
        )
        if not div_name:
            raise ValueError(f"division {div_id} has blank division_name")

        stage = _validate_stage(target.division_stage)
        is_archived = _validate_bool(target.is_archived, name="is_archived")
        is_current = _validate_bool(target.is_current_season, name="is_current_season")
        if is_current:
            marked_current_years.add(start_year)
            if len(marked_current_years) > 1:
                raise ValueError(
                    "multiple seasons marked is_current_season=True in batch: "
                    f"{sorted(marked_current_years)}"
                )
        if validated_current is not None and is_current != (
            start_year == validated_current
        ):
            raise ValueError(
                f"division {div_id} ({season}) is_current_season={is_current} "
                f"disagrees with current_season_start_year={validated_current}"
            )
        if not isinstance(target.raw_competition, dict):
            raise ValueError(f"division {div_id} raw_competition must be a JSON object")
        if not isinstance(target.raw_division, dict):
            raise ValueError(f"division {div_id} raw_division must be a JSON object")

        rows.append(
            (
                div_id,
                comp_id,
                group,
                season,
                start_year,
                comp_name,
                div_name,
                stage,
                is_archived,
                is_current,
                Jsonb(target.raw_competition),
                Jsonb(target.raw_division),
            )
        )

    effective_current = (
        validated_current
        if validated_current is not None
        else (next(iter(marked_current_years)) if marked_current_years else None)
    )

    with connection.transaction(), connection.cursor() as cursor:
        existing_years = {
            int(row["season_start_year"])
            for row in cursor.execute(
                "SELECT DISTINCT season_start_year FROM ingest_uk.division_targets;"
            ).fetchall()
        }
        apply_current_flag = effective_current is not None and (
            effective_current in incoming_years or effective_current in existing_years
        )
        params = [(*row, apply_current_flag) for row in rows]

        cursor.executemany(
            """
            INSERT INTO ingest_uk.division_targets (
                division_id,
                competition_id,
                competition_group,
                season,
                season_start_year,
                competition_name,
                division_name,
                division_stage,
                is_archived,
                is_current_season,
                raw_competition,
                raw_division
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (division_id) DO UPDATE SET
                competition_id = EXCLUDED.competition_id,
                competition_group = EXCLUDED.competition_group,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                competition_name = EXCLUDED.competition_name,
                division_name = EXCLUDED.division_name,
                division_stage = EXCLUDED.division_stage,
                is_archived = EXCLUDED.is_archived,
                is_current_season = CASE
                    WHEN %s THEN EXCLUDED.is_current_season
                    ELSE ingest_uk.division_targets.is_current_season
                END,
                raw_competition = EXCLUDED.raw_competition,
                raw_division = EXCLUDED.raw_division,
                last_seen_at = now();
            """,
            params,
        )
        if apply_current_flag and effective_current is not None:
            cursor.execute(
                """
                UPDATE ingest_uk.division_targets
                SET is_current_season = (season_start_year = %s)
                WHERE is_current_season IS DISTINCT FROM (season_start_year = %s);
                """,
                (effective_current, effective_current),
            )

    logger.info("uk_division_targets_landed", extra={"divisions": len(params)})
    return len(params)


def land_division_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[DivisionKey],
    payload: Any,
) -> list[DivisionKey]:
    """Upsert one combined division results + upcoming payload."""
    return land_division_matches_chunk(connection, [(summary, payload)])


def land_division_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[DivisionKey], Any]],
) -> list[DivisionKey]:
    """Upsert a chunk of UK division results/upcoming payloads in one transaction.

    An empty payload (``received_count = 0``) never replaces existing non-empty
    data, and ``summary.received_count`` must equal ``results_count + upcoming_count``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="division matches")
        div_id = _validate_positive_int32(summary.key.division_id, name="division_id")
        if div_id in seen_ids:
            raise ValueError(f"duplicate division_id in landing chunk: {div_id}")
        seen_ids.add(div_id)

        comp_id = _validate_positive_int32(
            summary.key.competition_id, name="competition_id"
        )
        group = _validate_group(summary.key.competition_group)
        season, start_year = _validate_season_pair(
            summary.key.season, summary.key.season_start_year
        )
        if not isinstance(payload, dict):
            raise ValueError(
                f"division matches payload for {div_id} must be a JSON object"
            )
        results_count, upcoming_count = count_division_ties(payload)
        expected_total = results_count + upcoming_count
        if summary.received_count != expected_total:
            raise ValueError(
                f"division {div_id} received_count ({summary.received_count}) does not "
                f"match results ({results_count}) + upcoming ({upcoming_count})"
            )
        raw_params.append(
            (
                div_id,
                comp_id,
                group,
                season,
                start_year,
                Jsonb(payload),
                summary.status_code,
                summary.received_count,
                results_count,
                upcoming_count,
                summary.payload_sha256,
                summary.fetched_at,
            )
        )

    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO ingest_uk.division_matches_raw (
                division_id,
                competition_id,
                competition_group,
                season,
                season_start_year,
                payload,
                http_status,
                received_count,
                results_count,
                upcoming_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (division_id) DO UPDATE SET
                competition_id = EXCLUDED.competition_id,
                competition_group = EXCLUDED.competition_group,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                results_count = EXCLUDED.results_count,
                upcoming_count = EXCLUDED.upcoming_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_uk.division_matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "uk_division_matches_empty_overwrite_blocked",
            extra={
                "division_id": summary.key.division_id,
                "season": summary.key.season,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "uk_division_matches_chunk_landed",
        extra={"divisions": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]


def land_matches_raw(
    connection: Connection[Any],
    summary: FetchSummary[MatchKey],
    payload: Any,
) -> list[MatchKey]:
    """Upsert one UK team tie match card into ``ingest_uk.matches_raw``."""
    return land_matches_chunk(connection, [(summary, payload)])


def land_matches_chunk(
    connection: Connection[Any],
    items: Sequence[tuple[FetchSummary[MatchKey], Any]],
) -> list[MatchKey]:
    """Upsert a chunk of UK match card payloads in one transaction.

    An empty payload (``received_count = 0`` sets) never replaces existing
    non-empty data, and ``summary.received_count`` must match
    ``count_match_card_sets(payload)``.
    """
    if not items:
        return []

    raw_params: list[tuple[Any, ...]] = []
    seen_ids: set[int] = set()
    for summary, payload in items:
        _validate_summary(summary, what="match card")
        match_id = _validate_positive_int32(summary.key.match_id, name="match_id")
        if match_id in seen_ids:
            raise ValueError(f"duplicate match_id in landing chunk: {match_id}")
        seen_ids.add(match_id)

        div_id = _validate_positive_int32(summary.key.division_id, name="division_id")
        comp_id = _validate_positive_int32(
            summary.key.competition_id, name="competition_id"
        )
        group = _validate_group(summary.key.competition_group)
        season, start_year = _validate_season_pair(
            summary.key.season, summary.key.season_start_year
        )
        home_score = _validate_optional_non_negative_int(
            summary.key.division_home_score, name="division_home_score"
        )
        away_score = _validate_optional_non_negative_int(
            summary.key.division_away_score, name="division_away_score"
        )
        updated_at = _validate_optional_text(
            summary.key.division_updated_at, name="division_updated_at"
        )
        if not isinstance(payload, dict):
            raise ValueError(
                f"match card payload for {match_id} must be a JSON object, "
                f"got {type(payload).__name__}"
            )
        actual_sets = count_match_card_sets(payload)
        if summary.received_count != actual_sets:
            raise ValueError(
                f"match card {match_id} received_count ({summary.received_count}) "
                f"does not match sets count ({actual_sets})"
            )
        raw_params.append(
            (
                match_id,
                div_id,
                comp_id,
                group,
                season,
                start_year,
                home_score,
                away_score,
                updated_at,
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
            INSERT INTO ingest_uk.matches_raw (
                match_id,
                division_id,
                competition_id,
                competition_group,
                season,
                season_start_year,
                division_home_score,
                division_away_score,
                division_updated_at,
                payload,
                http_status,
                received_count,
                payload_sha256,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (match_id) DO UPDATE SET
                division_id = EXCLUDED.division_id,
                competition_id = EXCLUDED.competition_id,
                competition_group = EXCLUDED.competition_group,
                season = EXCLUDED.season,
                season_start_year = EXCLUDED.season_start_year,
                division_home_score = COALESCE(
                    EXCLUDED.division_home_score,
                    ingest_uk.matches_raw.division_home_score
                ),
                division_away_score = COALESCE(
                    EXCLUDED.division_away_score,
                    ingest_uk.matches_raw.division_away_score
                ),
                division_updated_at = COALESCE(
                    EXCLUDED.division_updated_at,
                    ingest_uk.matches_raw.division_updated_at
                ),
                payload = EXCLUDED.payload,
                http_status = EXCLUDED.http_status,
                received_count = EXCLUDED.received_count,
                payload_sha256 = EXCLUDED.payload_sha256,
                fetched_at = EXCLUDED.fetched_at,
                ingested_at = now()
            WHERE ingest_uk.matches_raw.received_count = 0
               OR EXCLUDED.received_count > 0
            RETURNING 1;
            """,
            raw_params,
            returning=True,
        )
        blocked = _collect_blocked(cursor, items)

    for summary in blocked:
        logger.warning(
            "uk_match_card_empty_overwrite_blocked",
            extra={
                "match_id": summary.key.match_id,
                "division_id": summary.key.division_id,
                "http_status": summary.status_code,
                "reason": summary.reason,
            },
        )

    logger.debug(
        "uk_matches_chunk_landed",
        extra={"matches": len(items) - len(blocked), "blocked": len(blocked)},
    )
    return [summary.key for summary in blocked]
