"""Collect linked ``tabletennis.media`` player profiles into ``ingest_china``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from tt_stats.china.land import (
    PlayerSlugKey,
    count_player_bio_fields,
    land_players_chunk,
)
from tt_stats.china.parse_ttmedia_player import parse_ttmedia_player_profile
from tt_stats.core.clients.china_api import ChinaClient
from tt_stats.core.clients.china_routes import validate_ttmedia_slug
from tt_stats.core.clients.http import ApiPayloadError, ApiResponse
from tt_stats.core.collector import (
    Checked,
    Endpoint,
    PayloadShapeError,
    collector_main,
)
from tt_stats.core.ingest_runs import ENDPOINT_CHINA_TTMEDIA_PLAYER

if TYPE_CHECKING:
    from psycopg import Connection

    from tt_stats.core.config import Settings

_PENDING_PLAYERS_SQL = """
SELECT
    p.player_slug,
    p.reason
FROM ingest_china.players_pending AS p
ORDER BY
    CASE p.reason
        WHEN 'new' THEN 0
        ELSE 1
    END,
    p.player_slug ASC;
"""


def parse_player_slug_arg(raw: str) -> str:
    """Parse one ``--players`` CLI slug argument."""
    try:
        return validate_ttmedia_slug(raw.strip(), name="player_slug")
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def pending_players(
    connection: Connection[Any],
    limit: int | None = None,
) -> list[tuple[PlayerSlugKey, str]]:
    """Return ``(PlayerSlugKey, reason)`` pairs pending profile collection."""
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
    ):
        raise ValueError(f"limit must be a positive integer or None, got {limit!r}")
    rows = connection.execute(_PENDING_PLAYERS_SQL).fetchall()
    queue = [
        (
            PlayerSlugKey(
                player_slug=validate_ttmedia_slug(
                    str(row["player_slug"]), name="player_slug"
                )
            ),
            str(row["reason"]),
        )
        for row in rows
    ]
    return queue[:limit]


async def _fetch_player(client: ChinaClient, key: PlayerSlugKey) -> ApiResponse:
    response = await client.fetch_ttmedia_player(key.player_slug)
    try:
        parsed = parse_ttmedia_player_profile(
            response.data,
            player_slug=key.player_slug,
        )
    except ValueError as error:
        raise ApiPayloadError(str(error), status_code=response.status_code) from error
    return ApiResponse(
        status_code=response.status_code,
        content=response.content,
        data=parsed,
    )


def check_player_payload(key: PlayerSlugKey, payload: object) -> Checked:
    """Validate one parsed ``tabletennis.media`` player bio object."""
    if not isinstance(payload, dict):
        raise PayloadShapeError(
            f"expected parsed player JSON object, got {type(payload).__name__}"
        )
    if payload.get("player_slug") != key.player_slug:
        return Checked(
            0,
            error=(
                f"player_slug {payload.get('player_slug')!r} does not match "
                f"expected {key.player_slug!r}"
            ),
        )
    populated = count_player_bio_fields(payload)
    return Checked(populated)


TTMEDIA_PLAYERS = Endpoint[PlayerSlugKey, ChinaClient](
    name="china_ttmedia_players",
    endpoint=ENDPOINT_CHINA_TTMEDIA_PLAYER,
    unit="player",
    found_label="bio fields",
    fetch=_fetch_player,
    check=check_player_payload,
    raw_table="ingest_china.players_raw",
    entity_key=lambda key: key.player_slug,
)


def _queue(
    connection: Connection[Any],
    _settings: Settings,
    slugs: list[str] | None,
) -> Sequence[tuple[PlayerSlugKey, str | None]]:
    if slugs is None:
        return pending_players(connection)
    deduped: list[tuple[PlayerSlugKey, str | None]] = []
    seen: set[str] = set()
    for slug in slugs:
        validated = validate_ttmedia_slug(slug, name="player_slug")
        if validated not in seen:
            seen.add(validated)
            deduped.append((PlayerSlugKey(player_slug=validated), None))
    return deduped


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point used by ``tt-china-players-collect``."""
    return collector_main(
        TTMEDIA_PLAYERS,
        argv,
        description=(
            "Fetch pending tabletennis.media player profiles into "
            "ingest_china.players_raw."
        ),
        ids_flag="--players",
        ids_help="Explicit tabletennis.media player slugs to fetch (e.g. wang-chuqin).",
        queue=_queue,
        client_factory=ChinaClient,
        land_chunk=land_players_chunk,
        ingest_schema="ingest_china",
        ids_type=parse_player_slug_arg,
        concurrency=lambda settings: settings.china_max_concurrent_requests,
    )


if __name__ == "__main__":
    raise SystemExit(main())
