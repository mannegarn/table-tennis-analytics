"""Collect British League Premier division fixtures into ``division_matches_raw``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, cast

from tt_stats.core.clients.http import ApiResponse
from tt_stats.core.clients.uk_api import UkClient, UkCompetitionGroup
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_UK_DIVISION_MATCHES
from tt_stats.uk.discover import check_known_seasons, parse_uk_season_arg
from tt_stats.uk.land import (
    DivisionKey,
    count_division_ties,
    land_division_matches_chunk,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active / upcoming divisions first, then new historical divisions.
_PENDING_DIVISIONS_SQL = """
SELECT
    p.division_id,
    p.competition_id,
    p.competition_group,
    p.season,
    p.season_start_year,
    p.reason
FROM ingest_uk.divisions_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_season' THEN 0
        WHEN 'has_upcoming' THEN 1
        ELSE 2
    END,
    p.season_start_year DESC,
    p.competition_group ASC,
    p.division_id ASC;
"""

_EXPLICIT_SEASON_DIVISIONS_SQL = """
SELECT
    dt.division_id,
    dt.competition_id,
    dt.competition_group,
    dt.season,
    dt.season_start_year
FROM ingest_uk.division_targets AS dt
WHERE dt.season = ANY(%(seasons)s::text[])
ORDER BY dt.season_start_year DESC, dt.competition_group ASC, dt.division_id ASC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def _row_to_division_key(row: dict[str, Any]) -> DivisionKey:
    return DivisionKey(
        division_id=int(row["division_id"]),
        competition_id=int(row["competition_id"]),
        competition_group=cast(UkCompetitionGroup, str(row["competition_group"])),
        season=str(row["season"]),
        season_start_year=int(row["season_start_year"]),
    )


def pending_divisions(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[DivisionKey, str]]:
    """Return ``(DivisionKey, reason)`` pairs pending fixture collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_DIVISIONS_SQL).fetchall()
    queue = [(_row_to_division_key(row), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


async def fetch_division_bundle(
    client: UkClient,
    key: DivisionKey,
) -> ApiResponse:
    """Fetch both ``/results`` and ``/upcoming`` for one division into one bundle."""
    results_resp = await client.fetch_division_matches(key.division_id, upcoming=False)
    upcoming_resp = await client.fetch_division_matches(key.division_id, upcoming=True)
    combined = {
        "results": results_resp.data,
        "upcoming": upcoming_resp.data,
    }
    wire_bytes = json.dumps(
        combined,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return ApiResponse(
        status_code=results_resp.status_code,
        content=wire_bytes,
        data=combined,
    )


def check_payload(key: DivisionKey, payload: object) -> Checked:
    """Validate one combined division ``{"results": ..., "upcoming": ...}`` object."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for division matches, got {type(payload).__name__}"
        )
    problems: list[str] = []
    for bucket in ("results", "upcoming"):
        section = payload.get(bucket)
        if not isinstance(section, dict):
            problems.append(f"missing or non-object {bucket!r}")
            continue
        matches = section.get("matches")
        if not isinstance(matches, list):
            problems.append(f"missing or non-list '{bucket}.matches'")
            continue
        for idx, item in enumerate(matches):
            if not isinstance(item, dict):
                problems.append(f"{bucket}.matches[{idx}] is not an object")
                continue
            raw_id = item.get("id")
            if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
                problems.append(f"{bucket}.matches[{idx}] invalid 'id': {raw_id!r}")
            raw_div = item.get("divisionId")
            if raw_div is not None and (
                isinstance(raw_div, bool) or raw_div != key.division_id
            ):
                problems.append(
                    f"{bucket}.matches[{idx}] divisionId {raw_div!r} != "
                    f"{key.division_id}"
                )

    results_count, upcoming_count = count_division_ties(payload)
    return Checked(
        results_count + upcoming_count,
        error=rows_error(problems),
        facts={"results": results_count, "upcoming": upcoming_count},
    )


DIVISION_MATCHES = Endpoint[DivisionKey, UkClient](
    name="uk_division_matches",
    endpoint=ENDPOINT_UK_DIVISION_MATCHES,
    unit="division",
    found_label="ties",
    fetch=fetch_division_bundle,
    check=check_payload,
    raw_table="ingest_uk.division_matches_raw",
    entity_key=lambda key: str(key.division_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[DivisionKey, str | None]]:
    if seasons is None:
        return pending_divisions(connection)
    requested = check_known_seasons(connection, seasons)
    rows = connection.execute(
        _EXPLICIT_SEASON_DIVISIONS_SQL,
        {"seasons": requested},
    ).fetchall()
    return [(_row_to_division_key(row), None) for row in rows]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-uk-divisions-collect``."""
    return collector_main(
        DIVISION_MATCHES,
        argv,
        description=(
            "Fetch pending British League Premier division results and upcoming "
            "fixtures into ingest_uk.division_matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit discovered UK season slugs to collect (e.g. 2025-2026), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UkClient,
        land_chunk=land_division_matches_chunk,
        ingest_schema="ingest_uk",
        ids_type=parse_uk_season_arg,
        concurrency=lambda settings: settings.uk_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
