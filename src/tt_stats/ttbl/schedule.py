"""Collect TTBL gameday schedules into ``ingest_ttbl.gamedays_raw``."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiRequestError
from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.clients.ttbl_routes import validate_ttbl_competition
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    object_rows,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_GAMEDAY
from tt_stats.ttbl.land import GamedayKey, gameday_entity_key, land_gamedays_chunk

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence

    from psycopg import Connection

    from tt_stats.core.clients.http import ApiResponse
    from tt_stats.core.collector import FetchSummary
    from tt_stats.core.config import Settings

#: Current season first, then newest season, competition, and ascending gameday index.
_PENDING_GAMEDAYS_SQL = """
SELECT
    p.competition,
    p.season,
    p.gameday_index,
    p.reason
FROM ingest_ttbl.gamedays_pending AS p
WHERE (
    %(seasons)s::text[] IS NULL
    OR p.season = ANY(%(seasons)s::text[])
)
  AND (
    %(competition)s::text IS NULL
    OR p.competition = %(competition)s::text
)
ORDER BY
    (p.reason = 'current') DESC,
    p.season DESC,
    p.competition ASC,
    p.gameday_index ASC;
"""


def pending_gamedays(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
    competition: str | None = None,
) -> list[tuple[GamedayKey, str]]:
    """Return ``(GamedayKey, reason)`` pairs pending collection."""
    validated_comp = (
        validate_ttbl_competition(competition) if competition is not None else None
    )
    rows = connection.execute(
        _PENDING_GAMEDAYS_SQL,
        {
            "seasons": list(seasons) if seasons is not None else None,
            "competition": validated_comp,
        },
    ).fetchall()
    queue = [
        (
            GamedayKey(
                str(row["season"]),
                int(row["gameday_index"]),
                competition=str(row["competition"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


def check_payload(key: GamedayKey, payload: object) -> Checked:
    """Validate one gameday ``_next/data`` JSON payload and count its matches."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected gameday JSON object, got {type(payload).__name__}"
        )
    page_props = payload.get("pageProps")
    if not isinstance(page_props, dict):
        raise PayloadShapeError("missing 'pageProps' object in gameday payload")

    matches = object_rows(page_props.get("matches"), what="match rows")

    problems: list[str] = []
    selected = page_props.get("selectedGameday")
    if isinstance(selected, dict) and selected.get("index") is not None:
        selected_idx = selected.get("index")
        if (
            isinstance(selected_idx, bool)
            or not isinstance(selected_idx, int)
            or selected_idx != key.gameday_index
        ):
            problems.append(
                f"selectedGameday.index={selected_idx!r} != {key.gameday_index}"
            )

    for index, row in enumerate(matches):
        match_id = row.get("id")
        if not isinstance(match_id, str) or not match_id.strip():
            problems.append(f"match {index} missing non-empty 'id'")
        match_state = row.get("matchState")
        if not isinstance(match_state, str) or not match_state.strip():
            problems.append(f"match {index} missing non-empty 'matchState'")

    return Checked(len(matches), error=rows_error(problems))


async def _fetch_gameday(client: TtblClient, key: GamedayKey) -> ApiResponse:
    build_id = await client.get_build_id()
    try:
        return await client.fetch_gameday(
            build_id,
            key.season,
            key.gameday_index,
            competition=key.competition,
        )
    except ApiRequestError as error:
        if error.status_code != 404:
            raise
        # A mid-run Next.js deployment rotates buildId and makes old _next/data
        # URLs 404; refresh once and retry if the upstream buildId changed.
        fresh_build_id = await client.refresh_build_id(failed_build_id=build_id)
        if fresh_build_id == build_id:
            raise
        return await client.fetch_gameday(
            fresh_build_id,
            key.season,
            key.gameday_index,
            competition=key.competition,
        )


GAMEDAYS = Endpoint[GamedayKey, TtblClient](
    name="ttbl_schedule",
    endpoint=ENDPOINT_TTBL_GAMEDAY,
    unit="gameday",
    found_label="matches",
    fetch=_fetch_gameday,
    check=check_payload,
    raw_table="ingest_ttbl.gamedays_raw",
    entity_key=gameday_entity_key,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[GamedayKey, str | None]]:
    return pending_gamedays(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-schedule-collect``."""
    active_client: list[TtblClient] = []

    @asynccontextmanager
    async def _client_factory() -> AsyncIterator[TtblClient]:
        async with TtblClient() as client:
            active_client[:] = [client]
            yield client

    def _land_chunk(
        connection: Connection[Any],
        items: Sequence[tuple[FetchSummary[GamedayKey], Any]],
    ) -> list[GamedayKey]:
        build_id = active_client[0].build_id if active_client else None
        if build_id is None:
            raise RuntimeError("Cannot land gameday chunk without an active buildId")
        return land_gamedays_chunk(connection, items, build_id=build_id)

    return collector_main(
        GAMEDAYS,
        argv,
        description=(
            "Fetch pending TTBL gameday JSON schedules into ingest_ttbl.gamedays_raw. "
            "Fetches a fresh Next.js buildId once per non-empty run."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to gamedays in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=_client_factory,
        land_chunk=_land_chunk,
        ingest_schema="ingest_ttbl",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
