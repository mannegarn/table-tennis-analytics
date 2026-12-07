"""Collect TTBL player season-profile payloads into ``ingest_ttbl.players_raw``."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from tt_stats.core.clients.http import ApiRequestError
from tt_stats.core.clients.ttbl_api import TtblClient
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
    rows_error,
)
from tt_stats.core.ingest_runs import ENDPOINT_TTBL_PLAYER
from tt_stats.ttbl.land import PlayerKey, land_players_chunk

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence

    from psycopg import Connection

    from tt_stats.core.clients.http import ApiResponse
    from tt_stats.core.collector import FetchSummary
    from tt_stats.core.config import Settings

#: Newest season first, then deterministic league_player_id.
_PENDING_PLAYERS_SQL = """
SELECT
    p.league_player_id,
    p.season,
    p.reason
FROM ingest_ttbl.players_pending AS p
WHERE %(seasons)s::text[] IS NULL
   OR p.season = ANY(%(seasons)s::text[])
ORDER BY
    p.season DESC,
    p.league_player_id ASC;
"""


def pending_players(
    connection: Connection[Any],
    limit: int | None = None,
    *,
    seasons: Sequence[str] | None = None,
) -> list[tuple[PlayerKey, str]]:
    """Return ``(PlayerKey, reason)`` pairs pending collection."""
    rows = connection.execute(
        _PENDING_PLAYERS_SQL,
        {"seasons": list(seasons) if seasons is not None else None},
    ).fetchall()
    queue = [
        (
            PlayerKey(
                league_player_id=str(row["league_player_id"]),
                season=str(row["season"]),
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


_PLAYER_ROUTE_PREFIX = "/en/bundesliga/players/"


def _redirect_target_player_id(payload: object) -> str | None:
    """Return a canonical player ID if ``payload`` redirects to another player."""
    if not isinstance(payload, dict):
        return None
    page_props = payload.get("pageProps")
    if not isinstance(page_props, dict):
        return None
    redirect = page_props.get("__N_REDIRECT")
    if not isinstance(redirect, str) or not redirect.startswith(_PLAYER_ROUTE_PREFIX):
        return None
    target = redirect[len(_PLAYER_ROUTE_PREFIX) :].strip("/")
    if not target or "/" in target:
        return None
    return target


def check_payload(key: PlayerKey, payload: object) -> Checked:
    """Validate one player ``_next/data`` JSON payload."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected player JSON object, got {type(payload).__name__}"
        )
    page_props = payload.get("pageProps")
    if not isinstance(page_props, dict):
        raise PayloadShapeError("missing 'pageProps' object in player payload")

    if "__N_REDIRECT" in page_props:
        raise PayloadShapeError(
            f"player {key.league_player_id} redirected to "
            f"{page_props.get('__N_REDIRECT')!r}"
        )

    player = page_props.get("player")
    if not isinstance(player, dict):
        raise PayloadShapeError("missing 'pageProps.player' object in player payload")

    problems: list[str] = []
    player_id = player.get("id")
    if not isinstance(player_id, str) or not player_id.strip():
        problems.append("missing non-empty 'player.id'")

    season_player = player.get("seasonPlayer")
    if not isinstance(season_player, dict):
        problems.append("missing 'player.seasonPlayer' object")
    else:
        permanent_id = season_player.get("playerId")
        if not isinstance(permanent_id, str) or not permanent_id.strip():
            problems.append("missing non-empty 'seasonPlayer.playerId'")

    return Checked(1, error=rows_error(problems))


async def _fetch_player(client: TtblClient, key: PlayerKey) -> ApiResponse:
    async def _fetch_id(player_id: str) -> ApiResponse:
        build_id = await client.get_build_id()
        try:
            return await client.fetch_player(build_id, player_id)
        except ApiRequestError as error:
            if error.status_code != 404:
                raise
            fresh_build_id = await client.refresh_build_id(failed_build_id=build_id)
            if fresh_build_id == build_id:
                raise
            return await client.fetch_player(fresh_build_id, player_id)

    response = await _fetch_id(key.league_player_id)
    target = _redirect_target_player_id(response.data)
    if target is not None and target != key.league_player_id:
        return await _fetch_id(target)
    return response


PLAYERS = Endpoint[PlayerKey, TtblClient](
    name="ttbl_players",
    endpoint=ENDPOINT_TTBL_PLAYER,
    unit="player",
    found_label="profiles",
    fetch=_fetch_player,
    check=check_payload,
    raw_table="ingest_ttbl.players_raw",
    entity_key=lambda key: key.league_player_id,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    seasons: list[str] | None,
) -> Sequence[tuple[PlayerKey, str | None]]:
    return pending_players(connection, seasons=seasons)


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-ttbl-players-collect``."""
    active_client: list[TtblClient] = []

    @asynccontextmanager
    async def _client_factory() -> AsyncIterator[TtblClient]:
        async with TtblClient() as client:
            active_client[:] = [client]
            yield client

    def _land_chunk(
        connection: Connection[Any],
        items: Sequence[tuple[FetchSummary[PlayerKey], Any]],
    ) -> list[PlayerKey]:
        build_id = active_client[0].build_id if active_client else None
        if build_id is None:
            raise RuntimeError("Cannot land player chunk without an active buildId")
        return land_players_chunk(connection, items, build_id=build_id)

    return collector_main(
        PLAYERS,
        argv,
        description=(
            "Fetch pending TTBL player profiles into ingest_ttbl.players_raw."
        ),
        ids_flag="--seasons",
        ids_help="Limit collection to players seen in these seasons (e.g. 2025-2026).",
        queue=_queue,
        client_factory=_client_factory,
        land_chunk=_land_chunk,
        ingest_schema="ingest_ttbl",
        ids_type=str,
        concurrency=lambda settings: settings.ttbl_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
