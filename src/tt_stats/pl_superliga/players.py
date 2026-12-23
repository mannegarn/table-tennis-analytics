"""Collect Polish player profiles into ``ingest_pl_superliga.players_raw``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.clients.pl_superliga_api import PlSuperligaClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_PL_SUPERLIGA_PLAYER
from tt_stats.pl_superliga.discover import check_known_seasons, parse_season_arg
from tt_stats.pl_superliga.land import PlayerKey, land_players_chunk
from tt_stats.pl_superliga.parse import canonical_json_bytes, parse_player_page

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Connection

    from tt_stats.core.config import Settings

#: Newest season first, then league and player ID ascending.
_PENDING_PLAYERS_SQL = """
SELECT
    p.player_id,
    p.league_id,
    p.season,
    p.season_start_year,
    p.division,
    p.reason
FROM ingest_pl_superliga.players_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    p.season_start_year DESC,
    p.league_id ASC,
    p.player_id ASC;
"""


def pending_players(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[PlayerKey, str]]:
    """Return ``(PlayerKey, reason)`` pairs pending player profile collection."""
    validated_seasons = (
        check_known_seasons(connection, seasons) if seasons is not None else None
    )
    rows = connection.execute(
        _PENDING_PLAYERS_SQL,
        {"seasons": validated_seasons},
    ).fetchall()
    queue = [
        (
            PlayerKey(
                player_id=int(row["player_id"]),
                league_id=int(row["league_id"]),
                season=str(row["season"]),
                season_start_year=int(row["season_start_year"]),
                division=str(row["division"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


async def _fetch_player_profile(
    client: PlSuperligaClient,
    key: PlayerKey,
) -> ApiResponse:
    """Fetch HTML, parse to canonical JSONB, and return canonical bytes for hashing."""
    response = await client.fetch_player(key.player_id)
    try:
        parsed = parse_player_page(response.data, expected_player_id=key.player_id)
    except ApiPayloadError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=canonical_json_bytes(parsed),
        data=parsed,
    )


def check_payload(key: PlayerKey, raw: object) -> Checked:
    """Validate one parsed Polish player profile payload against ``key``.

    Note: ``payload['league_id']`` is NOT forced to equal ``key.league_id``
    because reserve-team players registered in 1. liga can legitimately play
    up in Superliga/Ekstraklasa matches during the same season.
    """
    if not isinstance(raw, dict):
        raise PayloadShapeError(
            f"expected parsed player JSON object, got {type(raw).__name__}"
        )

    problems: list[str] = []
    player_id = raw.get("player_id")
    if (
        isinstance(player_id, bool)
        or not isinstance(player_id, int)
        or player_id != key.player_id
    ):
        problems.append(
            f"player_id mismatch: expected {key.player_id}, got {player_id!r}"
        )

    full_name = raw.get("full_name")
    has_name = isinstance(full_name, str) and bool(full_name.strip())
    if not has_name:
        problems.append(f"missing non-empty 'full_name': {full_name!r}")

    season = raw.get("season")
    if season is not None and season != key.season:
        problems.append(f"season mismatch: expected {key.season!r}, got {season!r}")

    birth_year = raw.get("birth_year")
    if birth_year is not None and (
        isinstance(birth_year, bool)
        or not isinstance(birth_year, int)
        or not (1920 <= birth_year <= 2030)
    ):
        problems.append(f"invalid 'birth_year': {birth_year!r}")

    return Checked(
        1 if has_name else 0,
        error=rows_error(problems),
        payload=raw,
        facts={"birth_year": birth_year},
    )


PLAYERS = Endpoint[PlayerKey, PlSuperligaClient](
    name="pl_superliga_players",
    endpoint=ENDPOINT_PL_SUPERLIGA_PLAYER,
    unit="player",
    found_label="profiles",
    fetch=_fetch_player_profile,
    check=check_payload,
    raw_table="ingest_pl_superliga.players_raw",
    entity_key=lambda key: str(key.player_id),
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[PlayerKey, str | None]]:
    return pending_players(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-pl-superliga-players-collect``."""
    return collector_main(
        PLAYERS,
        argv,
        description=(
            "Fetch pending Polish per-season player profiles into "
            "ingest_pl_superliga.players_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to players in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=PlSuperligaClient,
        land_chunk=land_players_chunk,
        ingest_schema="ingest_pl_superliga",
        ids_type=parse_season_arg,
        concurrency=lambda settings: settings.pl_superliga_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
