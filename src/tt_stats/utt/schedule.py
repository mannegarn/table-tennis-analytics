"""Collect India UTT season fixture lists into ``ingest_utt.fixtures_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.utt_api import UttClient, parse_utt_season_title
from tt_stats.core.clients.utt_routes import validate_utt_slug
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_UTT_FIXTURES
from tt_stats.utt.discover import check_known_seasons, parse_positive_season_arg
from tt_stats.utt.land import (
    count_fixture_ties,
    land_fixtures_chunk,
    parse_optional_non_negative_score,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Active seasons and grace windows first, then stale catch-ups, retries, and new.
_PENDING_FIXTURES_SQL = """
SELECT
    p.season_number,
    p.reason
FROM ingest_utt.fixtures_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'active_season' THEN 0
        WHEN 'grace_window' THEN 1
        WHEN 'stale_after_end' THEN 2
        WHEN 'empty_retry' THEN 3
        ELSE 4
    END,
    p.season_number DESC;
"""


def _validate_optional_limit(limit: int | None) -> int | None:
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    return limit


def pending_seasons(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[int, str]]:
    """Return ``(season_number, reason)`` pairs pending fixtures collection."""
    validated_limit = _validate_optional_limit(limit)
    rows = connection.execute(_PENDING_FIXTURES_SQL).fetchall()
    queue = [(int(row["season_number"]), str(row["reason"])) for row in rows]
    return queue[:validated_limit]


def check_payload(season_number: int, payload: object) -> Checked:
    """Validate one UTT ``/api/fixtures?season={N}`` JSON envelope."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected a JSON object for UTT fixtures, got {type(payload).__name__}"
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PayloadShapeError(
            f"expected JSON object 'data' in UTT fixtures, got {type(data).__name__}"
        )
    fixtures = data.get("fixturesAndResults")
    if not isinstance(fixtures, list):
        raise PayloadShapeError(
            "expected list 'data.fixturesAndResults' in UTT fixtures, "
            f"got {type(fixtures).__name__}"
        )
    for idx, row in enumerate(fixtures):
        if not isinstance(row, dict):
            raise PayloadShapeError(
                f"fixture row {idx} is not an object: {type(row).__name__}"
            )

    problems: list[str] = []
    with_slug = 0
    completed_ties = 0

    for idx, row in enumerate(fixtures):
        raw_season = row.get("season")
        if raw_season is not None:
            if not isinstance(raw_season, dict):
                problems.append(
                    f"row {idx} invalid 'season': expected object, "
                    f"got {type(raw_season).__name__}"
                )
            else:
                raw_title = raw_season.get("title")
                if raw_title is not None:
                    parsed = parse_utt_season_title(raw_title)
                    if parsed != season_number:
                        problems.append(
                            f"row {idx} season.title {raw_title!r} does not match "
                            f"requested season {season_number}"
                        )

        raw_slug = row.get("slug")
        if raw_slug is not None:
            if not isinstance(raw_slug, str):
                problems.append(f"row {idx} invalid 'slug': {raw_slug!r}")
            elif raw_slug.strip():
                try:
                    validate_utt_slug(raw_slug.strip())
                except ValueError:
                    problems.append(f"row {idx} invalid 'slug': {raw_slug!r}")
                else:
                    with_slug += 1

        raw_date = row.get("date")
        if raw_date is not None and not isinstance(raw_date, str):
            problems.append(f"row {idx} invalid 'date': {raw_date!r}")

        for score_field in ("team1Score", "team2Score"):
            raw_score = row.get(score_field)
            if raw_score is None:
                continue
            try:
                parse_optional_non_negative_score(raw_score)
            except ValueError:
                problems.append(f"row {idx} invalid {score_field!r}: {raw_score!r}")

        raw_status = row.get("eventStatus")
        if raw_status is not None:
            if not isinstance(raw_status, str):
                problems.append(f"row {idx} invalid 'eventStatus': {raw_status!r}")
            elif raw_status.strip().lower() == "completed":
                completed_ties += 1

    return Checked(
        count_fixture_ties(payload),
        error=rows_error(problems),
        facts={"with_slug": with_slug, "completed_ties": completed_ties},
    )


FIXTURES = Endpoint[int, UttClient](
    name="utt_fixtures",
    endpoint=ENDPOINT_UTT_FIXTURES,
    unit="season",
    found_label="ties",
    fetch=lambda client, season_number: client.fetch_fixtures(season_number),
    check=check_payload,
    raw_table="ingest_utt.fixtures_raw",
    entity_key=str,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[int] | None,
) -> Sequence[tuple[int, str | None]]:
    if seasons is None:
        return pending_seasons(connection)
    requested = check_known_seasons(connection, seasons)
    return [(season_number, None) for season_number in requested]


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-utt-schedule-collect``."""
    return collector_main(
        FIXTURES,
        argv,
        description=(
            "Fetch pending India UTT season fixtures into ingest_utt.fixtures_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Explicit discovered UTT season numbers to collect (e.g. 6 7), "
            "bypassing the pending view."
        ),
        queue=_queue,
        client_factory=UttClient,
        land_chunk=land_fixtures_chunk,
        ingest_schema="ingest_utt",
        ids_type=parse_positive_season_arg,
        concurrency=lambda settings: settings.utt_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
