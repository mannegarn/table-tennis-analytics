"""Collect finished T.League tie details into ``ingest_tleague.matches_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError
from tt_stats.core.clients.tleague_api import TleagueClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TLEAGUE_MATCH
from tt_stats.tleague.land import MatchKey, MatchLandingData, land_matches_chunk
from tt_stats.tleague.parse import parse_match_detail_html

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Newest season first, then numeric-order tie_id without bigint overflow risk.
_PENDING_MATCHES_SQL = """
SELECT
    p.tie_id,
    p.season,
    p.season_start_year,
    p.gender,
    p.stage,
    p.reason
FROM ingest_tleague.matches_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    p.season_start_year DESC,
    length(p.tie_id) ASC,
    p.tie_id ASC;
"""


def pending_matches(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[MatchKey, str]]:
    """Return ``(MatchKey, reason)`` pairs pending collection."""
    rows = connection.execute(
        _PENDING_MATCHES_SQL,
        {"seasons": list(seasons) if seasons is not None else None},
    ).fetchall()
    queue = [
        (
            MatchKey(
                tie_id=str(row["tie_id"]),
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
                gender=str(row["gender"]),
                stage=str(row["stage"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: MatchKey, raw: object) -> Checked:
    """Parse (if HTML) and validate one finished T.League tie detail payload."""
    landing: MatchLandingData | dict[str, Any]
    if isinstance(raw, str):
        try:
            parsed = parse_match_detail_html(
                raw,
                tie_id=key.tie_id,
                season=key.season,
                season_start_year=key.season_start_year,
                gender=key.gender,
                stage=key.stage,
            )
        except ApiPayloadError as error:
            raise PayloadShapeError(str(error)) from error
        payload: object = parsed
        landing = MatchLandingData(payload=parsed, raw_html=raw)
    elif isinstance(raw, MatchLandingData):
        payload = raw.payload
        if not raw.raw_html.strip():
            raise PayloadShapeError(f"empty raw_html for tie_id={key.tie_id}")
        landing = raw
    elif isinstance(raw, dict):
        payload = raw
        landing = raw
    else:
        raise PayloadShapeError(
            f"expected match HTML or JSON object, got {type(raw).__name__}"
        )

    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected match JSON object, got {type(payload).__name__}"
        )

    rubbers = object_rows(payload.get("rubbers"), what="rubber rows")
    if not rubbers:
        raise PayloadShapeError(
            f"finished tie_id={key.tie_id} returned 0 rubber sections"
        )

    problems: list[str] = []
    if str(payload.get("tie_id", "")).strip() != key.tie_id:
        problems.append(
            f"tie_id mismatch: expected {key.tie_id!r}, got {payload.get('tie_id')!r}"
        )
    if not any(bool(rubber.get("is_played")) for rubber in rubbers):
        problems.append(f"finished tie_id={key.tie_id} has 0 played rubbers")

    return Checked(len(rubbers), error=rows_error(problems), payload=landing)


MATCHES = Endpoint[MatchKey, TleagueClient](
    name="tleague_matches",
    endpoint=ENDPOINT_TLEAGUE_MATCH,
    unit="match",
    found_label="rubbers",
    fetch=lambda client, key: client.fetch_match_detail(key.tie_id),
    check=check_payload,
    raw_table="ingest_tleague.matches_raw",
    entity_key=lambda key: key.tie_id,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[MatchKey, str | None]]:
    return pending_matches(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-tleague-matches-collect``."""
    return collector_main(
        MATCHES,
        argv,
        description=(
            "Fetch pending finished T.League tie details into "
            "ingest_tleague.matches_raw."
        ),
        ids_flag="--seasons",
        ids_help=(
            "Limit collection to finished ties in these seasons (e.g. 2025-2026)."
        ),
        queue=_queue,
        client_factory=TleagueClient,
        land_chunk=land_matches_chunk,
        ingest_schema="ingest_tleague",
        ids_type=str,
        concurrency=lambda settings: settings.tleague_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
