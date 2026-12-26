"""Discover in-scope India UTT seasons into ``ingest_utt.season_targets``."""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from psycopg import Connection

from tt_stats.core.cli import quiet_http_logs
from tt_stats.core.clients.http import ApiError, ApiPayloadError
from tt_stats.core.clients.utt_api import UttClient, parse_utt_season_title
from tt_stats.core.clients.utt_routes import (
    MAX_UTT_SEASON_NUMBER,
    validate_utt_document_id,
    validate_utt_season_number,
)
from tt_stats.core.config import get_settings
from tt_stats.core.db import get_connection
from tt_stats.core.logging_config import configure_logging, get_logger
from tt_stats.core.progress import plural
from tt_stats.utt.land import (
    MAX_PG_INT32,
    SeasonTarget,
    land_season_targets,
)

logger = get_logger(__name__)

_ISO_DATE_PREFIX_RE = re.compile(
    r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])",
    re.ASCII,
)

_KNOWN_SEASONS_SQL = """
SELECT season_number
FROM ingest_utt.season_targets
WHERE season_number = ANY(%(seasons)s::smallint[]);
"""


def parse_positive_season_arg(raw: str) -> int:
    """Parse one positive 16-bit integer ``--seasons`` CLI value (e.g. ``6``)."""
    cleaned = raw.strip()
    if (
        not cleaned
        or len(cleaned) > 5
        or not cleaned.isascii()
        or not cleaned.isdigit()
    ):
        raise argparse.ArgumentTypeError(
            f"invalid positive integer season number: {raw!r}"
        )
    value = int(cleaned)
    if value <= 0 or value > MAX_UTT_SEASON_NUMBER:
        raise argparse.ArgumentTypeError(
            f"--seasons values must be positive 16-bit integers, got {value}"
        )
    return value


def validate_season_number_list(seasons: Sequence[int]) -> list[int]:
    """Validate and deduplicate explicit UTT season numbers before lookup."""
    if not seasons:
        raise ValueError("seasons cannot be empty")
    deduped: list[int] = []
    seen: set[int] = set()
    for raw in seasons:
        validated = validate_utt_season_number(raw)
        if validated not in seen:
            seen.add(validated)
            deduped.append(validated)
    return deduped


def check_known_seasons(
    connection: Connection[Any],
    seasons: Sequence[int],
) -> list[int]:
    """Validate season numbers and verify every one exists in ``season_targets``."""
    requested = validate_season_number_list(seasons)
    rows = connection.execute(_KNOWN_SEASONS_SQL, {"seasons": requested}).fetchall()
    known = {int(row["season_number"]) for row in rows}
    unknown = [num for num in requested if num not in known]
    if unknown:
        raise ValueError(
            f"Unknown UTT season number(s) not in ingest_utt.season_targets: "
            f"{unknown}; run tt-utt-discover first"
        )
    return requested


def _parse_optional_iso_timestamptz(
    raw: Any,
    *,
    field_name: str,
    context: str,
) -> datetime | None:
    """Parse an optional ISO-8601 timestamp into a UTC timezone-aware datetime."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    cleaned = raw.strip()
    if not cleaned:
        return None
    if _ISO_DATE_PREFIX_RE.match(cleaned) is None:
        raise ApiPayloadError(f"{context} unparseable {field_name}: {raw!r}")
    try:
        parsed_dt = datetime.fromisoformat(cleaned)
    except ValueError as error:
        raise ApiPayloadError(f"{context} unparseable {field_name}: {raw!r}") from error
    if parsed_dt.tzinfo is None:
        return parsed_dt.replace(tzinfo=UTC)
    return parsed_dt.astimezone(UTC)


def _parse_optional_non_negative_int(
    raw: Any,
    *,
    field_name: str,
    context: str,
) -> int | None:
    if raw is None:
        return None
    if (
        isinstance(raw, bool)
        or not isinstance(raw, int)
        or not (0 <= raw <= MAX_PG_INT32)
    ):
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    return raw


def _parse_bool(
    raw: Any,
    *,
    field_name: str,
    context: str,
    default: bool = False,
) -> bool:
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ApiPayloadError(f"{context} invalid {field_name}: {raw!r}")
    return raw


def _parse_document_id_or_payload_error(raw: Any, *, context: str) -> str:
    if not isinstance(raw, str):
        raise ApiPayloadError(f"{context} invalid documentId: {raw!r}")
    try:
        return validate_utt_document_id(raw.strip(), name="documentId")
    except ValueError as error:
        raise ApiPayloadError(f"{context} invalid documentId: {raw!r}") from error


async def discover_targets(
    client: UttClient,
    *,
    seasons: Sequence[int] | None = None,
    start_season: int | None = None,
) -> tuple[list[SeasonTarget], int]:
    """Discover India UTT seasons from ``/api/seasons``.

    Returns ``(season_targets, current_season_number)`` where
    ``current_season_number`` is always computed as ``max(season_number)``
    across all discovered in-scope seasons BEFORE applying any ``--seasons``
    filter, so targeted runs never overwrite ``is_current_season`` wrongly.
    """
    requested = validate_season_number_list(seasons) if seasons is not None else None
    requested_set = set(requested) if requested is not None else None

    resolved_start = (
        get_settings().utt_start_season if start_season is None else start_season
    )
    validate_utt_season_number(resolved_start)

    response = await client.fetch_seasons()
    raw_seasons: list[dict[str, Any]] = response.data["data"]
    if not raw_seasons:
        raise ApiPayloadError(
            "No seasons returned by UTT /api/seasons",
            status_code=response.status_code,
        )

    parsed_meta: list[
        tuple[int, str, int | None, datetime | None, bool, dict[str, Any]]
    ] = []
    skipped: list[str] = []
    seen_numbers: set[int] = set()
    seen_doc_ids: set[str] = set()

    for raw_season in raw_seasons:
        raw_title = raw_season.get("title")
        season_number = parse_utt_season_title(raw_title)
        if season_number is None:
            skipped.append(f"{raw_season.get('id')!r}:{raw_title!r}")
            continue
        if season_number < resolved_start and (
            requested_set is None or season_number not in requested_set
        ):
            skipped.append(
                f"{raw_season.get('id')!r}:Season {season_number} "
                f"(< start_season={resolved_start})"
            )
            continue

        ctx = f"UTT Season {season_number}"
        doc_id = _parse_document_id_or_payload_error(
            raw_season.get("documentId"), context=ctx
        )
        if season_number in seen_numbers:
            raise ApiPayloadError(
                f"UTT /api/seasons returned duplicate season_number={season_number}"
            )
        if doc_id in seen_doc_ids:
            raise ApiPayloadError(
                f"UTT /api/seasons returned duplicate documentId={doc_id}"
            )
        seen_numbers.add(season_number)
        seen_doc_ids.add(doc_id)

        api_id = _parse_optional_non_negative_int(
            raw_season.get("id"), field_name="id", context=ctx
        )
        published_at = _parse_optional_iso_timestamptz(
            raw_season.get("publishedAt"), field_name="publishedAt", context=ctx
        )
        is_active_upstream = _parse_bool(
            raw_season.get("activeSeason"),
            field_name="activeSeason",
            context=ctx,
            default=False,
        )
        parsed_meta.append(
            (
                season_number,
                doc_id,
                api_id,
                published_at,
                is_active_upstream,
                raw_season,
            )
        )

    if skipped:
        logger.info(
            "utt_discover_skipped_seasons",
            extra={"count": len(skipped), "seasons": skipped},
        )

    if not parsed_meta:
        raise ApiPayloadError(
            f"No in-scope UTT seasons found among {len(raw_seasons)} seasons"
        )

    parsed_meta.sort(key=lambda item: item[0])
    # Compute max season number BEFORE applying any explicit --seasons filter.
    current_season_number = max(item[0] for item in parsed_meta)

    if requested is not None and requested_set is not None:
        available = {item[0] for item in parsed_meta}
        unknown = [num for num in requested if num not in available]
        if unknown:
            raise ValueError(
                f"Unknown UTT season number(s): {unknown}; "
                f"available: {sorted(available)}"
            )
        selected_meta = [item for item in parsed_meta if item[0] in requested_set]
    else:
        selected_meta = parsed_meta

    targets = [
        SeasonTarget(
            season_number=snum,
            season_document_id=doc_id,
            season_api_id=api_id,
            published_at=pub_at,
            is_active_upstream=is_active,
            is_current_season=(snum == current_season_number),
            raw_season=raw_season,
        )
        for snum, doc_id, api_id, pub_at, is_active, raw_season in selected_meta
    ]
    return targets, current_season_number


async def _run_discover(
    *,
    seasons: Sequence[int] | None,
    start_season: int,
) -> tuple[list[SeasonTarget], int]:
    async with UttClient() as client:
        return await discover_targets(
            client,
            seasons=seasons,
            start_season=start_season,
        )


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-utt-discover``."""
    parser = argparse.ArgumentParser(
        description=(
            "Discover in-scope India UTT seasons from ultimatetabletennis.in "
            "into ingest_utt.season_targets."
        )
    )
    parser.add_argument(
        "--seasons",
        nargs="+",
        type=parse_positive_season_arg,
        default=None,
        help="Optional UTT season numbers to discover (e.g. 6 7).",
    )
    args = parser.parse_args(argv)

    configure_logging()
    settings = get_settings()
    quiet_http_logs(settings)

    try:
        season_targets, current_season_number = asyncio.run(
            _run_discover(
                seasons=args.seasons,
                start_season=settings.utt_start_season,
            )
        )
        with get_connection(autocommit=True) as connection:
            landed_seasons = land_season_targets(
                connection,
                season_targets,
                current_season_number=current_season_number,
            )
    except (ApiError, ValueError) as error:
        logger.error("utt_discover_failed", extra={"error": str(error)})
        print(f"UTT discovery failed: {error}", file=sys.stderr)  # noqa: T201
        return 1

    print(  # noqa: T201
        f"Discovered {landed_seasons:,} {plural(landed_seasons, 'season')} -> "
        "ingest_utt.season_targets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
